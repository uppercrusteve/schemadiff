"""Human-readable (Chinese) report rendering."""

from __future__ import annotations

from .jsonutil import format_value
from .model import SEVERITY_MEANING, VERSION, Report

_VERDICT_TEXT = {
    "identical": "IDENTICAL — 未发现差异",
    "compatible": "COMPATIBLE — 未发现破坏性变更，旧版合法实例仍通过新版校验",
    "unverified": "UNVERIFIED — 无法确认兼容：存在未验证项（未验证不等于安全）",
    "breaking": "BREAKING — 存在破坏性变更：旧版合法实例会被新版拒绝",
}
_POLICY_TEXT = {
    "breaking": "--fail-on breaking（默认：仅 breaking 触发退出码 1）",
    "breaking+unverified": "--fail-on breaking+unverified（严格：breaking 或 unverified 触发退出码 1）",
    "never": "--fail-on never（仅报告，退出码恒为 0，输入错误仍为 2）",
}


def render_text(report: Report) -> str:
    """Render the full Chinese text report (deterministic, no ANSI colours)."""
    lines: list[str] = []
    lines.append(f"schemadiff {VERSION} — JSON Schema 向后兼容性体检")
    lines.append(
        "方向：向后兼容 = 对新版校验器而言，旧版合法实例是否仍然通过（旧版接受集合 ⊆ 新版接受集合）"
    )
    if report.old_file is not None or report.new_file is not None:
        lines.append(
            f"旧版: {report.old_file if report.old_file is not None else '(内存 schema)'}"
        )
        lines.append(
            f"新版: {report.new_file if report.new_file is not None else '(内存 schema)'}"
        )
    lines.append(f"策略: {_POLICY_TEXT[report.fail_on]}")
    lines.append("")
    lines.append(f"结论: {_VERDICT_TEXT[report.verdict]}")
    lines.append("")

    if not report.findings:
        lines.append("两份 schema 在受支持子集内未发现差异。")
    else:
        for index, finding in enumerate(report.findings, 1):
            header_path = finding.path if finding.path else "/"
            lines.append(
                f"[{index}] {finding.severity.upper()}  {finding.rule}  {header_path}"
            )
            if finding.old_path is not None and finding.old_path != finding.path:
                lines.append(
                    f"    旧版指针: {finding.old_path if finding.old_path else '/'}"
                )
            if finding.new_path is not None and finding.new_path != finding.path:
                lines.append(
                    f"    新版指针: {finding.new_path if finding.new_path else '/'}"
                )
            old_missing = finding.old_path is None and finding.old_value is None
            new_missing = finding.new_path is None and finding.new_value is None
            old_repr = "（无）" if old_missing else format_value(finding.old_value)
            new_repr = "（无）" if new_missing else format_value(finding.new_value)
            lines.append(f"    旧: {old_repr}  →  新: {new_repr}")
            lines.append(f"    原因: {finding.reason}")
            lines.append("")

    counts = report.summary
    lines.append(
        "汇总: "
        f"breaking={counts['breaking']} compatible={counts['compatible']} "
        f"info={counts['info']} unverified={counts['unverified']} total={counts['total']}"
    )
    lines.append(
        "严重级别说明: "
        + "；".join(
            f"{key}={SEVERITY_MEANING[key]}"
            for key in ("breaking", "compatible", "info", "unverified")
        )
    )
    if counts["unverified"] and report.fail_on == "breaking":
        lines.append(
            "注意: 存在未验证项——未验证不等于安全；默认策略下不触发退出码 1，"
            "建议使用 --strict（等价于 --fail-on breaking+unverified）在 CI 中一并拦截。"
        )
    exit_code = report.exit_code
    suffix = "（策略命中：存在按当前策略需要拦截的发现）" if exit_code == 1 else ""
    lines.append(f"退出码: {exit_code}{suffix}")
    return "\n".join(lines) + "\n"
