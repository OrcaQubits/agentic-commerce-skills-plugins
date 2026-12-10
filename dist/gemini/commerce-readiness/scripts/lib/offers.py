"""Do two prices that a site states for one item contradict each other?

Two prices conflict only if they apply in the same situation. Shops state member
prices, list prices, quantity tiers, delivery charges and other sellers' offers for
one item, and all of them can be right. So each pair is "same", "different" or
"unclear", and unclear is reported as unknown, never as a conflict or as agreement.

The markup comes from strangers: every value is read to a fixed depth and size, and
the number of prices compared is limited.
"""
import datetime
import re
from decimal import Decimal

from .probe import as_list, schema_types

MOST_NODES, MOST_DEPTH, MOST_TEXT = 40, 6, 300      # per condition
MOST_SPECS, MOST_PER_ITEM, MOST_TOTAL = 50, 100, 2000  # prices per offer, per item and per sample
UNREADABLE = object()

# Absence has a meaning: no member tier is a price for everyone, no price type is the selling price.
ORDINARY_WITHOUT = ("priceType", "priceComponentType", "validForMemberTier", "eligibleCustomerType", "referenceQuantity", "billingDuration",
                    "billingIncrement", "businessFunction", "includesObject", "eligibleDuration", "eligibleTransactionVolume", "leaseLength")
# Absence means the page did not say.
UNSTATED_WITHOUT = ("priceCurrency", "seller", "offeredBy", "itemCondition", "eligibleRegion", "ineligibleRegion", "areaServed",
                    "valueAddedTaxIncluded", "serialNumber", "availableDeliveryMethod", "availableAtOrFrom", "addOn", "unitCode")
# Often worded differently for the same offer, so a difference settles nothing.
LOOSE = ("category", "acceptedPaymentMethod", "warranty")
CHARGES = {"DeliveryChargeSpecification", "PaymentChargeSpecification"}  # not prices of the item
DEFAULTS = {"priceType": ("saleprice",), "businessFunction": ("sell", "http://purl.org/goodrelations/v1#sell")}


def plain(value):
    """A bounded, hashable spelling, or None when nothing is stated. Raises ValueError when too large."""
    left = [MOST_NODES]

    def walk(node, depth):
        left[0] -= 1
        if left[0] < 0 or depth > MOST_DEPTH:
            raise ValueError("too large to compare")
        if isinstance(node, (dict, list, str)) and len(node) > (MOST_TEXT if isinstance(node, str) else MOST_NODES):
            raise ValueError("too large to compare")
        if isinstance(node, dict):
            if isinstance(node.get("name"), str) and node["name"].strip():
                return walk(node["name"], depth + 1)  # {"@type": "Country", "name": "US"} is "US"
            parts = [(str(k), walk(v, depth + 1)) for k, v in node.items() if k != "@type"]
            return tuple(sorted((p for p in parts if p[1] is not None), key=repr)) or None
        if isinstance(node, list):
            parts = sorted({p for p in (walk(v, depth + 1) for v in node) if p is not None}, key=repr)
            return parts[0] if len(parts) == 1 else tuple(parts) or None
        if node is None:
            return None
        return re.sub(r"^(https?://schema\.org/|schema:)|/$", "", str(node).strip().lower()) or None

    return walk(value, 0)


def number(value):
    """A finite Decimal of sensible size, or None when absent. Raises ValueError otherwise."""
    while isinstance(value, list) and len(value) == 1:
        value = value[0]
    if value is None or value == "" or value == []:
        return None
    text = str(value).strip() if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ""
    if re.match(r"^\d{1,3}(,\d{3})+(\.\d+)?$", text):
        text = text.replace(",", "")
    if not re.match(r"^[+-]?(\d{1,20}(\.\d{0,20})?|\.\d{1,20})([eE][+-]?\d)?$", text):
        raise ValueError("not a number")
    return Decimal(text)


def _scalar(value):
    value = next((v for v in as_list(value)[:5] if isinstance(v, (str, int)) and not isinstance(v, bool) and str(v).strip()), None)
    return None if value is None or len(str(value)) > MOST_TEXT else str(value).strip()


def _identity(thing, brand):
    """{kind: value}. All GTIN spellings are one kind."""
    found = {}
    for key in ("gtin", "gtin14", "gtin13", "gtin12", "gtin8"):
        digits = re.sub(r"[\s-]", "", _scalar(thing.get(key)) or "")
        if re.match(r"^\d{8,14}$", digits):
            found["gtin"] = digits.zfill(14)
            break
    for key in ("sku", "productID"):
        if _scalar(thing.get(key)):
            found[key] = _scalar(thing[key])
    if _scalar(thing.get("mpn")):
        found["mpn"] = (brand, _scalar(thing["mpn"]))  # two brands can use one part number
    return found


