"""Boundary tests: boolean schemas, finite value domains, $ref, unsupported keywords."""

from __future__ import annotations

import unittest

from schemadiff import SchemaError, compare, validate_instance

from .helpers import by_rule, exactly_one, rules, severity_of


class TestBooleanSchemas(unittest.TestCase):
    def test_old_false_is_vacuously_compatible(self):
        report = compare(False, {"type": "string"})
        finding = exactly_one(report, "schema.vacuous_old")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(finding.old_value, False)
        self.assertEqual(report.exit_code, 0)
        self.assertIs(report.backward_compatible, True)

    def test_new_false_rejects_everything(self):
        report = compare({"type": "string"}, False)
        finding = exactly_one(report, "schema.rejects_all")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.path, "")
        self.assertEqual(finding.new_value, False)
        self.assertEqual(report.exit_code, 1)

    def test_both_false_is_identical(self):
        report = compare(False, False)
        self.assertEqual(report.findings, [])
        self.assertEqual(report.verdict, "identical")

    def test_old_true_to_constrained_is_breaking(self):
        report = compare(True, {"type": "string"})
        finding = exactly_one(report, "type.narrowed")
        self.assertEqual(finding.severity, "breaking")
        self.assertIsNone(finding.old_path)
        self.assertEqual(finding.new_path, "/type")

    def test_constrained_to_new_true_is_compatible(self):
        report = compare({"type": "string", "minLength": 5}, True)
        finding = exactly_one(report, "schema.unconstrained_new")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(finding.new_value, True)
        self.assertEqual(report.exit_code, 0)

    def test_new_empty_object_accepts_everything_even_with_old_combinator(self):
        old = {"oneOf": [{"type": "string"}, {"type": "integer"}]}
        report = compare(old, {})
        finding = exactly_one(report, "schema.unconstrained_new")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(report.verdict, "compatible")

    def test_new_false_against_unmodeled_old_is_unverified(self):
        report = compare({"allOf": [{"type": "string"}]}, False)
        finding = exactly_one(report, "schema.new_false_unmodeled_old")
        self.assertEqual(finding.severity, "unverified")
        self.assertIsNone(report.backward_compatible)

    def test_nested_boolean_property_true_to_typed_is_breaking(self):
        old = {"type": "object", "properties": {"a": True}}
        new = {"type": "object", "properties": {"a": {"type": "string"}}}
        report = compare(old, new)
        finding = exactly_one(report, "type.narrowed")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.path, "/properties/a/type")
        self.assertIsNone(finding.old_path)

    def test_nested_boolean_property_false_to_true_is_compatible(self):
        old = {"type": "object", "properties": {"a": False}}
        new = {"type": "object", "properties": {"a": True}}
        report = compare(old, new)
        finding = exactly_one(report, "schema.unconstrained_new")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(finding.path, "/properties/a")
        self.assertEqual(report.exit_code, 0)

    def test_nested_boolean_property_typed_to_false_is_breaking(self):
        old = {"type": "object", "properties": {"a": {"type": "string"}}}
        new = {"type": "object", "properties": {"a": False}}
        report = compare(old, new)
        finding = exactly_one(report, "schema.rejects_all")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.path, "/properties/a")


