"""Result model for schemadiff: findings, summary, policy and exit codes."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .jsonutil import canonical_json

VERSION = "0.1.0"

SEVERITIES = ("breaking", "compatible", "info", "unverified")
POLICIES = ("breaking", "breaking+unverified", "never")

DIRECTION = (
    "backward: every instance that is valid under the OLD schema must also be "
    "valid under the NEW schema"
)
SEVERITY_MEANING = {
    "breaking": "存在旧版合法实例会被新版拒绝（破坏向后兼容）",
    "compatible": "旧版合法实例仍然通过（放宽/等价，已验证的方向）",
    "info": "不影响校验通过性的提示（注解变化、不再声明但旧实例仍可通过等）",
    "unverified": "本工具无法可靠判定；不等于安全，严格策略下会拦截",
}


@dataclass(frozen=True)
class Finding:
    """One comparison result anchored at a JSON Pointer in a schema."""

    severity: str
    rule: str
    path: str
    old_path: str | None
    new_path: str | None
    old_value: Any
    new_value: Any
    reason: str

    def to_dict(self) -> dict:
        return {
            "severity": self.severity,
            "rule": self.rule,
            "path": self.path,
            "old_path": self.old_path,
            "new_path": self.new_path,
            "old_value": canonical_json(self.old_value),
            "new_value": canonical_json(self.new_value),
            "reason": self.reason,
        }


@dataclass
class Report:
    """Outcome of comparing two schemas."""

    findings: list[Finding] = field(default_factory=list)
    fail_on: str = "breaking"
    old_file: str | None = None
    new_file: str | None = None

    def __post_init__(self) -> None:
        if self.fail_on not in POLICIES:
            raise ValueError(f"unknown fail_on policy: {self.fail_on!r}")

    # -- aggregates ---------------------------------------------------------
    @property
    def summary(self) -> dict[str, int]:
        counts, _, _ = self.summary_with_order()
        return counts

    def summary_with_order(self) -> tuple[dict[str, int], dict[str, int], int]:
        counts = {name: 0 for name in SEVERITIES}
        rule_counts: dict[str, int] = {}
        for finding in self.findings:
            counts[finding.severity] += 1
            rule_counts[finding.rule] = rule_counts.get(finding.rule, 0) + 1
        counts["total"] = len(self.findings)
        return counts, rule_counts, len(self.findings)

    @property
    def verdict(self) -> str:
        counts = self.summary
        if counts["breaking"]:
            return "breaking"
        if counts["unverified"]:
            return "unverified"
        if counts["total"] == 0:
            return "identical"
        return "compatible"

    @property
    def backward_compatible(self) -> bool | None:
        """True (proved), False (breaking witness/rule), None (unverified)."""
        verdict = self.verdict
        if verdict in ("identical", "compatible"):
            return True
        if verdict == "breaking":
            return False
        return None

    @property
    def exit_code(self) -> int:
        counts = self.summary
        if self.fail_on == "never":
            return 0
        if self.fail_on == "breaking":
            return 1 if counts["breaking"] else 0
        if self.fail_on == "breaking+unverified":
            return 1 if (counts["breaking"] or counts["unverified"]) else 0
        raise ValueError(f"unknown fail_on policy: {self.fail_on!r}")

    # -- serialization ------------------------------------------------------
    def to_dict(self) -> dict:
        counts = self.summary
        return {
            "tool": "schemadiff",
            "version": VERSION,
            "direction": DIRECTION,
            "policy": {"fail_on": self.fail_on, "exit_code": self.exit_code},
            "verdict": self.verdict,
            "backward_compatible": self.backward_compatible,
            "summary": counts,
            "inputs": {"old": self.old_file, "new": self.new_file},
            "findings": [finding.to_dict() for finding in self.findings],
        }

    def to_json(self, indent: int | None = 2) -> str:
        import json

        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)

    def to_text(self) -> str:
        from .report import render_text

        return render_text(self)
