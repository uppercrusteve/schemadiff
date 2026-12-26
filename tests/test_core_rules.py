"""Rule-level tests: type, required, properties, enum, numeric, string, array, object."""

from __future__ import annotations

import unittest

from schemadiff import compare

from .helpers import assert_severities, by_rule, exactly_one, rules, severity_of


class TestIdenticalAndType(unittest.TestCase):
    def test_identical_schemas_produce_no_findings(self):
        schema = {
            "type": "object",
            "properties": {"id": {"type": "string"}},
            "required": ["id"],
            "additionalProperties": False,
        }
        report = compare(schema, dict(schema))
        self.assertEqual(report.findings, [])
        self.assertEqual(report.verdict, "identical")
        self.assertIs(report.backward_compatible, True)
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(report.summary["total"], 0)

    def test_key_order_does_not_matter_for_identity(self):
        old = {
            "type": "object",
            "required": ["a"],
            "properties": {"a": {"type": "string"}},
        }
        new = {
            "properties": {"a": {"type": "string"}},
            "required": ["a"],
            "type": "object",
        }
        self.assertEqual(compare(old, new).findings, [])

    def test_type_widening_integer_to_number_is_compatible(self):
        report = compare({"type": "integer"}, {"type": "number"})
        finding = exactly_one(report, "type.widened")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(finding.path, "/type")
        self.assertEqual(finding.old_value, "integer")
        self.assertEqual(finding.new_value, "number")
        self.assertEqual(report.verdict, "compatible")
        self.assertEqual(report.exit_code, 0)
        self.assertIs(report.backward_compatible, True)

    def test_type_narrowing_number_to_integer_is_breaking(self):
        report = compare({"type": "number"}, {"type": "integer"})
        finding = exactly_one(report, "type.narrowed")
        self.assertEqual(finding.severity, "breaking")
        self.assertIn("非整数 number", finding.reason)
        self.assertIn("非整数 number", finding.reason)
        self.assertEqual(report.verdict, "breaking")
        self.assertEqual(report.exit_code, 1)
        self.assertIs(report.backward_compatible, False)

    def test_type_array_gains_type_compatible(self):
        report = compare({"type": ["string"]}, {"type": ["string", "integer"]})
        exactly_one(report, "type.widened")
        self.assertEqual(report.verdict, "compatible")

    def test_type_array_loses_type_breaking(self):
        report = compare({"type": ["string", "integer"]}, {"type": ["string"]})
        finding = exactly_one(report, "type.narrowed")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.old_value, ["string", "integer"])
        self.assertEqual(finding.new_value, ["string"])

    def test_nullable_removed_is_breaking(self):
        report = compare({"type": ["string", "null"]}, {"type": "string"})
        finding = exactly_one(report, "type.null_removed")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.path, "/type")
        self.assertIn("null", finding.reason)
        self.assertIn("可空性", finding.reason)
        self.assertEqual(report.exit_code, 1)

    def test_nullable_added_is_compatible(self):
        report = compare({"type": "string"}, {"type": ["string", "null"]})
        finding = exactly_one(report, "type.null_added")
        self.assertEqual(finding.severity, "compatible")
        self.assertIn("可空性", finding.reason)
        self.assertIn("null", finding.reason)
        self.assertEqual(report.exit_code, 0)

    def test_type_absent_to_specified_is_narrowing(self):
        report = compare({}, {"type": "string"})
        finding = exactly_one(report, "type.narrowed")
        self.assertEqual(finding.severity, "breaking")
        self.assertIsNone(finding.old_path)
        self.assertEqual(finding.new_path, "/type")
        self.assertIsNone(finding.old_value)
        self.assertEqual(finding.new_value, "string")

    def test_type_specified_to_absent_is_widening(self):
        report = compare({"type": "string"}, {})
        finding = exactly_one(report, "schema.unconstrained_new")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(finding.old_path, "")
        self.assertEqual(finding.new_path, "")
        self.assertEqual(finding.new_value, {})
        self.assertEqual(report.verdict, "compatible")

    def test_number_and_integer_array_is_equivalent_to_number(self):
        report = compare({"type": ["number", "integer"]}, {"type": "number"})
        finding = exactly_one(report, "type.equivalent")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(report.exit_code, 0)

    def test_all_types_listed_equals_absent_type(self):
        every = ["null", "boolean", "object", "array", "string", "number", "integer"]
        report = compare({}, {"type": every})
        exactly_one(report, "type.equivalent")
        self.assertEqual(report.verdict, "compatible")

    def test_type_gain_and_loss_reports_both_directions(self):
        report = compare({"type": ["string", "null"]}, {"type": ["string", "integer"]})
        null_removed = exactly_one(report, "type.null_removed")
        widened = exactly_one(report, "type.widened")
        self.assertEqual(null_removed.severity, "breaking")
        self.assertEqual(widened.severity, "compatible")
        self.assertEqual(report.verdict, "breaking")

    def test_null_removed_inside_wider_narrowing_mentions_null(self):
        report = compare({"type": ["string", "null"]}, {"type": "integer"})
        finding = exactly_one(report, "type.narrowed")
        self.assertEqual(finding.severity, "breaking")
        self.assertIn("null", finding.reason)
        self.assertIn("可空性", finding.reason)


class TestRequired(unittest.TestCase):
    def test_required_added_is_breaking(self):
        old = {
            "type": "object",
            "properties": {"a": {"type": "string"}},
            "required": ["a"],
        }
        new = {
            "type": "object",
            "properties": {"a": {"type": "string"}, "b": {"type": "string"}},
            "required": ["a", "b"],
        }
        report = compare(old, new)
        finding = exactly_one(report, "required.added")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.path, "/required")
        self.assertEqual(finding.old_value, ["a"])
        self.assertEqual(finding.new_value, ["a", "b"])
        self.assertIn("b", finding.reason)
        self.assertEqual(report.verdict, "breaking")

    def test_required_added_with_default_is_still_breaking_with_note(self):
        old = {"type": "object", "properties": {"a": {"type": "string"}}}
        new = {
            "type": "object",
            "properties": {
                "a": {"type": "string"},
                "b": {"type": "string", "default": "x"},
            },
            "required": ["b"],
        }
        report = compare(old, new)
        finding = exactly_one(report, "required.added")
        self.assertEqual(finding.severity, "breaking")
        self.assertIn("default", finding.reason)
        self.assertIn("注解", finding.reason)
        self.assertIn("不会填充", finding.reason)
        # default is only an annotation and does not announce a narrowing type change
        self.assertEqual(severity_of(report, "required.added"), "breaking")

    def test_required_removed_is_compatible(self):
        old = {"type": "object", "required": ["a", "b"]}
        new = {"type": "object", "required": ["a"]}
        report = compare(old, new)
        finding = exactly_one(report, "required.removed")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(finding.old_value, ["a", "b"])
        self.assertEqual(finding.new_value, ["a"])
        self.assertIn("b", finding.reason)
        self.assertEqual(report.exit_code, 0)

    def test_required_only_removed_entirely_is_compatible(self):
        old = {"type": "object", "required": ["a"]}
        new = {"type": "object"}
        report = compare(old, new)
        finding = exactly_one(report, "required.removed")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(finding.old_path, "/required")
        self.assertIsNone(finding.new_path)
        self.assertIsNone(finding.new_value)

    def test_required_added_and_removed_reports_both(self):
        old = {"type": "object", "required": ["a"]}
        new = {"type": "object", "required": ["b"]}
        report = compare(old, new)
        self.assertEqual(severity_of(report, "required.added"), "breaking")
        self.assertEqual(severity_of(report, "required.removed"), "compatible")
        self.assertEqual(report.verdict, "breaking")

    def test_required_change_irrelevant_when_old_only_admits_strings(self):
        old = {"type": "string", "required": ["a"]}
        new = {"type": "string", "required": ["a", "b"]}
        report = compare(old, new)
        self.assertEqual(report.findings, [])
        self.assertEqual(report.verdict, "identical")