class TestFiniteDomains(unittest.TestCase):
    def test_enum_object_values_are_checked_against_nested_new_required(self):
        old = {"enum": [{"a": 1}, {"a": 2, "b": 3}]}
        new = {
            "type": "object",
            "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
            "required": ["a", "b"],
        }
        report = compare(old, new)
        finding = exactly_one(report, "enum.value.rejected")
        self.assertEqual(finding.severity, "breaking")
        self.assertIn('{"a": 1}', finding.reason)
        self.assertEqual(report.exit_code, 1)

    def test_finite_enum_with_all_values_preserved_by_anyof(self):
        old = {"enum": ["a", "bb"]}
        new = {
            "enum": ["a", "bb"],
            "anyOf": [{"minLength": 1}, {"type": "integer"}],
        }
        report = compare(old, new)
        finding = exactly_one(report, "enum.values_preserved")
        self.assertEqual(finding.severity, "compatible")

    def test_finite_enum_rejected_by_not(self):
        old = {"enum": [1, 2]}
        new = {"enum": [1, 2], "not": {"const": 2}}
        report = compare(old, new)
        finding = exactly_one(report, "enum.value.rejected")
        self.assertEqual(finding.severity, "breaking")
        self.assertIn("2", finding.reason)

    def test_finite_enum_with_if_then_rejected(self):
        old = {"enum": [{"kind": "a", "v": 1}, {"kind": "b", "v": "x"}]}
        new = {
            "if": {"properties": {"kind": {"const": "a"}}, "required": ["kind"]},
            "then": {"properties": {"v": {"type": "string"}}},
        }
        report = compare(old, new)
        finding = exactly_one(report, "enum.value.rejected")
        self.assertEqual(finding.severity, "breaking")

    def test_finite_enum_with_if_then_preserved(self):
        old = {"enum": [{"kind": "a", "v": "y"}, {"kind": "b", "v": 2}]}
        new = {
            "if": {"properties": {"kind": {"const": "a"}}, "required": ["kind"]},
            "then": {"properties": {"v": {"type": "string"}}},
            "else": {"properties": {"v": {"type": "integer"}}},
        }
        report = compare(old, new)
        finding = exactly_one(report, "enum.widened")
        self.assertEqual(finding.severity, "compatible")

    def test_finite_enum_with_external_ref_in_new_is_unverified(self):
        report = compare(
            {"enum": ["a", "b"]},
            {
                "enum": ["a", "b"],
                "allOf": [{"$ref": "https://example.invalid/base.json"}],
            },
        )
        finding = exactly_one(report, "enum.value.unverified")
        self.assertEqual(finding.severity, "unverified")
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(
            compare(
                {"enum": ["a"]},
                {
                    "enum": ["a"],
                    "allOf": [{"$ref": "https://example.invalid/base.json"}],
                },
                fail_on="breaking+unverified",
            ).exit_code,
            1,
        )

    def test_finite_enum_tuple_items_new(self):
        old = {"enum": [["a", 1], ["b", "x"]]}
        new = {
            "type": "array",
            "prefixItems": [{"type": "string"}, {"type": "integer"}],
        }
        report = compare(old, new)
        finding = exactly_one(report, "enum.value.rejected")
        self.assertEqual(finding.severity, "breaking")
        self.assertIn('["b", "x"]', finding.reason)

    def test_finite_enum_pattern_properties_new(self):
        old = {"enum": [{"x-a": "ok", "other": 1}, {"x-b": 5}]}
        new = {"type": "object", "patternProperties": {"^x-": {"type": "string"}}}
        report = compare(old, new)
        finding = exactly_one(report, "enum.value.rejected")
        self.assertEqual(finding.severity, "breaking")

    def test_const_old_gets_exact_validation(self):
        # value stays valid even though a restrictive-looking constraint is added
        old = {"const": "v1"}
        new = {"const": "v1", "maxLength": 2}
        report = compare(old, new)
        finding = exactly_one(report, "enum.values_preserved")
        self.assertEqual(finding.severity, "compatible")
        self.assertEqual(report.exit_code, 0)

    def test_old_enum_string_old_constraint_filters_value(self):
        # "a" is not old-valid (minLength 2); "bb" is. New keeps "bb" -> compatible.
        old = {"enum": ["a", "bb"], "minLength": 2}
        new = {"enum": ["bb"]}
        report = compare(old, new)
        finding = exactly_one(report, "enum.equivalent")
        self.assertEqual(finding.severity, "compatible")


