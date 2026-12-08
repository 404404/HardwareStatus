import datetime as dt
import hashlib
import io
import json
import os
import shutil
import socket
import ssl
import subprocess
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from easytier_collector import _empty_payload
import external_report_receiver as receiver_module
from external_report_receiver import BoundedHeaderReader, EasyTierReportReceiver, _parse_report, receiver_from_config


class EasyTierReportReceiverTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.token_path = root / "reporter-token"
        self.token_path.write_text("SYNTHETIC_REPORTER_TOKEN_VALUE_0123456789\n", encoding="ascii")
        self.token_path.chmod(0o600)
        self.state_path = root / "state" / "easytier.json"
        self.now = dt.datetime(2026, 12, 6, 12, 0, tzinfo=dt.timezone.utc)
        self.receiver = EasyTierReportReceiver({
            "site_id": "site-68", "source_id": "gk50-easytier", "stale_seconds": 180,
            "state_file": str(self.state_path), "reporter_token_file": str(self.token_path),
            "listen_host": "10.68.0.10", "listen_port": 19443,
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

    def test_accepts_sanitized_connector_status_and_metric_label_projection(self):
        data = _empty_payload("healthy")
        collected_at = self.now.isoformat(timespec="seconds").replace("+00:00", "Z")
        data.update({"source": "easytier_cli", "updated_at": collected_at, "stale": False, "error": None})
        data["connectors"].update({
            "total": 1, "displayed_total": 1, "truncated": False,
            "tcp_configured": True, "tcp_active": True,
            "items": [{"url": "tcp://127.0.0.1:11010", "endpoint": "127.0.0.1:11010",
                       "transport": "tcp", "address_family": "ipv4", "port": 11010,
                       "raw_status": 0, "status": "connected"}],
        })
        data["traffic"].update({
            "samples_total": 1, "samples_displayed": 1, "samples_truncated": False,
            "samples": [{"name": "connector_status", "value": 1,
                         "labels": {"method_name": "connector_list"}}],
        })
        self.assertEqual(self.receiver._accept(None, self._body(data=data)), "accepted")
        result = self.receiver.collect()
        self.assertEqual(result["connectors"]["items"][0]["raw_status"], 0)
        self.assertEqual(result["traffic"]["samples"][0]["labels"]["method_name"], "connector_list")

    def test_recursive_projection_still_rejects_forbidden_nested_fields(self):
        data = _empty_payload("healthy")
        data.update({
            "source": "easytier_cli",
            "updated_at": self.now.isoformat(timespec="seconds").replace("+00:00", "Z"),
            "stale": False,
            "error": None,
        })
        data["traffic"]["samples"] = [{"name": "safe_metric", "value": 1,
                                         "labels": {"api_key": "must-not-pass"}}]
        with self.assertRaisesRegex(ValueError, "forbidden field"):
            self.receiver._accept(None, self._body(data=data))

        for secret_like_text in (
            "credential=SYNTHETIC", "--token SYNTHETIC", "?key=SYNTHETIC", "access_token=SYNTHETIC",
            "refresh_token=SYNTHETIC", "passwd=SYNTHETIC", "/config/.env",
        ):
            unsafe = _empty_payload("healthy")
            unsafe.update({
                "source": "easytier_cli",
                "updated_at": self.now.isoformat(timespec="seconds").replace("+00:00", "Z"),
                "stale": False,
                "error": None,
            })
            unsafe["node"]["hostname"] = secret_like_text
            with self.subTest(secret_like_text=secret_like_text), self.assertRaisesRegex(ValueError, "credential-like"):
                self.receiver._accept(None, self._body(data=unsafe))

    def test_control_characters_rejected_before_snapshot_persistence(self):
        data = _empty_payload("healthy")
        data["node"]["state"] = "running\t"
        with self.assertRaisesRegex(ValueError, "text is invalid"):
            self.receiver._accept(None, self._body(data=data))
        self.assertFalse(self.state_path.exists())

    def test_projection_only_allows_raw_status_and_dynamic_labels_at_contract_paths(self):
        data = _empty_payload("healthy")
        data.update({
            "source": "easytier_cli",
            "updated_at": self.now.isoformat(timespec="seconds").replace("+00:00", "Z"),
            "stale": False,
            "error": None,
        })
        for raw_status in ("connected", 0.5, 2147483648):
            data["connectors"]["items"] = [{
                "transport": "tcp", "address_family": "ipv4", "port": 11010,
                "raw_status": raw_status, "status": "connected",
            }]
            with self.subTest(raw_status=raw_status), self.assertRaisesRegex(ValueError, "raw_status"):
                self.receiver._accept(None, self._body(data=data))

        data = _empty_payload("healthy")
        data.update({
            "source": "easytier_cli",
            "updated_at": self.now.isoformat(timespec="seconds").replace("+00:00", "Z"),
            "stale": False,
            "error": None,
        })
        data["node"]["raw_status"] = 0
        with self.assertRaisesRegex(ValueError, "object fields|raw_status"):
            self.receiver._accept(None, self._body(data=data))

        data = _empty_payload("healthy")
        data.update({
            "source": "easytier_cli",
            "updated_at": self.now.isoformat(timespec="seconds").replace("+00:00", "Z"),
            "stale": False,
            "error": None,
        })
        data["node"]["labels"] = {"method_name": "unexpected_location"}
        with self.assertRaisesRegex(ValueError, "object fields|unknown field"):
            self.receiver._accept(None, self._body(data=data))

        for labels in (
            {f"label_{index}": "value" for index in range(9)},
            {"method_name": 1},
            {"method_name": "x" * 129},
        ):
            data = _empty_payload("healthy")
            data.update({
                "source": "easytier_cli",
                "updated_at": self.now.isoformat(timespec="seconds").replace("+00:00", "Z"),
                "stale": False,
                "error": None,
            })
            data["traffic"]["samples"] = [{"name": "safe_metric", "value": 1, "labels": labels}]
            with self.subTest(labels=labels), self.assertRaises(ValueError):
                self.receiver._accept(None, self._body(data=data))

        malformed_collections = (
            ("samples", {"name": "safe_metric", "value": 1, "labels": {}}),
            ("samples", ["not-an-object"]),
            ("connector_items", "not-an-array"),
            ("connector_items", ["not-an-object"]),
        )
        for target, malformed in malformed_collections:
            data = _empty_payload("healthy")
            data.update({
                "source": "easytier_cli",
                "updated_at": self.now.isoformat(timespec="seconds").replace("+00:00", "Z"),
                "stale": False,
                "error": None,
            })
            if target == "samples":
                data["traffic"]["samples"] = malformed
            else:
                data["connectors"]["items"] = malformed
            with self.subTest(target=target, malformed=malformed), self.assertRaises(ValueError):
                self.receiver._accept(None, self._body(data=data))

    def test_projection_enforces_server_connector_and_metric_sample_limits(self):
        collected_at = self.now.isoformat(timespec="seconds").replace("+00:00", "Z")
        cases = (
            (
                "connectors",
                [{"transport": "tcp", "address_family": "ipv4", "port": 11010, "status": "connected"}
                 for _ in range(receiver_module.MAX_CONNECTOR_ITEMS + 1)],
                "connector items exceed the Server contract limit",
            ),
            (
                "samples",
                [{"name": "safe_metric", "value": 1, "labels": {}}
                 for _ in range(receiver_module.MAX_METRIC_SAMPLES + 1)],
                "metric samples exceed the Server contract limit",
            ),
        )
        for target, items, error in cases:
            with self.subTest(target=target):
                data = _empty_payload("healthy")
                data.update({"source": "easytier_cli", "updated_at": collected_at, "stale": False, "error": None})
                if target == "connectors":
                    data["connectors"].update({
                        "total": len(items), "displayed_total": len(items), "truncated": False,
                        "tcp_configured": True, "tcp_active": True, "items": items,
                    })
                else:
                    data["traffic"].update({
                        "samples_total": len(items), "samples_displayed": len(items),
                        "samples_truncated": False, "samples": items,
                    })
                with self.assertRaisesRegex(ValueError, error):
                    self.receiver._accept(None, self._body(data=data))

        data = _empty_payload("healthy")
        data.update({"source": "easytier_cli", "updated_at": collected_at, "stale": False, "error": None})
        data["connectors"].update({
            "total": receiver_module.MAX_CONNECTOR_ITEMS + 1,
            "displayed_total": receiver_module.MAX_CONNECTOR_ITEMS, "truncated": True,
            "tcp_configured": True, "tcp_active": True,
            "items": [{"transport": "tcp", "address_family": "ipv4", "port": 11010, "status": "connected"}
                      for _ in range(receiver_module.MAX_CONNECTOR_ITEMS)],
        })
        data["traffic"].update({
            "samples_total": receiver_module.MAX_METRIC_SAMPLES + 1,
            "samples_displayed": receiver_module.MAX_METRIC_SAMPLES, "samples_truncated": True,
            "samples": [{"name": "safe_metric_%d" % index, "value": 1, "labels": {}}
                        for index in range(receiver_module.MAX_METRIC_SAMPLES)],
        })
        self.assertEqual(self.receiver._accept(None, self._body(data=data)), "accepted")

    def test_projection_rejects_inconsistent_collection_summaries(self):
        collected_at = self.now.isoformat(timespec="seconds").replace("+00:00", "Z")
        cases = ("connectors", "samples")
        for target in cases:
            with self.subTest(target=target):
                data = _empty_payload("healthy")
                data.update({"source": "easytier_cli", "updated_at": collected_at, "stale": False, "error": None})
                if target == "connectors":
                    data["connectors"]["items"] = [{
                        "transport": "tcp", "address_family": "ipv4", "port": 11010, "status": "connected",
                    }]
                else:
                    data["traffic"]["samples"] = [{"name": "safe_metric", "value": 1, "labels": {}}]
                with self.assertRaisesRegex(ValueError, "collection summary"):
                    self.receiver._accept(None, self._body(data=data))

        data = _empty_payload("healthy")
        data.update({"source": "easytier_cli", "updated_at": collected_at, "stale": False, "error": None})
        data["peers"]["direct"] = 1
        with self.assertRaisesRegex(ValueError, "peer counts"):
            self.receiver._accept(None, self._body(data=data))

        data = _empty_payload("healthy")
        data.update({"source": "easytier_cli", "updated_at": collected_at, "stale": False, "error": None})
        data["connectors"] = []
        with self.assertRaisesRegex(ValueError, "sections must be objects"):
            self.receiver._accept(None, self._body(data=data))

    def test_projection_requires_server_nested_sections_and_commands(self):
        collected_at = self.now.isoformat(timespec="seconds").replace("+00:00", "Z")
        mutations = (
            ("command_status", lambda data: data.update(command_status={})),
            ("node", lambda data: data["node"].pop("state")),
            ("connectors", lambda data: data["connectors"].pop("tcp_configured")),
        )
        for name, mutate in mutations:
            with self.subTest(section=name):
                data = _empty_payload("healthy")
                data.update({"source": "easytier_cli", "updated_at": collected_at, "stale": False, "error": None})
                mutate(data)
                with self.assertRaises(ValueError):
                    self.receiver._accept(None, self._body(data=data))

        data = _empty_payload("healthy")
        data.update({"source": "easytier_cli", "updated_at": collected_at, "stale": False, "error": None})
        data["command_status"]["node_info"] = {}
        with self.assertRaisesRegex(ValueError, "command status is missing"):
            self.receiver._accept(None, self._body(data=data))

    def test_projection_checks_server_leaf_types_and_network_values(self):
        collected_at = self.now.isoformat(timespec="seconds").replace("+00:00", "Z")
        peer = {
            "peer_id": None, "overlay_ipv4": None, "hostname": None, "version": None,
            "path_state": "direct", "transport": "udp", "address_family": "ipv4",
            "locally_initiated": False, "latency_ms": None, "loss_rate": None,
            "rx_bytes": 0, "tx_bytes": 0, "rx_packets": 0, "tx_packets": 0, "closed": False,
        }
        mutations = (
            ("node-state-type", lambda data: data["node"].update(state=7)),
            ("peer-path-state", lambda data: data["peers"].update(total=1, direct=1, items=[{**peer, "path_state": "connected"}]) or data["peers"].update(displayed_total=1)),
            ("listener", lambda data: data["node"].update(listeners=["tcp://127.0.0.1:0"])),
            ("proxy-cidr", lambda data: data["node"].update(proxy_cidrs=["0.0.0.0/0"])),
        )
        for name, mutate in mutations:
            with self.subTest(case=name):
                data = _empty_payload("healthy")
                data.update({"source": "easytier_cli", "updated_at": collected_at, "stale": False, "error": None})
                mutate(data)
                with self.assertRaises(ValueError):
                    self.receiver._accept(None, self._body(data=data))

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

    def test_state_binds_snapshot_to_reporter_credential_generation(self):
        self.receiver._accept(None, self._body())
        persisted = self.state_path.read_text(encoding="utf-8")
        self.assertNotIn("SYNTHETIC_REPORTER_TOKEN_VALUE_0123456789", persisted)
        self.assertEqual(json.loads(persisted)["credential_generation"], hashlib.sha256(self.receiver._token).hexdigest())
        self.token_path.write_text("ROTATED_REPORTER_TOKEN_VALUE_0123456789\n", encoding="ascii")
        self.token_path.chmod(0o600)
        rotated = EasyTierReportReceiver({**self.receiver.config}, clock=lambda: self.now.timestamp())
        self.assertIsNone(rotated.collect()["reporting"]["last_success_at"])
        self.assertEqual(rotated.collect()["reporting"]["last_attempt_status"], "credential_rotated")
        self.assertNotIn('"last_good":{', self.state_path.read_text(encoding="utf-8"))

    def test_credential_rotation_persistence_failure_fails_only_receiver_closed(self):
        self.receiver._accept(None, self._body())
        self.token_path.write_text("ROTATED_REPORTER_TOKEN_VALUE_0123456789\n", encoding="ascii")
        self.token_path.chmod(0o600)
        with patch.object(EasyTierReportReceiver, "_persist", side_effect=OSError("synthetic disk error")):
            unavailable = receiver_module.receiver_from_config(self.receiver.config)
        self.assertIsInstance(unavailable, receiver_module.UnavailableEasyTierReportReceiver)
        projection = unavailable.collect()
        self.assertEqual(projection["status"], "unavailable")
        self.assertEqual(projection["source"], "easytier_reporter")
        self.assertIsNone(projection.get("updated_at"))
        self.assertTrue(projection["stale"])
        self.assertNotIn("last_good", projection)
        self.assertIn('"last_good":{', self.state_path.read_text(encoding="utf-8"))

    def test_header_reader_rejects_long_and_aggregate_headers(self):
        long_line = BoundedHeaderReader(io.BytesIO(b"GET / HTTP/1.1\r\n" + b"X" * (receiver_module.MAX_HEADER_LINE_BYTES + 5)))
        long_line.readline()
        with self.assertRaises(Exception):
            long_line.readline()
        aggregate = BoundedHeaderReader(io.BytesIO((b"GET / HTTP/1.1\r\n" + b"X: y\r\n" * (receiver_module.MAX_HEADER_COUNT + 2) + b"\r\n")))
        with self.assertRaises(Exception):
            while aggregate.readline():
                pass

    def test_tls_handshake_is_bounded_before_request_processing_and_shutdown_closes_sockets(self):
        openssl = shutil.which("openssl")
        if not openssl:
            self.skipTest("openssl command is unavailable")
        cert = Path(self.temp.name) / "receiver-cert.pem"
        key = Path(self.temp.name) / "receiver-key.pem"
        subprocess.run([
            openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
            "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1",
            "-keyout", str(key), "-out", str(cert),
        ], check=True, capture_output=True, timeout=20)
        key.chmod(0o600)
        config = {**self.receiver.config, "listen_host": "127.0.0.1", "listen_port": 0,
                  "certificate_file": str(cert), "private_key_file": str(key)}
        server = EasyTierReportReceiver(config, clock=lambda: self.now.timestamp())
        with patch.object(receiver_module, "MAX_CONNECTIONS", 1), \
             patch.object(receiver_module, "TLS_HANDSHAKE_TIMEOUT_SECONDS", 0.15), \
             patch.object(receiver_module, "REQUEST_IO_TIMEOUT_SECONDS", 0.15), \
             patch.object(receiver_module, "MAX_CONNECTION_SECONDS", 0.8):
            server.start()
            address = server._server.server_address

            def wait_for_active_sockets(expected):
                deadline = time.monotonic() + 2
                while time.monotonic() < deadline:
                    with server._server._active_lock:
                        if len(server._server._active_sockets) == expected:
                            return
                    time.sleep(0.01)
                with server._server._active_lock:
                    self.assertEqual(len(server._server._active_sockets), expected)

            stalled = socket.create_connection(address, timeout=2)
            time.sleep(0.03)
            rejected = socket.create_connection(address, timeout=2)
            rejected.settimeout(1)
            self.assertEqual(rejected.recv(1), b"")
            rejected.close()
            stalled.settimeout(1)
            self.assertEqual(stalled.recv(1), b"")
            stalled.close()
            context = ssl.create_default_context()
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
            with context.wrap_socket(socket.create_connection(address, timeout=2), server_hostname="localhost") as client:
                body = self._body()
                request = (f"POST {receiver_module.REPORT_PATH} HTTP/1.1\r\nHost: localhost\r\n"
                           f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n"
                           f"Authorization: Bearer SYNTHETIC_REPORTER_TOKEN_VALUE_0123456789\r\nConnection: close\r\n\r\n").encode() + body
                client.sendall(request)
                response = client.recv(2048)
                self.assertIn(b"200 OK", response)
            wait_for_active_sockets(0)
            with context.wrap_socket(socket.create_connection(address, timeout=2), server_hostname="localhost") as unauthorized:
                body = self._body()
                request = (f"POST {receiver_module.REPORT_PATH} HTTP/1.1\r\nHost: localhost\r\n"
                           f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n"
                           "Authorization: Bearer INVALID_SYNTHETIC_TOKEN\r\nConnection: close\r\n\r\n").encode() + body
                unauthorized.sendall(request)
                response = unauthorized.recv(2048)
                self.assertIn(b"401 Unauthorized", response)
            wait_for_active_sockets(0)
            with context.wrap_socket(socket.create_connection(address, timeout=2), server_hostname="localhost") as body_stall:
                body = self._body()
                headers = (f"POST {receiver_module.REPORT_PATH} HTTP/1.1\r\nHost: localhost\r\n"
                           f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n"
                           "Authorization: Bearer SYNTHETIC_REPORTER_TOKEN_VALUE_0123456789\r\n\r\n").encode()
                body_stall.settimeout(1)
                body_stall.sendall(headers + body[:1])
                time.sleep(0.25)
                response = body_stall.recv(1024)
                self.assertTrue(not response or b"503" in response)
            with patch.object(receiver_module, "MAX_CONNECTION_SECONDS", 0.18):
                with context.wrap_socket(socket.create_connection(address, timeout=2), server_hostname="localhost") as total_stall:
                    # The accepted socket has a short absolute deadline independent
                    # of the request-I/O timeout.
                    total_stall.sendall(b"P")
                    time.sleep(0.3)
                    total_stall.settimeout(1)
                    self.assertEqual(total_stall.recv(1), b"")
            idle = socket.create_connection(address, timeout=2)
            time.sleep(0.03)
            server.stop()
            idle.settimeout(1)
            self.assertEqual(idle.recv(1), b"")
            idle.close()
            self.assertFalse(server._server)


if __name__ == "__main__":
    unittest.main()