def identity(item, offer):
    try:
        brand = plain(item.get("brand"))
    except ValueError:
        brand = None
    of_item, of_offer = _identity(item, brand), _identity(offer, brand)
    if any(of_item.get(k, v) != v for k, v in of_offer.items()):
        return of_offer  # the offer is for another item than the one it is listed under
    return dict(of_item, **of_offer)


def _quantity(value):
    """(low, high, unit); None is open."""
    while isinstance(value, list) and len(value) == 1:
        value = value[0]
    if value in (None, "", [], {}):
        return None, None, None
    if not isinstance(value, dict):
        return number(value), number(value), "c62"  # C62 is one piece
    exact = number(value.get("value"))
    low, high = number(value.get("minValue")), number(value.get("maxValue"))
    low, high = (exact, exact) if low is None and high is None else (low, high)
    if low is None and high is None or None not in (low, high) and low > high:
        raise ValueError("not an interval")
    return low, high, plain(value.get("unitCode")) or plain(value.get("unitText")) or "c62"


def _moment(get, *names):
    """(date, time or None, whether a timezone is stated), normalized to UTC when it is."""
    value = next((_scalar(get(n)) for n in names if _scalar(get(n))), None)
    if value is None:
        return None
    found = re.match(r"^(\d{4}-\d\d-\d\d)(?:[T ](\d\d:\d\d)(:\d\d(?:\.\d+)?)?\s*(Z|[+-]\d\d:?\d\d)?)?$", value)
    if not found:
        raise ValueError("not a date")
    if not found.group(2):
        return datetime.datetime.strptime(found.group(1), "%Y-%m-%d").date(), None, False
    seconds, _, fraction = (found.group(3) or ":00").partition(".")
    text, zone = found.group(1) + found.group(2) + seconds, found.group(4)
    moment = datetime.datetime.strptime(text + (zone or "").replace("Z", "+0000").replace(":", ""), "%Y-%m-%d%H:%M:%S" + ("%z" if zone else ""))
    try:
        moment = moment.astimezone(datetime.timezone.utc) if zone else moment
    except OverflowError:
        raise ValueError("not a date")
    return moment.date(), (moment.time(), fraction[:MOST_TEXT].rstrip("0")), bool(zone)


def _exact(a, b):
    return a[1] is not None and b[1] is not None and a[2] == b[2]


def _same_moment(a, b):
    if a is None or b is None:
        return a is b
    return a[:2] == b[:2] if _exact(a, b) else a[0] == b[0]


def _before(end, start):
    if end is None or start is None:
        return False
    return end[:2] < start[:2] if _exact(end, start) else end[0] < start[0]


def _entry(offer, spec, serial, ids):
    """One stated price with its conditions. The specification is more precise than the offer around it."""
    def get(key):
        return spec[key] if spec.get(key) not in (None, "") else offer.get(key)

    entry = {"ids": ids, "offer": serial, "conditions": UNREADABLE}
    try:
        entry["price"] = number(get("price"))
    except ValueError:
        entry["price"] = UNREADABLE
    entry["shown"] = re.sub(r"\s+", " ", str(get("price")))[:40] if isinstance(get("price"), (str, int, float)) else "unreadable"
    try:
        availability = plain(get("availability"))
        entry["availability"] = re.sub(r"[^a-z]", "", availability) or None if isinstance(availability, str) else availability
        stated = {key: plain(get(key)) for key in ORDINARY_WITHOUT + UNSTATED_WITHOUT + LOOSE}
        for key, ordinary in DEFAULTS.items():
            stated[key] = None if stated[key] in ordinary else stated[key]
        entry["stated"] = stated
    except ValueError:
        entry.update(stated=None, availability=None)
        return entry
    try:
        # Identical wording is the same condition, even when it cannot be parsed.
        entry["wording"] = [plain(get(k)) for k in ("eligibleQuantity", "validFrom", "availabilityStarts", "validThrough", "priceValidUntil", "availabilityEnds")]
        entry["conditions"] = (_quantity(get("eligibleQuantity")), _moment(get, "validFrom", "availabilityStarts"),
                               _moment(get, "validThrough", "priceValidUntil", "availabilityEnds"))
    except ValueError:
        entry.setdefault("wording", None)
    return entry