class TestValidatorBasics(unittest.TestCase):
    def test_types(self):
        self.assertIs(validate_instance({"type": "integer"}, 1), True)
        self.assertIs(validate_instance({"type": "integer"}, 1.0), True)
        self.assertIs(validate_instance({"type": "integer"}, 1.5), False)
        self.assertIs(validate_instance({"type": "number"}, 1.5), True)
        self.assertIs(validate_instance({"type": "integer"}, True), False)
        self.assertIs(validate_instance({"type": "number"}, False), False)
        self.assertIs(validate_instance({"type": "null"}, None), True)
        self.assertIs(validate_instance({"type": ["string", "null"]}, None), True)

    def test_enum_uses_json_equality(self):
        self.assertIs(validate_instance({"enum": [1]}, True), False)
        self.assertIs(validate_instance({"enum": [1]}, 1.0), True)
        self.assertIs(
            validate_instance({"enum": [{"a": 1, "b": 2}]}, {"b": 2, "a": 1}), True
        )

    def test_numeric_multiple_of_decimal(self):
        self.assertIs(validate_instance({"multipleOf": 0.1}, 0.3), True)
        self.assertIs(validate_instance({"multipleOf": 0.1}, 0.35), False)

    def test_combinators(self):
        schema = {"allOf": [{"type": "integer"}, {"minimum": 3}]}
        self.assertIs(validate_instance(schema, 4), True)
        self.assertIs(validate_instance(schema, 2), False)
        self.assertIs(
            validate_instance({"anyOf": [{"type": "string"}, {"type": "integer"}]}, 1),
            True,
        )
        self.assertIs(
            validate_instance({"anyOf": [{"type": "string"}, {"type": "integer"}]}, []),
            False,
        )
        self.assertIs(
            validate_instance({"oneOf": [{"maximum": 1}, {"minimum": 1}]}, 1), False
        )
        self.assertIs(
            validate_instance({"oneOf": [{"maximum": 1}, {"minimum": 1}]}, 2), True
        )
        self.assertIs(validate_instance({"not": {"type": "string"}}, "x"), False)
        self.assertIs(validate_instance({"not": {"type": "string"}}, 1), True)

    def test_unknown_keyword_makes_result_unknown(self):
        self.assertIsNone(validate_instance({"type": "string", "x-special": 1}, "a"))
        self.assertIs(validate_instance({"type": "string", "x-special": 1}, 1), False)

    def test_unknown_keyword_cannot_hide_a_definite_failure(self):
        self.assertIs(validate_instance({"enum": ["a"], "x-special": 1}, "b"), False)

    def test_ref_with_validation_siblings_is_unknown(self):
        schema = {
            "$ref": "#/$defs/S",
            "minLength": 5,
            "$defs": {"S": {"type": "string"}},
        }
        self.assertIsNone(validate_instance(schema, "abcdefg"))

    def test_object_dependencies_and_patterns(self):
        schema = {
            "type": "object",
            "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
            "patternProperties": {"^x-": {"type": "string"}},
            "additionalProperties": False,
            "dependentRequired": {"a": ["b"]},
        }
        self.assertIs(validate_instance(schema, {"a": 1, "b": 2, "x-name": "ok"}), True)
        self.assertIs(validate_instance(schema, {"a": 1}), False)
        self.assertIs(validate_instance(schema, {"x-name": 1}), False)
        self.assertIs(validate_instance(schema, {"c": 1}), False)


