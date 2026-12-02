import io
import json
import os
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from meraki_reader import ReadError, Reader


class Response(io.BytesIO):
    def __init__(self, data, headers=None):
        super().__init__(json.dumps(data).encode("utf-8"))
        self.headers = headers or {}


class ReaderTests(unittest.TestCase):
    def setUp(self):
        with patch.dict(os.environ, {"MERAKI_BASE_URL": "https://api.meraki.com/api/v1"}):
            self.reader = Reader("fake-api-key")
        self.opener = self.reader.opener.open = Mock()

    def test_get_follows_next_and_preserves_order(self):
        self.opener.side_effect = [Response([1], {"Link": '<?after=1>; rel="next"'}), Response([2])]
        self.assertEqual(self.reader.get("/networks/N/devices"), [1, 2])
        calls = [c.args[0] for c in self.opener.call_args_list]
        self.assertEqual([r.get_method() for r in calls], ["GET", "GET"])
        self.assertEqual(calls[1].full_url, "https://api.meraki.com/api/v1/networks/N/devices?after=1")

    def test_envelope_pages(self):
        self.opener.side_effect = [Response({"items": [1]}, {"Link": '<?after=1>; rel="next"'}),
                                   Response({"items": [2]})]
        self.assertEqual(self.reader.get("/organizations/1/devices")["items"], [1, 2])

    def test_redirect_and_pagination_block_untrusted_hosts(self):
        for test in ["redirect", "link"]:
            with self.subTest(test=test):
                self.opener.reset_mock()
                external = "https://example.org/api/v1/networks/N"
                first = (HTTPError("", 302, "", {"Location": external}, io.BytesIO()) if test == "redirect"
                         else Response([], {"Link": '<' + external + '>; rel="next"'}))
                self.opener.side_effect = [first]
                with self.assertRaises(ReadError):
                    self.reader.get("/networks/N")
                self.assertEqual(self.opener.call_count, 1)

    def test_retries_429_and_sanitizes_http_errors(self):
        self.opener.side_effect = [
            HTTPError("", 429, "", {"Retry-After": "0"}, io.BytesIO()),
            HTTPError("", 403, "", {}, io.BytesIO(b"fake-api-key")),
        ]
        with patch("meraki_reader.time.sleep") as sleep, self.assertRaises(ReadError) as error:
            self.reader.get("/networks/N")
        sleep.assert_called_once_with(0)
        self.assertIn("403", str(error.exception))
        self.assertNotIn("fake-api-key", str(error.exception))

    def test_malformed_json_is_not_a_pass(self):
        self.opener.side_effect = [io.BytesIO(b"invalid")]
        with self.assertRaises(ReadError):
            self.reader.get("/networks/N")

    def test_trusted_regional_base_and_shard_redirect(self):
        with patch.dict(os.environ, {"MERAKI_BASE_URL": "https://api.gov-meraki.com/api/v1"}):
            reader = Reader("dummy")
        shard = "https://n123.gov-meraki.com/api/v1/networks/N"
        reader.opener.open = Mock(side_effect=[
            HTTPError("", 307, "", {"Location": shard}, io.BytesIO()), Response({"id": "N"})])
        self.assertEqual(reader.get("/networks/N"), {"id": "N"})
        self.assertEqual(reader.opener.open.call_args.args[0].full_url, shard)

    def test_rejects_lookalike_region_and_excessive_retry(self):
        with patch.dict(os.environ, {"MERAKI_BASE_URL": "https://api.meraki.example/api/v1"}):
            with self.assertRaises(ReadError):
                Reader("dummy")
        self.opener.side_effect = [HTTPError("", 429, "", {"Retry-After": "120"}, io.BytesIO())]
        with patch("meraki_reader.time.sleep") as sleep, self.assertRaises(ReadError):
            self.reader.get("/networks/N")
        sleep.assert_not_called()

    def test_pagination_loop_is_incomplete(self):
        self.opener.side_effect = [Response([], {"Link": '</api/v1/networks/N>; rel=next'})]
        with self.assertRaises(ReadError):
            self.reader.get("/networks/N")
