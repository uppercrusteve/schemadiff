"""Core comparison engine: OLD-valid instances must stay NEW-valid.

Every finding is one of four severities:

* ``breaking``    – old-valid instances exist that the new schema rejects
* ``compatible``  – the change relaxes / preserves the accepted set
* ``info``        – annotations or declarations that do not affect validity
* ``unverified``  – not reliably decidable here; never presented as safe
"""

from __future__ import annotations

from fractions import Fraction
import math
from typing import Any

from .jsonutil import (
    format_value,
    is_number,
    json_dumps,
    json_equal,
    json_in,
)
from .keywords import (
    ANNOTATION_KEYWORDS,
    PURE_ANNOTATION_KEYS,
    UNSUPPORTED_KEYWORDS,
)
from .loader import validate_schema_shape
from .model import Finding, Report
from .refs import SchemaError, deref, join_pointer
from .validator import validate_instance

_MISSING = object()

ALL_ATOMS = frozenset(
    {"null", "boolean", "object", "array", "string", "integer", "frac"}
)
NUM_ATOMS = frozenset({"integer", "frac"})
TYPE_ATOMS = {
    "null": frozenset({"null"}),
    "boolean": frozenset({"boolean"}),
    "object": frozenset({"object"}),
    "array": frozenset({"array"}),
    "string": frozenset({"string"}),
    "integer": frozenset({"integer"}),
    "number": frozenset({"integer", "frac"}),
}
_ATOM_ORDER = ("null", "boolean", "object", "array", "string", "integer", "frac")
_ATOM_LABEL = {
    "null": "null",
    "boolean": "boolean",
    "object": "object",
    "array": "array",
    "string": "string",
    "integer": "integer",
    "frac": "非整数 number",
}
_UNIVERSAL_PATTERNS = frozenset({"", ".*", "[\\s\\S]*", "^[\\s\\S]*$"})
_ANNOTATION_EXTRA = {
    "default": " default 仅为注解：不会填充缺失字段，也不能满足 required，不改变校验通过性。",
    "$schema": " 声明的方言发生变化；本工具只比较 draft-07/2020-12 的共有校验子集，方言专属语义未建模。",
    "$id": " 标识变化；本工具只解析文档内本地 $ref，不依赖 $id 作为基准 URI。",
    "readOnly": " readOnly 是注解，不参与 JSON Schema 校验。",
    "writeOnly": " writeOnly 是注解，不参与 JSON Schema 校验。",
    "deprecated": " deprecated 是注解，不参与 JSON Schema 校验。",
}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def schema_atoms(schema: dict) -> frozenset:
    raw = schema.get("type", _MISSING)
    if raw is _MISSING:
        return ALL_ATOMS
    names = [raw] if isinstance(raw, str) else raw
    atoms: set[str] = set()
    for name in names:
        atoms |= TYPE_ATOMS[name]
    return frozenset(atoms)


def _atoms_desc(atoms: frozenset) -> str:
    return "、".join(_ATOM_LABEL[a] for a in _ATOM_ORDER if a in atoms)


def _fmt_frac(value: Any) -> str:
    if value is None:
        return "无"
    if isinstance(value, Fraction):
        if value.denominator == 1:
            return str(value.numerator)
        return format(float(value), ".10g")
    return str(value)


def _to_frac(value: Any) -> Fraction:
    if isinstance(value, int):
        return Fraction(value)
    return Fraction(str(value))


def _fmt_values(values: list) -> str:
    return "[" + "、".join(json_dumps(v) for v in values) + "]"


def _effective_bound(
    bounds: list,
    *,
    direction: str,
):
    """Pick the strictest bound; keep both entries when they tie (report both)."""
    if not bounds:
        return []
    if direction == "lower":
        best = max(b[0] for b in bounds)
    else:
        best = min(b[0] for b in bounds)
    return [b for b in bounds if b[0] == best]


def _lower_bound(schema: dict):
    bounds = []
    if "minimum" in schema:
        bounds.append((_to_frac(schema["minimum"]), True, "minimum", schema["minimum"]))
    if "exclusiveMinimum" in schema:
        bounds.append(
            (
                _to_frac(schema["exclusiveMinimum"]),
                False,
                "exclusiveMinimum",
                schema["exclusiveMinimum"],
            )
        )
    return _effective_bound(bounds, direction="lower")


def _upper_bound(schema: dict):
    bounds = []
    if "maximum" in schema:
        bounds.append((_to_frac(schema["maximum"]), True, "maximum", schema["maximum"]))
    if "exclusiveMaximum" in schema:
        bounds.append(
            (
                _to_frac(schema["exclusiveMaximum"]),
                False,
                "exclusiveMaximum",
                schema["exclusiveMaximum"],
            )
        )
    return _effective_bound(bounds, direction="upper")


def _describe_bounds(bounds: list, kind: str) -> str:
    if not bounds:
        return "无下界（-∞）" if kind == "lower" else "无上界（+∞）"
    return " 且 ".join(
        f"{keyword}={json_dumps(raw)}（{'包含边界' if inclusive else '不包含边界'}）"
        for _, inclusive, keyword, raw in bounds
    )


def _effective_pair(bounds: list) -> tuple | None:
    """(value, inclusive) of the strictest bound, or None when unbounded.

    When inclusive and exclusive bounds tie, the exclusive one is stricter.
    """
    if not bounds:
        return None
    value = bounds[0][0]
    inclusive = all(entry[1] for entry in bounds)
    return (value, inclusive)


def _lower_int(bounds: list):
    if not bounds:
        return None
    values = []
    for value, inclusive, *_ in bounds:
        values.append(math.ceil(value) if inclusive else math.floor(value) + 1)
    return max(values)


def _upper_int(bounds: list):
    if not bounds:
        return None
    values = []
    for value, inclusive, *_ in bounds:
        values.append(math.floor(value) if inclusive else math.ceil(value) - 1)
    return min(values)


def _lower_grid(bounds: list, multiple: Fraction):
    if not bounds:
        return None
    values = []
    for value, inclusive, *_ in bounds:
        quotient = value / multiple
        k = math.ceil(quotient) if inclusive else math.floor(quotient) + 1
        values.append(k * multiple)
    return max(values)


def _upper_grid(bounds: list, multiple: Fraction):
    if not bounds:
        return None
    values = []
    for value, inclusive, *_ in bounds:
        quotient = value / multiple
        k = math.floor(quotient) if inclusive else math.ceil(quotient) - 1
        values.append(k * multiple)
    return min(values)


def _int_modulus(multiple: Any) -> int:
    """For integer instances, multiples of ``m`` are exactly multiples of this."""
    return _to_frac(multiple).numerator


def _primary_changed_key(o: dict, n: dict, keys: tuple[str, ...]) -> str:
    # Prefer a keyword that exists (and changed) in the NEW schema, because the
    # primary pointer names the constraint as the new validator sees it.
    for key in keys:
        nv = n.get(key, _MISSING)
        ov = o.get(key, _MISSING)
        if nv is not _MISSING and (ov is _MISSING or not json_equal(ov, nv)):
            return key
    for key in keys:
        ov = o.get(key, _MISSING)
        nv = n.get(key, _MISSING)
        if ov is not _MISSING and nv is _MISSING:
            return key
    return keys[0]


def _top_value(schema: dict) -> tuple[str | None, Any]:
    if "enum" in schema:
        return "enum", schema["enum"]
    if "const" in schema:
        return "const", schema["const"]
    return None, None


