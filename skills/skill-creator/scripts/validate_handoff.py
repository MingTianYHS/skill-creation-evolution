#!/usr/bin/env python3
"""Validate a Skill Creator Handoff JSON file against the bundled schema."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
from pathlib import Path
from urllib.parse import urlsplit


SUPPORTED_KEYWORDS = {
    "$schema", "title", "description", "type", "required", "properties",
    "additionalProperties", "items", "const", "enum", "minLength",
    "maxLength", "pattern", "format",
}
TYPE_NAMES = {"object", "array", "string", "integer", "number", "boolean", "null"}


def _matches_type(value, expected):
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    raise ValueError(f"Unsupported JSON Schema type: {expected!r}")


def _validate_format(value, format_name):
    if format_name == "uri":
        try:
            return bool(urlsplit(value).scheme)
        except ValueError:
            return False
    if format_name == "date-time":
        if not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})",
            value,
        ):
            return False
        try:
            parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return False
        return parsed.tzinfo is not None
    raise ValueError(f"Unsupported JSON Schema format: {format_name!r}")


def validate_instance(instance, schema):
    """Validate the bounded JSON Schema subset used by Skill Handoff.

    Unsupported keywords and formats fail closed instead of being silently ignored.
    """
    errors = []

    def check(value, rule, location):
        if not isinstance(rule, dict):
            raise ValueError(f"{location}: schema rule must be an object")
        unsupported = set(rule) - SUPPORTED_KEYWORDS
        if unsupported:
            raise ValueError(
                f"{location}: unsupported JSON Schema keywords: {sorted(unsupported)}"
            )

        expected = rule.get("type")
        if expected is not None:
            allowed = expected if isinstance(expected, list) else [expected]
            if not allowed or any(name not in TYPE_NAMES for name in allowed):
                raise ValueError(f"{location}: unsupported JSON Schema type declaration")
            if not any(_matches_type(value, name) for name in allowed):
                errors.append(f"{location}: expected type {' or '.join(allowed)}")
                return

        if "const" in rule and value != rule["const"]:
            errors.append(f"{location}: value does not match const")
        if "enum" in rule and value not in rule["enum"]:
            errors.append(f"{location}: value is not in the allowed enum")

        if isinstance(value, str):
            if "minLength" in rule and len(value) < rule["minLength"]:
                errors.append(f"{location}: string is shorter than minLength")
            if "maxLength" in rule and len(value) > rule["maxLength"]:
                errors.append(f"{location}: string exceeds maxLength")
            if "pattern" in rule:
                try:
                    matched = re.search(rule["pattern"], value) is not None
                except re.error as exc:
                    raise ValueError(f"{location}: invalid schema pattern: {exc}") from exc
                if not matched:
                    errors.append(f"{location}: string does not match pattern")
            if "format" in rule and not _validate_format(value, rule["format"]):
                errors.append(f"{location}: string is not a valid {rule['format']}")

        if isinstance(value, dict):
            for name in rule.get("required", []):
                if name not in value:
                    errors.append(f"{location}: missing required property {name!r}")
            properties = rule.get("properties", {})
            if not isinstance(properties, dict):
                raise ValueError(f"{location}: properties must be an object")
            for name, child_rule in properties.items():
                if name in value:
                    check(value[name], child_rule, f"{location}.{name}")
            additional = rule.get("additionalProperties", True)
            extras = set(value) - set(properties)
            if additional is False and extras:
                errors.append(f"{location}: unexpected properties {sorted(extras)}")
            elif isinstance(additional, dict):
                for name in sorted(extras):
                    check(value[name], additional, f"{location}.{name}")
            elif not isinstance(additional, bool):
                raise ValueError(f"{location}: additionalProperties must be boolean or schema")

        if isinstance(value, list) and "items" in rule:
            for index, item in enumerate(value):
                check(item, rule["items"], f"{location}[{index}]")

    if not isinstance(schema, dict):
        raise ValueError("Handoff schema root must be an object")
    check(instance, schema, "$")
    if errors:
        raise ValueError("Handoff validation failed:\n- " + "\n- ".join(errors))
    return True


def validate_handoff_file(handoff_path, schema_path=None):
    """Load and validate one Handoff record using this package's bundled schema."""
    handoff_path = Path(handoff_path).expanduser()
    if schema_path is None:
        schema_path = (
            Path(__file__).resolve().parents[1]
            / "schemas"
            / "skill-handoff.schema.json"
        )
    schema_path = Path(schema_path).expanduser()
    try:
        record = json.loads(handoff_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid Handoff JSON: {exc}") from exc
    try:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid bundled Handoff schema JSON: {exc}") from exc
    validate_instance(record, schema)
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--handoff", required=True, help="Path to a Skill Handoff JSON file")
    args = parser.parse_args(argv)
    try:
        record = validate_handoff_file(args.handoff)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps({
        "valid": True,
        "handoff_id": record["handoff_id"],
        "skill_id": record["skill_id"],
        "schema": "schemas/skill-handoff.schema.json",
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
