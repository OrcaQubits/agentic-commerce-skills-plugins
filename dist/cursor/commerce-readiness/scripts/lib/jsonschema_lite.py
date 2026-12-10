"""Validate the JSON Schema subset this repository's own contracts use.

Stdlib only. Canonical copy in commerce-readiness; scripts/sync_shared_modules.py
copies it into plugins that must install independently. An unsupported keyword
raises instead of being ignored, so a schema edit cannot silently weaken a check.
"""
import re

ANNOTATIONS = {"$schema", "$id", "$defs", "title", "description", "examples", "default"}
SUPPORTED = {"$ref", "type", "enum", "const", "required", "properties", "additionalProperties",
             "items", "pattern", "minLength", "minItems", "maxItems", "minimum", "maximum", "anyOf"}
TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}


def _is_type(value, name):
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, TYPES[name])


def _same(a, b):
    """JSON equality: true and 1 differ even though Python compares them equal."""
    return a == b and isinstance(a, bool) == isinstance(b, bool)


def resolve(root, ref):
    if not ref.startswith("#/"):
        raise ValueError("only local references are supported: " + ref)
    node = root
    for part in ref[2:].split("/"):
        node = node[part.replace("~1", "/").replace("~0", "~")]
    return node


def errors(value, schema, root=None, path="$"):
    """Return human-readable violations; an empty list means the value conforms."""
    root = schema if root is None else root
    unsupported = set(schema) - SUPPORTED - ANNOTATIONS
    if unsupported:
        raise ValueError("unsupported schema keywords at {}: {}".format(path, sorted(unsupported)))
    found = []
    if "$ref" in schema:
        found += errors(value, resolve(root, schema["$ref"]), root, path)
    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_is_type(value, n) for n in names):
            return found + ["{}: expected {}".format(path, " or ".join(names))]
    if "const" in schema and not _same(value, schema["const"]):
        found.append("{}: expected {!r}".format(path, schema["const"]))
    if "enum" in schema and not any(_same(value, option) for option in schema["enum"]):
        found.append("{}: {!r} is not one of {}".format(path, value, schema["enum"]))
    if "anyOf" in schema:
        branches = [errors(value, branch, root, path) for branch in schema["anyOf"]]
        if all(branches):
            found.append("{}: no alternative matches ({})".format(path, min(branches, key=len)[0]))
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            found.append("{}: must not be empty".format(path))
        if "pattern" in schema and not re.search(schema["pattern"], value):
            found.append("{}: {!r} does not match {}".format(path, value[:80], schema["pattern"]))
    if _is_type(value, "number"):
        if "minimum" in schema and value < schema["minimum"]:
            found.append("{}: below minimum {}".format(path, schema["minimum"]))
        if "maximum" in schema and value > schema["maximum"]:
            found.append("{}: above maximum {}".format(path, schema["maximum"]))
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in value:
                found.append("{}: missing {}".format(path, key))
        extra = schema.get("additionalProperties", True)
        for key, item in value.items():
            child = "{}.{}".format(path, key)
            if key in properties:
                found += errors(item, properties[key], root, child)
            elif extra is False:
                found.append("{}: unexpected member".format(child))
            elif isinstance(extra, dict):
                found += errors(item, extra, root, child)
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            found.append("{}: needs at least {} item(s)".format(path, schema["minItems"]))
        if len(value) > schema.get("maxItems", len(value)):
            found.append("{}: allows at most {} item(s)".format(path, schema["maxItems"]))
        if "items" in schema:
            for index, item in enumerate(value):
                found += errors(item, schema["items"], root, "{}[{}]".format(path, index))
    return found
