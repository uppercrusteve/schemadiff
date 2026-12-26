"""A small, conservative instance validator for the supported subset.

It returns ``True`` (definitely valid), ``False`` (definitely invalid) or
``None`` (cannot decide: unsupported composition, unknown/custom keyword,
external reference, invalid regex for Python's ``re`` ...).

The validator is used for exact results when the OLD schema has a finite value
domain (``enum`` / ``const`` / null-boolean-only ``type``).  It is exported as
a convenience but makes no claim of full JSON Schema conformance.
"""

from __future__ import annotations

from fractions import Fraction
import re
from typing import Any

from .jsonutil import json_equal, is_number
from .keywords import KNOWN_KEYWORDS
from .refs import deref

__all__ = ["validate_instance"]


def _to_fraction(value: Any) -> Fraction:
    if isinstance(value, int):
        return Fraction(value)
    return Fraction(str(value))


def _is_multiple(value: Any, divisor: Any) -> bool:
    try:
        ratio = _to_fraction(value) / _to_fraction(divisor)
    except (ValueError, ZeroDivisionError):
        return False
    return ratio.denominator == 1


def _type_matches(type_value: Any, instance: Any) -> bool:
    names = [type_value] if isinstance(type_value, str) else type_value
    for name in names:
        if name == "null" and instance is None:
            return True
        if name == "boolean" and isinstance(instance, bool):
            return True
        if name == "object" and isinstance(instance, dict):
            return True
        if name == "array" and isinstance(instance, list):
            return True
        if name == "string" and isinstance(instance, str):
            return True
        if name == "number" and is_number(instance):
            return True
        if name == "integer" and is_number(instance):
            if isinstance(instance, int) or float(instance).is_integer():
                return True
    return False


def validate_instance(schema: Any, instance: Any) -> bool | None:
    """Validate ``instance`` against ``schema`` (True / False / None=unknown)."""
    return _validate(schema, instance, schema, set())


def _validate(schema: Any, instance: Any, root: Any, seen: set) -> bool | None:
    if schema is True:
        return True
    if schema is False:
        return False
    if not isinstance(schema, dict):
        return None

    key = (id(schema), id(instance))
    if key in seen:
        return True  # co-inductive guard for pure reference cycles
    seen.add(key)
    try:
        return _validate_dict(schema, instance, root, seen)
    finally:
        seen.discard(key)


