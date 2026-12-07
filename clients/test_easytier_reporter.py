import datetime as dt
import json
import shutil
import ssl
import subprocess
import tempfile
import unittest
from pathlib import Path

from easytier_collector import _empty_payload
from easytier_reporter import _build_report, _tls_context, load_config, send_report
from external_report_receiver import EasyTierReportReceiver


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

    def test_verified_https_bearer_reporter_e2e_without_client_certificate(self):
        openssl = shutil.which("openssl")
        if not openssl:
            self.skipTest("openssl command is unavailable")

        certificate = self.root / "receiver-cert.pem"
        private_key = self.root / "receiver-key.pem"
        token_path = self.root / "reporter-token"
        token_path.write_text("SYNTHETIC_E2E_REPORTER_TOKEN_0123456789\n", encoding="ascii")
        token_path.chmod(0o600)
        subprocess.run([
            openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
            "-subj", "/CN=127.0.0.1",
            "-addext", "subjectAltName=IP:127.0.0.1,DNS:localhost",
            "-addext", "basicConstraints=critical,CA:TRUE",
            "-addext", "keyUsage=critical,digitalSignature,keyCertSign,keyEncipherment",
            "-keyout", str(private_key), "-out", str(certificate),
        ], check=True, capture_output=True, timeout=20)
        private_key.chmod(0o600)

        now = dt.datetime(2026, 12, 7, 12, 0, tzinfo=dt.timezone.utc)
        receiver = EasyTierReportReceiver({
            "site_id": self.config["site_id"],
            "source_id": self.config["source_id"],
            "stale_seconds": 180,
            "state_file": str(self.root / "state" / "receiver.json"),
            "reporter_token_file": str(token_path),
            "listen_host": "127.0.0.1",
            "listen_port": 0,
            "certificate_file": str(certificate),
            "private_key_file": str(private_key),
        }, clock=lambda: now.timestamp())
        self.assertEqual(receiver._tls_context().verify_mode, ssl.CERT_NONE)

        payload = _empty_payload("healthy")
        payload["updated_at"] = now.isoformat(timespec="seconds").replace("+00:00", "Z")

        class Snapshot:
            def collect(self):
                return payload

        receiver.start()
        try:
            host, port = receiver._server.server_address[:2]
            reporter_config = {
                **self.config,
                "receiver_url": f"https://{host}:{port}/api/v1/reports/easytier",
                "reporter_token_file": str(token_path),
                "tls_ca_file": str(certificate),
            }
            reporter_tls = _tls_context(str(certificate))
            self.assertTrue(reporter_tls.check_hostname)
            self.assertEqual(reporter_tls.verify_mode, ssl.CERT_REQUIRED)
            loaded = load_config(self._write(reporter_config))
            self.assertEqual(send_report(loaded, collector=Snapshot(), sleep=lambda _delay: None), "accepted")
            received = receiver.collect()
            self.assertEqual(received["reporting"]["source_id"], self.config["source_id"])
            self.assertEqual(received["status"], "healthy")

            wrong_token = self.root / "wrong-reporter-token"
            wrong_token.write_text("SYNTHETIC_WRONG_REPORTER_TOKEN_0123456789\n", encoding="ascii")
            wrong_token.chmod(0o600)
            rejected = load_config(self._write({**reporter_config, "reporter_token_file": str(wrong_token)}))
            with self.assertRaises(ValueError):
                send_report(rejected, collector=Snapshot(), sleep=lambda _delay: None)
            self.assertEqual(receiver.collect()["reporting"]["last_attempt_status"], "healthy")
        finally:
            receiver.stop()


if __name__ == "__main__":
    unittest.main()
