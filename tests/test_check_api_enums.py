import importlib.util
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "check_api_enums.py"

spec = importlib.util.spec_from_file_location("check_api_enums", SCRIPT)
check_api_enums = importlib.util.module_from_spec(spec)
sys.modules["check_api_enums"] = check_api_enums
spec.loader.exec_module(check_api_enums)

SWAGGER = json.loads((ROOT / "Beliq" / "apiDefinition.swagger.json").read_text(encoding="utf-8"))


class Compare(unittest.TestCase):
    def test_equal_lists_pass(self):
        self.assertEqual(check_api_enums.compare("f", ["a", "b"], ["b", "a"], {}), [])

    def test_a_value_the_api_does_not_take_fails(self):
        findings = check_api_enums.compare("f", ["a", "z"], ["a"], {})
        self.assertEqual(findings, ["f: offers 'z', which the API does not take"])

    def test_a_value_left_out_without_a_reason_fails(self):
        findings = check_api_enums.compare("f", ["a"], ["a", "b"], {})
        self.assertEqual(len(findings), 1)
        self.assertIn("leaves out 'b'", findings[0])

    def test_a_value_left_out_with_a_reason_passes(self):
        self.assertEqual(check_api_enums.compare("f", ["a"], ["a", "b"], {"b": "why"}), [])

    def test_a_reason_for_a_value_the_connector_offers_fails(self):
        findings = check_api_enums.compare("f", ["a", "b"], ["a", "b"], {"b": "why"})
        self.assertEqual(findings, ["f: LEFT_OUT gives a reason for 'b', which the connector offers"])

    def test_a_reason_for_a_value_the_api_dropped_fails(self):
        findings = check_api_enums.compare("f", ["a"], ["a"], {"b": "why"})
        self.assertEqual(findings, ["f: LEFT_OUT gives a reason for 'b', which the connector and the API both lack"])


class EnumValues(unittest.TestCase):
    def test_reads_an_any_of_of_one_value_enums_through_a_ref(self):
        doc = {
            "components": {"schemas": {"F": {"anyOf": [{"enum": ["a"]}, {"$ref": "#/components/schemas/G"}]}}},
        }
        doc["components"]["schemas"]["G"] = {"type": "string", "enum": ["b"]}
        self.assertEqual(check_api_enums.enum_values({"$ref": "#/components/schemas/F"}, doc), ["a", "b"])


class Pairs(unittest.TestCase):
    def test_every_pair_finds_its_enum_in_the_connector_definition(self):
        for pair in check_api_enums.PAIRS:
            with self.subTest(pair.name):
                self.assertTrue(pair.connector(SWAGGER))

    def test_every_left_out_list_belongs_to_a_pair(self):
        names = {pair.name for pair in check_api_enums.PAIRS}
        self.assertLessEqual(set(check_api_enums.LEFT_OUT), names)

    def test_a_missing_enum_in_the_api_spec_is_a_finding(self):
        findings = check_api_enums.check(SWAGGER, {"paths": {}})
        self.assertEqual(len(findings), len(check_api_enums.PAIRS))
        self.assertTrue(all("not found" in finding for finding in findings))


if __name__ == "__main__":
    unittest.main()