def relation(a, b):
    """Do two prices apply in the same situation? "same", "different" or "unclear"."""
    if any(a["ids"].get(k, v) != v for k, v in b["ids"].items() if k in ("sku", "gtin")):
        return "different"
    if a["stated"] is None or b["stated"] is None:
        return "unclear"
    # Variants often share a part number, so on its own it does not identify one item.
    unclear = not any(k in a["ids"] and k in b["ids"] for k in ("sku", "gtin"))
    for key, value in a["stated"].items():
        other = b["stated"][key]
        if value != other:
            if key in LOOSE or key in UNSTATED_WITHOUT and None in (value, other):
                unclear = True
            else:
                return "different"
    if a["wording"] is None or a["wording"] != b["wording"]:
        if UNREADABLE in (a["conditions"], b["conditions"]):
            return "unclear"
        (quantity, start, end), (quantity2, start2, end2) = a["conditions"], b["conditions"]
        if quantity[2] == quantity2[2] and (None not in (quantity[1], quantity2[0]) and quantity[1] < quantity2[0]
                                            or None not in (quantity2[1], quantity[0]) and quantity2[1] < quantity[0]):
            return "different"
        if _before(end, start2) or _before(end2, start):
            return "different"
        unclear = unclear or quantity != quantity2 or not (_same_moment(start, start2) and _same_moment(end, end2))
    return "unclear" if unclear else "same"


def _leaves(offers):
    """Individual offers, including those inside an AggregateOffer, whose own price is only a range."""
    waiting = [(o, 0) for o in reversed(offers)]
    while waiting:
        offer, depth = waiting.pop()
        nested = [o for o in as_list(offer.get("offers")) if isinstance(o, dict)]
        if nested and depth < 3:
            waiting += [(dict(o, priceCurrency=o.get("priceCurrency") or offer.get("priceCurrency")) if len(o) <= MOST_NODES * 5 else o, depth + 1)
                        for o in reversed(nested[:MOST_TOTAL])]
        if "AggregateOffer" not in schema_types(offer):
            yield offer


def _prices(offer, serial, ids):
    specs = [s for s in as_list(offer.get("priceSpecification"))[:MOST_SPECS] if isinstance(s, dict) and not CHARGES & schema_types(s)]
    priced = [s for s in specs if s.get("price") not in (None, "")]
    entries = [_entry(offer, s, serial, ids) for s in priced]
    own = offer.get("price") not in (None, "")
    if own or not priced:
        plainly = _entry(offer, {}, serial, ids)
        # A specification that repeats the offer's price states the conditions of that price.
        if not any(e["price"] == plainly["price"] and e["stated"] and not e["stated"]["priceType"] for e in entries):
            unpriced = [s for s in specs if s not in priced] if len(specs) - len(priced) == 1 else []
            entries.append(_entry(offer, unpriced[0], serial, ids) if unpriced else plainly)
    return entries


def _differ(a, b):
    """True, False, or None when a price cannot be read."""
    if None not in (a["price"], b["price"]):
        if UNREADABLE in (a["price"], b["price"]):
            if a["shown"] != b["shown"] or a["shown"] == "unreadable":
                return None
        elif a["price"] != b["price"]:
            return True
    # A missing price or availability is reported by r3.offer-fields, not as a disagreement.
    return None not in (a["availability"], b["availability"]) and a["availability"] != b["availability"]


def _say(entry):
    stated = entry["stated"] or {}
    return " ".join(str(x)[:40] for x in (entry["shown"] if entry["price"] is not None else "no price", (stated.get("priceCurrency") or "").upper(),
                                         entry["availability"]) if x)


def compare(item, offers, label, seen):
    """(conflicts, unclear, whether comparable prices were found) for one item.

    seen is a dict that carries prices across items and pages. One message per kind
    and item is enough to act on.
    """
    by_id = seen.setdefault("by_id", {})
    conflicts, unclear, repeated = [], [], False
    for offer in _leaves(offers):
        ids = identity(item, offer)
        if not ids:
            continue
        if len(as_list(offer.get("priceSpecification"))) > MOST_SPECS or seen.get("total", 0) >= MOST_TOTAL:
            unclear.append("{} has more prices than this check compares".format(label))
            if seen.get("total", 0) >= MOST_TOTAL:
                break
        seen["serial"] = seen.get("serial", 0) + 1
        for entry in _prices(offer, seen["serial"], ids):
            seen["total"] = seen.get("total", 0) + 1
            known = {id(e): e for key in ids.items() for e in by_id.get(key, [])}
            for other in known.values():
                how = relation(other, entry)
                if how == "different" or how == "unclear" and other["offer"] == entry["offer"] and UNREADABLE not in (other["conditions"], entry["conditions"]):
                    continue  # one offer that states a price and an exception to it is not unclear
                differ = _differ(other, entry)
                repeated = repeated or how == "same" and differ is False and None not in (other["price"], entry["price"])
                if differ or differ is None:
                    (conflicts if how == "same" and differ else unclear).append("{} is stated as {} and {}".format(label, _say(other), _say(entry)))
            if any(len(by_id.get(key, [])) >= MOST_PER_ITEM for key in ids.items()):
                unclear.append("{} has more prices than this check compares".format(label))
                break
            for key in ids.items():
                by_id.setdefault(key, []).append(entry)
            del conflicts[1:], unclear[1:]
    return conflicts[:1], unclear[:1], repeated or bool(conflicts)
