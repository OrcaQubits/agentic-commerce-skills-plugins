"""Remove credential-shaped values before anything is stored or returned."""
import re

MASK = "[redacted]"
PATTERNS = (
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)", re.S), MASK),
    (re.compile(r"\beyJ[\w-]{6,}\.[\w-]{6,}(?:\.[\w-]*)?"), MASK),
    (re.compile(r"\b(?:sk|rk|pk)_(?:live|test)_\w{8,}|\bwhsec_\w{8,}"), MASK),
    (re.compile(r"(?i)\b(bearer|basic|dpop)\s+[\w.~+/=-]{8,}"), r"\1 " + MASK),
    (re.compile(r"(?i)([\"']?(?:[\w-]*(?:token|secret|password|passwd|api[_-]?key|authorization|cookie|credential|session[_-]?id))"
                r"[\"']?\s*[:=]\s*)(\"[^\"]{4,}\"?|'[^']{4,}'?|[^\s\"'&,;}\]]{8,})"), r"\1" + MASK),
    (re.compile(r"(\"(?:d|p|q|dp|dq|qi|k)\"\s*:\s*)\"[\w-]{16,}\"?"), r"" + MASK),  # private JWK members
    (re.compile(r"(?i)(://)[^/\s:@]+:[^/\s@]+@"), r"\1" + MASK + "@"),
    (re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b"), "[email]"),
    (re.compile(r"\b\d(?:[ -]?\d){14,18}\b"), lambda match: _mask_card(match.group())),
)


def _mask_card(text):
    """Mask Luhn-valid 15-19 digit runs. GTINs have at most 14 digits and stay readable."""
    digits = [int(ch) for ch in reversed(text) if ch.isdigit()]
    total = sum(d if i % 2 == 0 else sum(divmod(2 * d, 10)) for i, d in enumerate(digits))
    return "[card number]" if total % 10 == 0 else text


SENSITIVE_KEY = re.compile(r"(?i)(?:token|secret|password|passwd|api[_-]?key|private[_-]?key|authorization|cookie|credential|session[_-]?id)s?$")


def redact(value):
    """Redact strings inside any JSON value; structure and other types are kept."""
    if isinstance(value, str):
        value = value.encode("utf-8", "replace").decode("utf-8")  # lone surrogates cannot be stored
        for pattern, replacement in PATTERNS:
            value = pattern.sub(replacement, value)
        return value
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, dict):
        return {redact(key): MASK if SENSITIVE_KEY.search(key) and item not in (None, "", [], {}) else redact(item)
                for key, item in value.items()}
    return value
