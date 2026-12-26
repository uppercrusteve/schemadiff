"""Local JSON Reference (``$ref``) resolution.

Only references inside the same JSON document are resolved:

* ``#``                 -> document root
* ``#/a/b~1c``          -> RFC 6901 JSON Pointer (``~0``/``~1`` unescaped,
                           URI percent-encoding decoded first)
* ``#name``             -> ``$anchor: "name"`` in the same document

Anything else (``http://...``, ``other.json#/...``) is *external*: it is never
fetched.  The diff engine reports such sites as ``unverified``.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import unquote

from .keywords import REF_SIBLING_ALLOWED


class SchemaError(ValueError):
    """Raised for malformed input schemas or unresolvable local references."""

    def __init__(
        self, message: str, source: str | None = None, pointer: str | None = None
    ):
        self.source = source
        self.pointer = pointer
        prefix = ""
        if source:
            prefix += f"{source}: "
        if pointer:
            prefix += f"{pointer}: "
        super().__init__(prefix + message)


def escape_pointer(token: str) -> str:
    """Escape one RFC 6901 reference token."""
    return str(token).replace("~", "~0").replace("/", "~1")


def join_pointer(base: str | None, *tokens: str) -> str | None:
    """Append escaped tokens to a JSON Pointer; ``None`` means "not present"."""
    if base is None:
        return None
    out = base
    for token in tokens:
        out += "/" + escape_pointer(token)
    return out


def has_validation_ref_siblings(node: Any) -> bool:
    """True when a ``$ref`` object also carries validation keywords.

    draft-07 ignores siblings of ``$ref`` while 2020-12 applies them next to the
    referenced schema.  We do not guess which dialect the validator uses.
    """
    if not isinstance(node, dict) or "$ref" not in node:
        return False
    return any(key not in REF_SIBLING_ALLOWED for key in node)


def _pointer_error(ref: str, detail: str) -> SchemaError:
    return SchemaError(f"本地 $ref {ref!r} 无法解析：{detail}")


def resolve_pointer(root: Any, pointer: str, ref: str = "") -> Any:
    """Resolve an RFC 6901 JSON Pointer inside ``root``."""
    if pointer == "":
        return root
    if not pointer.startswith("/"):
        raise _pointer_error(ref, f"非法 JSON Pointer {pointer!r}")
    current = root
    for raw_token in pointer[1:].split("/"):
        token = raw_token.replace("~1", "/").replace("~0", "~")
        if isinstance(current, dict):
            if token not in current:
                raise _pointer_error(ref, f"路径 {pointer!r} 中缺少键 {token!r}")
            current = current[token]
        elif isinstance(current, list):
            if not token.isdigit() or (len(token) > 1 and token.startswith("0")):
                raise _pointer_error(
                    ref, f"路径 {pointer!r} 中的数组下标 {token!r} 非法"
                )
            index = int(token)
            if index >= len(current):
                raise _pointer_error(ref, f"路径 {pointer!r} 的数组下标 {index} 越界")
            current = current[index]
        else:
            raise _pointer_error(ref, f"路径 {pointer!r} 无法继续解析（遇到标量）")
    return current


def _iter_subschemas(node: Any):
    """Yield every dict/list node reachable in the document (for anchors)."""
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        if isinstance(current, dict):
            stack.extend(reversed(list(current.values())))
        elif isinstance(current, list):
            stack.extend(reversed(current))


def _find_anchor(root: Any, name: str) -> Any | None:
    for node in _iter_subschemas(root):
        if isinstance(node, dict):
            anchor = node.get("$anchor")
            if isinstance(anchor, str) and anchor == name:
                return node
            node_id = node.get("$id")
            if isinstance(node_id, str) and node_id == "#" + name:
                return node
    return None


def resolve_ref(root: Any, ref: str) -> tuple[str, Any]:
    """Resolve one ``$ref`` string.

    Returns ``("ok", target)`` or ``("external", None)``.  Raises
    :class:`SchemaError` for local references that cannot be resolved.
    """
    if not isinstance(ref, str):
        raise SchemaError("$ref 必须是字符串")
    if not ref.startswith("#"):
        return ("external", None)
    fragment = ref[1:]
    if fragment == "":
        return ("ok", root)
    if fragment.startswith("/"):
        decoded = unquote(fragment)
        if not decoded.startswith("/"):
            raise _pointer_error(ref, "百分号解码后不是合法 JSON Pointer")
        return ("ok", resolve_pointer(root, decoded, ref))
    name = unquote(fragment)
    target = _find_anchor(root, name)
    if target is None:
        raise _pointer_error(ref, f"未找到 $anchor {name!r}")
    return ("ok", target)


def deref(node: Any, root: Any) -> tuple[str, Any, str | None]:
    """Follow a chain of local ``$ref`` objects starting at ``node``.

    Returns ``(kind, value, ref_string)`` where ``kind`` is one of:

    ``"ok"``            value is the fully resolved schema (dict or bool)
    ``"external"``      chain reaches a non-local reference (value is the
                        offending node, ref_string its ``$ref``)
    ``"ref_siblings"``  a referenced object also carries validation keywords
    ``"vacuous"``       a pure ``$ref`` cycle with no base constraint
    """
    current = node
    seen: set[int] = set()
    while isinstance(current, dict) and "$ref" in current:
        if has_validation_ref_siblings(current):
            return ("ref_siblings", current, current.get("$ref"))
        if id(current) in seen:
            return ("vacuous", True, None)
        seen.add(id(current))
        ref = current["$ref"]
        kind, target = resolve_ref(root, ref)
        if kind == "external":
            return ("external", current, ref)
        current = target
    return ("ok", current, None)