class TestLocalRefs(unittest.TestCase):
    def test_local_ref_resolves_and_reports_logical_path(self):
        old = {
            "type": "object",
            "properties": {"user": {"$ref": "#/$defs/User"}},
            "$defs": {
                "User": {
                    "type": "object",
                    "required": ["id"],
                    "properties": {"id": {"type": "string"}},
                }
            },
        }
        new = {
            "type": "object",
            "properties": {"user": {"$ref": "#/$defs/User"}},
            "$defs": {
                "User": {
                    "type": "object",
                    "required": ["id", "name"],
                    "properties": {
                        "id": {"type": "string"},
                        "name": {"type": "string"},
                    },
                }
            },
        }
        report = compare(old, new)
        finding = exactly_one(report, "required.added")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.path, "/properties/user/required")
        self.assertEqual(finding.old_value, ["id"])
        self.assertEqual(finding.new_value, ["id", "name"])

    def test_definitions_keyword_is_supported(self):
        old = {"$ref": "#/definitions/A", "definitions": {"A": {"type": "string"}}}
        new = {"$ref": "#/definitions/A", "definitions": {"A": {"type": "integer"}}}
        report = compare(old, new)
        self.assertIn("type.narrowed", rules(report))
        self.assertEqual(report.verdict, "breaking")

    def test_root_ref_same_text_different_targets_is_compared(self):
        old = {"$ref": "#/$defs/A", "$defs": {"A": {"type": "number"}}}
        new = {"$ref": "#/$defs/A", "$defs": {"A": {"type": "integer"}}}
        report = compare(old, new)
        finding = exactly_one(report, "type.narrowed")
        self.assertEqual(finding.path, "/type")

    def test_local_ref_with_escaped_pointer_token(self):
        old = {"$ref": "#/$defs/a~1b", "$defs": {"a/b": {"type": "string"}}}
        new = {"$ref": "#/$defs/a~1b", "$defs": {"a/b": {"type": "integer"}}}
        report = compare(old, new)
        self.assertIn("type.narrowed", rules(report))

    def test_anchor_refs_resolve_on_both_sides(self):
        old = {"$ref": "#str", "$defs": {"S": {"$anchor": "str", "minLength": 1}}}
        new = {"$ref": "#str", "$defs": {"S": {"$anchor": "str", "minLength": 3}}}
        report = compare(old, new)
        finding = exactly_one(report, "string.minLength.tightened")
        self.assertEqual(finding.severity, "breaking")
        self.assertEqual(finding.path, "/minLength")

    def test_missing_local_pointer_raises_schema_error(self):
        with self.assertRaises(SchemaError) as ctx:
            compare({"type": "string"}, {"$ref": "#/$defs/Missing"})
        self.assertIn("$defs/Missing", str(ctx.exception))
        self.assertIn("无法解析", str(ctx.exception))

    def test_missing_anchor_raises_schema_error(self):
        with self.assertRaises(SchemaError):
            compare({"$ref": "#nope"}, {"type": "string"})

    def test_ref_with_validation_siblings_is_unverified(self):
        old = {"$ref": "#/$defs/A", "minimum": 10, "$defs": {"A": {"type": "integer"}}}
        new = {"$ref": "#/$defs/A", "$defs": {"A": {"type": "integer"}}}
        report = compare(old, new)
        finding = exactly_one(report, "ref.unresolved")
        self.assertEqual(finding.severity, "unverified")
        self.assertEqual(finding.path, "/$ref")
        self.assertIn("同级", finding.reason)
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(compare(old, new, fail_on="breaking+unverified").exit_code, 1)

    def test_ref_with_annotation_siblings_still_resolves(self):
        old = {
            "$ref": "#/$defs/A",
            "description": "x",
            "$defs": {"A": {"type": "number"}},
        }
        new = {
            "$ref": "#/$defs/A",
            "description": "x",
            "$defs": {"A": {"type": "integer"}},
        }
        report = compare(old, new)
        self.assertIn("type.narrowed", rules(report))
        self.assertEqual(report.verdict, "breaking")

    def test_external_ref_is_unverified_not_error(self):
        report = compare(
            {"type": "object"},
            {
                "type": "object",
                "properties": {"a": {"$ref": "https://example.invalid/a.json"}},
            },
        )
        finding = exactly_one(report, "ref.unresolved")
        self.assertEqual(finding.severity, "unverified")
        self.assertEqual(finding.path, "/properties/a/$ref")
        self.assertEqual(finding.new_value, "https://example.invalid/a.json")
        self.assertEqual(report.verdict, "unverified")
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(
            compare(
                {"type": "object"},
                {"$ref": "https://example.invalid/a.json"},
                fail_on="breaking+unverified",
            ).exit_code,
            1,
        )

    def test_relative_external_ref_is_unverified(self):
        report = compare({"type": "string"}, {"$ref": "other.json#/definitions/A"})
        finding = exactly_one(report, "ref.unresolved")
        self.assertEqual(finding.severity, "unverified")

    def test_identical_external_ref_is_ignored(self):
        schema = {"$ref": "https://example.invalid/a.json"}
        report = compare(dict(schema), dict(schema))
        self.assertEqual(report.findings, [])
        self.assertEqual(report.verdict, "identical")

    def test_unused_definitions_are_ignored(self):
        old = {"type": "string", "$defs": {"X": {"type": "integer"}}}
        new = {
            "type": "string",
            "$defs": {"X": {"type": "number"}, "Y": {"type": "object"}},
        }
        report = compare(old, new)
        self.assertEqual(report.findings, [])
        self.assertEqual(report.verdict, "identical")

    def test_recursive_ref_terminates_and_detects_change(self):
        old = {
            "$ref": "#/$defs/Node",
            "$defs": {
                "Node": {
                    "type": "object",
                    "properties": {
                        "next": {"$ref": "#/$defs/Node"},
                        "v": {"type": "integer"},
                    },
                }
            },
        }
        new = {
            "$ref": "#/$defs/Node",
            "$defs": {
                "Node": {
                    "type": "object",
                    "properties": {
                        "next": {"$ref": "#/$defs/Node"},
                        "v": {"type": "string"},
                    },
                }
            },
        }
        report = compare(old, new)
        self.assertEqual(rules(report), ["type.narrowed", "type.widened"])
        self.assertEqual(report.findings[0].path, "/properties/v/type")
        self.assertEqual(report.verdict, "breaking")

    def test_identical_recursive_refs_give_identical(self):
        schema = {
            "$ref": "#/$defs/Node",
            "$defs": {
                "Node": {
                    "type": "object",
                    "properties": {
                        "next": {"$ref": "#/$defs/Node"},
                        "v": {"type": "integer"},
                    },
                }
            },
        }
        report = compare(schema, schema)
        self.assertEqual(report.findings, [])
        self.assertEqual(report.verdict, "identical")

    def test_pure_ref_cycle_is_treated_as_unconstrained(self):
        report = compare({"$ref": "#"}, {"type": "string"})
        finding = exactly_one(report, "type.narrowed")
        self.assertEqual(finding.severity, "breaking")

    def test_ref_changed_from_one_target_to_another(self):
        old = {
            "$ref": "#/$defs/A",
            "$defs": {"A": {"type": "string"}, "B": {"type": "number"}},
        }
        new = {
            "$ref": "#/$defs/B",
            "$defs": {"A": {"type": "string"}, "B": {"type": "number"}},
        }
        report = compare(old, new)
        self.assertIn("type.narrowed", rules(report))
        self.assertIn("type.widened", rules(report))
        self.assertEqual(report.verdict, "breaking")


