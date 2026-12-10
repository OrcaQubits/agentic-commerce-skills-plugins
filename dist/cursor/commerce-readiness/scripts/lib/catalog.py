"""Load the committed check catalog, profiles and schemas."""
import json
import os

from .jsonschema_lite import errors

CONTRACT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "contract")


def load(name):
    with open(os.path.join(CONTRACT, name), encoding="utf-8") as f:
        return json.load(f)


CATALOG = load("checks.json")
CHECKS = {c["id"]: c for c in CATALOG["checks"]}
GROUPS = CATALOG["groups"]
OPERATIONS = CATALOG["operations"]
REVIEWED_AT = CATALOG["reviewed_at"]
_PROFILES = load("profiles.json")
PROFILES = {p["id"]: p for p in _PROFILES["profiles"]}
DEFAULT_PROFILE = _PROFILES["default"]
REPORT_SCHEMA = load("readiness-v2.schema.json")
CONFIG_SCHEMA = load("config.schema.json")


class InputError(ValueError):
    """Invalid caller input; the message is safe to show."""


def validate_config(config):
    found = errors(config, CONFIG_SCHEMA)
    if found:
        raise InputError("invalid configuration: " + "; ".join(found[:5]))
    unknown = sorted(set(config.get("not_applicable", {})) - set(CHECKS))
    if unknown:
        raise InputError("not_applicable names unknown checks: " + ", ".join(unknown))
    return config


def validate_supplied(document):
    found = errors(document, {"$ref": "#/$defs/suppliedDocument"}, REPORT_SCHEMA)
    if found:
        raise InputError("invalid evidence records: " + "; ".join(found[:5]))
    for index, record in enumerate(document["records"]):
        if record["kind"] == "observation" and not (record.get("observation") and record.get("reason")):
            raise InputError("records[{}]: an observation needs observation and reason".format(index))
        if record["check_id"] not in CHECKS:
            raise InputError("records[{}]: unknown check {}".format(index, record["check_id"]))
    return document["records"]


def report_errors(report):
    return errors(report, REPORT_SCHEMA)
