"""schemadiff — backward-compatibility checker for JSON Schemas.

Public API::

    from schemadiff import compare, compare_files, Report, Finding, SchemaError

    report = compare(old_schema, new_schema)          # parsed dict/bool
    report = compare_files("old.json", "new.json")
    print(report.to_text())                           # Chinese report
    print(report.verdict, report.exit_code)

Backward compatibility means: every instance valid under the OLD schema must
also be valid under the NEW schema (OLD accepted set ⊆ NEW accepted set).
"""

from __future__ import annotations

from .diff import compare
from .loader import load_schema_file, load_schema_text, validate_schema_shape
from .model import DIRECTION, POLICIES, SEVERITIES, VERSION, Finding, Report
from .refs import SchemaError
from .validator import validate_instance

__version__ = VERSION

__all__ = [
    "DIRECTION",
    "Finding",
    "POLICIES",
    "Report",
    "SEVERITIES",
    "SchemaError",
    "VERSION",
    "__version__",
    "compare",
    "compare_files",
    "load_schema_file",
    "load_schema_text",
    "validate_instance",
    "validate_schema_shape",
]


def compare_files(old_path, new_path, fail_on: str = "breaking") -> Report:
    """Load two schema files and compare them (raises SchemaError on bad input)."""
    old_schema = load_schema_file(old_path)
    new_schema = load_schema_file(new_path)
    report = compare(old_schema, new_schema, fail_on=fail_on)
    report.old_file = str(old_path)
    report.new_file = str(new_path)
    return report
