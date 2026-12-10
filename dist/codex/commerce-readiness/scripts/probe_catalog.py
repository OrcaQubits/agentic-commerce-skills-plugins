#!/usr/bin/env python3
"""
R3 - Catalog representation.

Reads JSON-LD from a small product-page sample. Prefer explicit product_urls in
the configuration: without them the sample comes from sitemap path patterns,
and finding none says nothing about what the site sells.
"""
from lib.offers import compare
from lib.probe import PageMarkup, as_list, find_product_urls, looks_challenged, schema_types
from lib.report import http_evidence

DETAIL = ("r3.identifiers", "r3.offer-fields", "r3.offer-consistency")
CHECKS = ("r3.product-markup",) + DETAIL
IDENTIFIERS = ("sku", "gtin", "gtin8", "gtin12", "gtin13", "gtin14", "mpn", "productID")


def identifier(item):
    for key in IDENTIFIERS:
        for value in as_list(item.get(key)):
            if isinstance(value, (str, int)) and not isinstance(value, bool) and str(value).strip():
                return "{}:{}".format(key, str(value).strip())
    return None


def purchasable(markup):
    """(products, [(item, problem)]) with one entry per purchasable product or variant.

    problem names a missing variant-to-group association, or is None.
    """
    products = [o for o in markup.objects if {"Product", "ProductGroup"} & schema_types(o)]
    groups = {str(o.get("productGroupID")) for o in products if "ProductGroup" in schema_types(o) and o.get("productGroupID")}
    items = []
    for product in products:
        if "ProductGroup" in schema_types(product):
            variants = [v for v in as_list(product.get("hasVariant")) if isinstance(v, dict)]
            # A variant may be a reference to a Product described elsewhere on the page.
            items += [(v, None) for v in variants if set(v) - {"@id", "@type", "url"}]
            if not variants and product.get("offers"):
                items.append((product, "the product group has an offer but no variant"))
        else:
            parent = product.get("isVariantOf")
            group_id = product.get("inProductGroupWithID")
            orphan = group_id is not None and not parent and groups and str(group_id) not in groups
            items.append((product, "inProductGroupWithID matches no group on the page" if orphan else None))
    return products, items


def offers_of(item):
    return [o for o in as_list(item.get("offers")) if isinstance(o, dict)]


def offer_facts(offer):
    """Price, currency and availability. A price of 0 is a price."""
    spec = next((s for s in as_list(offer.get("priceSpecification")) if isinstance(s, dict)), {})

    def first(*values):
        return next((v for v in values if v is not None and v != ""), None)

    return {"price": first(offer.get("price"), offer.get("lowPrice"), spec.get("price")),
            "currency": first(offer.get("priceCurrency"), spec.get("priceCurrency")),
            "availability": first(offer.get("availability"))}


def inspect(markup, seen):
    """Problems per detail check for one page, plus whether offers repeat.

    seen carries offers across pages, so one SKU cannot have two prices unnoticed.
    """
    products, items = purchasable(markup)
    problems = dict({check: [] for check in DETAIL}, unclear=[])
    repeated = False
    for index, (item, association) in enumerate(items):
        key = identifier(item)
        label = key or "item {}".format(index + 1)
        if not key:
            problems["r3.identifiers"].append("{} has no identifier".format(label))
        if association:
            problems["r3.identifiers"].append("{}: {}".format(label, association))
        offers = offers_of(item)
        if not offers:
            problems["r3.offer-fields"].append("{} has no offer".format(label))
        for offer in offers:
            facts = offer_facts(offer)
            missing = [name for name, value in facts.items() if value is None]
            if missing:
                problems["r3.offer-fields"].append("{} lacks {}".format(label, ", ".join(missing)))
        conflicts, unclear, again = compare(item, offers, label, seen)
        problems["r3.offer-consistency"] += conflicts
        problems["unclear"] += unclear
        repeated = repeated or again
    return products, items, problems, repeated


def _unresolved(rec, observation, code, reason, evidence=(), blocked_by=()):
    for check in CHECKS:
        rec.add(check, observation, code, reason, evidence, blocked_by)


