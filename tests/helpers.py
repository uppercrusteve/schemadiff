"""Shared test helpers."""

from __future__ import annotations

from schemadiff import compare


def rules(report):
    return [finding.rule for finding in report.findings]


def severity_of(report, rule):
    matches = [finding.severity for finding in report.findings if finding.rule == rule]
    if len(matches) != 1:
        raise AssertionError(
            f"expected exactly one finding with rule {rule!r}, got {rules(report)} :: "
            + "; ".join(f"{f.severity} {f.rule} {f.reason}" for f in report.findings)
        )
    return matches[0]


def by_rule(report, rule):
    return [finding for finding in report.findings if finding.rule == rule]


def exactly_one(report, rule):
    matches = by_rule(report, rule)
    if len(matches) != 1:
        raise AssertionError(
            f"expected exactly one finding with rule {rule!r}, got {rules(report)} :: "
            + "; ".join(f"{f.severity} {f.rule} {f.reason}" for f in report.findings)
        )
    return matches[0]


def severities(report):
    return sorted({finding.severity for finding in report.findings})


def assert_severities(testcase, report, expected):
    testcase.assertEqual(
        set(severities(report)), set(expected), msg=f"rules={rules(report)}"
    )


def cmp(old, new, **kwargs):
    return compare(old, new, **kwargs)
