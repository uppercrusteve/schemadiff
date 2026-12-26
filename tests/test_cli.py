"""CLI, report format, exit-code and determinism tests (subprocess based)."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from schemadiff import __version__
from schemadiff.cli import main as cli_main

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"


def run_cli(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "schemadiff", *args],
        cwd=str(cwd or ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )


class TestCli(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, name: str, content) -> Path:
        path = self.tmp / name
        if isinstance(content, str):
            path.write_text(content, encoding="utf-8")
        else:
            path.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
        return path

    # -- basic outputs ------------------------------------------------------
    def test_version(self):
        result = run_cli("--version")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), f"schemadiff {__version__}")

    def test_demo_human_report(self):
        result = run_cli(str(EXAMPLES / "user-v1.json"), str(EXAMPLES / "user-v2.json"))
        self.assertEqual(result.returncode, 1, msg=result.stderr)
        out = result.stdout
        self.assertIn("schemadiff 0.1.0", out)
        self.assertIn("结论: BREAKING", out)
        self.assertIn("旧版: ", out)
        self.assertIn("新版: ", out)
        self.assertIn("向后兼容 = 对新版校验器而言，旧版合法实例是否仍然通过", out)
        self.assertIn("汇总: breaking=5 compatible=2 info=2 unverified=1 total=10", out)
        self.assertIn("退出码: 1", out)
        self.assertIn("旧版合法实例会被新版拒绝", out)
        self.assertIn("未验证不等于安全", out)
        # each severity appears with its label
        for label in ("BREAKING", "COMPATIBLE", "UNVERIFIED", "INFO"):
            self.assertIn(label, out)
        # paths are shown as JSON pointers
        self.assertIn("/properties/age/minimum", out)
        self.assertIn("/properties/email/pattern", out)
        # no ANSI escapes in machine-captured output
        self.assertNotIn("\x1b[", out)

    def test_demo_json_report_structure(self):
        result = run_cli(
            str(EXAMPLES / "user-v1.json"), str(EXAMPLES / "user-v2.json"), "--json"
        )
        self.assertEqual(result.returncode, 1)
        data = json.loads(result.stdout)
        self.assertEqual(data["tool"], "schemadiff")
        self.assertEqual(data["version"], "0.1.0")
        self.assertIn("OLD", data["direction"])
        self.assertIn("NEW", data["direction"])
        self.assertEqual(data["verdict"], "breaking")
        self.assertIs(data["backward_compatible"], False)
        self.assertEqual(data["policy"], {"fail_on": "breaking", "exit_code": 1})
        self.assertEqual(
            data["summary"],
            {"breaking": 5, "compatible": 2, "info": 2, "unverified": 1, "total": 10},
        )
        findings = data["findings"]
        self.assertEqual(len(findings), 10)
        self.assertEqual(data["inputs"]["old"], str(EXAMPLES / "user-v1.json"))
        self.assertEqual(data["inputs"]["new"], str(EXAMPLES / "user-v2.json"))
        for finding in findings:
            self.assertEqual(
                set(finding.keys()),
                {
                    "severity",
                    "rule",
                    "path",
                    "old_path",
                    "new_path",
                    "old_value",
                    "new_value",
                    "reason",
                },
            )
            self.assertIn(
                finding["severity"], ("breaking", "compatible", "info", "unverified")
            )
            self.assertTrue(finding["path"].startswith("/") or finding["path"] == "")
            self.assertTrue(finding["reason"])
            for side in ("old_path", "new_path"):
                if finding[side] is not None:
                    self.assertTrue(
                        finding[side].startswith("/") or finding[side] == ""
                    )
        by_rule = {f["rule"]: f for f in findings}
        self.assertEqual(by_rule["required.added"]["path"], "/required")
        self.assertEqual(by_rule["numeric.lower_bound.tightened"]["old_value"], 0)
        self.assertEqual(by_rule["numeric.lower_bound.tightened"]["new_value"], 18)
        self.assertEqual(by_rule["type.null_removed"]["path"], "/properties/age/type")
        self.assertEqual(by_rule["string.pattern.added"]["severity"], "unverified")
        self.assertEqual(by_rule["properties.removed"]["severity"], "breaking")
        self.assertEqual(by_rule["enum.widened"]["severity"], "compatible")
        # counts agree with findings
        summary = data["summary"]
        for severity in ("breaking", "compatible", "info", "unverified"):
            self.assertEqual(
                summary[severity], sum(1 for f in findings if f["severity"] == severity)
            )

    # -- exit codes ---------------------------------------------------------
    def test_exit_zero_for_compatible(self):
        old = self.write("old.json", {"type": "integer"})
        new = self.write("new.json", {"type": "number"})
        result = run_cli(str(old), str(new), "--json")
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["verdict"], "compatible")
        self.assertIs(data["backward_compatible"], True)
        self.assertEqual(data["policy"]["exit_code"], 0)

    def test_exit_zero_for_identical(self):
        old = self.write("old.json", {"type": "string", "minLength": 2})
        new = self.write("new.json", {"minLength": 2, "type": "string"})
        result = run_cli(str(old), str(new), "--json")
        self.assertEqual(result.returncode, 0)
        data = json.loads(result.stdout)
        self.assertEqual(data["verdict"], "identical")
        self.assertEqual(data["summary"]["total"], 0)
        self.assertEqual(data["findings"], [])
        self.assertIs(data["backward_compatible"], True)

    def test_unverified_default_exit_zero_and_strict_exit_one(self):
        old = self.write("old.json", {"type": "string", "pattern": "^[a-z]+$"})
        new = self.write("new.json", {"type": "string", "pattern": "^[A-Za-z]+$"})
        default = run_cli(str(old), str(new), "--json")
        self.assertEqual(default.returncode, 0)
        data = json.loads(default.stdout)
        self.assertEqual(data["verdict"], "unverified")
        self.assertIsNone(data["backward_compatible"])
        self.assertEqual(data["findings"][0]["severity"], "unverified")
        strict = run_cli(str(old), str(new), "--json", "--strict")
        self.assertEqual(strict.returncode, 1)
        strict_data = json.loads(strict.stdout)
        self.assertEqual(
            strict_data["policy"], {"fail_on": "breaking+unverified", "exit_code": 1}
        )
        explicit = run_cli(str(old), str(new), "--fail-on", "breaking+unverified")
        self.assertEqual(explicit.returncode, 1)
        self.assertIn("退出码: 1", explicit.stdout)
        never = run_cli(str(old), str(new), "--fail-on", "never")
        self.assertEqual(never.returncode, 0)
        self.assertIn("退出码: 0", never.stdout)

    def test_strict_alone_reports_unverified_not_safe(self):
        old = self.write("old.json", {"type": "string"})
        new = self.write("new.json", {"type": "string", "pattern": "^x"})
        result = run_cli(str(old), str(new), "--strict")
        self.assertEqual(result.returncode, 1)
        self.assertIn("结论: UNVERIFIED", result.stdout)
        self.assertIn("未验证不等于安全", result.stdout)

    def test_fail_on_never_exit_zero_even_with_breaking(self):
        result = run_cli(
            str(EXAMPLES / "user-v1.json"),
            str(EXAMPLES / "user-v2.json"),
            "--fail-on",
            "never",
            "--json",
        )
        self.assertEqual(result.returncode, 0)
        data = json.loads(result.stdout)
        self.assertEqual(data["verdict"], "breaking")
        self.assertEqual(data["policy"], {"fail_on": "never", "exit_code": 0})

    def test_strict_conflicting_with_other_fail_on_is_exit_two(self):
        old = self.write("old.json", {"type": "string"})
        new = self.write("new.json", {"type": "number"})
        result = run_cli(str(old), str(new), "--strict", "--fail-on", "never")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--strict", result.stderr)
        self.assertEqual(result.stdout, "")
        same = run_cli(
            str(old), str(new), "--strict", "--fail-on", "breaking+unverified"
        )
        self.assertEqual(same.returncode, 1)

    def test_invalid_policy_argument_is_exit_two(self):
        old = self.write("old.json", {"type": "string"})
        new = self.write("new.json", {"type": "string"})
        result = run_cli(str(old), str(new), "--fail-on", "sometimes")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")

    # -- input errors -------------------------------------------------------
    def test_invalid_json_is_exit_two(self):
        old = self.write("old.json", "{not json")
        new = self.write("new.json", {"type": "string"})
        result = run_cli(str(old), str(new))
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("输入错误", result.stderr)
        self.assertIn("不是合法 JSON", result.stderr)

    def test_missing_file_is_exit_two(self):
        new = self.write("new.json", {"type": "string"})
        result = run_cli(str(self.tmp / "nope.json"), str(new))
        self.assertEqual(result.returncode, 2)
        self.assertIn("文件不存在", result.stderr)

    def test_schema_shape_errors_are_exit_two(self):
        new = self.write("new.json", {"type": "string"})
        cases = {
            "root.json": "[1, 2]",
            "bad_type.json": '{"type": "strng"}',
            "bad_required.json": '{"required": "a"}',
            "bad_multiple.json": '{"multipleOf": 0}',
            "draft04.json": '{"exclusiveMinimum": true}',
            "bad_props.json": '{"properties": []}',
            "bad_min_items.json": '{"minItems": -1}',
        }
        for name, text in cases.items():
            with self.subTest(case=name):
                old = self.write(name, text)
                result = run_cli(str(old), str(new))
                self.assertEqual(
                    result.returncode, 2, msg=f"{name}: {result.stdout} {result.stderr}"
                )
                self.assertIn("输入错误", result.stderr)

    def test_bad_local_ref_is_exit_two(self):
        old = self.write("old.json", {"type": "string"})
        new = self.write("new.json", {"$ref": "#/$defs/Missing"})
        result = run_cli(str(old), str(new))
        self.assertEqual(result.returncode, 2)
        self.assertIn("输入错误", result.stderr)
        self.assertIn("$defs/Missing", result.stderr)

    def test_utf8_bom_input_is_accepted(self):
        old = self.tmp / "old.json"
        old.write_bytes(
            b"\xef\xbb\xbf" + json.dumps({"type": "string"}).encode("utf-8")
        )
        new = self.write("new.json", {"type": "string"})
        result = run_cli(str(old), str(new))
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn("结论: IDENTICAL", result.stdout)

    # -- determinism --------------------------------------------------------
    def test_json_output_is_deterministic_across_key_orders(self):
        old_a = self.write(
            "old_a.json",
            {
                "type": "object",
                "properties": {"b": {"type": "integer"}, "a": {"type": "string"}},
                "required": ["a"],
            },
        )
        old_b = self.write(
            "old_b.json",
            {
                "required": ["a"],
                "properties": {"a": {"type": "string"}, "b": {"type": "integer"}},
                "type": "object",
            },
        )
        new = self.write(
            "new.json",
            {
                "type": "object",
                "properties": {"b": {"type": "string"}, "a": {"type": "string"}},
                "required": ["a", "b"],
            },
        )
        first = run_cli(str(old_a), str(new), "--json")
        second = run_cli(str(old_b), str(new), "--json")
        self.assertEqual(first.returncode, 1)
        self.assertEqual(second.returncode, 1)
        data_a = json.loads(first.stdout)
        data_b = json.loads(second.stdout)
        self.assertEqual(data_a["findings"], data_b["findings"])
        self.assertEqual(data_a["summary"], data_b["summary"])
        # running the exact same command twice gives byte-identical output
        third = run_cli(str(old_a), str(new), "--json")
        self.assertEqual(first.stdout, third.stdout)

    def test_exit_two_errors_do_not_print_a_report(self):
        old = self.write("old.json", "[]")
        new = self.write("new.json", "[]")
        result = run_cli(str(old), str(new), "--json")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("输入错误", result.stderr)

    # -- in-process main ----------------------------------------------------
    def test_main_function_returns_exit_code(self):
        old = self.write("old.json", {"type": "number"})
        new = self.write("new.json", {"type": "integer"})
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = cli_main([str(old), str(new), "--json"])
        self.assertEqual(code, 1)
        payload = json.loads(buffer.getvalue())
        self.assertEqual(payload["verdict"], "breaking")
        self.assertEqual(payload["summary"]["breaking"], 1)


if __name__ == "__main__":
    unittest.main()
