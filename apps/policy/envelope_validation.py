"""Index only the exact, mutually exclusive component guards of the policy schema."""
from functools import lru_cache

from jsonschema import Draft202012Validator, FormatChecker

from .registry import envelope_schema


def _guard(rule):
    # Anything else (including an else branch) must always be evaluated.
    if isinstance(rule, dict) and set(rule) == {"if", "then"}:
        match rule["if"]:
            case {"properties": {"component_id": {"const": str(key)}}}:
                if rule["if"] == {"properties": {"component_id": {"const": key}}}:
                    return key
    return None


@lru_cache(maxsize=1)
def _index():
    schema = envelope_schema()
    rules = [(rule, _guard(rule)) for rule in schema["allOf"]]
    return {
        key: {**schema, "allOf": [rule for rule, guard in rules if guard is None or guard == key]}
        for key in {guard for _, guard in rules if guard is not None}
    }


def envelope_errors(envelope):
    # Missing keys can match every JSON Schema "properties" predicate.
    # Keep the original schema for malformed and unknown components.
    key = envelope.get("component_id") if isinstance(envelope, dict) else None
    schema = _index().get(key, envelope_schema()) if type(key) is str else envelope_schema()
    return Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(envelope)