class TestPropertiesAndAdditionalProperties(unittest.TestCase):
    def test_property_removed_with_additional_properties_false_is_breaking(self):
        old = {
            "type": "object",
            "properties": {"a": {"type": "string"}, "b": {"type": "string"}},
            "additionalProperties": False,
        }
        new = {
            "type": "object",
            "properties": {"a": {"type": "string"}},
            "additionalProperties": False,
        }
        report = compare(old, new)
        finding = exactly_one(report, "properties.removed")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.path, "/properties/b")
        self.assertEqual(finding.old_path, "/properties/b")
        self.assertIsNone(finding.new_path)
        self.assertEqual(finding.old_value, {"type": "string"})
        self.assertIn("additionalProperties=false", finding.reason)
        self.assertEqual(report.verdict, "breaking")

    def test_property_removed_with_additional_properties_true_is_info(self):
        old = {
            "type": "object",
            "properties": {"a": {"type": "string"}, "b": {"type": "string"}},
            "additionalProperties": True,
        }
        new = {
            "type": "object",
            "properties": {"a": {"type": "string"}},
            "additionalProperties": True,
        }
        report = compare(old, new)
        finding = exactly_one(report, "properties.removed")
        self.assertEqual(finding.severity, "info")
        self.assertEqual(finding.path, "/properties/b")
        self.assertEqual(report.verdict, "compatible")
        self.assertEqual(report.exit_code, 0)
        self.assertIs(report.backward_compatible, True)

    def test_property_removed_with_default_additional_properties_is_info(self):
        old = {
            "type": "object",
            "properties": {"a": {"type": "string"}, "b": {"type": "string"}},
        }
        new = {"type": "object", "properties": {"a": {"type": "string"}}}
        report = compare(old, new)
        finding = exactly_one(report, "properties.removed")
        self.assertEqual(finding.severity, "info")
        self.assertEqual(report.exit_code, 0)

    def test_property_added_with_additional_properties_false_is_compatible(self):
        old = {
            "type": "object",
            "properties": {"a": {"type": "string"}},
            "additionalProperties": False,
        }
        new = {
            "type": "object",
            "properties": {
                "a": {"type": "string"},
                "b": {"type": "integer", "minimum": 3},
            },
            "additionalProperties": False,
        }
        report = compare(old, new)
        finding = exactly_one(report, "properties.added")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(finding.path, "/properties/b")
        self.assertEqual(finding.new_value, {"type": "integer", "minimum": 3})
        self.assertEqual(report.verdict, "compatible")

    def test_property_added_typed_with_open_old_object_is_breaking(self):
        # Old allowed arbitrary values for unknown key "b"; new constrains it.
        old = {"type": "object", "properties": {"a": {"type": "string"}}}
        new = {
            "type": "object",
            "properties": {"a": {"type": "string"}, "b": {"type": "integer"}},
        }
        report = compare(old, new)
        finding = exactly_one(report, "type.narrowed")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.path, "/properties/b/type")
        self.assertIsNone(finding.old_path)
        self.assertEqual(finding.new_path, "/properties/b/type")
        self.assertEqual(report.verdict, "breaking")

    def test_property_added_unconstrained_with_open_old_object_is_compatible(self):
        old = {"type": "object"}
        new = {"type": "object", "properties": {"note": {"description": "free text"}}}
        report = compare(old, new)
        finding = exactly_one(report, "properties.added")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(report.exit_code, 0)

    def test_property_added_uses_old_additional_properties_schema(self):
        # Old allowed any string for key "b"; new narrows it to integer.
        old = {"type": "object", "additionalProperties": {"type": "string"}}
        new = {
            "type": "object",
            "properties": {"b": {"type": "integer"}},
            "additionalProperties": {"type": "string"},
        }
        report = compare(old, new)
        finding = exactly_one(report, "type.narrowed")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.old_path, "/additionalProperties/type")
        self.assertEqual(finding.new_path, "/properties/b/type")
        self.assertEqual(finding.old_value, "string")
        self.assertEqual(finding.new_value, "integer")

    def test_property_added_relaxing_additional_properties_schema_is_compatible(self):
        # Old allowed any integer for key "b"; new allows any number there.
        old = {"type": "object", "additionalProperties": {"type": "integer"}}
        new = {
            "type": "object",
            "properties": {"b": {"type": "number"}},
            "additionalProperties": {"type": "integer"},
        }
        report = compare(old, new)
        finding = exactly_one(report, "type.widened")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(finding.old_path, "/additionalProperties/type")
        self.assertEqual(finding.new_path, "/properties/b/type")
        self.assertEqual(report.exit_code, 0)

    def test_common_property_changes_recurse(self):
        old = {
            "type": "object",
            "properties": {
                "address": {"type": "object", "properties": {"zip": {"type": "string"}}}
            },
        }
        new = {
            "type": "object",
            "properties": {
                "address": {
                    "type": "object",
                    "properties": {"zip": {"type": "integer"}},
                    "required": ["zip"],
                }
            },
        }
        report = compare(old, new)
        self.assertEqual(
            rules(report), ["required.added", "type.narrowed", "type.widened"]
        )
        self.assertEqual(report.findings[0].path, "/properties/address/required")
        self.assertEqual(
            report.findings[1].path, "/properties/address/properties/zip/type"
        )
        self.assertEqual(report.verdict, "breaking")

    def test_property_removed_when_old_property_was_false_is_info(self):
        old = {"type": "object", "properties": {"a": True, "forbidden": False}}
        new = {"type": "object", "properties": {"a": True}}
        report = compare(old, new)
        finding = exactly_one(report, "properties.removed")
        self.assertEqual(finding.severity, "info")
        self.assertEqual(finding.old_value, False)
        self.assertEqual(report.exit_code, 0)

    def test_property_removed_falls_back_to_new_additional_properties_schema(self):
        # Old: b was any string. New: b removed, extra keys must be any string. No narrowing for b.
        old = {
            "type": "object",
            "properties": {"a": {"type": "string"}, "b": {"type": "string"}},
        }
        new = {
            "type": "object",
            "properties": {"a": {"type": "string"}},
            "additionalProperties": {"type": "string"},
        }
        report = compare(old, new)
        # old AP was unrestricted, so tightening extras to strings is breaking;
        # the b->additionalProperties comparison itself is equal and silent.
        finding = exactly_one(report, "type.narrowed")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.new_path, "/additionalProperties/type")
        self.assertIsNone(finding.old_path)

    def test_property_removed_new_additional_properties_schema_narrower_than_old_property(
        self,
    ):
        old = {
            "type": "object",
            "properties": {"a": {"type": "string"}, "b": {"type": "number"}},
            "additionalProperties": {"type": "number"},
        }
        new = {
            "type": "object",
            "properties": {"a": {"type": "string"}},
            "additionalProperties": {"type": "integer"},
        }
        report = compare(old, new)
        type_findings = by_rule(report, "type.narrowed")
        # one narrowing for the removed property falling back to the new
        # additionalProperties schema, one for the additionalProperties change
        mapping = [f for f in type_findings if f.old_path == "/properties/b/type"]
        self.assertEqual(len(mapping), 1)
        self.assertEqual(mapping[0].new_path, "/additionalProperties/type")
        self.assertEqual(mapping[0].severity, "breaking")

    def test_additional_properties_true_to_false_is_breaking(self):
        report = compare(
            {"type": "object"}, {"type": "object", "additionalProperties": False}
        )
        finding = exactly_one(report, "additionalProperties.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.path, "/additionalProperties")
        self.assertIsNone(finding.old_path)
        self.assertIsNone(finding.old_value)
        self.assertEqual(finding.new_value, False)
        self.assertIn("默认 true", finding.reason)

    def test_additional_properties_explicit_true_to_false_is_breaking(self):
        report = compare(
            {"type": "object", "additionalProperties": True},
            {"type": "object", "additionalProperties": False},
        )
        finding = exactly_one(report, "additionalProperties.tightened")
        self.assertEqual(finding.old_path, "/additionalProperties")
        self.assertEqual(finding.old_value, True)

    def test_additional_properties_false_to_true_is_compatible(self):
        report = compare(
            {"type": "object", "additionalProperties": False},
            {"type": "object", "additionalProperties": True},
        )
        finding = exactly_one(report, "additionalProperties.relaxed")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(finding.old_value, False)
        self.assertEqual(finding.new_value, True)

    def test_additional_properties_false_to_undeclared_is_compatible(self):
        report = compare(
            {"type": "object", "additionalProperties": False}, {"type": "object"}
        )
        finding = exactly_one(report, "additionalProperties.relaxed")
        self.assertEqual(finding.severity, "compatible")
        self.assertIsNone(finding.new_path)

    def test_additional_properties_true_to_schema_recurses(self):
        report = compare(
            {"type": "object"},
            {"type": "object", "additionalProperties": {"type": "string"}},
        )
        finding = exactly_one(report, "type.narrowed")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.path, "/additionalProperties/type")
        self.assertIsNone(finding.old_path)

    def test_additional_properties_schema_to_false_is_breaking(self):
        report = compare(
            {"type": "object", "additionalProperties": {"type": "string"}},
            {"type": "object", "additionalProperties": False},
        )
        finding = exactly_one(report, "additionalProperties.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.old_value, {"type": "string"})
        self.assertEqual(finding.new_value, False)

    def test_additional_properties_false_to_schema_is_compatible(self):
        report = compare(
            {"type": "object", "additionalProperties": False},
            {"type": "object", "additionalProperties": {"type": "string"}},
        )
        finding = exactly_one(report, "additionalProperties.relaxed")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(finding.old_value, False)

    def test_additional_properties_schema_relaxation_recurses(self):
        report = compare(
            {"type": "object", "additionalProperties": {"type": "integer"}},
            {"type": "object", "additionalProperties": {"type": "number"}},
        )
        finding = exactly_one(report, "type.widened")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(finding.path, "/additionalProperties/type")
        self.assertEqual(report.exit_code, 0)

    def test_additional_properties_schema_tightened_recurses(self):
        report = compare(
            {"type": "object", "additionalProperties": {"type": "number"}},
            {"type": "object", "additionalProperties": {"type": "integer"}},
        )
        finding = exactly_one(report, "type.narrowed")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.path, "/additionalProperties/type")

    def test_pattern_properties_presence_marks_property_removal_unverified(self):
        old = {
            "type": "object",
            "properties": {"a": {"type": "string"}},
            "patternProperties": {"^a$": {"type": "string"}},
            "additionalProperties": False,
        }
        new = {
            "type": "object",
            "patternProperties": {"^a$": {"type": "string"}},
            "additionalProperties": False,
        }
        report = compare(old, new)
        finding = exactly_one(report, "properties.removed.unverified")
        self.assertEqual(finding.severity, "unverified")
        self.assertEqual(report.verdict, "unverified")
        self.assertEqual(report.exit_code, 0)

    def test_required_removed_and_property_removed_open_object_is_compatible(self):
        old = {
            "type": "object",
            "properties": {"a": {"type": "string"}, "b": {"type": "string"}},
            "required": ["a", "b"],
        }
        new = {"type": "object", "properties": {"a": {"type": "string"}}}
        report = compare(old, new)
        self.assertEqual(severity_of(report, "required.removed"), "compatible")
        self.assertEqual(severity_of(report, "properties.removed"), "info")
        self.assertEqual(report.verdict, "compatible")
        self.assertEqual(report.exit_code, 0)


