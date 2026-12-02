import unittest

from meraki_expect import compare, redact


class ComparisonTests(unittest.TestCase):
    def test_partial_object_and_ordered_lists(self):
        actual = {"rules": [{"policy": "allow", "comment": "test"}, {"policy": "deny"}], "other": 5}
        self.assertEqual(compare({"rules": [{"policy": "allow"}, {"policy": "deny"}]}, actual), [])
        self.assertTrue(compare({"rules": [{"policy": "deny"}, {"policy": "allow"}]}, actual))
        self.assertTrue(compare({"rules": [{"policy": "allow"}]}, actual))

    def test_missing_null_and_boolean_types(self):
        self.assertTrue(compare({"unknown": None}, {}))
        self.assertEqual(compare({"known": None}, {"known": None}), [])
        self.assertTrue(compare(True, 1))
        self.assertTrue(compare(False, 0))
        self.assertTrue(compare("20", 20))

    def test_known_secret_values_do_not_reach_diagnostics(self):
        actual = {"radiusServers": [{"key": "SENSITIVE"}], "rtspUrl": "SENSITIVE"}
        self.assertNotIn("SENSITIVE", str(redact(actual)))
        self.assertNotIn("SENSITIVE", str(compare([], actual)))
        self.assertTrue(compare({"rtspUrl": "SENSITIVE"}, actual))
        self.assertNotIn("SENSITIVE", str(compare({"rtspUrl": "SENSITIVE"}, actual)))

    def test_signed_links_and_nested_meraki_fields(self):
        actual = {
            "link": "https://example.org/file?signature=SENSITIVE",
            "camera": {"rtspUrl": "rtsp://example.org/SENSITIVE"},
            "snmp": {"v2CommunityString": "SENSITIVE"},
            "oldValue": "SENSITIVE",
        }
        self.assertNotIn("SENSITIVE", str(redact(actual)))
