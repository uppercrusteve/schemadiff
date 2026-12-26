"""Command line interface for schemadiff.

Exit codes
----------
0  no finding matched the selected policy (compatible / info / unverified-only
   under the default policy)
1  at least one finding matched the selected policy
2  input error (bad arguments, unreadable/invalid JSON, malformed schema,
   unresolvable local ``$ref``)
"""

from __future__ import annotations

import argparse
import sys

from .diff import compare
from .loader import load_schema_file
from .model import POLICIES, VERSION
from .refs import SchemaError

_DESCRIPTION = (
    "schemadiff — JSON Schema 向后兼容性体检。"
    "判断旧版合法实例在新版校验器下是否仍然通过（旧版接受集合 ⊆ 新版接受集合），"
    "输出 breaking / compatible / info / unverified 发现项。"
)
_EPILOG = (
    "示例:\n"
    "  python -m schemadiff old.json new.json\n"
    "  python -m schemadiff old.json new.json --json\n"
    "  python -m schemadiff old.json new.json --strict\n"
    "退出码: 0=策略未命中 1=策略命中 2=输入错误"
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="schemadiff",
        description=_DESCRIPTION,
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("old", help="旧版 JSON Schema 文件路径（UTF-8 JSON）")
    parser.add_argument("new", help="新版 JSON Schema 文件路径（UTF-8 JSON）")
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="输出机器可读的 JSON 报告（默认输出中文文本报告）",
    )
    parser.add_argument(
        "--fail-on",
        choices=list(POLICIES),
        default=None,
        metavar="POLICY",
        help="退出码 1 的触发策略：breaking（默认）| breaking+unverified | never",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="严格模式，等价于 --fail-on breaking+unverified（unverified 也拦截）",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"schemadiff {VERSION}",
    )
    return parser


def _force_utf8(stream) -> None:
    reconfigure = getattr(stream, "reconfigure", None)
    if reconfigure is not None:
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def main(argv: list[str] | None = None) -> int:
    _force_utf8(sys.stdout)
    _force_utf8(sys.stderr)
    parser = build_parser()
    args = parser.parse_args(argv)

    policy = args.fail_on
    if args.strict:
        if policy is not None and policy != "breaking+unverified":
            parser.error(
                "--strict 等价于 --fail-on breaking+unverified，不能与其它 --fail-on 策略同时使用"
            )
        policy = "breaking+unverified"
    if policy is None:
        policy = "breaking"

    try:
        old_schema = load_schema_file(args.old)
        new_schema = load_schema_file(args.new)
        report = compare(old_schema, new_schema, fail_on=policy)
    except SchemaError as exc:
        sys.stderr.write(f"schemadiff: 输入错误: {exc}\n")
        return 2

    report.old_file = args.old
    report.new_file = args.new
    if args.as_json:
        sys.stdout.write(report.to_json() + "\n")
    else:
        sys.stdout.write(report.to_text())
    return report.exit_code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
