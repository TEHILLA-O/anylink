"""Lightweight JSON Schema validation for tool arguments."""

from __future__ import annotations

from typing import Any

from anylink.errors import ValidationError

_TYPE_MAP: dict[str, tuple[type, ...]] = {
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "object": (dict,),
    "array": (list,),
    "null": (type(None),),
}


def validate_arguments(schema: dict[str, Any], arguments: dict[str, Any]) -> dict[str, Any]:
    if schema.get("type", "object") != "object":
        raise ValidationError("tool input schema must be an object")
    if not isinstance(arguments, dict):
        raise ValidationError("tool arguments must be a JSON object")

    properties = schema.get("properties") or {}
    required = schema.get("required") or []
    additional = schema.get("additionalProperties", True)

    missing = [name for name in required if name not in arguments]
    if missing:
        raise ValidationError("missing required arguments: " + ", ".join(missing))

    cleaned: dict[str, Any] = {}
    for key, value in arguments.items():
        if key not in properties:
            if additional is False:
                raise ValidationError(f"unexpected argument: {key}")
            cleaned[key] = value
            continue
        cleaned[key] = _validate_value(key, value, properties[key])
    return cleaned


def _validate_value(name: str, value: Any, schema: dict[str, Any]) -> Any:
    expected = schema.get("type")
    if expected:
        allowed = _TYPE_MAP.get(expected)
        if allowed is None:
            return value
        if expected == "integer" and isinstance(value, bool):
            raise ValidationError(f"argument '{name}' must be an integer")
        if expected == "number" and isinstance(value, bool):
            raise ValidationError(f"argument '{name}' must be a number")
        if not isinstance(value, allowed):
            raise ValidationError(f"argument '{name}' must be of type {expected}")
    if "enum" in schema and value not in schema["enum"]:
        raise ValidationError(f"argument '{name}' must be one of {schema['enum']}")
    if expected == "object" and isinstance(value, dict):
        nested = {
            "type": "object",
            "properties": schema.get("properties") or {},
            "required": schema.get("required") or [],
            "additionalProperties": schema.get("additionalProperties", True),
        }
        return validate_arguments(nested, value)
    if expected == "array" and isinstance(value, list) and "items" in schema:
        return [_validate_value(f"{name}[]", item, schema["items"]) for item in value]
    return value


def object_schema(
    properties: dict[str, Any],
    *,
    required: list[str] | None = None,
    additional: bool = False,
) -> dict[str, Any]:
    schema: dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "additionalProperties": additional,
    }
    if required:
        schema["required"] = required
    return schema
