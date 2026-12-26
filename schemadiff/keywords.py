"""Keyword tables for the supported JSON Schema subset (draft-07 / 2020-12).

The tool models the common validation vocabulary shared by draft-07 and
2020-12.  Everything else is either an annotation (reported as ``info`` when it
changes) or a keyword whose change is reported as ``unverified``.
"""

from __future__ import annotations

TYPES = ("null", "boolean", "object", "array", "number", "integer", "string")

# Annotations: changing them is reported as ``info`` and never proves or breaks
# backward compatibility.
ANNOTATION_KEYWORDS = (
    "title",
    "description",
    "default",
    "examples",
    "example",
    "$comment",
    "readOnly",
    "writeOnly",
    "deprecated",
    "contentEncoding",
    "contentMediaType",
    "$schema",
    "$id",
    "$anchor",
)

# Keywords that carry no validation semantics at all (annotations + containers
# whose contents only matter when reached through $ref).
PURE_ANNOTATION_KEYS = frozenset(ANNOTATION_KEYWORDS) | frozenset(
    {"$defs", "definitions"}
)

# Validation keywords the structural comparator understands.
HANDLED_VALIDATION_KEYWORDS = frozenset(
    {
        "type",
        "enum",
        "const",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "multipleOf",
        "minLength",
        "maxLength",
        "pattern",
        "items",
        "minItems",
        "maxItems",
        "uniqueItems",
        "required",
        "properties",
        "additionalProperties",
        "minProperties",
        "maxProperties",
    }
)

# Keywords with validation semantics that are NOT structurally compared.  If
# they are identical on both sides they cancel out; if they change, the result
# is ``unverified`` (never silently treated as compatible).
UNSUPPORTED_KEYWORDS = (
    "allOf",
    "anyOf",
    "oneOf",
    "not",
    "if",
    "then",
    "else",
    "patternProperties",
    "propertyNames",
    "dependentSchemas",
    "dependentRequired",
    "dependencies",
    "prefixItems",
    "additionalItems",
    "contains",
    "minContains",
    "maxContains",
    "unevaluatedProperties",
    "unevaluatedItems",
    "$dynamicRef",
    "$recursiveRef",
    "$recursiveAnchor",
    "$dynamicAnchor",
    "$vocabulary",
    "contentSchema",
)

# ``format`` is an annotation by default in draft-07/2020-12 but many
# validators assert it.  A change is therefore reported as ``unverified``.
FORMAT_KEYWORD = "format"

# Every keyword this tool claims to know about.  Any other keyword is a
# custom/extension keyword: if it differs between the schemas we cannot know
# whether it asserts something, so the change is ``unverified``.
KNOWN_KEYWORDS = (
    HANDLED_VALIDATION_KEYWORDS
    | frozenset(UNSUPPORTED_KEYWORDS)
    | PURE_ANNOTATION_KEYS
    | frozenset({FORMAT_KEYWORD, "$ref"})
)

# Keywords allowed next to ``$ref`` without changing its validation meaning.
REF_SIBLING_ALLOWED = frozenset({"$ref"}) | PURE_ANNOTATION_KEYS
