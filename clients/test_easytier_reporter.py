import json
import tempfile
import unittest
from pathlib import Path

from easytier_reporter import _build_report, load_config


class EasyTierReporterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.config_path = self.root / "reporter.json"
        self.config = {
            "schema_version": 1,
            "site_id": "site-68",
            "source_id": "router-68",
            "receiver_url": "https://receiver.example.invalid:19443/api/v1/reports/easytier",
            "reporter_token_file": str(self.root / "reporter.token"),
            "tls_ca_file": str(self.root / "ca.crt"),
            "cli_path": "/usr/local/bin/easytier-cli",
            "rpc_portal": "127.0.0.1:15888",
            "timeout_seconds": 5,
            "interval_seconds": 60,
            "stale_seconds": 180,
        }

    def tearDown(self):
        self.temp.cleanup()

    def _write(self, value):
        self.config_path.write_text(json.dumps(value), encoding="utf-8")
        self.config_path.chmod(0o600)
        return str(self.config_path)

    def test_fixed_readonly_rpc_target_and_timing_contract(self):
        self.assertEqual(load_config(self._write(self.config)), self.config)
        for mutate in (
            lambda item: item.update(rpc_portal="0.0.0.0:15888"),
            lambda item: item.update(receiver_url="http://receiver.example.invalid/api/v1/reports/easytier"),
            lambda item: item.update(receiver_url="https://user:pass@receiver.example.invalid/api/v1/reports/easytier"),
            lambda item: item.update(receiver_url="https://receiver.example.invalid/other"),
            lambda item: item.update(stale_seconds=30),
            lambda item: item.update(cli_path="/bin/sh"),
        ):
            candidate = dict(self.config)
            mutate(candidate)
            with self.subTest(candidate=candidate):
                with self.assertRaises(ValueError):
                    load_config(self._write(candidate))

    def test_report_contains_only_site_scoped_module_projection(self):
        class Collector:
            def collect(self):
                return {
                    "status": "healthy",
                    "updated_at": "2026-12-06T12:00:00Z",
                    "source": "easytier_cli",
                    "node": {}, "peers": {}, "routes": {}, "connectors": {},
                    "traffic": {}, "command_status": {}, "stale": False, "error": None,
                }

        report = json.loads(_build_report(
            self.config, Collector(), now=__import__("datetime").datetime.fromisoformat("2026-12-06T12:00:00+00:00"),
            report_id="9c6df4f1-f74f-4f51-8e4f-854da8a21030",
        ))
        self.assertEqual(report["module"], "easytier")
        self.assertEqual(report["site_id"], "site-68")
        self.assertEqual(report["source_id"], "router-68")
        self.assertNotIn("device_token", report)
        self.assertNotIn("hostname", report)


if __name__ == "__main__":
    unittest.main()