def probe(ctx, rec):
    explicit = ctx.config.get("product_urls")
    urls = explicit or find_product_urls(ctx)
    if not urls:
        _unresolved(rec, "blocked", "no-product-sample",
                    "No product page was supplied and sitemap path patterns found none. This does not show what the site sells.",
                    blocked_by=["product_urls in the assessment configuration"])
        return
    basis = "explicit product_urls" if explicit else "sitemap path patterns"
    limits = ["Sample: {} page(s) from {}.".format(len(urls), basis)]
    evidence, pages, unobserved = [], [], []
    for url in urls:
        r = ctx.get(url)
        outcome = "HTTP {}".format(r["status"]) if r["status"] else "no response"
        markup = PageMarkup(r["body"]) if r["status"] == 200 else None
        # Shops embed captcha scripts in ordinary pages, so wording alone does
        # not discard a page that carries markup.
        described = markup and purchasable(markup)[0]
        if markup and not described and looks_challenged(r):
            markup, outcome = None, "HTTP 200 resembling a challenge page"
        elif markup and not described and r["truncated"]:
            markup, outcome = None, "a page larger than the inspection limit"
        evidence.append(http_evidence(r, "{} from {}".format(outcome, basis)))
        if markup:
            pages.append((url, markup))
        else:
            unobserved.append(outcome)
    if not pages:
        seen = ", ".join(sorted(set(unobserved)))
        if set(unobserved) <= {"HTTP 401", "HTTP 403"}:
            _unresolved(rec, "blocked", "sample-refused", "Every sampled page refused this request ({}).".format(seen), evidence,
                        ["access to the sampled product pages from the test environment"])
        else:
            _unresolved(rec, "unknown", "sample-not-observed", "No sampled product page could be read ({}).".format(seen), evidence)
        return

    bare, invalid, totals, repeated = [], [], dict({check: [] for check in DETAIL}, unclear=[]), False
    inspected, seen = 0, {}
    for url, markup in pages:
        products, items, problems, again = inspect(markup, seen)
        if markup.malformed:
            invalid.append("{} invalid JSON-LD block(s) on {}".format(markup.malformed, url))
        if not products:
            bare.append((url, markup.og_type))
            continue
        inspected += 1
        repeated = repeated or again
        if not items:
            problems["r3.identifiers"].append("no purchasable item is described on " + url)
            problems["r3.offer-fields"].append("no purchasable item is described on " + url)
        for check in totals:
            totals[check] += problems[check]

    def add(check, observation, code, reason):
        rec.add(check, observation, code, reason, evidence, limits=limits)

    partial = "{} of {} sampled pages could not be read ({}).".format(
        len(unobserved), len(urls), ", ".join(sorted(set(unobserved)))) if unobserved else None
    confirmed = [u for u, og in bare if explicit or (og or "").startswith("product")]
    if confirmed:
        add("r3.product-markup", "fail", "markup-missing", "No Product or ProductGroup JSON-LD on {}.{}".format(
            ", ".join(confirmed), " " + "; ".join(invalid) + "." if invalid else ""))
    elif invalid:
        add("r3.product-markup", "fail", "malformed-markup", "; ".join(invalid) + ".")
    elif bare:
        add("r3.product-markup", "unknown", "sample-uncertain",
            "{} matched a product URL pattern but has no product markup; it may not be a product page.".format(
                ", ".join(u for u, _ in bare)))
    elif partial:
        add("r3.product-markup", "unknown", "sample-incomplete", partial)
    else:
        add("r3.product-markup", "pass", "markup-present", "Product markup is present on all {} sampled page(s).".format(len(pages)))

    for check in DETAIL:
        if not inspected:
            rec.add(check, "blocked", "prerequisite-missing", "No sampled page had product markup to inspect.",
                    blocked_by=["r3.product-markup"])
        elif totals[check]:
            more = len(totals[check]) - 4
            add(check, "fail", "criterion-not-met", "; ".join(totals[check][:4]) + (" and {} more".format(more) if more > 0 else "") + ".")
        elif check == "r3.offer-consistency" and totals["unclear"]:
            add(check, "unknown", "conditions-not-comparable", "{}. The conditions overlap or could not be compared, so this may be "
                "a valid special price or a conflict.".format("; ".join(totals["unclear"][:4])))
        elif check == "r3.offer-consistency" and not repeated:
            add(check, "not-applicable", "nothing-to-compare", "No identifier has more than one comparable offer in the sampled markup.")
        elif partial or inspected < len(pages):
            add(check, "unknown", "sample-incomplete", "No problem was found, but only {} of {} sampled pages could be inspected.".format(
                inspected, len(urls)))
        else:
            add(check, "pass", "criterion-met", "Met for every purchasable item on the {} sampled page(s).".format(inspected))
