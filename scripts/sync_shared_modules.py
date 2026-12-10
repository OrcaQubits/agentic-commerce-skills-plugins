"""Copy repository-owned contract files into plugins that install independently.

The first path is canonical. validate_inventory.py fails when a copy differs.
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
SHARED = (
    ("commerce-readiness/scripts/official_sources.py", "commerce-agent-workflows/scripts/official_sources.py"),
    ("commerce-readiness/scripts/contract/sources.json", "commerce-agent-workflows/references/sources.json"),
    ("commerce-readiness/scripts/lib/jsonschema_lite.py", "commerce-agent-workflows/scripts/jsonschema_lite.py"),
    ("commerce-readiness/scripts/contract/readiness-v2.schema.json", "commerce-agent-workflows/references/schemas/readiness-v2.schema.json"),
    ("x402-agentic-payments/scripts/payment_challenges.py", "commerce-readiness/scripts/lib/payment_challenges.py"),
)


def differing():
    return [(a, b) for a, b in SHARED if not (ROOT / b).is_file() or (ROOT / a).read_bytes() != (ROOT / b).read_bytes()]


if __name__ == "__main__":
    for source, target in differing():
        (ROOT / target).write_bytes((ROOT / source).read_bytes())
        print("Synchronized", target)
    sys.exit(0)