def _validate_dict(schema: dict, instance: Any, root: Any, seen: set) -> bool | None:
    unknown = False

    if "$ref" in schema:
        kind, value, _ = deref(schema, root)
        if kind == "ok":
            return _validate(value, instance, root, seen)
        if kind == "vacuous":
            return True
        return None

    # --- generic -----------------------------------------------------------
    if "type" in schema and not _type_matches(schema["type"], instance):
        return False
    if "enum" in schema and not any(
        json_equal(instance, item) for item in schema["enum"]
    ):
        return False
    if "const" in schema and not json_equal(instance, schema["const"]):
        return False

    # --- numbers -----------------------------------------------------------
    if is_number(instance):
        try:
            if "minimum" in schema and instance < schema["minimum"]:
                return False
            if "maximum" in schema and instance > schema["maximum"]:
                return False
            if (
                "exclusiveMinimum" in schema
                and not instance > schema["exclusiveMinimum"]
            ):
                return False
            if (
                "exclusiveMaximum" in schema
                and not instance < schema["exclusiveMaximum"]
            ):
                return False
            if "multipleOf" in schema and not _is_multiple(
                instance, schema["multipleOf"]
            ):
                return False
        except TypeError:
            unknown = True

    # --- strings -----------------------------------------------------------
    if isinstance(instance, str):
        if "minLength" in schema and len(instance) < schema["minLength"]:
            return False
        if "maxLength" in schema and len(instance) > schema["maxLength"]:
            return False
        if "pattern" in schema:
            try:
                if re.search(schema["pattern"], instance) is None:
                    return False
            except re.error:
                unknown = True

    # --- arrays ------------------------------------------------------------
    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            return False
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            return False
        if schema.get("uniqueItems") is True:
            for i in range(len(instance)):
                for j in range(i + 1, len(instance)):
                    if json_equal(instance[i], instance[j]):
                        return False
        if "prefixItems" in schema:
            for i, sub in enumerate(schema["prefixItems"]):
                if i < len(instance):
                    result = _validate(sub, instance[i], root, seen)
                    if result is False:
                        return False
                    if result is None:
                        unknown = True
            if "items" in schema:
                for item in instance[len(schema["prefixItems"]) :]:
                    result = _validate(schema["items"], item, root, seen)
                    if result is False:
                        return False
                    if result is None:
                        unknown = True
        elif "items" in schema:
            items = schema["items"]
            if isinstance(items, list):
                for i, sub in enumerate(items):
                    if i < len(instance):
                        result = _validate(sub, instance[i], root, seen)
                        if result is False:
                            return False
                        if result is None:
                            unknown = True
                if "additionalItems" in schema:
                    for item in instance[len(items) :]:
                        result = _validate(schema["additionalItems"], item, root, seen)
                        if result is False:
                            return False
                        if result is None:
                            unknown = True
            else:
                for item in instance:
                    result = _validate(items, item, root, seen)
                    if result is False:
                        return False
                    if result is None:
                        unknown = True
        if "contains" in schema:
            minimum = schema.get("minContains", 1)
            maximum = schema.get("maxContains")
            count_true = 0
            unknown_count = 0
            for item in instance:
                result = _validate(schema["contains"], item, root, seen)
                if result is True:
                    count_true += 1
                elif result is None:
                    unknown_count += 1
            if maximum is not None and count_true > maximum:
                return False
            if count_true + unknown_count < minimum:
                return False
            if count_true < minimum:
                unknown = True
            if maximum is not None and unknown_count and count_true <= maximum:
                unknown = True
        if "unevaluatedItems" in schema:
            unknown = True

    # --- objects -----------------------------------------------------------
    if isinstance(instance, dict):
        if "minProperties" in schema and len(instance) < schema["minProperties"]:
            return False
        if "maxProperties" in schema and len(instance) > schema["maxProperties"]:
            return False
        for name in schema.get("required", []):
            if name not in instance:
                return False
        properties = schema.get("properties", {})
        patterns = schema.get("patternProperties", {})
        matched_by_pattern: set[str] = set()
        for key, value in instance.items():
            if key in properties:
                result = _validate(properties[key], value, root, seen)
                if result is False:
                    return False
                if result is None:
                    unknown = True
            for pattern, sub in patterns.items():
                try:
                    matched = re.search(pattern, key) is not None
                except re.error:
                    unknown = True
                    continue
                if matched:
                    matched_by_pattern.add(key)
                    result = _validate(sub, value, root, seen)
                    if result is False:
                        return False
                    if result is None:
                        unknown = True
            if key not in properties and key not in matched_by_pattern:
                if "additionalProperties" in schema:
                    result = _validate(
                        schema["additionalProperties"], value, root, seen
                    )
                    if result is False:
                        return False
                    if result is None:
                        unknown = True
        if "propertyNames" in schema:
            for key in instance:
                result = _validate(schema["propertyNames"], key, root, seen)
                if result is False:
                    return False
                if result is None:
                    unknown = True
        if "dependentRequired" in schema:
            for key, deps in schema["dependentRequired"].items():
                if key in instance:
                    for dep in deps:
                        if dep not in instance:
                            return False
        if "dependencies" in schema:
            for key, dep in schema["dependencies"].items():
                if key in instance:
                    if isinstance(dep, list):
                        for name in dep:
                            if name not in instance:
                                return False
                    else:
                        result = _validate(dep, instance, root, seen)
                        if result is False:
                            return False
                        if result is None:
                            unknown = True
        if "dependentSchemas" in schema:
            for key, dep in schema["dependentSchemas"].items():
                if key in instance:
                    result = _validate(dep, instance, root, seen)
                    if result is False:
                        return False
                    if result is None:
                        unknown = True
        if "if" in schema:
            condition = _validate(schema["if"], instance, root, seen)
            if condition is True:
                if "then" in schema:
                    result = _validate(schema["then"], instance, root, seen)
                    if result is False:
                        return False
                    if result is None:
                        unknown = True
            elif condition is False:
                if "else" in schema:
                    result = _validate(schema["else"], instance, root, seen)
                    if result is False:
                        return False
                    if result is None:
                        unknown = True
            else:
                if "then" in schema or "else" in schema:
                    unknown = True
        if "unevaluatedProperties" in schema:
            unknown = True

    # --- boolean combinators ----------------------------------------------
    if "allOf" in schema:
        for sub in schema["allOf"]:
            result = _validate(sub, instance, root, seen)
            if result is False:
                return False
            if result is None:
                unknown = True
    if "anyOf" in schema:
        results = [_validate(sub, instance, root, seen) for sub in schema["anyOf"]]
        if not any(result is True for result in results):
            if any(result is None for result in results):
                unknown = True
            else:
                return False
    if "oneOf" in schema:
        results = [_validate(sub, instance, root, seen) for sub in schema["oneOf"]]
        true_count = sum(1 for result in results if result is True)
        if true_count > 1:
            return False
        if any(result is None for result in results):
            unknown = True
        elif true_count == 0:
            return False
    if "not" in schema:
        result = _validate(schema["not"], instance, root, seen)
        if result is True:
            return False
        if result is None:
            unknown = True

    # --- keywords that may assert something we do not model ----------------
    for key in ("$dynamicRef", "$recursiveRef", "contentSchema", "$vocabulary"):
        if key in schema:
            unknown = True
    for key in schema:
        if key not in KNOWN_KEYWORDS:
            unknown = True
            break

    return None if unknown else True
