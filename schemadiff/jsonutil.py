"""Small JSON helpers shared by the loader, validator and diff engine.

Zero dependencies.  The helpers here deliberately avoid Python's ``==`` for
schema values because ``True == 1`` and ``False == 0`` in Python, while JSON
Schema (and JSON itself) treats booleans and numbers as different values.
"""

from __future__ import annotations

from typing import Any

_MISSING = object()


def is_number(value: Any) -> bool:
    """True for JSON numbers (int/float), never for booleans."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def json_equal(left: Any, right: Any) -> bool:
    """JSON value equality: 1 == 1.0, but True != 1; object key order ignored."""
    if isinstance(left, bool) or isinstance(right, bool):
        return isinstance(left, bool) and isinstance(right, bool) and left == right
    if is_number(left) or is_number(right):
        return is_number(left) and is_number(right) and left == right
    if left is None or right is None:
        return left is None and right is None
    if isinstance(left, str) or isinstance(right, str):
        return isinstance(left, str) and isinstance(right, str) and left == right
    if isinstance(left, list) or isinstance(right, list):
        if not (isinstance(left, list) and isinstance(right, list)):
            return False
        if len(left) != len(right):
            return False
        return all(json_equal(a, b) for a, b in zip(left, right))
    if isinstance(left, dict) or isinstance(right, dict):
        if not (isinstance(left, dict) and isinstance(right, dict)):
            return False
        if set(left.keys()) != set(right.keys()):
            return False
        return all(json_equal(left[k], right[k]) for k in left)
    return type(left) is type(right) and left == right


def json_in(needle: Any, haystack: list) -> bool:
    """Membership test using JSON equality instead of Python equality."""
    return any(json_equal(needle, item) for item in haystack)


def json_dumps(value: Any) -> str:
    """Compact, deterministic rendering used in human reports and reasons."""
    import json

    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(", ", ": ")
    )


def format_value(value: Any, limit: int = 96) -> str:
    """Render a before/after value for the Chinese text report."""
    text = json_dumps(value)
    if len(text) > limit:
        return text[: limit - 1] + "…"
    return text


def canonical_json(value: Any) -> Any:
    """Return a deep copy with object keys sorted (stable serialization)."""
    if isinstance(value, dict):
        return {key: canonical_json(value[key]) for key in sorted(value)}
    if isinstance(value, list):
        return [canonical_json(item) for item in value]
    return value