class TestUnsupportedAndUnknown(unittest.TestCase):
    SAMPLES = {
        "allOf": [{"type": "string"}],
        "anyOf": [{"type": "string"}],
        "oneOf": [{"type": "string"}],
        "not": {"type": "string"},
        "if": {"type": "string"},
        "then": {"minLength": 1},
        "else": {"type": "null"},
        "patternProperties": {"^x": {"type": "string"}},
        "propertyNames": {"minLength": 1},
        "dependentSchemas": {"a": {"required": ["b"]}},
        "dependentRequired": {"a": ["b"]},
        "dependencies": {"a": ["b"]},
        "prefixItems": [{"type": "string"}],
        "additionalItems": {"type": "string"},
        "contains": {"type": "string"},
        "minContains": 1,
        "maxContains": 2,
        "unevaluatedProperties": False,
        "unevaluatedItems": False,
        "$dynamicRef": "#meta",
        "$recursiveRef": "#",
        "$recursiveAnchor": True,
        "$dynamicAnchor": "meta",
        "$vocabulary": {"https://json-schema.org/draft/2020-12/vocab/core": True},
        "contentSchema": {"type": "string"},
    }

    def test_every_unsupported_keyword_change_is_unverified_never_compatible(self):
        for keyword, sample in self.SAMPLES.items():
            with self.subTest(keyword=keyword):
                report = compare({}, {keyword: sample})
                self.assertTrue(report.findings, msg=f"no finding for {keyword}")
                for finding in report.findings:
                    self.assertEqual(
                        finding.severity, "unverified", msg=f"{keyword}: {finding.rule}"
                    )
                target = [
                    f for f in report.findings if f.rule == f"unsupported.{keyword}"
                ]
                self.assertEqual(len(target), 1, msg=f"rules={rules(report)}")
                self.assertEqual(target[0].severity, "unverified")
                self.assertEqual(report.verdict, "unverified")
                self.assertIsNone(report.backward_compatible)
                self.assertEqual(report.exit_code, 0)
                self.assertEqual(
                    compare(
                        {}, {keyword: sample}, fail_on="breaking+unverified"
                    ).exit_code,
                    1,
                )

    def test_modified_unsupported_keyword_is_unverified(self):
        modified_samples = {
            "allOf": [{"type": "number"}],
            "anyOf": [{"type": "number"}],
            "oneOf": [{"type": "number"}],
            "not": {"type": "number"},
            "if": {"type": "number"},
            "then": {"minLength": 2},
            "else": {"type": "boolean"},
            "patternProperties": {"^y": {"type": "string"}},
            "propertyNames": {"minLength": 2},
            "dependentSchemas": {"a": {"required": ["c"]}},
            "dependentRequired": {"a": ["c"]},
            "dependencies": {"a": ["c"]},
            "prefixItems": [{"type": "number"}],
            "additionalItems": {"type": "number"},
            "contains": {"type": "number"},
            "minContains": 2,
            "maxContains": 3,
            "unevaluatedProperties": True,
            "unevaluatedItems": True,
            "$dynamicRef": "#other",
            "$recursiveRef": "#other",
            "$recursiveAnchor": False,
            "$dynamicAnchor": "other",
            "$vocabulary": {"https://example.invalid/vocab": True},
            "contentSchema": {"type": "number"},
        }
        for keyword, sample in self.SAMPLES.items():
            modified = modified_samples[keyword]
            with self.subTest(keyword=keyword):
                report = compare({keyword: sample}, {keyword: modified})
                self.assertIn(f"unsupported.{keyword}", rules(report))
                self.assertNotIn("compatible", [f.severity for f in report.findings])
                self.assertEqual(report.exit_code, 0)

    def test_identical_unsupported_keyword_cancels_out(self):
        old = {"type": "string", "oneOf": [{"minLength": 1}, {"minLength": 2}]}
        new = {
            "type": "string",
            "oneOf": [{"minLength": 1}, {"minLength": 2}],
            "minLength": 3,
        }
        report = compare(old, new)
        self.assertEqual(rules(report), ["string.minLength.tightened"])
        self.assertFalse(any(rule.startswith("unsupported.") for rule in rules(report)))

    def test_removed_unsupported_keyword_is_unverified(self):
        report = compare(
            {"type": "string", "oneOf": [{"minLength": 1}]}, {"type": "string"}
        )
        finding = exactly_one(report, "unsupported.oneOf")
        self.assertEqual(finding.severity, "unverified")
        self.assertIn("移除", finding.reason)
        self.assertEqual(finding.old_value, [{"minLength": 1}])
        self.assertIsNone(finding.new_value)

    def test_nested_unsupported_keyword_path(self):
        old = {"type": "object", "properties": {"x": {"type": "string"}}}
        new = {
            "type": "object",
            "properties": {"x": {"type": "string", "oneOf": [{"minLength": 1}]}},
        }
        report = compare(old, new)
        finding = exactly_one(report, "unsupported.oneOf")
        self.assertEqual(finding.path, "/properties/x/oneOf")

    def test_unknown_keyword_changed_is_unverified(self):
        report = compare(
            {"type": "string"}, {"type": "string", "x-vendor": {"minLength": 5}}
        )
        finding = exactly_one(report, "unknown.keyword")
        self.assertEqual(finding.severity, "unverified")
        self.assertEqual(finding.path, "/x-vendor")
        self.assertIn("x-vendor", finding.reason)
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(
            compare(
                {"type": "string"},
                {"type": "string", "x-vendor": 1},
                fail_on="breaking+unverified",
            ).exit_code,
            1,
        )

    def test_unknown_keyword_value_change_is_unverified(self):
        report = compare(
            {"type": "string", "x-flag": 1}, {"type": "string", "x-flag": 2}
        )
        finding = exactly_one(report, "unknown.keyword")
        self.assertEqual(finding.severity, "unverified")
        self.assertEqual(finding.old_value, 1)
        self.assertEqual(finding.new_value, 2)

    def test_openapi_nullable_extension_is_not_silently_treated_as_compatible(self):
        report = compare({"type": "string"}, {"type": "string", "nullable": True})
        finding = exactly_one(report, "unknown.keyword")
        self.assertEqual(finding.severity, "unverified")
        self.assertIn("nullable", finding.reason)

    def test_identical_unknown_keyword_is_ignored(self):
        report = compare(
            {"type": "string", "x-flag": 1}, {"type": "string", "x-flag": 1}
        )
        self.assertEqual(report.findings, [])
        self.assertEqual(report.verdict, "identical")

    def test_exit_code_policies_via_library(self):
        breaking = compare({"type": "number"}, {"type": "integer"})
        self.assertEqual(breaking.exit_code, 1)
        self.assertEqual(
            compare({"type": "number"}, {"type": "integer"}, fail_on="never").exit_code,
            0,
        )
        unverified = compare({"type": "string"}, {"type": "string", "pattern": "^x"})
        self.assertEqual(unverified.exit_code, 0)
        self.assertEqual(unverified.fail_on, "breaking")
        self.assertEqual(
            compare(
                {"type": "string"},
                {"type": "string", "pattern": "^x"},
                fail_on="breaking+unverified",
            ).exit_code,
            1,
        )
        self.assertEqual(
            compare(
                {"type": "string"}, {"type": "string", "pattern": "^x"}, fail_on="never"
            ).exit_code,
            0,
        )
        compatible = compare({"type": "integer"}, {"type": "number"})
        self.assertEqual(compatible.exit_code, 0)
        for policy in ("never",):
            self.assertEqual(
                compare(
                    {"type": "number"}, {"type": "integer"}, fail_on=policy
                ).exit_code,
                0,
            )

    def test_invalid_policy_rejected(self):
        with self.assertRaises(ValueError):
            compare({}, {}, fail_on="sometimes")


if __name__ == "__main__":
    unittest.main()
