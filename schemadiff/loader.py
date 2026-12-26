"""Loading and structural validation of input schemas."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .keywords import TYPES
from .refs import SchemaError, escape_pointer

__all__ = [
    "SchemaError",
    "load_schema_text",
    "load_schema_file",
    "validate_schema_shape",
]


def _bad(source: str, pointer: str, message: str) -> SchemaError:
    return SchemaError(message, source=source, pointer=pointer or "/")


def _reject_constant(token: str) -> Any:
    raise ValueError(f"JSON 不允许的数值常量 {token!r}")


def _is_schema(value: Any) -> bool:
    return isinstance(value, (dict, bool))


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_nonneg_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _check_schema_list(
    value: Any, source: str, pointer: str, *, allow_empty: bool
) -> None:
    if not isinstance(value, list):
        raise _bad(source, pointer, "必须是 schema 数组")
    if not value and not allow_empty:
        raise _bad(source, pointer, "不能为空数组")
    for index, item in enumerate(value):
        _check(item, f"{pointer}/{index}", source)


def _check_schema_map(value: Any, source: str, pointer: str) -> None:
    if not isinstance(value, dict):
        raise _bad(source, pointer, "必须是 名称→schema 的对象")
    for name, sub in value.items():
        _check(sub, f"{pointer}/{escape_pointer(name)}", source)


def _check(node: Any, pointer: str, source: str) -> None:
    if isinstance(node, bool):
        return
    if not isinstance(node, dict):
        raise _bad(source, pointer, "schema 必须是对象或布尔值")

    def sub(keyword: str, sub_node: Any, child_pointer: str | None = None) -> None:
        _check(
            sub_node, child_pointer or f"{pointer}/{escape_pointer(keyword)}", source
        )

    for keyword, value in node.items():
        path = f"{pointer}/{escape_pointer(keyword)}"
        if keyword == "type":
            if isinstance(value, str):
                if value not in TYPES:
                    raise _bad(source, path, f"未知的 type 名称 {value!r}")
            elif isinstance(value, list):
                if not value:
                    raise _bad(source, path, "type 数组不能为空")
                seen: set[str] = set()
                for item in value:
                    if not isinstance(item, str) or item not in TYPES:
                        raise _bad(source, path, f"type 数组包含非法类型 {item!r}")
                    if item in seen:
                        raise _bad(source, path, f"type 数组包含重复类型 {item!r}")
                    seen.add(item)
            else:
                raise _bad(source, path, "type 必须是字符串或字符串数组")

        elif keyword == "enum":
            if not isinstance(value, list) or len(value) == 0:
                raise _bad(source, path, "enum 必须是非空数组")

        elif keyword == "required":
            if not isinstance(value, list) or any(
                not isinstance(item, str) for item in value
            ):
                raise _bad(source, path, "required 必须是字符串数组")

        elif keyword in ("minimum", "maximum", "minimumCanEqual", "maximumCanEqual"):
            if not _is_number(value):
                raise _bad(source, path, f"{keyword} 必须是数值")

        elif keyword in ("exclusiveMinimum", "exclusiveMaximum"):
            if isinstance(value, bool):
                raise _bad(
                    source,
                    path,
                    f"不支持 draft-04 的布尔形式 {keyword}；请使用 draft-07/2020-12 的数值形式",
                )
            if not _is_number(value):
                raise _bad(source, path, f"{keyword} 必须是数值")

        elif keyword == "multipleOf":
            if not _is_number(value) or value <= 0:
                raise _bad(source, path, "multipleOf 必须是大于 0 的数值")

        elif keyword in (
            "minLength",
            "maxLength",
            "minItems",
            "maxItems",
            "minProperties",
            "maxProperties",
            "minContains",
            "maxContains",
        ):
            if not _is_nonneg_int(value):
                raise _bad(source, path, f"{keyword} 必须是非负整数")

        elif keyword in ("pattern", "format", "contentEncoding", "contentMediaType"):
            if not isinstance(value, str):
                raise _bad(source, path, f"{keyword} 必须是字符串")

        elif keyword == "uniqueItems":
            if not isinstance(value, bool):
                raise _bad(source, path, "uniqueItems 必须是布尔值")

        elif keyword in (
            "properties",
            "patternProperties",
            "$defs",
            "definitions",
            "dependentSchemas",
        ):
            _check_schema_map(value, source, path)

        elif keyword in (
            "additionalProperties",
            "additionalItems",
            "unevaluatedProperties",
            "unevaluatedItems",
            "propertyNames",
            "contains",
            "not",
            "if",
            "then",
            "else",
            "contentSchema",
        ):
            sub(keyword, value, path)

        elif keyword == "items":
            if isinstance(value, list):
                if "prefixItems" in node:
                    raise _bad(
                        source, path, "不能同时使用数组形式的 items 与 prefixItems"
                    )
                for index, item in enumerate(value):
                    _check(item, f"{path}/{index}", source)
            elif _is_schema(value):
                sub(keyword, value, path)
            else:
                raise _bad(source, path, "items 必须是 schema、布尔值或 schema 数组")

        elif keyword == "prefixItems":
            _check_schema_list(value, source, path, allow_empty=True)

        elif keyword in ("allOf", "anyOf", "oneOf"):
            _check_schema_list(value, source, path, allow_empty=False)

        elif keyword == "dependencies":
            if not isinstance(value, dict):
                raise _bad(source, path, "dependencies 必须是对象")
            for name, dep in value.items():
                dep_path = f"{path}/{escape_pointer(name)}"
                if isinstance(dep, list):
                    if any(not isinstance(item, str) for item in dep):
                        raise _bad(
                            source, dep_path, "数组形式的 dependencies 只能包含字符串"
                        )
                elif _is_schema(dep):
                    _check(dep, dep_path, source)
                else:
                    raise _bad(
                        source, dep_path, "dependencies 的值必须是 schema 或字符串数组"
                    )

        elif keyword == "dependentRequired":
            if not isinstance(value, dict):
                raise _bad(source, path, "dependentRequired 必须是对象")
            for name, dep in value.items():
                if not isinstance(dep, list) or any(
                    not isinstance(item, str) for item in dep
                ):
                    raise _bad(
                        source,
                        f"{path}/{escape_pointer(name)}",
                        "dependentRequired 的值必须是字符串数组",
                    )

        elif keyword == "$ref":
            if not isinstance(value, str) or value == "":
                raise _bad(source, path, "$ref 必须是非空字符串")

        elif keyword in ("$schema", "$id", "$anchor", "$dynamicAnchor"):
            if not isinstance(value, str):
                raise _bad(source, path, f"{keyword} 必须是字符串")

        elif keyword == "$recursiveAnchor":
            if not isinstance(value, bool):
                raise _bad(source, path, "$recursiveAnchor 必须是布尔值")

        elif keyword == "$vocabulary":
            if not isinstance(value, dict):
                raise _bad(source, path, "$vocabulary 必须是对象")

        elif keyword == "const":
            pass  # any JSON value

        elif keyword in ("$dynamicRef", "$recursiveRef"):
            if not isinstance(value, str):
                raise _bad(source, path, f"{keyword} 必须是字符串")

        elif keyword in (
            "title",
            "description",
            "$comment",
            "default",
            "examples",
            "example",
            "readOnly",
            "writeOnly",
            "deprecated",
        ):
            pass  # annotations: any JSON value

        else:
            # Unknown / extension keyword: carried along, never assumed harmless.
            pass


def validate_schema_shape(schema: Any, source: str = "schema") -> Any:
    """Validate the structural shape of a schema document; return it."""
    if not _is_schema(schema):
        raise _bad(source, "/", "根 schema 必须是 JSON 对象或布尔值")
    _check(schema, "", source)
    return schema


def load_schema_text(text: str, source: str = "<input>") -> Any:
    """Parse JSON text and validate schema shape."""
    try:
        data = json.loads(text, parse_constant=_reject_constant)
    except json.JSONDecodeError as exc:
        raise SchemaError(
            f"不是合法 JSON：第 {exc.lineno} 行第 {exc.colno} 列：{exc.msg}",
            source=source,
        )
    except ValueError as exc:
        raise SchemaError(f"不是合法 JSON：{exc}", source=source)
    return validate_schema_shape(data, source=source)


def load_schema_file(path: str | Path) -> Any:
    """Read, parse and validate a schema file."""
    source = str(path)
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise SchemaError("文件不存在", source=source)
    except IsADirectoryError:
        raise SchemaError("路径是目录而不是文件", source=source)
    except UnicodeDecodeError as exc:
        raise SchemaError(f"文件不是 UTF-8 文本：{exc}", source=source)
    except OSError as exc:
        raise SchemaError(f"无法读取文件：{exc.strerror or exc}", source=source)
    return load_schema_text(text, source=source)
