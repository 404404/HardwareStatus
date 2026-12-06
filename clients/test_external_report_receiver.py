import datetime as dt
import json
import os
import tempfile
import unittest
import uuid
from pathlib import Path

from easytier_collector import _empty_payload
from external_report_receiver import EasyTierReportReceiver, _parse_report, receiver_from_config


class EasyTierReportReceiverTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.token_path = root / "reporter-token"
        self.token_path.write_text("synthetic-reporter-token-value-0123456789\n", encoding="ascii")
        self.token_path.chmod(0o600)
        self.state_path = root / "state" / "easytier.json"
        self.now = dt.datetime(2026, 12, 6, 12, 0, tzinfo=dt.timezone.utc)
        self.receiver = EasyTierReportReceiver({
            "site_id": "site-68", "source_id": "gk50-easytier", "stale_seconds": 180,
            "state_file": str(self.state_path), "reporter_token_file": str(self.token_path),
            "listen_host": "192.0.2.10", "listen_port": 19443,
            "certificate_file": str(Path(self.temp.name) / "cert.pem"),
            "private_key_file": str(Path(self.temp.name) / "key.pem"),
        }, clock=lambda: self.now.timestamp())

    def tearDown(self):
        self.temp.cleanup()

    def test_missing_reporter_secret_fails_soft_as_module_unavailable(self):
        receiver = receiver_from_config({
            "site_id": "site-68", "source_id": "gk50-easytier", "stale_seconds": 180,
            "state_file": str(self.state_path), "reporter_token_file": str(self.state_path.parent / "missing-token"),
        })
        result = receiver.collect()
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["source"], "easytier_reporter")
        self.assertEqual(result["error"]["source"], "easytier_reporter")

    def _body(self, *, report_id=None, collected_at=None, status="healthy", data=None, site_id="site-68", source_id="gk50-easytier"):
        if status in {"healthy", "degraded"} and data is None:
            data = _empty_payload("healthy")
            data["updated_at"] = collected_at or self.now.isoformat(timespec="seconds").replace("+00:00", "Z")
        return json.dumps({
            "schema_version": 1, "module": "easytier", "site_id": site_id,
            "source_id": source_id, "report_id": report_id or str(uuid.uuid4()),
            "collected_at": collected_at or self.now.isoformat(timespec="seconds").replace("+00:00", "Z"),
            "status": status, "data": data if status in {"healthy", "degraded"} else None,
        }, separators=(",", ":")).encode()

    def test_accept_persists_snapshot_and_reporting_timestamps(self):
        body = self._body()
        self.assertEqual(self.receiver._accept(None, body), "accepted")
        result = self.receiver.collect()
        self.assertEqual(result["source"], "easytier_reporter")
        self.assertEqual(result["reporting"]["source_id"], "gk50-easytier")
        self.assertEqual(result["reporting"]["last_success_at"], self.now.isoformat(timespec="seconds").replace("+00:00", "Z"))
        self.assertEqual(self.state_path.stat().st_mode & 0o777, 0o600)

    def test_duplicate_is_idempotent_but_id_conflict_is_rejected(self):
        identifier = str(uuid.uuid4())
        body = self._body(report_id=identifier)
        self.assertEqual(self.receiver._accept(None, body), "accepted")
        self.assertEqual(self.receiver._accept(None, body), "duplicate")
        spaced = json.dumps(json.loads(body), indent=2).encode()
        self.assertEqual(self.receiver._accept(None, spaced), "duplicate")
        changed = self._body(report_id=identifier, data={**_empty_payload("healthy"), "updated_at": "2026-12-06T11:59:59Z"})
        with self.assertRaises(FileExistsError):
            self.receiver._accept(None, changed)

    def test_out_of_order_report_cannot_replace_last_good(self):
        later = self.now.isoformat(timespec="seconds").replace("+00:00", "Z")
        earlier_time = (self.now - dt.timedelta(seconds=1)).isoformat(timespec="seconds").replace("+00:00", "Z")
        self.receiver._accept(None, self._body(collected_at=later))
        with self.assertRaises(FileExistsError):
            self.receiver._accept(None, self._body(collected_at=earlier_time))

    def test_failed_attempt_preserves_last_good_and_actual_collection_time(self):
        good_at = (self.now - dt.timedelta(seconds=30)).isoformat(timespec="seconds").replace("+00:00", "Z")
        self.receiver._accept(None, self._body(collected_at=good_at))
        failed_at = (self.now - dt.timedelta(seconds=10)).isoformat(timespec="seconds").replace("+00:00", "Z")
        self.receiver._accept(None, self._body(collected_at=failed_at, status="unavailable"))
        result = self.receiver.collect()
        self.assertEqual(result["updated_at"], good_at)
        self.assertEqual(result["reporting"]["last_success_at"], good_at)
        self.assertEqual(result["reporting"]["last_attempt_status"], "unavailable")
        self.assertFalse(result["stale"])

    def test_stale_snapshot_is_not_refreshed_by_device_v2_polling(self):
        collected = (self.now - dt.timedelta(seconds=181)).isoformat(timespec="seconds").replace("+00:00", "Z")
        self.receiver._accept(None, self._body(collected_at=collected))
        result = self.receiver.collect()
        self.assertTrue(result["stale"])
        self.assertEqual(result["updated_at"], collected)
        self.assertEqual(result["reporting"]["last_success_at"], collected)

    def test_scope_timestamp_and_payload_limits_fail_closed(self):
        with self.assertRaises(PermissionError):
            self.receiver._accept(None, self._body(site_id="other-site"))
        future = (self.now + dt.timedelta(seconds=31)).isoformat(timespec="seconds").replace("+00:00", "Z")
        with self.assertRaises(ValueError):
            self.receiver._accept(None, self._body(collected_at=future))
        unsafe_data = _empty_payload("healthy")
        unsafe_data["updated_at"] = self.now.isoformat(timespec="seconds").replace("+00:00", "Z")
        unsafe_data["node"]["config"] = {"network_secret": "do-not-accept"}
        with self.assertRaises(ValueError):
            self.receiver._accept(None, self._body(data=unsafe_data))
        mismatched_status = _empty_payload("degraded")
        with self.assertRaisesRegex(ValueError, "data is inconsistent"):
            self.receiver._accept(None, self._body(status="healthy", data=mismatched_status))

    def test_restart_restores_last_good_but_rejects_damaged_state(self):
        body = self._body()
        self.receiver._accept(None, body)
        restored = EasyTierReportReceiver({
            **self.receiver.config,
        }, clock=lambda: self.now.timestamp())
        self.assertEqual(restored.collect()["updated_at"], self.now.isoformat(timespec="seconds").replace("+00:00", "Z"))
        self.state_path.write_text("{broken", encoding="utf-8")
        damaged = EasyTierReportReceiver({**self.receiver.config}, clock=lambda: self.now.timestamp())
        self.assertIsNone(damaged.collect()["reporting"]["last_success_at"])
        self.assertEqual(damaged.collect()["reporting"]["last_attempt_status"], "invalid_state")


if __name__ == "__main__":
    unittest.main()