class TestEnumAndConst(unittest.TestCase):
    def test_enum_widened_is_compatible(self):
        report = compare({"enum": ["a", "b"]}, {"enum": ["a", "b", "c"]})
        finding = exactly_one(report, "enum.widened")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(finding.path, "/enum")
        self.assertEqual(finding.old_path, "/enum")
        self.assertEqual(finding.new_path, "/enum")
        self.assertEqual(finding.old_value, ["a", "b"])
        self.assertEqual(finding.new_value, ["a", "b", "c"])
        self.assertEqual(report.exit_code, 0)

    def test_enum_narrowed_is_breaking(self):
        report = compare({"enum": ["a", "b", "c"]}, {"enum": ["a", "b"]})
        finding = exactly_one(report, "enum.narrowed")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.old_value, ["a", "b", "c"])
        self.assertEqual(finding.new_value, ["a", "b"])
        self.assertIn("c", finding.reason)
        self.assertEqual(report.verdict, "breaking")

    def test_enum_removed_is_compatible(self):
        report = compare({"type": "string", "enum": ["a", "b"]}, {"type": "string"})
        finding = exactly_one(report, "enum.widened")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(finding.old_value, ["a", "b"])
        self.assertIsNone(finding.new_value)
        self.assertIn("未再使用 enum/const", finding.reason)
        self.assertEqual(report.exit_code, 0)

    def test_enum_added_when_old_unconstrained_is_breaking(self):
        report = compare({"type": "string"}, {"type": "string", "enum": ["a", "b"]})
        finding = exactly_one(report, "enum.added")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.path, "/enum")
        self.assertIsNone(finding.old_path)
        self.assertIsNone(finding.old_value)
        self.assertEqual(finding.new_value, ["a", "b"])
        self.assertIn("旧版未限制取值范围", finding.reason)

    def test_enum_replaced_with_disjoint_values_is_breaking(self):
        report = compare({"enum": ["a", "b"]}, {"enum": ["x", "y"]})
        finding = exactly_one(report, "enum.narrowed")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(report.verdict, "breaking")

    def test_const_changed_is_breaking(self):
        report = compare({"const": "v1"}, {"const": "v2"})
        finding = exactly_one(report, "enum.narrowed")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.path, "/const")
        self.assertEqual(finding.old_value, "v1")
        self.assertEqual(finding.new_value, "v2")
        self.assertIn("v1", finding.reason)

    def test_const_to_wider_enum_is_compatible(self):
        report = compare({"const": "v1"}, {"enum": ["v1", "v2"]})
        finding = exactly_one(report, "enum.widened")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(finding.old_value, "v1")
        self.assertEqual(finding.new_value, ["v1", "v2"])

    def test_const_to_same_single_enum_is_compatible_equivalent(self):
        report = compare({"const": "v1"}, {"enum": ["v1"]})
        finding = exactly_one(report, "enum.equivalent")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(report.exit_code, 0)

    def test_enum_single_to_same_const_is_compatible_equivalent(self):
        report = compare({"enum": ["v1"]}, {"const": "v1"})
        finding = exactly_one(report, "enum.equivalent")
        self.assertEqual(finding.severity, "compatible")

    def test_enum_values_filtered_by_old_type_do_not_cause_false_positive(self):
        # Old type:string means only "a" is actually valid; 1 never was.
        report = compare({"enum": ["a", 1], "type": "string"}, {"enum": ["a"]})
        finding = exactly_one(report, "enum.equivalent")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(report.exit_code, 0)

    def test_enum_values_filtered_by_old_type_still_breaking_when_valid_value_removed(
        self,
    ):
        report = compare({"enum": ["a", 1], "type": "string"}, {"enum": [1]})
        finding = exactly_one(report, "enum.narrowed")
        self.assertEqual(finding.severity, "breaking")
        self.assertIn('"a"', finding.reason)

    def test_enum_rejected_by_new_non_enum_constraint_is_breaking(self):
        report = compare({"enum": ["a", "b"]}, {"type": "string", "minLength": 2})
        finding = exactly_one(report, "enum.value.rejected")
        self.assertEqual(finding.severity, "breaking")
        self.assertIn('"a"', finding.reason)
        self.assertIn('"b"', finding.reason)
        self.assertEqual(report.verdict, "breaking")

    def test_enum_kept_but_partially_rejected_by_other_new_constraint(self):
        report = compare(
            {"enum": ["a", "bb", "ccc"]}, {"enum": ["a", "bb", "ccc"], "maxLength": 2}
        )
        finding = exactly_one(report, "enum.value.rejected")
        self.assertEqual(finding.severity, "breaking")
        self.assertIn('"ccc"', finding.reason)

    def test_enum_kept_and_new_constraint_passes_all_is_compatible(self):
        report = compare({"enum": ["a", "bb"]}, {"enum": ["a", "bb"], "minLength": 1})
        finding = exactly_one(report, "enum.values_preserved")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(report.exit_code, 0)

    def test_enum_bool_and_int_are_distinct_values(self):
        report = compare({"enum": [1]}, {"enum": [True]})
        finding = exactly_one(report, "enum.narrowed")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.old_value, [1])
        self.assertEqual(finding.new_value, [True])
        self.assertIn("被拒绝的旧版合法值：[1]", finding.reason)

    def test_enum_numeric_equality_between_int_and_float(self):
        report = compare({"enum": [1]}, {"enum": [1.0]})
        # 1 and 1.0 are the same JSON number, so the schemas are identical.
        self.assertEqual(report.findings, [])
        self.assertEqual(report.verdict, "identical")

    def test_enum_objects_compare_structurally(self):
        old = {"enum": [{"a": 1, "b": 2}]}
        new = {"enum": [{"b": 2, "a": 1}, {"c": 3}]}
        report = compare(old, new)
        finding = exactly_one(report, "enum.widened")
        self.assertEqual(finding.severity, "compatible")

    def test_boolean_type_to_enum_subset_is_breaking(self):
        report = compare({"type": "boolean"}, {"enum": [True]})
        finding = exactly_one(report, "enum.narrowed")
        self.assertEqual(finding.severity, "breaking")
        self.assertIn("false", finding.reason)
        self.assertEqual(finding.new_path, "/enum")

    def test_boolean_type_to_full_enum_is_equivalent(self):
        report = compare(
            {"type": "boolean"}, {"type": "boolean", "enum": [True, False]}
        )
        finding = exactly_one(report, "enum.equivalent")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(report.exit_code, 0)

    def test_null_type_to_const_null_is_equivalent(self):
        report = compare({"type": "null"}, {"const": None})
        finding = exactly_one(report, "enum.equivalent")
        self.assertEqual(finding.severity, "compatible")

    def test_enum_with_new_unknown_keyword_is_unverified(self):
        report = compare({"enum": ["a", "b"]}, {"enum": ["a", "b"], "x-vendor-rule": 7})
        finding = exactly_one(report, "enum.value.unverified")
        self.assertEqual(finding.severity, "unverified")
        self.assertNotIn("compatible", severities_of(report))
        self.assertEqual(report.verdict, "unverified")
        self.assertIsNone(report.backward_compatible)
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(
            compare(
                {"enum": ["a"]},
                {"enum": ["a"], "x-vendor-rule": 7},
                fail_on="breaking+unverified",
            ).exit_code,
            1,
        )

    def test_enum_with_new_combinator_is_decided_exactly(self):
        # 1 matches only the first branch; 2 matches just the second -> all pass.
        report = compare(
            {"enum": [1, 2]},
            {"enum": [1, 2], "anyOf": [{"maximum": 1}, {"minimum": 2}]},
        )
        finding = exactly_one(report, "enum.values_preserved")
        self.assertEqual(finding.severity, "compatible")

    def test_enum_with_new_one_of_rejecting_value_is_breaking(self):
        report = compare(
            {"enum": [1, 2]},
            {"enum": [1, 2], "oneOf": [{"maximum": 1}, {"minimum": 1}]},
        )
        finding = exactly_one(report, "enum.value.rejected")
        self.assertEqual(finding.severity, "breaking")
        self.assertIn("1", finding.reason)

    def test_old_enum_with_all_of_uses_exact_validation(self):
        old = {"allOf": [{"type": "string"}], "enum": ["a", "bb"]}
        new = {"enum": ["a"]}
        report = compare(old, new)
        finding = exactly_one(report, "enum.narrowed")
        self.assertEqual(finding.severity, "breaking")
        self.assertIn('"bb"', finding.reason)

    def test_enum_with_no_old_valid_values_is_vacuous(self):
        report = compare({"enum": ["a"], "type": "integer"}, {"type": "string"})
        finding = exactly_one(report, "schema.vacuous_old")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(report.exit_code, 0)


