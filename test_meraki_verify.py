"""Offline verification of the four product families and the CLI entry point."""

import io
import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import meraki_verify as verify
from meraki_reader import ReadError


class Dashboard:
    def __init__(self, documents):
        self.documents = documents
        self.calls = []

    def get(self, path):
        self.calls.append(path)
        result = self.documents[path]
        if isinstance(result, Exception):
            raise result
        return result


class VerifyTests(unittest.TestCase):
    def run_cli(self, args, dashboard, plan=None):
        output, errors = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(errors), \
                patch.dict(os.environ, {"MERAKI_DASHBOARD_API_KEY": "dummy"}), \
                patch.object(verify, "Reader", return_value=dashboard), \
                patch.object(Path, "read_text", return_value=json.dumps(plan)):
            result = verify.main(args)
        return result, output.getvalue(), errors.getvalue()

    def test_post_change_plan_across_all_families(self):
        example = Path(__file__).with_name("verify.example.json")
        plan = json.loads(example.read_text(encoding="utf-8-sig"))
        net = "N_lab"
        checks = verify.load_plan(example, {"network": net})
        self.assertEqual({entry["check"][:2] for entry in plan["checks"]}, {"mx", "ms", "mr", "mv"})
        docs = {check.path: check.expected for check in checks}
        for check in checks:
            if check.device:
                docs["/devices/" + check.device] = {"networkId": net}
        client = Dashboard(docs)
        status, output, errors = self.run_cli(["--network", net, "--plan", "plan.json"], client, plan)
        self.assertEqual((status, errors), (0, ""))
        self.assertIn("PASS {} | FAIL 0 | ERROR 0".format(len(checks)), output)
        self.assertTrue(all(check.path in client.calls for check in checks))

    def test_plan_continues_and_prioritizes_read_errors(self):
        entries = [
            {"check": "mx.vlan", "vlan": 20, "expect": {"name": "Voice"}},
            {"check": "mr.ssid", "number": 0, "expect": {"enabled": True}},
            {"check": "ms.settings", "expect": {"mtu": 1500}},
        ]
        client = Dashboard({
            "/networks/N/appliance/vlans/20": {"name": "Data"},
            "/networks/N/wireless/ssids/0": ReadError("HTTP 403"),
            "/networks/N/switch/settings": {"mtu": 1500},
        })
        status, output, errors = self.run_cli(["--network", "N", "--plan", "p"], client, {"checks": entries})
        self.assertEqual(status, 2)
        self.assertIn("PASS 1 | FAIL 1 | ERROR 1", output)
        self.assertIn("Voice", output)
        self.assertIn("Data", output)
        self.assertIn("403", errors)

    def test_network_membership_checked_before_device_read(self):
        client = Dashboard({"/devices/Q": {"networkId": "another"}})
        status, _, errors = self.run_cli(["--network", "N", "--serial", "Q", "--check", "mv.quality"], client)
        self.assertEqual((status, client.calls), (2, ["/devices/Q"]))
        self.assertIn("red", errors)

    def test_custom_path_for_future_configuration(self):
        path = "/organizations/O/newConfig?perPage=5"
        client = Dashboard({path: {"enabled": True, "psk": "secret-data"}})
        args = ["--org", "O", "--path", "newConfig?perPage=5"]
        status, output, _ = self.run_cli(args, client)
        self.assertEqual(status, 0)
        self.assertTrue(json.loads(output)["enabled"])
        self.assertNotIn("secret-data", output)
        status, output, _ = self.run_cli(args + ["--expect", '{"enabled":false}'], client)
        self.assertEqual(status, 1)
        self.assertNotIn("secret-data", output)

    def test_invalid_targets_and_paths_never_contact_dashboard(self):
        for args in (["--serial", "Q", "--check", "mx.vlans"],
                     ["--serial", "../outside", "--check", "ms.ports"],
                     ["--network", "N", "--path", "https://example.org"],
                     ["--network", "N", "--path", "../admin"],
                     ["--network", "N", "--path", "%2e%2e/admin"],
                     ["--network", "N", "--check", "mr.ssid"],
                     ["--network", "N", "--check", "mx.vlans", "--number", "1"],
                     ["--network", "N", "--check", "mr.ssids", "--expect", '{"psk":"secret-data"}']):
            with self.subTest(args=args):
                client = Dashboard({})
                status, _, errors = self.run_cli(args, client)
                self.assertEqual((status, client.calls), (2, []))
                self.assertNotIn("secret-data", errors)

    def test_plan_validation_precedes_all_requests(self):
        client = Dashboard({})
        plan = {"checks": [{"check": "mr.ssids", "expect": []}, {"check": "ms.ports"}]}
        status, _, errors = self.run_cli(["--network", "N", "--plan", "p"], client, plan)
        self.assertEqual((status, client.calls), (2, []))
        self.assertIn("2", errors)

    def test_guided_device_selection_scopes_inventory_to_network_and_family(self):
        client = Dashboard({
            "/organizations": [{"id": "O", "name": "Test"}],
            "/organizations/O/networks": [{"id": "N", "name": "Site", "productTypes": ["camera"]}],
            "/organizations/O/devices?networkIds%5B%5D=N&productTypes%5B%5D=camera": [
                {"serial": "Q", "model": "MV72"}],
            "/devices/Q": {"networkId": "N"},
            "/devices/Q/camera/qualityAndRetention": {"audioRecordingEnabled": False},
        })
        with patch("builtins.input", side_effect=["1", "1", "2", "1", '{"audioRecordingEnabled":false}']):
            status, output, _ = self.run_cli([], client)
        self.assertEqual(status, 0)
        self.assertIn("PASS /devices/Q/camera/qualityAndRetention", output)
        self.assertNotIn("mx.", output)

    def test_normal_entry_point_lists_checks_without_credentials_or_dependencies(self):
        entry = Path(__file__).with_name("rid_meraki.py")
        env = dict(os.environ)
        env.pop("MERAKI_DASHBOARD_API_KEY", None)
        result = subprocess.run([sys.executable, "-B", "-S", str(entry), "verify", "--list"],
                                env=env, capture_output=True, text=True, check=True)
        for name in verify.CHECKS:
            self.assertIn(name, result.stdout)


if __name__ == "__main__":
    unittest.main()