# ---------------------------------------------------------------------------
# comparator
# ---------------------------------------------------------------------------
class Comparator:
    def __init__(self, old_root: Any, new_root: Any):
        self.old_root = old_root
        self.new_root = new_root
        self.findings: list[Finding] = []
        self._active: set[tuple[int, int]] = set()

    # -- plumbing -----------------------------------------------------------
    def run(self) -> list[Finding]:
        self.compare(self.old_root, self.new_root, "", "")
        return self.findings

    def _add(
        self,
        severity: str,
        rule: str,
        reason: str,
        *,
        old_path: str | None = None,
        new_path: str | None = None,
        old_value: Any = None,
        new_value: Any = None,
        path: str | None = None,
    ) -> None:
        if path is None:
            if new_path is not None:
                path = new_path
            elif old_path is not None:
                path = old_path
            else:
                path = ""
        self.findings.append(
            Finding(
                severity=severity,
                rule=rule,
                path=path,
                old_path=old_path,
                new_path=new_path,
                old_value=old_value,
                new_value=new_value,
                reason=reason,
            )
        )

    @staticmethod
    def _has_validation_keys(schema: dict) -> bool:
        return any(key not in PURE_ANNOTATION_KEYS for key in schema)

    @staticmethod
    def _has_unmodeled(schema: dict) -> bool:
        from .keywords import KNOWN_KEYWORDS

        for key in schema:
            if key in UNSUPPORTED_KEYWORDS or key not in KNOWN_KEYWORDS:
                return True
        return False

    # -- entry: deref then compare -----------------------------------------
    def compare(
        self, old_node: Any, new_node: Any, old_path: str | None, new_path: str | None
    ) -> None:
        okind, o, oref = deref(old_node, self.old_root)
        nkind, n, nref = deref(new_node, self.new_root)
        if okind not in ("ok", "vacuous") or nkind not in ("ok", "vacuous"):
            if (
                okind == "external"
                and nkind == "external"
                and json_equal(old_node, new_node)
            ):
                return
            self._ref_unverified(
                okind, oref, old_node, old_path, nkind, nref, new_node, new_path
            )
            return
        if okind == "vacuous":
            o = True
        if nkind == "vacuous":
            n = True
        key = (id(o), id(n))
        if key in self._active:
            # Recursive $ref pair already being compared: co-inductive stop.
            return
        self._active.add(key)
        try:
            self._compare_resolved(o, n, old_path, new_path)
        finally:
            self._active.discard(key)

    def _ref_unverified(
        self, okind, oref, old_node, old_path, nkind, nref, new_node, new_path
    ) -> None:
        old_has_ref = isinstance(old_node, dict) and isinstance(
            old_node.get("$ref"), str
        )
        new_has_ref = isinstance(new_node, dict) and isinstance(
            new_node.get("$ref"), str
        )
        old_p = join_pointer(old_path, "$ref") if old_has_ref else None
        new_p = join_pointer(new_path, "$ref") if new_has_ref else None
        parts: list[str] = []
        if okind == "external":
            parts.append(f"旧版 $ref {oref!r} 指向外部文档，本工具不联网解析")
        elif okind == "ref_siblings":
            parts.append(
                f"旧版 $ref {oref!r} 带有校验同级关键字（draft-07 会忽略同级，2020-12 叠加生效，语义因方言而异）"
            )
        if nkind == "external":
            parts.append(f"新版 $ref {nref!r} 指向外部文档，本工具不联网解析")
        elif nkind == "ref_siblings":
            parts.append(
                f"新版 $ref {nref!r} 带有校验同级关键字（draft-07 会忽略同级，2020-12 叠加生效，语义因方言而异）"
            )
        self._add(
            "unverified",
            "ref.unresolved",
            "；".join(parts)
            + "；该位置的约束无法比较，标为 unverified（不视为兼容）。",
            old_path=old_p,
            new_path=new_p,
            old_value=old_node["$ref"] if old_has_ref else None,
            new_value=new_node["$ref"] if new_has_ref else None,
            path=new_p if new_p is not None else old_p,
        )

    # -- resolved schemas ---------------------------------------------------
    def _compare_resolved(
        self, o: Any, n: Any, old_path: str | None, new_path: str | None
    ) -> None:
        if json_equal(o, n):
            return

        n_is_dict = isinstance(n, dict)
        n_unconstrained = n is True or (n_is_dict and not self._has_validation_keys(n))
        if n_unconstrained:
            o_unconstrained = o is True or (
                isinstance(o, dict) and not self._has_validation_keys(o)
            )
            if o_unconstrained:
                if isinstance(o, dict) and n_is_dict:
                    self._diff_annotations(o, n, old_path, new_path)
                return
            self._add(
                "compatible",
                "schema.unconstrained_new",
                "新版未施加任何校验约束（true 或仅含注解），接受所有实例；旧版合法实例必然通过。",
                old_path=old_path
                if isinstance(o, dict) and self._has_validation_keys(o)
                else None,
                new_path=new_path,
                old_value=o
                if isinstance(o, dict) and self._has_validation_keys(o)
                else None,
                new_value=n if new_path is not None else None,
            )
            if isinstance(o, dict) and n_is_dict:
                self._diff_annotations(o, n, old_path, new_path)
            return

        if n is False:
            if isinstance(o, dict) and self._has_unmodeled(o):
                self._add(
                    "unverified",
                    "schema.new_false_unmodeled_old",
                    "新版 schema 为 false（拒绝所有实例），但旧版含未建模关键字（组合约束/未知关键字），"
                    "无法确认旧版是否存在合法实例；标为 unverified。",
                    old_path=old_path,
                    new_path=new_path,
                    old_value=None,
                    new_value=False,
                )
            else:
                self._add(
                    "breaking",
                    "schema.rejects_all",
                    "新版 schema 为 false，拒绝所有实例；旧版至少存在一个合法实例，因此旧版合法实例在新版下全部失效。",
                    old_path=old_path,
                    new_path=new_path,
                    old_value=None,
                    new_value=False,
                )
            return

        annotations_done = False
        if isinstance(o, dict) and isinstance(n, dict):
            # old annotations are reported now only when old is unconstrained
            # and gets normalised away below; otherwise reported at the end.
            if not self._has_validation_keys(o):
                self._diff_annotations(o, n, old_path, new_path)
                annotations_done = True
        if o is True or (isinstance(o, dict) and not self._has_validation_keys(o)):
            o = {}

        if o is False:
            self._add(
                "compatible",
                "schema.vacuous_old",
                "旧版 schema 为 false，不接受任何实例；向后兼容空洞成立（不存在需要检验的旧版合法实例）。",
                old_path=old_path,
                new_path=None,
                old_value=False if old_path is not None else None,
                new_value=None,
            )
            return

        assert isinstance(o, dict) and isinstance(n, dict)

        old_atoms = schema_atoms(o)
        new_atoms = schema_atoms(n)
        old_values, old_kw, old_raw = self._finite_values(o)
        new_kw, _ = _top_value(n)
        use_finite = old_values is not None and (
            old_kw is not None or new_kw is not None
        )
        if use_finite:
            self._compare_finite(
                o,
                n,
                old_path,
                new_path,
                old_values,
                old_kw,
                old_raw,
                old_atoms,
                new_atoms,
            )
            return

        # ---- structural families (fixed order for deterministic output) ----
        self._diff_type(o, n, old_path, new_path, old_atoms, new_atoms)
        if new_kw is not None:
            self._enum_added(o, n, old_path, new_path)
        relevant = old_atoms & new_atoms
        integer_only = (old_atoms & NUM_ATOMS) == frozenset({"integer"})
        if relevant & NUM_ATOMS:
            self._diff_numeric(o, n, old_path, new_path, integer_only)
        if "string" in relevant:
            self._diff_string(o, n, old_path, new_path)
        if "array" in relevant:
            self._diff_array(o, n, old_path, new_path)
        if "object" in relevant:
            self._diff_object(o, n, old_path, new_path)
        self._diff_format(o, n, old_path, new_path)
        self._diff_unsupported(o, n, old_path, new_path)
        self._diff_unknown(o, n, old_path, new_path)
        if not annotations_done:
            self._diff_annotations(o, n, old_path, new_path)

    # -- finite OLD value domain -------------------------------------------
    @staticmethod
    def _finite_values(schema: dict):
        if "enum" in schema or "const" in schema:
            if "enum" in schema and "const" in schema:
                values = [v for v in schema["enum"] if json_equal(v, schema["const"])]
            elif "enum" in schema:
                values = list(schema["enum"])
            else:
                values = [schema["const"]]
            kw = "enum" if "enum" in schema else "const"
            return values, kw, schema[kw]
        atoms = schema_atoms(schema)
        if atoms and atoms <= frozenset({"null", "boolean"}):
            values = []
            if "null" in atoms:
                values.append(None)
            if "boolean" in atoms:
                values.extend([True, False])
            return values, None, None
        return None, None, None

    def _compare_finite(
        self,
        o: dict,
        n: dict,
        old_path: str | None,
        new_path: str | None,
        old_values: list,
        old_kw: str | None,
        old_raw: Any,
        old_atoms: frozenset,
        new_atoms: frozenset,
    ) -> None:
        new_kw, new_raw = _top_value(n)
        new_vals = None
        if new_kw is not None:
            new_vals, _, _ = self._finite_values(n)
        valid_old: list = []
        unknown_old: list = []
        for value in old_values:
            result = validate_instance(o, value)
            if result is True:
                valid_old.append(value)
            elif result is None:
                unknown_old.append(value)

        old_top_present = old_kw is not None
        new_top_present = new_kw is not None
        old_ref_path = join_pointer(old_path, old_kw) if old_top_present else old_path
        new_ref_path = join_pointer(new_path, new_kw) if new_top_present else new_path
        old_display = old_raw if old_top_present else list(old_values)
        new_display = new_raw if new_top_present else None
        old_top_path = join_pointer(old_path, old_kw) if old_top_present else None
        new_top_path = join_pointer(new_path, new_kw) if new_top_present else None

        if unknown_old:
            self._add(
                "unverified",
                "enum.value.unverified",
                f"旧版含未建模关键字（组合约束/未知关键字/外部 $ref），无法确认枚举取值 {_fmt_values(unknown_old)} 在旧版下是否合法；标为 unverified。",
                old_path=old_ref_path,
                new_path=new_top_path,
                old_value=old_display,
                new_value=new_display,
            )

        if not valid_old and not unknown_old:
            self._add(
                "compatible",
                "schema.vacuous_old",
                f"旧版有限值域 {_fmt_values(old_values)} 全部被旧版其它约束排除，不存在旧版合法实例；向后兼容空洞成立。",
                old_path=old_top_path,
                new_path=new_top_path,
                old_value=old_display,
                new_value=new_display,
            )
            self._finish_finite(o, n, old_path, new_path, emit_type=False)
            return

        rejected_by_set: list = []
        rejected_other: list = []
        unverified_new: list = []
        for value in valid_old:
            result = validate_instance(n, value)
            if result is True:
                continue
            if result is None:
                unverified_new.append(value)
                continue
            if new_top_present and not json_in(value, new_vals):
                rejected_by_set.append(value)
            else:
                rejected_other.append(value)

        if rejected_by_set:
            self._add(
                "breaking",
                "enum.narrowed",
                f"新版收窄了取值范围：旧版有限值域中的合法取值 {_fmt_values(valid_old)}，新版 {new_kw} 只允许 "
                f"{_fmt_values(new_vals)}；被拒绝的旧版合法值：{_fmt_values(rejected_by_set)}。",
                old_path=old_ref_path if old_top_present else None,
                new_path=new_top_path,
                old_value=old_display,
                new_value=new_display,
            )
        if rejected_other:
            self._add(
                "breaking",
                "enum.value.rejected",
                f"有限值域逐值校验：旧版合法取值 {_fmt_values(rejected_other)} 未通过新版 schema 的校验"
                "（被新版的其它约束拒绝）。",
                old_path=old_ref_path,
                new_path=new_top_path,
                old_value=old_display,
                new_value=new_display,
            )
        if unverified_new or unknown_old:
            pending = list(unverified_new)
            reason_parts = []
            if pending:
                reason_parts.append(
                    f"旧版合法取值 {_fmt_values(pending)} 在新版下无法判定（新版含未建模关键字/外部 $ref 或校验器不支持的组合）"
                )
            if unknown_old:
                reason_parts.append("旧版存在无法判定合法性的取值")
            self._add(
                "unverified",
                "enum.value.unverified",
                "；".join(reason_parts)
                + "；有限值域逐值校验未完成，标为 unverified（不视为兼容）。",
                old_path=old_ref_path,
                new_path=new_ref_path,
                old_value=old_display,
                new_value=new_display,
            )

        if (
            not rejected_by_set
            and not rejected_other
            and not unverified_new
            and not unknown_old
        ):
            if new_top_present:
                added = [v for v in new_vals if not json_in(v, valid_old)]
                if added:
                    rule = "enum.widened"
                    reason = (
                        f"新版 {new_kw} 覆盖了旧版全部合法取值 {_fmt_values(valid_old)}，并额外允许 "
                        f"{_fmt_values(added)}；取值范围放宽，旧版合法实例仍然通过。"
                    )
                elif old_top_present and not json_equal(old_raw, new_raw):
                    rule = "enum.equivalent"
                    reason = (
                        f"取值集合等价但写法不同：旧版 {old_kw}={json_dumps(old_raw)}，新版 "
                        f"{new_kw}={json_dumps(new_raw)}；旧版有限合法取值 {_fmt_values(valid_old)} 全部通过。"
                    )
                elif not old_top_present:
                    rule = "enum.equivalent"
                    reason = (
                        f"新版 {new_kw} 的取值集合恰好等于旧版有限值域 {_fmt_values(valid_old)}；"
                        "旧版合法取值全部通过，新版的枚举没有额外收紧。"
                    )
                else:
                    rule = "enum.values_preserved"
                    reason = f"旧版有限合法取值 {_fmt_values(valid_old)} 在新版下全部通过校验（取值集合未收窄）。"
                self._add(
                    "compatible",
                    rule,
                    reason,
                    old_path=old_ref_path,
                    new_path=new_top_path,
                    old_value=old_display,
                    new_value=new_display,
                )
            else:
                self._add(
                    "compatible",
                    "enum.widened",
                    f"新版未再使用 enum/const 限定取值；旧版有限合法取值 {_fmt_values(valid_old)} 全部通过新版校验，取值范围放宽。",
                    old_path=old_ref_path,
                    new_path=None,
                    old_value=old_display,
                    new_value=None,
                )
        self._finish_finite(o, n, old_path, new_path)

    def _finish_finite(
        self, o: dict, n: dict, old_path, new_path, emit_type: bool = True
    ) -> None:
        self._diff_format(o, n, old_path, new_path)
        if emit_type and ("type" in o or "type" in n):
            self._diff_type(o, n, old_path, new_path, schema_atoms(o), schema_atoms(n))
        self._diff_annotations(o, n, old_path, new_path)

    # -- type ---------------------------------------------------------------
    def _diff_type(self, o, n, old_path, new_path, old_atoms, new_atoms) -> None:
        raw_o = o.get("type", _MISSING)
        raw_n = n.get("type", _MISSING)
        if raw_o is _MISSING and raw_n is _MISSING:
            return
        o_present = raw_o is not _MISSING
        n_present = raw_n is not _MISSING
        old_display = raw_o if o_present else None
        new_display = raw_n if n_present else None
        old_p = join_pointer(old_path, "type") if o_present else None
        new_p = join_pointer(new_path, "type") if n_present else None
        if old_atoms == new_atoms:
            if not (o_present and n_present and json_equal(raw_o, raw_n)):
                self._add(
                    "compatible",
                    "type.equivalent",
                    f"type 写法不同但允许的类型集合语义等价（均接受：{_atoms_desc(old_atoms)}）。",
                    old_path=old_p,
                    new_path=new_p,
                    old_value=old_display,
                    new_value=new_display,
                )
            return
        lost = old_atoms - new_atoms
        gained = new_atoms - old_atoms
        if lost:
            if lost == frozenset({"null"}):
                rule = "type.null_removed"
                reason = (
                    f"可空性收紧：旧版 type 允许 null，新版只允许 {_atoms_desc(new_atoms)}；"
                    "旧版合法的 null 值在新版下会被拒绝。"
                )
            else:
                rule = "type.narrowed"
                reason = (
                    f"类型集合缩小：旧版允许 {_atoms_desc(old_atoms)}，新版只允许 {_atoms_desc(new_atoms)}；"
                    f"旧版中属于 {_atoms_desc(lost)} 的合法实例在新版下会被拒绝。"
                )
                if "null" in lost:
                    reason += "（其中包含 null，可空性也被移除）"
            self._add(
                "breaking",
                rule,
                reason,
                old_path=old_p,
                new_path=new_p,
                old_value=old_display,
                new_value=new_display,
            )
        if gained:
            if gained == frozenset({"null"}):
                rule = "type.null_added"
                reason = (
                    f"可空性放宽：新版 type 新增 null（旧版允许 {_atoms_desc(old_atoms)}，"
                    f"新版允许 {_atoms_desc(new_atoms)}）；旧版合法实例仍然通过。"
                )
            else:
                rule = "type.widened"
                reason = (
                    f"类型集合扩大：旧版允许 {_atoms_desc(old_atoms)}，新版允许 {_atoms_desc(new_atoms)}"
                    f"（新增 {_atoms_desc(gained)}）；旧版合法实例仍然通过。"
                )
            self._add(
                "compatible",
                rule,
                reason,
                old_path=old_p,
                new_path=new_p,
                old_value=old_display,
                new_value=new_display,
            )

    # -- enum / const added when OLD is not finite --------------------------
    def _enum_added(self, o, n, old_path, new_path) -> None:
        kw = "enum" if "enum" in n else "const"
        raw = n[kw]
        allowed = n["enum"] if kw == "enum" else [n["const"]]
        witness: Any = "another-value"
        for candidate in (None, True, False, 0, 1, -1, "", "schemadiff", [], {}):
            if not json_in(candidate, allowed):
                witness = candidate
                break
        self._add(
            "breaking",
            "enum.added",
            f"旧版未限制取值范围；新版通过 {kw}={json_dumps(raw)} 只接受这些值，"
            f"旧版合法的其它取值（例如 {json_dumps(witness)}）在新版下会被拒绝。",
            old_path=None,
            new_path=join_pointer(new_path, kw),
            old_value=None,
            new_value=raw,
        )

    # -- numbers ------------------------------------------------------------
    def _diff_numeric(self, o, n, old_path, new_path, integer_only: bool) -> None:
        self._diff_lower(o, n, old_path, new_path, integer_only)
        self._diff_upper(o, n, old_path, new_path, integer_only)
        self._diff_multiple(o, n, old_path, new_path, integer_only)

    def _diff_lower(self, o, n, old_path, new_path, integer_only: bool) -> None:
        raw_o = {k: o[k] for k in ("minimum", "exclusiveMinimum") if k in o}
        raw_n = {k: n[k] for k in ("minimum", "exclusiveMinimum") if k in n}
        if len(raw_o) == len(raw_n) and all(
            k in raw_n and json_equal(v, raw_n[k]) for k, v in raw_o.items()
        ):
            return
        ob = _lower_bound(o)
        nb = _lower_bound(n)
        common_m = None
        if (
            not integer_only
            and "multipleOf" in o
            and "multipleOf" in n
            and json_equal(o["multipleOf"], n["multipleOf"])
        ):
            common_m = _to_frac(n["multipleOf"])

        if integer_only:
            p_old = _int_modulus(o["multipleOf"]) if "multipleOf" in o else 1
            p_new = _int_modulus(n["multipleOf"]) if "multipleOf" in n else 1
            base_o = _lower_int(ob)
            base_n = _lower_int(nb)
            ov = None if base_o is None else math.ceil(Fraction(base_o, p_old)) * p_old
            nv = None if base_n is None else math.ceil(Fraction(base_n, p_new)) * p_new
            if p_old == 1 and p_new == 1:
                mode = "integer 类型按整数阈值比较"
            else:
                mode = f"integer 类型计入 multipleOf 后按整数网格比较（旧版步长 {p_old}，新版步长 {p_new}）"
        elif common_m is not None:
            ov = _lower_grid(ob, common_m)
            nv = _lower_grid(nb, common_m)
            mode = f"两侧 multipleOf 相同（{n['multipleOf']}），按倍数网格比较"
        else:
            ov = ob[0][0] if ob else None
            nv = nb[0][0] if nb else None
            mode = "实数域比较"

        status = "equivalent"
        if integer_only or common_m is not None:
            if ov is None and nv is None:
                status = "equivalent"
            elif ov is None:
                status = "tightened"
            elif nv is None:
                status = "relaxed"
            elif nv > ov:
                status = "tightened"
            elif nv < ov:
                status = "relaxed"
        else:
            oe = _effective_pair(ob)
            ne = _effective_pair(nb)
            if oe is None and ne is None:
                status = "equivalent"
            elif oe is None:
                status = "tightened"
            elif ne is None:
                status = "relaxed"
            elif ne[0] > oe[0]:
                status = "tightened"
            elif ne[0] < oe[0]:
                status = "relaxed"
            else:
                if oe[1] and not ne[1]:
                    status = "tightened"
                elif (not oe[1]) and ne[1]:
                    status = "relaxed"

        if status == "tightened":
            if integer_only:
                w = (nv - p_old) if ov is None else ov
                reason = (
                    f"数值下界收紧（{mode}）：旧版 {_describe_bounds(ob, 'lower')}，新版 {_describe_bounds(nb, 'lower')}；"
                    f"旧版合法整数 {w} 在新版下会被拒绝。"
                )
            elif common_m is not None:
                w = (nv - common_m) if ov is None else ov
                reason = (
                    f"数值下界收紧（{mode}）：旧版 {_describe_bounds(ob, 'lower')}，新版 {_describe_bounds(nb, 'lower')}；"
                    f"旧版合法数值 {_fmt_frac(w)} 在新版下会被拒绝。"
                )
            else:
                oe = _effective_pair(ob)
                ne = _effective_pair(nb)
                if oe is None:
                    witness = (ne[0] - 1) if ne[1] else ne[0]
                elif oe[1]:
                    witness = oe[0]
                else:
                    witness = (oe[0] + ne[0]) / 2
                reason = (
                    f"数值下界收紧：旧版 {_describe_bounds(ob, 'lower')}，新版 {_describe_bounds(nb, 'lower')}；"
                    f"旧版合法的数值（如 {_fmt_frac(witness)}）在新版下会被拒绝。"
                )
        elif status == "relaxed":
            reason = f"数值下界放宽（{mode}）：旧版 {_describe_bounds(ob, 'lower')}，新版 {_describe_bounds(nb, 'lower')}；旧版合法数值仍然通过。"
        else:
            reason = f"数值下界写法变化但约束等价（{mode}）：旧版 {_describe_bounds(ob, 'lower')}，新版 {_describe_bounds(nb, 'lower')}。"

        severity = "breaking" if status == "tightened" else "compatible"
        kw = _primary_changed_key(o, n, ("minimum", "exclusiveMinimum"))
        self._add(
            severity,
            f"numeric.lower_bound.{status}",
            reason,
            old_path=join_pointer(old_path, kw) if kw in o else None,
            new_path=join_pointer(new_path, kw) if kw in n else None,
            old_value=o.get(kw),
            new_value=n.get(kw),
        )

    def _diff_upper(self, o, n, old_path, new_path, integer_only: bool) -> None:
        raw_o = {k: o[k] for k in ("maximum", "exclusiveMaximum") if k in o}
        raw_n = {k: n[k] for k in ("maximum", "exclusiveMaximum") if k in n}
        if len(raw_o) == len(raw_n) and all(
            k in raw_n and json_equal(v, raw_n[k]) for k, v in raw_o.items()
        ):
            return
        ob = _upper_bound(o)
        nb = _upper_bound(n)
        common_m = None
        if (
            not integer_only
            and "multipleOf" in o
            and "multipleOf" in n
            and json_equal(o["multipleOf"], n["multipleOf"])
        ):
            common_m = _to_frac(n["multipleOf"])

        if integer_only:
            p_old = _int_modulus(o["multipleOf"]) if "multipleOf" in o else 1
            p_new = _int_modulus(n["multipleOf"]) if "multipleOf" in n else 1
            base_o = _upper_int(ob)
            base_n = _upper_int(nb)
            ov = None if base_o is None else math.floor(Fraction(base_o, p_old)) * p_old
            nv = None if base_n is None else math.floor(Fraction(base_n, p_new)) * p_new
            if p_old == 1 and p_new == 1:
                mode = "integer 类型按整数阈值比较"
            else:
                mode = f"integer 类型计入 multipleOf 后按整数网格比较（旧版步长 {p_old}，新版步长 {p_new}）"
        elif common_m is not None:
            ov = _upper_grid(ob, common_m)
            nv = _upper_grid(nb, common_m)
            mode = f"两侧 multipleOf 相同（{n['multipleOf']}），按倍数网格比较"
        else:
            ov = ob[0][0] if ob else None
            nv = nb[0][0] if nb else None
            mode = "实数域比较"

        status = "equivalent"
        if integer_only or common_m is not None:
            if ov is None and nv is None:
                status = "equivalent"
            elif ov is None:
                status = "tightened"
            elif nv is None:
                status = "relaxed"
            elif nv < ov:
                status = "tightened"
            elif nv > ov:
                status = "relaxed"
        else:
            oe = _effective_pair(ob)
            ne = _effective_pair(nb)
            if oe is None and ne is None:
                status = "equivalent"
            elif oe is None:
                status = "tightened"
            elif ne is None:
                status = "relaxed"
            elif ne[0] < oe[0]:
                status = "tightened"
            elif ne[0] > oe[0]:
                status = "relaxed"
            else:
                if oe[1] and not ne[1]:
                    status = "tightened"
                elif (not oe[1]) and ne[1]:
                    status = "relaxed"

        if status == "tightened":
            if integer_only:
                w = (nv + p_old) if ov is None else ov
                reason = (
                    f"数值上界收紧（{mode}）：旧版 {_describe_bounds(ob, 'upper')}，新版 {_describe_bounds(nb, 'upper')}；"
                    f"旧版合法整数 {w} 在新版下会被拒绝。"
                )
            elif common_m is not None:
                w = (nv + common_m) if ov is None else ov
                reason = (
                    f"数值上界收紧（{mode}）：旧版 {_describe_bounds(ob, 'upper')}，新版 {_describe_bounds(nb, 'upper')}；"
                    f"旧版合法数值 {_fmt_frac(w)} 在新版下会被拒绝。"
                )
            else:
                oe = _effective_pair(ob)
                ne = _effective_pair(nb)
                if oe is None:
                    witness = (ne[0] + 1) if ne[1] else ne[0]
                elif oe[1]:
                    witness = oe[0]
                else:
                    witness = (oe[0] + ne[0]) / 2
                reason = (
                    f"数值上界收紧：旧版 {_describe_bounds(ob, 'upper')}，新版 {_describe_bounds(nb, 'upper')}；"
                    f"旧版合法的数值（如 {_fmt_frac(witness)}）在新版下会被拒绝。"
                )
        elif status == "relaxed":
            reason = f"数值上界放宽（{mode}）：旧版 {_describe_bounds(ob, 'upper')}，新版 {_describe_bounds(nb, 'upper')}；旧版合法数值仍然通过。"
        else:
            reason = f"数值上界写法变化但约束等价（{mode}）：旧版 {_describe_bounds(ob, 'upper')}，新版 {_describe_bounds(nb, 'upper')}。"

        severity = "breaking" if status == "tightened" else "compatible"
        kw = _primary_changed_key(o, n, ("maximum", "exclusiveMaximum"))
        self._add(
            severity,
            f"numeric.upper_bound.{status}",
            reason,
            old_path=join_pointer(old_path, kw) if kw in o else None,
            new_path=join_pointer(new_path, kw) if kw in n else None,
            old_value=o.get(kw),
            new_value=n.get(kw),
        )

    def _diff_multiple(self, o, n, old_path, new_path, integer_only: bool) -> None:
        mo = o.get("multipleOf", _MISSING)
        mn = n.get("multipleOf", _MISSING)
        if mo is _MISSING and mn is _MISSING:
            return
        if mo is not _MISSING and mn is not _MISSING and json_equal(mo, mn):
            return
        old_p = join_pointer(old_path, "multipleOf") if mo is not _MISSING else None
        new_p = join_pointer(new_path, "multipleOf") if mn is not _MISSING else None
        ov = None if mo is _MISSING else mo
        nv = None if mn is _MISSING else mn
        if mn is _MISSING:
            self._add(
                "compatible",
                "numeric.multipleOf.relaxed",
                f"新版移除了 multipleOf={mo} 约束；数值限制放宽，旧版合法数值仍然通过。",
                old_path=old_p,
                new_path=None,
                old_value=ov,
                new_value=None,
            )
            return
        if integer_only:
            p_new = _int_modulus(mn)
            if mo is _MISSING:
                if p_new == 1:
                    self._add(
                        "compatible",
                        "numeric.multipleOf.equivalent",
                        f"integer 类型下所有整数都是 {mn} 的倍数（有效倍数为 1），新增 multipleOf 不构成实际收紧。",
                        old_path=None,
                        new_path=new_p,
                        old_value=None,
                        new_value=nv,
                    )
                else:
                    self._add(
                        "breaking",
                        "numeric.multipleOf.tightened",
                        f"新增 multipleOf={mn}：integer 类型下只接受 {p_new} 的倍数，旧版合法整数（如 1）在新版下会被拒绝。",
                        old_path=None,
                        new_path=new_p,
                        old_value=None,
                        new_value=nv,
                    )
                return
            p_old = _int_modulus(mo)
            if p_old == p_new:
                self._add(
                    "compatible",
                    "numeric.multipleOf.equivalent",
                    f"integer 类型下 multipleOf={mo} 与 multipleOf={mn} 对整数等价（都只接受 {p_new} 的倍数）。",
                    old_path=old_p,
                    new_path=new_p,
                    old_value=ov,
                    new_value=nv,
                )
            elif p_new == 1 or p_old % p_new == 0:
                self._add(
                    "compatible",
                    "numeric.multipleOf.relaxed",
                    f"multipleOf 由 {mo} 改为 {mn}：integer 类型下旧版接受的整数（{p_old} 的倍数）都被新版接受，约束放宽。",
                    old_path=old_p,
                    new_path=new_p,
                    old_value=ov,
                    new_value=nv,
                )
            else:
                self._add(
                    "breaking",
                    "numeric.multipleOf.tightened",
                    f"multipleOf 由 {mo} 改为 {mn}：integer 类型下旧版接受 {p_old} 的倍数，新版只接受 {p_new} 的倍数；"
                    f"旧版合法整数 {p_old} 在新版下会被拒绝。",
                    old_path=old_p,
                    new_path=new_p,
                    old_value=ov,
                    new_value=nv,
                )
            return
        # real numbers
        if mo is _MISSING:
            witness = _to_frac(mn) / 2
            self._add(
                "breaking",
                "numeric.multipleOf.tightened",
                f"新增 multipleOf={mn} 约束：旧版合法数值（如 {_fmt_frac(witness)}）不一定是 {mn} 的倍数，在新版下会被拒绝。",
                old_path=None,
                new_path=new_p,
                old_value=None,
                new_value=nv,
            )
            return
        ratio = _to_frac(mo) / _to_frac(mn)
        if ratio.denominator == 1:
            self._add(
                "compatible",
                "numeric.multipleOf.relaxed",
                f"multipleOf 由 {mo} 改为 {mn}：{mo} 是 {mn} 的 {ratio.numerator} 倍，旧版允许的数值都是 {mn} 的倍数，约束放宽。",
                old_path=old_p,
                new_path=new_p,
                old_value=ov,
                new_value=nv,
            )
        else:
            self._add(
                "breaking",
                "numeric.multipleOf.tightened",
                f"multipleOf 由 {mo} 改为 {mn}：旧版允许的 {mo} 的倍数（如 {mo}）不一定是 {mn} 的倍数，旧版合法数值在新版下会被拒绝。",
                old_path=old_p,
                new_path=new_p,
                old_value=ov,
                new_value=nv,
            )

    # -- strings ------------------------------------------------------------
    def _diff_string(self, o, n, old_path, new_path) -> None:
        o_min = o.get("minLength", 0)
        n_min = n.get("minLength", 0)
        if n_min != o_min:
            op = join_pointer(old_path, "minLength") if "minLength" in o else None
            np = join_pointer(new_path, "minLength") if "minLength" in n else None
            if n_min > o_min:
                self._add(
                    "breaking",
                    "string.minLength.tightened",
                    f"字符串最小长度上调：旧版 minLength={o_min}，新版 minLength={n_min}；"
                    f"旧版合法的较短字符串（长度为 {o_min}）在新版下会被拒绝。",
                    old_path=op,
                    new_path=np,
                    old_value=o.get("minLength"),
                    new_value=n.get("minLength"),
                )
            else:
                self._add(
                    "compatible",
                    "string.minLength.relaxed",
                    f"字符串最小长度下调：旧版 minLength={o_min}，新版 minLength={n_min}；限制放宽，旧版合法字符串仍然通过。",
                    old_path=op,
                    new_path=np,
                    old_value=o.get("minLength"),
                    new_value=n.get("minLength"),
                )

        o_max = o.get("maxLength")
        n_max = n.get("maxLength")
        if not json_equal(o_max, n_max):
            op = join_pointer(old_path, "maxLength") if "maxLength" in o else None
            np = join_pointer(new_path, "maxLength") if "maxLength" in n else None
            if n_max is not None and (o_max is None or n_max < o_max):
                self._add(
                    "breaking",
                    "string.maxLength.tightened",
                    f"字符串最大长度下调：旧版 maxLength={json_dumps(o_max) if o_max is not None else '无（∞）'}，"
                    f"新版 maxLength={n_max}；旧版合法的较长字符串在新版下会被拒绝。",
                    old_path=op,
                    new_path=np,
                    old_value=o_max,
                    new_value=n_max,
                )
            else:
                self._add(
                    "compatible",
                    "string.maxLength.relaxed",
                    f"字符串最大长度上调：旧版 maxLength={json_dumps(o_max) if o_max is not None else '无（∞）'}，"
                    f"新版 maxLength={n_max if n_max is not None else '无（∞）'}；限制放宽，旧版合法字符串仍然通过。",
                    old_path=op,
                    new_path=np,
                    old_value=o_max,
                    new_value=n_max,
                )

        po = o.get("pattern", _MISSING)
        pn = n.get("pattern", _MISSING)
        if po is _MISSING and pn is _MISSING:
            return
        if po is not _MISSING and pn is not _MISSING and json_equal(po, pn):
            return
        op = join_pointer(old_path, "pattern") if po is not _MISSING else None
        np = join_pointer(new_path, "pattern") if pn is not _MISSING else None
        if po is not _MISSING and pn is _MISSING:
            self._add(
                "compatible",
                "string.pattern.removed",
                f"新版移除了 pattern={json_dumps(po)} 约束；字符串限制放宽，旧版合法字符串仍然通过。",
                old_path=op,
                new_path=None,
                old_value=po,
                new_value=None,
            )
            return
        if po is _MISSING:
            if pn in _UNIVERSAL_PATTERNS:
                self._add(
                    "compatible",
                    "string.pattern.universal",
                    f"新版新增 pattern={json_dumps(pn)}，该正则对任意字符串恒真（search 语义下匹配空串），不构成实际限制。",
                    old_path=None,
                    new_path=np,
                    old_value=None,
                    new_value=pn,
                )
            else:
                self._add(
                    "unverified",
                    "string.pattern.added",
                    f"新版新增 pattern={json_dumps(pn)} 约束；正则语言对任意字符串的排除关系未在本工具中证明，"
                    "既不能断言兼容也不冒充必然破坏，标为 unverified。",
                    old_path=None,
                    new_path=np,
                    old_value=None,
                    new_value=pn,
                )
            return
        # both present and different
        if pn in _UNIVERSAL_PATTERNS:
            self._add(
                "compatible",
                "string.pattern.universal",
                f"新版 pattern={json_dumps(pn)} 对任意字符串恒真（search 语义下匹配空串），旧版 pattern 限制被放宽。",
                old_path=op,
                new_path=np,
                old_value=po,
                new_value=pn,
            )
        else:
            self._add(
                "unverified",
                "string.pattern.changed",
                f"pattern 发生变化（旧 {json_dumps(po)} → 新 {json_dumps(pn)}）；正则表达式语言的包含关系无法仅凭文本可靠判定，"
                "标为 unverified（不视为兼容）。",
                old_path=op,
                new_path=np,
                old_value=po,
                new_value=pn,
            )

    # -- arrays -------------------------------------------------------------
    def _diff_array(self, o, n, old_path, new_path) -> None:
        o_min = o.get("minItems", 0)
        n_min = n.get("minItems", 0)
        if n_min != o_min:
            op = join_pointer(old_path, "minItems") if "minItems" in o else None
            np = join_pointer(new_path, "minItems") if "minItems" in n else None
            if n_min > o_min:
                self._add(
                    "breaking",
                    "array.minItems.tightened",
                    f"数组最小长度上调：旧版 minItems={o_min}，新版 minItems={n_min}；旧版合法的较短数组（长度 {o_min}）在新版下会被拒绝。",
                    old_path=op,
                    new_path=np,
                    old_value=o.get("minItems"),
                    new_value=n.get("minItems"),
                )
            else:
                self._add(
                    "compatible",
                    "array.minItems.relaxed",
                    f"数组最小长度下调：旧版 minItems={o_min}，新版 minItems={n_min}；限制放宽，旧版合法数组仍然通过。",
                    old_path=op,
                    new_path=np,
                    old_value=o.get("minItems"),
                    new_value=n.get("minItems"),
                )

        o_max = o.get("maxItems")
        n_max = n.get("maxItems")
        if not json_equal(o_max, n_max):
            op = join_pointer(old_path, "maxItems") if "maxItems" in o else None
            np = join_pointer(new_path, "maxItems") if "maxItems" in n else None
            if n_max is not None and (o_max is None or n_max < o_max):
                self._add(
                    "breaking",
                    "array.maxItems.tightened",
                    f"数组最大长度下调：旧版 maxItems={json_dumps(o_max) if o_max is not None else '无（∞）'}，"
                    f"新版 maxItems={n_max}；旧版合法的较长数组在新版下会被拒绝。",
                    old_path=op,
                    new_path=np,
                    old_value=o_max,
                    new_value=n_max,
                )
            else:
                self._add(
                    "compatible",
                    "array.maxItems.relaxed",
                    f"数组最大长度上调：旧版 maxItems={json_dumps(o_max) if o_max is not None else '无（∞）'}，"
                    f"新版 maxItems={n_max if n_max is not None else '无（∞）'}；限制放宽，旧版合法数组仍然通过。",
                    old_path=op,
                    new_path=np,
                    old_value=o_max,
                    new_value=n_max,
                )

        o_uniq = o.get("uniqueItems", False)
        n_uniq = n.get("uniqueItems", False)
        if o_uniq != n_uniq:
            op = join_pointer(old_path, "uniqueItems") if "uniqueItems" in o else None
            np = join_pointer(new_path, "uniqueItems") if "uniqueItems" in n else None
            if n_uniq is True:
                old_max = o.get("maxItems")
                if old_max is not None and old_max <= 1:
                    self._add(
                        "compatible",
                        "array.uniqueItems.equivalent",
                        f"旧版 maxItems={old_max} ≤ 1，数组不可能出现重复元素；新增 uniqueItems=true 不改变接受集合。",
                        old_path=None,
                        new_path=np,
                        old_value=None,
                        new_value=n_uniq,
                    )
                else:
                    self._add(
                        "breaking",
                        "array.uniqueItems.tightened",
                        "新增 uniqueItems=true：旧版允许重复元素（例如 [0, 0] 在旧版约束内），新版会拒绝这类旧版合法数组。",
                        old_path=op,
                        new_path=np,
                        old_value=o.get("uniqueItems"),
                        new_value=n_uniq,
                    )
            else:
                self._add(
                    "compatible",
                    "array.uniqueItems.relaxed",
                    "uniqueItems 由 true 放宽为 false/未声明：重复元素不再被拒绝，旧版合法数组仍然通过。",
                    old_path=op,
                    new_path=np,
                    old_value=o_uniq,
                    new_value=n.get("uniqueItems"),
                )

        self._diff_items(o, n, old_path, new_path)

    def _diff_items(self, o, n, old_path, new_path) -> None:
        oi = o.get("items", _MISSING)
        ni = n.get("items", _MISSING)
        op = join_pointer(old_path, "items") if oi is not _MISSING else None
        np = join_pointer(new_path, "items") if ni is not _MISSING else None
        if oi is _MISSING and ni is _MISSING:
            return
        if oi is not _MISSING and ni is not _MISSING and json_equal(oi, ni):
            return
        if ni is _MISSING:
            self._add(
                "compatible",
                "array.items.removed",
                "新版移除了 items 约束（元素恢复为任意值）；数组元素限制放宽，旧版合法数组仍然通过。",
                old_path=op,
                new_path=None,
                old_value=oi,
                new_value=None,
            )
            return
        if ni is True or (isinstance(ni, dict) and not self._has_validation_keys(ni)):
            if isinstance(ni, dict):
                self._diff_annotations(oi if isinstance(oi, dict) else {}, ni, op, np)
            self._add(
                "compatible",
                "array.items.removed",
                "新版 items 未施加任何校验约束（true 或仅含注解）；元素恢复为任意值，限制放宽。",
                old_path=op,
                new_path=np,
                old_value=oi if oi is not _MISSING else None,
                new_value=ni,
            )
            return
        if isinstance(oi, list) or isinstance(ni, list):
            self._add(
                "unverified",
                "array.items.tuple",
                "items 使用数组（元组）形式或在新旧两侧形式不一致；逐位元组与 additionalItems 的包含关系未建模，标为 unverified。",
                old_path=op,
                new_path=np,
                old_value=oi if oi is not _MISSING else None,
                new_value=ni,
            )
            return
        if oi is _MISSING:
            self.compare(True, ni, None, np)
        else:
            self.compare(oi, ni, op, np)

    # -- objects ------------------------------------------------------------
    def _diff_object(self, o, n, old_path, new_path) -> None:
        o_req_raw = o.get("required", _MISSING)
        n_req_raw = n.get("required", _MISSING)
        o_req = set(o_req_raw) if o_req_raw is not _MISSING else set()
        n_req = set(n_req_raw) if n_req_raw is not _MISSING else set()

        # minProperties / maxProperties (effective min considers |required|)
        o_minp = o.get("minProperties", 0)
        n_minp = n.get("minProperties", 0)
        if o_minp != n_minp:
            op = (
                join_pointer(old_path, "minProperties")
                if "minProperties" in o
                else None
            )
            np = (
                join_pointer(new_path, "minProperties")
                if "minProperties" in n
                else None
            )
            o_eff = max(o_minp, len(o_req))
            n_eff = max(n_minp, len(n_req))
            if n_eff > o_eff:
                self._add(
                    "breaking",
                    "object.minProperties.tightened",
                    f"对象最小属性数上调：旧版 minProperties={o_minp}，新版 minProperties={n_minp}"
                    f"（计入 required 后有效下界 {o_eff} → {n_eff}）；旧版合法对象（属性数 {o_eff}）在新版下会被拒绝。",
                    old_path=op,
                    new_path=np,
                    old_value=o.get("minProperties"),
                    new_value=n.get("minProperties"),
                )
            elif n_eff < o_eff:
                self._add(
                    "compatible",
                    "object.minProperties.relaxed",
                    f"对象最小属性数下调：旧版 minProperties={o_minp}，新版 minProperties={n_minp}"
                    f"（计入 required 后有效下界 {o_eff} → {n_eff}）；限制放宽，旧版合法对象仍然通过。",
                    old_path=op,
                    new_path=np,
                    old_value=o.get("minProperties"),
                    new_value=n.get("minProperties"),
                )
            else:
                self._add(
                    "compatible",
                    "object.minProperties.equivalent",
                    f"minProperties 写法变化（{o_minp} → {n_minp}），但计入 required 后有效下界同为 {o_eff}，接受集合不变。",
                    old_path=op,
                    new_path=np,
                    old_value=o.get("minProperties"),
                    new_value=n.get("minProperties"),
                )

        o_maxp = o.get("maxProperties")
        n_maxp = n.get("maxProperties")
        if not json_equal(o_maxp, n_maxp):
            op = (
                join_pointer(old_path, "maxProperties")
                if "maxProperties" in o
                else None
            )
            np = (
                join_pointer(new_path, "maxProperties")
                if "maxProperties" in n
                else None
            )
            if n_maxp is not None and (o_maxp is None or n_maxp < o_maxp):
                self._add(
                    "breaking",
                    "object.maxProperties.tightened",
                    f"对象最大属性数下调：旧版 maxProperties={json_dumps(o_maxp) if o_maxp is not None else '无（∞）'}，"
                    f"新版 maxProperties={n_maxp}；旧版合法的较多属性对象在新版下会被拒绝。",
                    old_path=op,
                    new_path=np,
                    old_value=o_maxp,
                    new_value=n_maxp,
                )
            else:
                self._add(
                    "compatible",
                    "object.maxProperties.relaxed",
                    f"对象最大属性数上调：旧版 maxProperties={json_dumps(o_maxp) if o_maxp is not None else '无（∞）'}，"
                    f"新版 maxProperties={n_maxp if n_maxp is not None else '无（∞）'}；限制放宽，旧版合法对象仍然通过。",
                    old_path=op,
                    new_path=np,
                    old_value=o_maxp,
                    new_value=n_maxp,
                )

        # required
        added = sorted(n_req - o_req)
        removed = sorted(o_req - n_req)
        if added:
            op = (
                join_pointer(old_path, "required")
                if o_req_raw is not _MISSING
                else None
            )
            np = (
                join_pointer(new_path, "required")
                if n_req_raw is not _MISSING
                else None
            )
            reason = f"新增必填字段：{', '.join(added)}。旧版合法对象可以缺少这些字段，新版 required 会拒绝。"
            n_props = n.get("properties", {})
            with_default = [
                name
                for name in added
                if isinstance(n_props, dict)
                and name in n_props
                and isinstance(n_props[name], dict)
                and "default" in n_props[name]
            ]
            if with_default:
                reason += (
                    f" 注意：新版虽为 {', '.join(with_default)} 提供 default，但 default 仅为注解，"
                    "不会填充缺失字段，也不能满足 required，因此仍是 breaking。"
                )
            self._add(
                "breaking",
                "required.added",
                reason,
                old_path=op,
                new_path=np,
                old_value=o_req_raw if o_req_raw is not _MISSING else None,
                new_value=n_req_raw,
            )
        if removed:
            op = (
                join_pointer(old_path, "required")
                if o_req_raw is not _MISSING
                else None
            )
            np = (
                join_pointer(new_path, "required")
                if n_req_raw is not _MISSING
                else None
            )
            self._add(
                "compatible",
                "required.removed",
                f"移除必填字段：{', '.join(removed)}。新版不再要求这些字段，旧版合法对象仍然通过。",
                old_path=op,
                new_path=np,
                old_value=o_req_raw if o_req_raw is not _MISSING else None,
                new_value=n_req_raw if n_req_raw is not _MISSING else None,
            )

        o_props = o.get("properties", {})
        n_props = n.get("properties", {})
        o_ap_raw = o.get("additionalProperties", _MISSING)
        n_ap_raw = n.get("additionalProperties", _MISSING)
        o_ap = True if o_ap_raw is _MISSING else o_ap_raw
        n_ap = True if n_ap_raw is _MISSING else n_ap_raw
        interference = (
            bool(o.get("patternProperties"))
            or bool(n.get("patternProperties"))
            or ("unevaluatedProperties" in o or "unevaluatedProperties" in n)
        )

        for name in sorted(set(o_props) | set(n_props)):
            old_prop_path = join_pointer(old_path, "properties", name)
            new_prop_path = join_pointer(new_path, "properties", name)
            if name in o_props and name in n_props:
                self.compare(o_props[name], n_props[name], old_prop_path, new_prop_path)
            elif name in o_props:
                old_schema = o_props[name]
                if old_schema is False:
                    self._add(
                        "info",
                        "properties.removed",
                        f"新版移除属性定义 {name!r}；旧版该属性 schema 为 false（从不允许出现），旧实例集合不受影响。",
                        old_path=old_prop_path,
                        new_path=None,
                        old_value=False,
                        new_value=None,
                    )
                elif interference:
                    self._add(
                        "unverified",
                        "properties.removed.unverified",
                        f"新版移除了属性定义 {name!r}；由于存在 patternProperties/unevaluatedProperties，"
                        "无法确定新版是否仍接受该键，标为 unverified。",
                        old_path=old_prop_path,
                        new_path=None,
                        old_value=old_schema,
                        new_value=None,
                    )
                elif n_ap is False:
                    self._add(
                        "breaking",
                        "properties.removed",
                        f"新版移除了属性定义 {name!r} 且 additionalProperties=false：旧版合法对象若包含该属性，在新版下会被拒绝。",
                        old_path=old_prop_path,
                        new_path=None,
                        old_value=old_schema,
                        new_value=None,
                    )
                elif n_ap is True:
                    self._add(
                        "info",
                        "properties.removed",
                        f"新版移除了属性定义 {name!r}，但 additionalProperties=true（或未声明，默认 true）："
                        "旧版含该属性的实例在新版下不再受该属性 schema 约束，仍可通过。",
                        old_path=old_prop_path,
                        new_path=None,
                        old_value=old_schema,
                        new_value=None,
                    )
                else:
                    self.compare(
                        old_schema,
                        n_ap,
                        old_prop_path,
                        join_pointer(new_path, "additionalProperties"),
                    )
            else:
                new_schema = n_props[name]
                if interference:
                    self._add(
                        "unverified",
                        "properties.added.unverified",
                        f"新版新增属性定义 {name!r}；由于存在 patternProperties/unevaluatedProperties，"
                        "无法可靠判定旧版对该键的实际约束与覆盖情况，标为 unverified。",
                        old_path=None,
                        new_path=new_prop_path,
                        old_value=None,
                        new_value=new_schema,
                    )
                elif o_ap is False:
                    self._add(
                        "compatible",
                        "properties.added",
                        f"新增属性 {name!r}；旧版 additionalProperties=false，旧版合法对象不会包含该键，"
                        "新增定义不会拒绝任何旧版合法实例。",
                        old_path=None,
                        new_path=new_prop_path,
                        old_value=None,
                        new_value=new_schema,
                    )
                elif o_ap is True:
                    if new_schema is True or (
                        isinstance(new_schema, dict)
                        and not self._has_validation_keys(new_schema)
                    ):
                        self._add(
                            "compatible",
                            "properties.added",
                            f"新增可选属性 {name!r}，新版未对其施加校验约束（等价于旧版 additionalProperties=true 已允许任意值），"
                            "旧版合法实例不受影响。",
                            old_path=None,
                            new_path=new_prop_path,
                            old_value=None,
                            new_value=new_schema,
                        )
                    else:
                        self.compare(True, new_schema, None, new_prop_path)
                else:
                    self.compare(
                        o_ap,
                        new_schema,
                        join_pointer(old_path, "additionalProperties"),
                        new_prop_path,
                    )

        # additionalProperties transitions
        def unconstrained(value: Any) -> bool:
            return value is True or (
                isinstance(value, dict) and not self._has_validation_keys(value)
            )

        o_norm = True if unconstrained(o_ap) else o_ap
        n_norm = True if unconstrained(n_ap) else n_ap
        if json_equal(o_norm, n_norm):
            return
        op = (
            join_pointer(old_path, "additionalProperties")
            if o_ap_raw is not _MISSING
            else None
        )
        np = (
            join_pointer(new_path, "additionalProperties")
            if n_ap_raw is not _MISSING
            else None
        )
        ov = None if o_ap_raw is _MISSING else o_ap_raw
        nv = None if n_ap_raw is _MISSING else n_ap_raw
        if interference:
            self._add(
                "unverified",
                "additionalProperties.unverified",
                "additionalProperties 发生变化，但存在 patternProperties/unevaluatedProperties，"
                "无法确定哪些键实际受其约束，标为 unverified（不视为兼容）。",
                old_path=op,
                new_path=np,
                old_value=ov,
                new_value=nv,
            )
            return
        if o_norm is True and n_norm is False:
            self._add(
                "breaking",
                "additionalProperties.tightened",
                "additionalProperties 由 true（或未声明，默认 true）收紧为 false："
                "旧版合法的、含未声明额外键的对象在新版下会被拒绝。",
                old_path=op,
                new_path=np,
                old_value=ov,
                new_value=nv,
            )
        elif o_norm is False and n_norm is True:
            self._add(
                "compatible",
                "additionalProperties.relaxed",
                "additionalProperties 由 false 放宽为 true（或未声明）：额外键不再被禁止，旧版合法对象仍然通过。",
                old_path=op,
                new_path=np,
                old_value=ov,
                new_value=nv,
            )
        elif o_norm is False and isinstance(n_norm, dict):
            self._add(
                "compatible",
                "additionalProperties.relaxed",
                "additionalProperties 由 false 放宽为额外的属性 schema（允许部分额外键）：旧版合法对象不含额外键，仍全部通过。",
                old_path=op,
                new_path=np,
                old_value=ov,
                new_value=nv,
            )
        elif o_norm is True and isinstance(n_norm, dict):
            self.compare(True, n_norm, op, np)
        elif isinstance(o_norm, dict) and n_norm is True:
            self._add(
                "compatible",
                "additionalProperties.relaxed",
                "additionalProperties 由 schema 放宽为 true（或未声明）：旧版对额外键的限制被移除，旧版合法对象仍然通过。",
                old_path=op,
                new_path=np,
                old_value=ov,
                new_value=nv,
            )
        elif isinstance(o_norm, dict) and n_norm is False:
            self._add(
                "breaking",
                "additionalProperties.tightened",
                "additionalProperties 由允许部分值的 schema 收紧为 false：旧版可含满足旧 schema 的额外键，新版一律拒绝。",
                old_path=op,
                new_path=np,
                old_value=ov,
                new_value=nv,
            )
        elif isinstance(o_norm, dict) and isinstance(n_norm, dict):
            self.compare(o_norm, n_norm, op, np)

    # -- format / unsupported / unknown / annotations ------------------------
    def _diff_format(self, o, n, old_path, new_path) -> None:
        fo = o.get("format", _MISSING)
        fn = n.get("format", _MISSING)
        if fo is _MISSING and fn is _MISSING:
            return
        if fo is not _MISSING and fn is not _MISSING and json_equal(fo, fn):
            return
        self._add(
            "unverified",
            "format.changed",
            "format 发生变化：draft-07/2020-12 默认把它当注解，但部分校验器会启用 format 断言；"
            "无法确定目标校验器的行为，标为 unverified（不视为兼容）。",
            old_path=join_pointer(old_path, "format") if fo is not _MISSING else None,
            new_path=join_pointer(new_path, "format") if fn is not _MISSING else None,
            old_value=None if fo is _MISSING else fo,
            new_value=None if fn is _MISSING else fn,
        )

    def _diff_unsupported(self, o, n, old_path, new_path) -> None:
        for kw in UNSUPPORTED_KEYWORDS:
            ov = o.get(kw, _MISSING)
            nv = n.get(kw, _MISSING)
            if ov is _MISSING and nv is _MISSING:
                continue
            if ov is not _MISSING and nv is not _MISSING and json_equal(ov, nv):
                continue
            if ov is _MISSING:
                change = "新增"
            elif nv is _MISSING:
                change = "移除"
            else:
                change = "修改"
            self._add(
                "unverified",
                f"unsupported.{kw}",
                f"关键字 {kw} 发生变化（{change}）；该组合/应用器约束的包含关系未在本工具中做可靠证明，"
                "标为 unverified，不视为兼容。",
                old_path=join_pointer(old_path, kw) if ov is not _MISSING else None,
                new_path=join_pointer(new_path, kw) if nv is not _MISSING else None,
                old_value=None if ov is _MISSING else ov,
                new_value=None if nv is _MISSING else nv,
            )

    def _diff_unknown(self, o, n, old_path, new_path) -> None:
        from .keywords import KNOWN_KEYWORDS

        for kw in sorted(set(o) | set(n)):
            if kw in KNOWN_KEYWORDS:
                continue
            ov = o.get(kw, _MISSING)
            nv = n.get(kw, _MISSING)
            if ov is not _MISSING and nv is not _MISSING and json_equal(ov, nv):
                continue
            self._add(
                "unverified",
                "unknown.keyword",
                f"未识别关键字 {kw!r} 发生变化；无法确认它是否携带校验语义（自定义 vocabulary 或扩展关键字），"
                "标为 unverified，不视为兼容。",
                old_path=join_pointer(old_path, kw) if ov is not _MISSING else None,
                new_path=join_pointer(new_path, kw) if nv is not _MISSING else None,
                old_value=None if ov is _MISSING else ov,
                new_value=None if nv is _MISSING else nv,
            )

    def _diff_annotations(self, o, n, old_path, new_path) -> None:
        for kw in sorted(ANNOTATION_KEYWORDS):
            ov = o.get(kw, _MISSING)
            nv = n.get(kw, _MISSING)
            if ov is _MISSING and nv is _MISSING:
                continue
            if ov is not _MISSING and nv is not _MISSING and json_equal(ov, nv):
                continue
            extra = _ANNOTATION_EXTRA.get(kw, "")
            self._add(
                "info",
                "annotation.changed",
                f"注解 {kw} 发生变化；该关键字不参与实例校验，不影响向后兼容结论。{extra}",
                old_path=join_pointer(old_path, kw) if ov is not _MISSING else None,
                new_path=join_pointer(new_path, kw) if nv is not _MISSING else None,
                old_value=None if ov is _MISSING else ov,
                new_value=None if nv is _MISSING else nv,
            )


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------
def compare(old_schema: Any, new_schema: Any, fail_on: str = "breaking") -> Report:
    """Compare two parsed JSON Schemas for backward compatibility.

    Backward compatible means: every instance valid under ``old_schema`` is
    also valid under ``new_schema``.  Raises :class:`SchemaError` for malformed
    schemas or unresolvable local ``$ref``.
    """
    validate_schema_shape(old_schema, source="old schema")
    validate_schema_shape(new_schema, source="new schema")
    if fail_on not in ("breaking", "breaking+unverified", "never"):
        raise ValueError(f"unknown fail_on policy: {fail_on!r}")
    findings = Comparator(old_schema, new_schema).run()
    return Report(findings=findings, fail_on=fail_on)