class TestNumericRules(unittest.TestCase):
    def test_minimum_raised_is_breaking(self):
        report = compare(
            {"type": "integer", "minimum": 0}, {"type": "integer", "minimum": 18}
        )
        finding = exactly_one(report, "numeric.lower_bound.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.path, "/minimum")
        self.assertEqual(finding.old_value, 0)
        self.assertEqual(finding.new_value, 18)
        self.assertIn("18", finding.reason)

    def test_minimum_lowered_is_compatible(self):
        report = compare(
            {"type": "integer", "minimum": 18}, {"type": "integer", "minimum": 0}
        )
        finding = exactly_one(report, "numeric.lower_bound.relaxed")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(report.exit_code, 0)

    def test_minimum_added_is_breaking(self):
        report = compare({"type": "number"}, {"type": "number", "minimum": -5})
        finding = exactly_one(report, "numeric.lower_bound.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertIsNone(finding.old_path)
        self.assertEqual(finding.new_path, "/minimum")
        self.assertIsNone(finding.old_value)
        self.assertEqual(finding.new_value, -5)
        self.assertIn("-6", finding.reason)

    def test_minimum_removed_is_compatible(self):
        report = compare({"type": "number", "minimum": 5}, {"type": "number"})
        finding = exactly_one(report, "numeric.lower_bound.relaxed")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(finding.old_value, 5)
        self.assertIsNone(finding.new_path)

    def test_maximum_lowered_is_breaking(self):
        report = compare(
            {"type": "integer", "maximum": 100}, {"type": "integer", "maximum": 10}
        )
        finding = exactly_one(report, "numeric.upper_bound.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.path, "/maximum")
        self.assertEqual(finding.new_value, 10)

    def test_maximum_raised_is_compatible(self):
        report = compare(
            {"type": "integer", "maximum": 10}, {"type": "integer", "maximum": 100}
        )
        finding = exactly_one(report, "numeric.upper_bound.relaxed")
        self.assertEqual(finding.severity, "compatible")

    def test_maximum_added_is_breaking(self):
        report = compare({"type": "number"}, {"type": "number", "maximum": 3})
        finding = exactly_one(report, "numeric.upper_bound.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertIsNone(finding.old_path)
        self.assertEqual(finding.new_path, "/maximum")

    def test_exclusive_bound_same_value_is_stricter(self):
        report = compare(
            {"type": "number", "minimum": 0},
            {"type": "number", "exclusiveMinimum": 0},
        )
        finding = exactly_one(report, "numeric.lower_bound.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.path, "/exclusiveMinimum")
        self.assertIsNone(finding.old_path)
        self.assertEqual(finding.new_value, 0)
        self.assertIn("如 0", finding.reason)

    def test_inclusive_upper_bound_same_value_is_relaxation(self):
        report = compare(
            {"type": "number", "exclusiveMaximum": 5},
            {"type": "number", "maximum": 5},
        )
        finding = exactly_one(report, "numeric.upper_bound.relaxed")
        self.assertEqual(finding.severity, "compatible")

    def test_exclusive_minimum_value_lowered_is_relaxation(self):
        report = compare(
            {"type": "number", "exclusiveMinimum": 5},
            {"type": "number", "exclusiveMinimum": 1},
        )
        finding = exactly_one(report, "numeric.lower_bound.relaxed")
        self.assertEqual(finding.severity, "compatible")

    def test_effective_bound_uses_stricter_keyword(self):
        # Old effective lower bound is exclusiveMinimum=6 (stricter than minimum=0).
        old = {"type": "number", "minimum": 0, "exclusiveMinimum": 6}
        new = {"type": "number", "minimum": 3, "exclusiveMinimum": 6}
        report = compare(old, new)
        # the ineffective minimum moves 0 -> 3; the strictest bound is unchanged
        finding = exactly_one(report, "numeric.lower_bound.equivalent")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(finding.path, "/minimum")

    def test_integer_domain_minimum_one_equals_exclusive_zero(self):
        report = compare(
            {"type": "integer", "minimum": 1},
            {"type": "integer", "exclusiveMinimum": 0},
        )
        finding = exactly_one(report, "numeric.lower_bound.equivalent")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(finding.path, "/exclusiveMinimum")

    def test_integer_domain_bound_between_integers_is_equivalent(self):
        report = compare(
            {"type": "integer", "exclusiveMinimum": 5},
            {"type": "integer", "exclusiveMinimum": 5.5},
        )
        finding = exactly_one(report, "numeric.lower_bound.equivalent")
        self.assertEqual(finding.severity, "compatible")

    def test_real_domain_bound_between_values_is_breaking(self):
        report = compare(
            {"type": "number", "minimum": 5},
            {"type": "number", "minimum": 5.5},
        )
        finding = exactly_one(report, "numeric.lower_bound.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertIn("如 5", finding.reason)

    def test_integer_domain_exclusive_bound_shift_is_breaking(self):
        report = compare(
            {"type": "integer", "exclusiveMinimum": 5},
            {"type": "integer", "exclusiveMinimum": 6},
        )
        finding = exactly_one(report, "numeric.lower_bound.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertIn("6", finding.reason)

    def test_multiple_of_added_is_breaking(self):
        report = compare({"type": "number"}, {"type": "number", "multipleOf": 5})
        finding = exactly_one(report, "numeric.multipleOf.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.path, "/multipleOf")
        self.assertEqual(finding.new_value, 5)

    def test_multiple_of_removed_is_compatible(self):
        report = compare({"type": "number", "multipleOf": 5}, {"type": "number"})
        finding = exactly_one(report, "numeric.multipleOf.relaxed")
        self.assertEqual(finding.severity, "compatible")

    def test_multiple_of_relaxed_to_divisor_is_compatible(self):
        report = compare(
            {"type": "number", "multipleOf": 4},
            {"type": "number", "multipleOf": 2},
        )
        finding = exactly_one(report, "numeric.multipleOf.relaxed")
        self.assertEqual(finding.severity, "compatible")
        self.assertIn("4 是 2 的 2 倍", finding.reason)

    def test_multiple_of_tightened_to_multiple_is_breaking(self):
        report = compare(
            {"type": "number", "multipleOf": 2},
            {"type": "number", "multipleOf": 4},
        )
        finding = exactly_one(report, "numeric.multipleOf.tightened")
        self.assertEqual(finding.severity, "breaking")

    def test_multiple_of_incomparable_is_breaking(self):
        report = compare(
            {"type": "number", "multipleOf": 2},
            {"type": "number", "multipleOf": 3},
        )
        finding = exactly_one(report, "numeric.multipleOf.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertIn("2", finding.reason)

    def test_integer_type_multiple_of_fraction_is_noop(self):
        report = compare({"type": "integer"}, {"type": "integer", "multipleOf": 0.5})
        finding = exactly_one(report, "numeric.multipleOf.equivalent")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(report.exit_code, 0)

    def test_integer_type_multiple_of_three_tenths_is_tightening(self):
        report = compare({"type": "integer"}, {"type": "integer", "multipleOf": 0.3})
        finding = exactly_one(report, "numeric.multipleOf.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertIn("3 的倍数", finding.reason)

    def test_integer_type_multiple_of_two_to_four_is_tightening(self):
        report = compare(
            {"type": "integer", "multipleOf": 2},
            {"type": "integer", "multipleOf": 4},
        )
        finding = exactly_one(report, "numeric.multipleOf.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertIn("旧版合法整数 2", finding.reason)

    def test_integer_type_multiple_of_four_to_two_is_relaxation(self):
        report = compare(
            {"type": "integer", "multipleOf": 4},
            {"type": "integer", "multipleOf": 2},
        )
        finding = exactly_one(report, "numeric.multipleOf.relaxed")
        self.assertEqual(finding.severity, "compatible")

    def test_integer_type_multiple_of_half_to_one_is_equivalent(self):
        report = compare(
            {"type": "integer", "multipleOf": 0.5},
            {"type": "integer", "multipleOf": 1},
        )
        finding = exactly_one(report, "numeric.multipleOf.equivalent")
        self.assertEqual(finding.severity, "compatible")

    def test_integer_bounds_respect_same_multiple_of_grid(self):
        # multiples of 10 >= 1 and >= 2 are the same set {10, 20, ...}
        old = {"type": "integer", "multipleOf": 10, "minimum": 1}
        new = {"type": "integer", "multipleOf": 10, "minimum": 2}
        report = compare(old, new)
        finding = exactly_one(report, "numeric.lower_bound.equivalent")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(report.exit_code, 0)

    def test_integer_bounds_crossing_grid_step_is_breaking_with_witness(self):
        old = {"type": "integer", "multipleOf": 10, "minimum": 1}
        new = {"type": "integer", "multipleOf": 10, "minimum": 11}
        report = compare(old, new)
        finding = exactly_one(report, "numeric.lower_bound.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertIn("旧版合法整数 10", finding.reason)

    def test_real_multiple_of_grid_tightening(self):
        old = {"type": "number", "multipleOf": 0.1, "minimum": 0}
        new = {"type": "number", "multipleOf": 0.1, "minimum": 0.3}
        report = compare(old, new)
        finding = exactly_one(report, "numeric.lower_bound.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertIn("旧版合法数值 0", finding.reason)

    def test_real_multiple_of_grid_equivalent(self):
        old = {"type": "number", "multipleOf": 0.1, "minimum": 0.30000000000000004}
        new = {"type": "number", "multipleOf": 0.1, "minimum": 0.35}
        report = compare(old, new)
        finding = exactly_one(report, "numeric.lower_bound.equivalent")
        self.assertEqual(finding.severity, "compatible")

    def test_numeric_rules_irrelevant_for_string_only_schema(self):
        report = compare(
            {"type": "string", "minimum": 0},
            {"type": "string", "minimum": 5},
        )
        self.assertEqual(report.findings, [])
        self.assertEqual(report.verdict, "identical")

    def test_numeric_family_skipped_when_new_type_excludes_numbers(self):
        report = compare(
            {"type": "number", "minimum": 0},
            {"type": "string", "minimum": 5},
        )
        self.assertIn("type.narrowed", rules(report))
        self.assertFalse(any(rule.startswith("numeric.") for rule in rules(report)))


class TestStringRules(unittest.TestCase):
    def test_min_length_raised_is_breaking(self):
        report = compare(
            {"type": "string", "minLength": 1}, {"type": "string", "minLength": 3}
        )
        finding = exactly_one(report, "string.minLength.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.path, "/minLength")
        self.assertEqual(finding.old_value, 1)
        self.assertEqual(finding.new_value, 3)

    def test_min_length_added_is_breaking(self):
        report = compare({"type": "string"}, {"type": "string", "minLength": 2})
        finding = exactly_one(report, "string.minLength.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertIsNone(finding.old_path)
        self.assertEqual(finding.new_value, 2)

    def test_min_length_lowered_is_compatible(self):
        report = compare(
            {"type": "string", "minLength": 3}, {"type": "string", "minLength": 1}
        )
        finding = exactly_one(report, "string.minLength.relaxed")
        self.assertEqual(finding.severity, "compatible")

    def test_min_length_zero_is_noop(self):
        report = compare({"type": "string"}, {"type": "string", "minLength": 0})
        self.assertEqual(report.findings, [])
        self.assertEqual(report.verdict, "identical")

    def test_max_length_lowered_is_breaking(self):
        report = compare(
            {"type": "string", "maxLength": 10}, {"type": "string", "maxLength": 5}
        )
        finding = exactly_one(report, "string.maxLength.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.new_value, 5)

    def test_max_length_added_is_breaking(self):
        report = compare({"type": "string"}, {"type": "string", "maxLength": 5})
        finding = exactly_one(report, "string.maxLength.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertIsNone(finding.old_path)
        self.assertEqual(finding.new_value, 5)

    def test_max_length_removed_is_compatible(self):
        report = compare({"type": "string", "maxLength": 5}, {"type": "string"})
        finding = exactly_one(report, "string.maxLength.relaxed")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(finding.old_value, 5)
        self.assertIsNone(finding.new_path)

    def test_max_length_raised_is_compatible(self):
        report = compare(
            {"type": "string", "maxLength": 5}, {"type": "string", "maxLength": 50}
        )
        finding = exactly_one(report, "string.maxLength.relaxed")
        self.assertEqual(finding.severity, "compatible")

    def test_pattern_changed_is_unverified(self):
        report = compare(
            {"type": "string", "pattern": "^[a-z]+$"},
            {"type": "string", "pattern": "^[a-z0-9]+$"},
        )
        finding = exactly_one(report, "string.pattern.changed")
        self.assertEqual(finding.severity, "unverified")
        self.assertEqual(finding.path, "/pattern")
        self.assertEqual(report.verdict, "unverified")
        self.assertIsNone(report.backward_compatible)
        self.assertEqual(report.exit_code, 0)

    def test_pattern_added_is_unverified(self):
        report = compare({"type": "string"}, {"type": "string", "pattern": "^[a-z]+$"})
        finding = exactly_one(report, "string.pattern.added")
        self.assertEqual(finding.severity, "unverified")
        self.assertIsNone(finding.old_path)
        self.assertEqual(finding.new_path, "/pattern")
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(
            compare(
                {"type": "string"},
                {"type": "string", "pattern": "^[a-z]+$"},
                fail_on="breaking+unverified",
            ).exit_code,
            1,
        )

    def test_pattern_removed_is_compatible(self):
        report = compare({"type": "string", "pattern": "^[a-z]+$"}, {"type": "string"})
        finding = exactly_one(report, "string.pattern.removed")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(finding.old_value, "^[a-z]+$")
        self.assertEqual(report.exit_code, 0)

    def test_pattern_identical_produces_no_finding(self):
        schema = {"type": "string", "pattern": "^[a-z]+$"}
        report = compare(
            schema, {"type": "string", "pattern": "^[a-z]+$", "minLength": 2}
        )
        self.assertEqual(rules(report), ["string.minLength.tightened"])

    def test_universal_pattern_added_is_compatible_not_unverified(self):
        for pattern in (".*", "", "[\\s\\S]*"):
            with self.subTest(pattern=pattern):
                report = compare(
                    {"type": "string"}, {"type": "string", "pattern": pattern}
                )
                finding = exactly_one(report, "string.pattern.universal")
                self.assertEqual(finding.severity, "compatible")

    def test_pattern_replaced_by_universal_pattern_is_compatible(self):
        report = compare(
            {"type": "string", "pattern": "^[a-z]+$"},
            {"type": "string", "pattern": ".*"},
        )
        finding = exactly_one(report, "string.pattern.universal")
        self.assertEqual(finding.severity, "compatible")

    def test_string_rules_irrelevant_for_integer_only_schema(self):
        report = compare(
            {"type": "integer", "minLength": 1, "pattern": "^a"},
            {"type": "integer", "minLength": 5, "pattern": "^b"},
        )
        self.assertEqual(report.findings, [])
        self.assertEqual(report.verdict, "identical")

    def test_format_changed_is_unverified(self):
        report = compare(
            {"type": "string", "format": "email"},
            {"type": "string", "format": "date-time"},
        )
        finding = exactly_one(report, "format.changed")
        self.assertEqual(finding.severity, "unverified")
        self.assertEqual(finding.path, "/format")
        self.assertEqual(finding.old_value, "email")
        self.assertEqual(finding.new_value, "date-time")
        self.assertEqual(report.verdict, "unverified")

    def test_format_added_is_unverified(self):
        report = compare({"type": "string"}, {"type": "string", "format": "email"})
        finding = exactly_one(report, "format.changed")
        self.assertEqual(finding.severity, "unverified")
        self.assertIsNone(finding.old_path)

    def test_format_unchanged_is_not_reported(self):
        report = compare(
            {"type": "string", "format": "email"},
            {"type": "string", "format": "email", "minLength": 5},
        )
        self.assertEqual(rules(report), ["string.minLength.tightened"])


class TestArrayRules(unittest.TestCase):
    def test_min_items_raised_is_breaking(self):
        report = compare(
            {"type": "array", "minItems": 0}, {"type": "array", "minItems": 1}
        )
        finding = exactly_one(report, "array.minItems.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.path, "/minItems")
        self.assertEqual(finding.new_value, 1)

    def test_min_items_lowered_is_compatible(self):
        report = compare(
            {"type": "array", "minItems": 2}, {"type": "array", "minItems": 1}
        )
        finding = exactly_one(report, "array.minItems.relaxed")
        self.assertEqual(finding.severity, "compatible")

    def test_max_items_lowered_is_breaking(self):
        report = compare(
            {"type": "array", "maxItems": 10}, {"type": "array", "maxItems": 4}
        )
        finding = exactly_one(report, "array.maxItems.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.old_value, 10)
        self.assertEqual(finding.new_value, 4)

    def test_max_items_added_is_breaking(self):
        report = compare({"type": "array"}, {"type": "array", "maxItems": 4})
        finding = exactly_one(report, "array.maxItems.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertIsNone(finding.old_path)
        self.assertEqual(finding.new_value, 4)

    def test_max_items_removed_is_compatible(self):
        report = compare({"type": "array", "maxItems": 4}, {"type": "array"})
        finding = exactly_one(report, "array.maxItems.relaxed")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(finding.old_value, 4)
        self.assertIsNone(finding.new_path)

    def test_unique_items_added_is_breaking(self):
        report = compare({"type": "array"}, {"type": "array", "uniqueItems": True})
        finding = exactly_one(report, "array.uniqueItems.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertIn("[0, 0]", finding.reason)

    def test_unique_items_added_with_max_items_one_is_equivalent(self):
        report = compare(
            {"type": "array", "maxItems": 1},
            {"type": "array", "maxItems": 1, "uniqueItems": True},
        )
        finding = exactly_one(report, "array.uniqueItems.equivalent")
        self.assertEqual(finding.severity, "compatible")

    def test_unique_items_removed_is_compatible(self):
        report = compare(
            {"type": "array", "uniqueItems": True},
            {"type": "array", "uniqueItems": False},
        )
        finding = exactly_one(report, "array.uniqueItems.relaxed")
        self.assertEqual(finding.severity, "compatible")

    def test_items_recursion_reports_nested_path(self):
        report = compare(
            {"type": "array", "items": {"type": "string", "minLength": 1}},
            {"type": "array", "items": {"type": "string", "minLength": 3}},
        )
        finding = exactly_one(report, "string.minLength.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.path, "/items/minLength")

    def test_items_removed_is_compatible(self):
        report = compare(
            {"type": "array", "items": {"type": "string"}},
            {"type": "array"},
        )
        finding = exactly_one(report, "array.items.removed")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(finding.old_path, "/items")
        self.assertIsNone(finding.new_path)

    def test_items_added_is_breaking(self):
        report = compare(
            {"type": "array"}, {"type": "array", "items": {"type": "string"}}
        )
        finding = exactly_one(report, "type.narrowed")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.path, "/items/type")
        self.assertIsNone(finding.old_path)

    def test_items_added_as_true_is_no_constraint(self):
        report = compare({"type": "array"}, {"type": "array", "items": True})
        finding = exactly_one(report, "array.items.removed")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(report.exit_code, 0)

    def test_items_added_as_empty_schema_is_no_constraint(self):
        report = compare({"type": "array"}, {"type": "array", "items": {}})
        finding = exactly_one(report, "array.items.removed")
        self.assertEqual(finding.severity, "compatible")

    def test_tuple_items_changed_is_unverified(self):
        report = compare(
            {"type": "array", "items": [{"type": "string"}]},
            {"type": "array", "items": [{"type": "integer"}]},
        )
        finding = exactly_one(report, "array.items.tuple")
        self.assertEqual(finding.severity, "unverified")
        self.assertEqual(report.verdict, "unverified")

    def test_tuple_items_removed_is_compatible(self):
        report = compare(
            {"type": "array", "items": [{"type": "string"}], "additionalItems": False},
            {"type": "array"},
        )
        finding = exactly_one(report, "array.items.removed")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(report.exit_code, 0)

    def test_array_rules_irrelevant_for_object_only_schema(self):
        report = compare(
            {"type": "object", "minItems": 1},
            {"type": "object", "minItems": 5},
        )
        self.assertEqual(report.findings, [])
        self.assertEqual(report.verdict, "identical")


class TestObjectCountRules(unittest.TestCase):
    def test_min_properties_raised_is_breaking(self):
        report = compare(
            {"type": "object", "minProperties": 1},
            {"type": "object", "minProperties": 3},
        )
        finding = exactly_one(report, "object.minProperties.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.path, "/minProperties")
        self.assertEqual(finding.new_value, 3)

    def test_min_properties_effective_bound_with_required_avoids_false_positive(self):
        old = {"type": "object", "required": ["a", "b"], "minProperties": 1}
        new = {"type": "object", "required": ["a", "b"], "minProperties": 2}
        report = compare(old, new)
        finding = exactly_one(report, "object.minProperties.equivalent")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(report.exit_code, 0)

    def test_min_properties_effective_bound_still_breaking_when_exceeding_required(
        self,
    ):
        old = {"type": "object", "required": ["a", "b"], "minProperties": 1}
        new = {"type": "object", "required": ["a", "b"], "minProperties": 3}
        report = compare(old, new)
        finding = exactly_one(report, "object.minProperties.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertIn("有效下界 2 → 3", finding.reason)

    def test_min_properties_lowered_is_compatible(self):
        report = compare(
            {"type": "object", "minProperties": 3},
            {"type": "object", "minProperties": 1},
        )
        finding = exactly_one(report, "object.minProperties.relaxed")
        self.assertEqual(finding.severity, "compatible")

    def test_max_properties_lowered_is_breaking(self):
        report = compare(
            {"type": "object", "maxProperties": 10},
            {"type": "object", "maxProperties": 3},
        )
        finding = exactly_one(report, "object.maxProperties.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.new_value, 3)

    def test_max_properties_added_is_breaking(self):
        report = compare({"type": "object"}, {"type": "object", "maxProperties": 3})
        finding = exactly_one(report, "object.maxProperties.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertIsNone(finding.old_path)

    def test_max_properties_removed_is_compatible(self):
        report = compare({"type": "object", "maxProperties": 3}, {"type": "object"})
        finding = exactly_one(report, "object.maxProperties.relaxed")
        self.assertEqual(finding.severity, "compatible")


class TestNestedAndPointers(unittest.TestCase):
    def test_nested_combination_order_and_paths(self):
        old = {
            "type": "object",
            "properties": {
                "user": {
                    "type": "object",
                    "properties": {"age": {"type": "integer", "minimum": 0}},
                    "required": ["age"],
                }
            },
        }
        new = {
            "type": "object",
            "properties": {
                "user": {
                    "type": "object",
                    "properties": {"age": {"type": "integer", "minimum": 18}},
                    "required": ["age", "name"],
                }
            },
        }
        report = compare(old, new)
        self.assertEqual(
            rules(report), ["required.added", "numeric.lower_bound.tightened"]
        )
        self.assertEqual(report.findings[0].path, "/properties/user/required")
        self.assertEqual(
            report.findings[1].path, "/properties/user/properties/age/minimum"
        )
        self.assertEqual(report.findings[0].old_path, "/properties/user/required")
        self.assertEqual(
            report.findings[1].new_path, "/properties/user/properties/age/minimum"
        )

    def test_pointer_tokens_are_escaped(self):
        name = "a/b~c"
        old = {"type": "object", "properties": {name: {"type": "string"}}}
        new = {"type": "object", "properties": {name: {"type": "integer"}}}
        report = compare(old, new)
        finding = exactly_one(report, "type.narrowed")
        self.assertEqual(finding.path, "/properties/a~1b~0c/type")
        self.assertEqual(finding.old_path, "/properties/a~1b~0c/type")

    def test_several_property_findings_are_sorted_by_property_name(self):
        old = {
            "type": "object",
            "properties": {
                "z": {"type": "integer"},
                "a": {"type": "integer"},
                "m": {"type": "integer"},
            },
        }
        new = {
            "type": "object",
            "properties": {
                "z": {"type": "string"},
                "a": {"type": "string"},
                "m": {"type": "string"},
            },
        }
        report = compare(old, new)
        paths = [f.path for f in report.findings if f.rule == "type.narrowed"]
        self.assertEqual(
            paths,
            ["/properties/a/type", "/properties/m/type", "/properties/z/type"],
        )


class TestMetadataAndStability(unittest.TestCase):
    def test_annotation_changes_are_info_and_do_not_fail(self):
        old = {
            "title": "A",
            "description": "old",
            "type": "string",
            "default": "x",
            "examples": ["x"],
        }
        new = {
            "title": "B",
            "description": "new",
            "type": "string",
            "default": "y",
            "examples": ["y"],
        }
        report = compare(old, new)
        self.assertEqual(len(report.findings), 4)
        for finding in report.findings:
            self.assertEqual(finding.severity, "info")
            self.assertEqual(finding.rule, "annotation.changed")
        self.assertEqual(report.verdict, "compatible")
        self.assertEqual(report.exit_code, 0)
        self.assertIs(report.backward_compatible, True)
        default_finding = [f for f in report.findings if f.path == "/default"][0]
        self.assertIn("注解", default_finding.reason)
        self.assertIn("不会填充缺失字段", default_finding.reason)

    def test_default_only_change_does_not_satisfy_required(self):
        old = {
            "type": "object",
            "properties": {"a": {"type": "string", "default": "x"}},
        }
        new = {
            "type": "object",
            "properties": {"a": {"type": "string", "default": "x"}},
            "required": ["a"],
        }
        report = compare(old, new)
        self.assertEqual(severity_of(report, "required.added"), "breaking")
        self.assertEqual(report.exit_code, 1)

    def test_id_and_schema_changes_are_info(self):
        old = {
            "$schema": "http://json-schema.org/draft-07/schema#",
            "$id": "https://e.invalid/a",
            "type": "string",
        }
        new = {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "$id": "https://e.invalid/b",
            "type": "string",
        }
        report = compare(old, new)
        self.assertEqual([f.path for f in report.findings], ["/$id", "/$schema"])
        self.assertTrue(all(f.severity == "info" for f in report.findings))
        self.assertEqual(report.exit_code, 0)

    def test_default_added_is_info(self):
        report = compare({"type": "string"}, {"type": "string", "default": "x"})
        finding = exactly_one(report, "annotation.changed")
        self.assertEqual(finding.severity, "info")
        self.assertEqual(finding.path, "/default")
        self.assertIsNone(finding.old_path)
        self.assertEqual(report.exit_code, 0)

    def test_removing_only_annotation_is_info(self):
        report = compare({"type": "string", "title": "A"}, {"type": "string"})
        finding = exactly_one(report, "annotation.changed")
        self.assertEqual(finding.severity, "info")
        self.assertEqual(finding.old_path, "/title")
        self.assertIsNone(finding.new_path)

    def test_findings_are_stable_when_input_key_order_is_shuffled(self):
        old_a = {
            "type": "object",
            "required": ["a"],
            "properties": {
                "a": {"type": "string", "minLength": 1},
                "b": {"type": "integer", "minimum": 0},
                "c": {"enum": ["x", "y"]},
            },
            "additionalProperties": False,
        }
        old_b = {
            "additionalProperties": False,
            "properties": {
                "c": {"enum": ["x", "y"]},
                "b": {"minimum": 0, "type": "integer"},
                "a": {"minLength": 1, "type": "string"},
            },
            "required": ["a"],
            "type": "object",
        }
        new_a = {
            "type": "object",
            "required": ["a", "b"],
            "properties": {
                "a": {"type": "string", "minLength": 3},
                "c": {"enum": ["x"]},
            },
            "additionalProperties": False,
        }
        new_b = {
            "additionalProperties": False,
            "properties": {
                "c": {"enum": ["x"]},
                "a": {"minLength": 3, "type": "string"},
            },
            "required": ["a", "b"],
            "type": "object",
        }
        first = compare(old_a, new_a).to_json()
        second = compare(old_b, new_b).to_json()
        self.assertEqual(first, second)
        report = compare(old_a, new_a)
        self.assertEqual(
            rules(report),
            [
                "required.added",
                "string.minLength.tightened",
                "properties.removed",
                "enum.narrowed",
            ],
        )

    def test_summary_counts_match_findings(self):
        report = compare(open_example("user-v1.json"), open_example("user-v2.json"))
        summary = report.summary
        self.assertEqual(summary["total"], len(report.findings))
        self.assertEqual(
            summary["total"],
            sum(summary[k] for k in ("breaking", "compatible", "info", "unverified")),
        )
        for finding in report.findings:
            self.assertIn(
                finding.severity, ("breaking", "compatible", "info", "unverified")
            )
            self.assertTrue(finding.path == "" or finding.path.startswith("/"))
            self.assertTrue(finding.reason)
            self.assertTrue(finding.rule)
            self.assertTrue(
                finding.old_path is None
                or finding.old_path == ""
                or finding.old_path.startswith("/")
            )
            self.assertTrue(
                finding.new_path is None
                or finding.new_path == ""
                or finding.new_path.startswith("/")
            )


def open_example(name: str):
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parent.parent / "examples" / name
    return json.loads(path.read_text(encoding="utf-8"))


def severities_of(report):
    return [finding.severity for finding in report.findings]


if __name__ == "__main__":
    unittest.main()
