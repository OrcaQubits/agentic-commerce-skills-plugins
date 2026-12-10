"""Turn a fetched well-known document into one finding.

Absence only fails a criterion when the route is selected and an official rule
puts the document at that exact location.
"""
import re

from .catalog import CHECKS
from .report import http_evidence


def is_newer(declared, check_id):
    """Is a declared version later than the one this check was written for?

    Protocols add and rename things. A later version that looks wrong to an old
    check is a reason to update the check, not evidence against the site.
    """
    reviewed = CHECKS[check_id]["requirement"]["version"] or ""
    numbers = [[int(n) for n in re.findall(r"\d+", v)] if isinstance(v, str) and re.match(r"^\d+(?:[.-]\d+)+$", v) else None
               for v in (declared, reviewed)]
    return None not in numbers and numbers[0] > numbers[1]


def newer_result(declared, violations):
    return ("unknown", "newer-version", "Version {} is newer than this check. Against the older rules: {}. Read the current "
            "specification before judging it.".format(declared, "; ".join(violations[:4])))


def record_document(ctx, rec, check_id, doc, validate, name, version=lambda value: None):
    """validate(value) returns violations; version(value) the version it declares."""
    if not rec.wants(check_id):
        return
    check = CHECKS[check_id]
    selected = check["route"] in ctx.routes
    evidence = [http_evidence(doc.response, kind="declaration" if doc.state == "ok" else "observation")]

    def add(observation, code, reason):
        rec.add(check_id, observation, code, reason, evidence)

    if doc.state == "ok":
        violations, declared = validate(doc.value), version(doc.value)
        if violations and is_newer(declared, check_id):
            add(*newer_result(declared, violations))
        elif violations:
            add("fail", "schema-violation", "The published {} violates its criterion: {}.".format(name, "; ".join(violations[:4])))
        else:
            add("pass", "declared", "A conforming {} is published.".format(name))
    elif doc.state == "malformed":
        add("fail", "malformed-document", "The published {} is not valid JSON ({}).".format(name, doc.detail))
    elif doc.state == "unsupported":
        add("unknown", "unsupported-response", "The probe could not inspect the {}: {}.".format(name, doc.detail))
    elif doc.state in ("unreachable", "refused"):
        add("unknown", "not-observed", "The {} could not be read ({}), so support is unknown.".format(name, doc.detail))
    elif not selected:
        add("not-applicable", "route-not-selected",
            "The {} route was not selected and the target does not declare it ({}).".format(check["route"], doc.detail))
    elif check["requirement"]["strength"] == "MUST":
        add("fail", "not-published", "The selected route requires a {} here; the response was {}.".format(name, doc.detail))
    else:
        add("unknown", "optional-document-absent",
            "No {} was served ({}). It is optional, so support is neither shown nor ruled out.".format(name, doc.detail))


def needs_profile(ctx, rec, check_id, doc):
    """Record a check that cannot run without a UCP profile. True when recorded."""
    if doc.state == "ok" and isinstance(doc.value, dict) and isinstance(doc.value.get("ucp"), dict):
        return False
    if CHECKS[check_id]["route"] in ctx.routes:
        rec.add(check_id, "blocked", "prerequisite-missing", "No usable UCP profile was read ({}).".format(
            doc.detail or "the ucp member is missing"), blocked_by=["r2.ucp-profile"])
    elif doc.state in ("absent", "redirect"):
        rec.add(check_id, "not-applicable", "route-not-selected",
                "The {} route was not selected and no UCP profile declares it.".format(CHECKS[check_id]["route"]))
    else:
        rec.add(check_id, "unknown", "not-observed", "No usable UCP profile was read ({}).".format(
            doc.detail or "the ucp member is missing"))
    return True
