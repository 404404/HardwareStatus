"""Bounded HTTPS receiver for module-scoped Virtual Client Reporter snapshots.

Only the EasyTier read-only projection is accepted. The receiver has no
Device-v2 token, Registry access, command execution, or management routes.
"""

from __future__ import annotations

import copy
import datetime as dt
import hashlib
import http.client
import hmac
import http.server
import json
import math
import os
import re
import secrets
import ssl
import stat
import tempfile
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from secure_file import SecureFileError, secure_read_bounded_regular_file


REPORT_PATH = "/api/v1/reports/easytier"
MAX_BODY_BYTES = 64 * 1024
MAX_STATE_BYTES = 1024 * 1024
MAX_HEADER_LINE_BYTES = 8192
MAX_HEADER_BYTES = 16 * 1024
MAX_HEADER_COUNT = 48
TLS_HANDSHAKE_TIMEOUT_SECONDS = 5
REQUEST_IO_TIMEOUT_SECONDS = 5
MAX_CONNECTION_SECONDS = 20
MAX_CONNECTIONS = 4
MAX_FUTURE_SKEW_SECONDS = 30
MAX_REPORT_AGE_SECONDS = 3600
MAX_TREE_NODES = 5000
MAX_TREE_DEPTH = 12
MAX_SAFE_INTEGER = 9007199254740991
STATUSES = {"healthy", "degraded", "unavailable", "stale", "unsupported_version", "invalid_data"}
REPORT_ID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
SECRET_VALUE_RE = re.compile(r"(?i)(?:bearer\s+\S+|authorization\s*:|(?:network_)?secret\s*[:=]|(?:api[_-]?key|password|token)\s*[:=])")

_ALLOWED_KEYS = {
    "status", "source", "node", "peers", "routes", "connectors", "traffic", "command_status", "updated_at", "stale", "error", "reporting",
    "state", "instance_name", "network_name", "version", "peer_id", "overlay_ipv4", "proxy_cidrs", "administrative_role", "hostname", "inst_id", "listeners", "stun_info", "schema_compatibility",
    "udp_nat_type", "tcp_nat_type", "public_ips", "last_update_time",
    "total", "displayed_total", "truncated", "direct", "relay", "unknown_path", "ipv6_udp_direct", "items",
    "path_state", "transport", "address_family", "locally_initiated", "latency_ms", "loss_rate", "rx_bytes", "tx_bytes", "rx_packets", "tx_packets", "closed", "cost", "established_tunnels", "nat_type", "rx_display", "tx_display",
    "next_hop_peer_id", "path_latency_ms", "is_local", "proxy_cidrs",
    "tcp_configured", "tcp_active", "tcp_listener_available", "url", "endpoint", "port", "raw_status",
    "bytes_rx", "bytes_tx", "bytes_forwarded", "packets_rx", "packets_tx", "rx_bps", "tx_bps", "by_instance", "by_instance_total", "by_instance_displayed", "by_instance_truncated", "samples", "samples_total", "samples_displayed", "samples_truncated", "from_instance_id", "to_instance_id", "name", "value", "labels",
    "node_info", "peer_list", "route_list", "connector_list", "stats_show", "last_success_at", "collected_at", "duration_ms", "code", "message", "retryable", "http_status",
    "schema_version", "module", "site_id", "source_id", "report_id", "received_at", "last_attempt_at", "last_success_at", "last_attempt_status", "stale_after_seconds",
}


class BoundedHeaderReader:
    """Limit HTTP header line/count/aggregate bytes before parsing values."""

    def __init__(self, stream):
        self._stream = stream
        self._header_bytes = 0
        self._header_lines = 0
        self._in_headers = True

    def readline(self, size=-1):
        if self._in_headers:
            limit = MAX_HEADER_LINE_BYTES + 1
            if isinstance(size, int) and size >= 0:
                limit = min(limit, size)
            line = self._stream.readline(limit)
            self._header_bytes += len(line)
            self._header_lines += 1
            if len(line) > MAX_HEADER_LINE_BYTES:
                raise http.client.LineTooLong("Reporter header line exceeds limit")
            if self._header_bytes > MAX_HEADER_BYTES or self._header_lines > MAX_HEADER_COUNT:
                raise http.client.HTTPException("Reporter headers exceed limits")
            if line in (b"\r\n", b"\n", b""):
                self._in_headers = False
            return line
        return self._stream.readline(size)

    def read(self, size=-1):
        return self._stream.read(size)

    def close(self):
        return self._stream.close()

    def __getattr__(self, name):
        return getattr(self._stream, name)


class CredentialRevocationPersistenceError(RuntimeError):
    """Credential rotation could not be durably separated from an old cache."""


def _close_connection(connection):
    try:
        connection.shutdown(2)
    except OSError:
        pass
    try:
        connection.close()
    except OSError:
        pass


def _strict_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def _reject_constant(_value):
    raise ValueError("non-finite JSON number")


def _timestamp(value: Any) -> dt.datetime:
    if not isinstance(value, str) or len(value) > 40 or not value.endswith("Z"):
        raise ValueError("invalid timestamp")
    try:
        parsed = dt.datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as exc:
        raise ValueError("invalid timestamp") from exc
    if parsed.tzinfo is None:
        raise ValueError("invalid timestamp")
    return parsed.astimezone(dt.timezone.utc)


def _validate_tree(value: Any, *, depth: int = 0, budget: list[int] | None = None) -> None:
    if budget is None:
        budget = [MAX_TREE_NODES]
    budget[0] -= 1
    if budget[0] < 0 or depth > MAX_TREE_DEPTH:
        raise ValueError("EasyTier report exceeds structural limits")
    if isinstance(value, dict):
        if len(value) > 128:
            raise ValueError("EasyTier object exceeds field limit")
        for key, child in value.items():
            if not isinstance(key, str) or key not in _ALLOWED_KEYS:
                raise ValueError("EasyTier report contains an unknown field")
            lowered = key.lower()
            if any(marker in lowered for marker in ("token", "secret", "password", "command_line", "stderr", "raw")) or lowered == "config":
                raise ValueError("EasyTier report contains a forbidden field")
            _validate_tree(child, depth=depth + 1, budget=budget)
    elif isinstance(value, list):
        if len(value) > 256:
            raise ValueError("EasyTier list exceeds item limit")
        for child in value:
            _validate_tree(child, depth=depth + 1, budget=budget)
    elif isinstance(value, str):
        if len(value) > 256 or any(ord(char) < 0x20 and char not in "\t" for char in value) or "\x7f" in value:
            raise ValueError("EasyTier text is invalid")
        if SECRET_VALUE_RE.search(value):
            raise ValueError("EasyTier text contains credential-like data")
    elif isinstance(value, bool) or value is None:
        return
    elif isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("EasyTier number is invalid")
        if value < 0 or value > MAX_SAFE_INTEGER:
            raise ValueError("EasyTier number is outside bounds")
    else:
        raise ValueError("EasyTier report contains an unsupported value")


def _validate_easy_tier_data(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("EasyTier data must be an object")
    required = {"status", "source", "node", "peers", "routes", "connectors", "traffic", "command_status", "updated_at", "stale", "error"}
    if not required.issubset(data) or "reporting" in data or set(data) - (_ALLOWED_KEYS - {"schema_version", "module", "site_id", "source_id", "report_id", "received_at", "last_attempt_at", "last_success_at", "last_attempt_status", "stale_after_seconds", "reporting"}):
        raise ValueError("EasyTier data fields do not match the module contract")
    if data.get("source") not in {"easytier_cli", "easytier_reporter", "unavailable"}:
        raise ValueError("EasyTier source is invalid")
    if data.get("status") not in STATUSES or not isinstance(data.get("stale"), bool):
        raise ValueError("EasyTier status is invalid")
    _validate_tree(data)
    return copy.deepcopy(data)


def _read_token(path: str) -> bytes:
    try:
        token = secure_read_bounded_regular_file(path, 4096).strip()
    except SecureFileError as exc:
        raise ValueError("Reporter token is unavailable") from exc
    if not 32 <= len(token) <= 4096 or any(byte < 0x21 or byte > 0x7e for byte in token):
        raise ValueError("Reporter token is invalid")
    return token


def _safe_certificate_file(path: str, *, private: bool) -> None:
    try:
        info = os.lstat(path)
    except OSError as exc:
        raise ValueError("Receiver TLS file is unavailable") from exc
    if not stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode):
        raise ValueError("Receiver TLS file is invalid")
    if private and (info.st_mode & 0o077):
        raise ValueError("Receiver private key permissions are too broad")


def _parse_report(body: bytes, *, site_id: str, source_id: str, now: dt.datetime) -> dict[str, Any]:
    try:
        report = json.loads(body.decode("utf-8"), object_pairs_hook=_strict_object, parse_constant=_reject_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError("Reporter body is invalid") from exc
    required = {"schema_version", "module", "site_id", "source_id", "report_id", "collected_at", "status", "data"}
    if not isinstance(report, dict) or set(report) != required:
        raise ValueError("Reporter fields do not match the contract")
    if report["schema_version"] != 1 or report["module"] != "easytier":
        raise ValueError("Reporter version or module is invalid")
    if report["site_id"] != site_id or report["source_id"] != source_id:
        raise PermissionError("Reporter scope mismatch")
    if not isinstance(report["report_id"], str) or not REPORT_ID_RE.fullmatch(report["report_id"]):
        raise ValueError("Reporter ID is invalid")
    collected_at = _timestamp(report["collected_at"])
    age = (now - collected_at).total_seconds()
    if age < -MAX_FUTURE_SKEW_SECONDS or age > MAX_REPORT_AGE_SECONDS:
        raise ValueError("Reporter timestamp is outside the accepted window")
    if report["status"] not in STATUSES:
        raise ValueError("Reporter status is invalid")
    if report["status"] in {"healthy", "degraded"}:
        report["data"] = _validate_easy_tier_data(report["data"])
        if (
            report["data"].get("updated_at") is None
            or report["data"].get("status") != report["status"]
            or report["data"].get("source") != "easytier_cli"
        ):
            raise ValueError("Successful EasyTier report data is inconsistent")
    elif report["data"] is not None:
        raise ValueError("Failed EasyTier reports must not include data")
    return report


class EasyTierReportReceiver:
    """A persistent cache and TLS endpoint scoped to one site/source pair."""

    def __init__(self, config: dict[str, Any], *, clock=time.time):
        self.config = dict(config)
        self.clock = clock
        self.site_id = self.config["site_id"]
        self.source_id = self.config["source_id"]
        self.source = "easytier_reporter"
        self.stale_seconds = self.config["stale_seconds"]
        self.state_file = self.config["state_file"]
        self._token = _read_token(self.config["reporter_token_file"])
        self._credential_generation = hashlib.sha256(self._token).hexdigest()
        self._lock = threading.RLock()
        self._request_times: list[float] = []
        self._auth_failures: list[float] = []
        self._blocked_until = 0.0
        self._state = self._load_state()
        self._server = None
        self._thread = None

    @classmethod
    def from_config(cls, config):
        return cls(config)

    def _load_state(self):
        def empty(status):
            return {
                "schema_version": 1, "site_id": self.site_id, "source_id": self.source_id,
                "credential_generation": self._credential_generation,
                "last_good": None, "last_attempt_at": None,
                "last_attempt_collected_at": None, "last_attempt_status": status,
                "seen_reports": [],
            }
        try:
            os.lstat(self.state_file)
        except FileNotFoundError:
            return empty("never_received")
        except OSError:
            return empty("invalid_state")
        try:
            raw = secure_read_bounded_regular_file(self.state_file, MAX_STATE_BYTES)
            state = json.loads(raw.decode("utf-8"), object_pairs_hook=_strict_object, parse_constant=_reject_constant)
            if not isinstance(state, dict) or state.get("schema_version") != 1 or state.get("site_id") != self.site_id or state.get("source_id") != self.source_id:
                return empty("invalid_state")
            if not isinstance(state.get("credential_generation"), str) or not hmac.compare_digest(state["credential_generation"], self._credential_generation):
                # Persist the empty generation now so a later credential rollback
                # cannot resurrect the snapshot associated with an older secret.
                revoked = empty("credential_rotated")
                try:
                    self._persist(revoked)
                except OSError as exc:
                    # Do not start a receiver while an older durable snapshot can
                    # be revived by restoring the previous Reporter credential.
                    raise CredentialRevocationPersistenceError(
                        "Reporter credential rotation could not be persisted"
                    ) from exc
                return revoked
            good = state.get("last_good")
            if good is not None:
                if not isinstance(good, dict) or good.get("source_id") != self.source_id or good.get("site_id") != self.site_id:
                    raise ValueError("persisted Reporter scope mismatch")
                _validate_easy_tier_data(good.get("data"))
                _timestamp(good.get("collected_at"))
            seen = state.get("seen_reports", [])
            if not isinstance(seen, list) or len(seen) > 128:
                raise ValueError("persisted Reporter replay state is invalid")
            for entry in seen:
                if not isinstance(entry, dict) or set(entry) != {"report_id", "digest"} or not isinstance(entry["report_id"], str) or not REPORT_ID_RE.fullmatch(entry["report_id"]) or not isinstance(entry["digest"], str) or not re.fullmatch(r"[0-9a-f]{64}", entry["digest"]):
                    raise ValueError("persisted Reporter replay item is invalid")
            if state.get("last_attempt_collected_at") is not None:
                _timestamp(state["last_attempt_collected_at"])
            if state.get("last_attempt_at") is not None:
                _timestamp(state["last_attempt_at"])
            if state.get("last_attempt_status") not in STATUSES | {"never_received", "invalid_state", "credential_rotated"}:
                raise ValueError("persisted Reporter status is invalid")
            state["credential_generation"] = self._credential_generation
            return state
        except FileNotFoundError:
            pass
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError, SecureFileError):
            # Damaged state never becomes telemetry. A later valid report may
            # safely replace it atomically while the error remains observable.
            return empty("invalid_state")
        return empty("never_received")

    def _persist(self, state):
        path = Path(self.state_file)
        parent = path.parent
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if parent.is_symlink() or not parent.is_dir():
            raise OSError("unsafe Reporter state directory")
        fd, temporary = tempfile.mkstemp(prefix=".easytier-reporter-", dir=str(parent))
        try:
            os.fchmod(fd, 0o600)
            payload = json.dumps(state, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
            if len(payload) > MAX_STATE_BYTES:
                raise OSError("Reporter state exceeds size limit")
            with os.fdopen(fd, "wb", closefd=True) as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
            directory_fd = os.open(parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except Exception:
            try:
                os.close(fd)
            except OSError:
                pass
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise

    def _auth_allowed(self):
        now = self.clock()
        return now >= self._blocked_until

    def _auth_failed(self):
        now = self.clock()
        self._auth_failures = [stamp for stamp in self._auth_failures if now - stamp < 60]
        self._auth_failures.append(now)
        if len(self._auth_failures) >= 5:
            self._blocked_until = now + 30

    def _accept(self, report, raw_body):
        now = dt.datetime.fromtimestamp(self.clock(), dt.timezone.utc)
        report = _parse_report(raw_body, site_id=self.site_id, source_id=self.source_id, now=now)
        canonical = json.dumps(report, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
        digest = hashlib.sha256(canonical).hexdigest()
        with self._lock:
            seen = self._state.get("seen_reports", [])
            for item in seen:
                if item["report_id"] == report["report_id"]:
                    if hmac.compare_digest(item["digest"], digest):
                        return "duplicate"
                    raise FileExistsError("report ID conflicts with prior content")
            previous_attempt = self._state.get("last_attempt_collected_at")
            if previous_attempt is not None and _timestamp(report["collected_at"]) <= _timestamp(previous_attempt):
                raise FileExistsError("report is older than the last accepted snapshot")
            now_text = now.isoformat(timespec="seconds").replace("+00:00", "Z")
            state = copy.deepcopy(self._state)
            state["last_attempt_at"] = now_text
            state["last_attempt_collected_at"] = report["collected_at"]
            state["last_attempt_status"] = report["status"]
            state["seen_reports"] = (seen + [{"report_id": report["report_id"], "digest": digest}])[-128:]
            if report["status"] in {"healthy", "degraded"}:
                state["last_good"] = {
                    "site_id": self.site_id, "source_id": self.source_id,
                    "report_id": report["report_id"], "collected_at": report["collected_at"],
                    "received_at": now_text, "data": report["data"],
                }
            self._persist(state)
            self._state = state
        return "accepted"

    def _tls_context(self):
        certificate = self.config["certificate_file"]
        private_key = self.config["private_key_file"]
        _safe_certificate_file(certificate, private=False)
        _safe_certificate_file(private_key, private=True)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(certificate, private_key)
        ca_file = self.config.get("client_ca_file")
        if ca_file:
            _safe_certificate_file(ca_file, private=False)
            context.load_verify_locations(cafile=ca_file)
            context.verify_mode = ssl.CERT_REQUIRED
        return context

    def start(self):
        if self._server is not None:
            return
        receiver = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def setup(self):
                super().setup()
                self.rfile = BoundedHeaderReader(self.rfile)

            def log_message(self, _format, *args):
                return

            def _reply(self, status, body=b"{}"):
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()
                try:
                    self.wfile.write(body)
                except OSError:
                    pass
                self.close_connection = True

            def do_POST(self):
                if self.path != REPORT_PATH:
                    self._reply(404)
                    return
                with receiver._lock:
                    if not receiver._auth_allowed():
                        self._reply(429)
                        return
                if self.headers.get("Transfer-Encoding") or self.headers.get_content_type() != "application/json":
                    self._reply(400)
                    return
                if len(self.headers.get_all("Content-Length", [])) != 1:
                    self._reply(400)
                    return
                try:
                    length = int(self.headers.get("Content-Length", ""))
                except ValueError:
                    self._reply(400)
                    return
                if length < 1 or length > MAX_BODY_BYTES:
                    self._reply(413 if length > MAX_BODY_BYTES else 400)
                    return
                auth = self.headers.get("Authorization", "")
                supplied = auth[7:].encode("ascii", "ignore") if auth.startswith("Bearer ") else b""
                if not hmac.compare_digest(receiver._token, supplied):
                    with receiver._lock:
                        receiver._auth_failed()
                    self._reply(401)
                    return
                now_mono = receiver.clock()
                with receiver._lock:
                    receiver._request_times = [stamp for stamp in receiver._request_times if now_mono - stamp < 60]
                    if len(receiver._request_times) >= 12:
                        self._reply(429)
                        return
                    receiver._request_times.append(now_mono)
                try:
                    body = self.rfile.read(length)
                    if len(body) != length:
                        self._reply(400)
                        return
                    result = receiver._accept(None, body)
                    self._reply(200, (json.dumps({"accepted": True, "duplicate": result == "duplicate"}, separators=(",", ":"))).encode())
                except PermissionError:
                    self._reply(403)
                except FileExistsError:
                    self._reply(409)
                except OSError:
                    self._reply(503)
                except (TypeError, ValueError):
                    self._reply(400)

            def do_GET(self):
                self._reply(404)

            def do_PUT(self):
                self._reply(405)

            def do_DELETE(self):
                self._reply(405)

        class BoundedServer(http.server.ThreadingHTTPServer):
            daemon_threads = False
            request_queue_size = 8

            def __init__(self, address, handler):
                self._slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
                self._active_lock = threading.Lock()
                self._active_sockets = set()
                self._context = receiver._tls_context()
                super().__init__(address, handler)

            def process_request(self, request, client_address):
                if not self._slots.acquire(blocking=False):
                    self.shutdown_request(request)
                    return
                with self._active_lock:
                    self._active_sockets.add(request)
                try:
                    super().process_request(request, client_address)
                except Exception:
                    with self._active_lock:
                        self._active_sockets.discard(request)
                    self._slots.release()
                    self.shutdown_request(request)
                    raise

            def process_request_thread(self, request, client_address):
                started = time.monotonic()
                wrapped = None
                timer = None
                try:
                    request.settimeout(TLS_HANDSHAKE_TIMEOUT_SECONDS)
                    wrapped = self._context.wrap_socket(
                        request, server_side=True, do_handshake_on_connect=False
                    )
                    with self._active_lock:
                        self._active_sockets.discard(request)
                        self._active_sockets.add(wrapped)
                    remaining = max(0.001, MAX_CONNECTION_SECONDS - (time.monotonic() - started))
                    timer = threading.Timer(remaining, _close_connection, (wrapped,))
                    timer.daemon = True
                    timer.start()
                    wrapped.settimeout(TLS_HANDSHAKE_TIMEOUT_SECONDS)
                    wrapped.do_handshake()
                    if time.monotonic() - started >= MAX_CONNECTION_SECONDS:
                        raise TimeoutError("Reporter connection deadline exceeded")
                    wrapped.settimeout(REQUEST_IO_TIMEOUT_SECONDS)
                    super().process_request_thread(wrapped, client_address)
                    wrapped = None  # ThreadingMixIn's base method has closed it.
                except (OSError, ssl.SSLError, TimeoutError):
                    # If TLS wrapping itself failed, `request` is still the only
                    # owned socket; otherwise close the SSLSocket wrapper.
                    self.shutdown_request(wrapped if wrapped is not None else request)
                finally:
                    if timer is not None:
                        timer.cancel()
                    with self._active_lock:
                        self._active_sockets.discard(request)
                        if wrapped is not None:
                            self._active_sockets.discard(wrapped)
                    self._slots.release()

            def close_active_connections(self):
                with self._active_lock:
                    sockets = tuple(self._active_sockets)
                    self._active_sockets.clear()
                for active in sockets:
                    _close_connection(active)

        server = BoundedServer((self.config["listen_host"], self.config["listen_port"]), Handler)
        self._server = server
        self._thread = threading.Thread(target=server.serve_forever, name="easytier-reporter-receiver", daemon=True)
        self._thread.start()

    def stop(self):
        server, thread = self._server, self._thread
        if server is None:
            return
        server.shutdown()
        server.close_active_connections()
        server.server_close()
        if thread is not None:
            thread.join(timeout=5)
        self._server = None
        self._thread = None

    def collect(self):
        from easytier_collector import _empty_payload, _error

        now = dt.datetime.fromtimestamp(self.clock(), dt.timezone.utc)
        with self._lock:
            state = copy.deepcopy(self._state)
        last_good = state.get("last_good")
        if last_good is None:
            result = _empty_payload("unavailable", _error("command_failed", "easytier_reporter"))
            result["error"]["message"] = "EasyTier Reporter has not provided a valid snapshot"
            result["source"] = "easytier_reporter"
            result["reporting"] = {
                "source_id": self.source_id, "report_id": None, "received_at": None,
                "last_attempt_at": state.get("last_attempt_at"), "last_success_at": None,
                "last_attempt_status": state.get("last_attempt_status"), "stale_after_seconds": self.stale_seconds,
            }
            return result
        result = copy.deepcopy(last_good["data"])
        age = (now - _timestamp(last_good["collected_at"])).total_seconds()
        is_stale = age > self.stale_seconds
        result["source"] = "easytier_reporter"
        result["stale"] = is_stale
        if is_stale and result.get("status") in {"healthy", "degraded"}:
            result["status"] = "stale"
        result["reporting"] = {
            "source_id": self.source_id, "report_id": last_good["report_id"],
            "received_at": last_good["received_at"], "last_attempt_at": state.get("last_attempt_at"),
            "last_success_at": last_good["collected_at"], "last_attempt_status": state.get("last_attempt_status"),
            "stale_after_seconds": self.stale_seconds,
        }
        return result


class UnavailableEasyTierReportReceiver:
    """Fail-soft module placeholder when Reporter material cannot be opened."""

    source = "easytier_reporter"

    def start(self):
        return None

    def stop(self):
        return None

    def collect(self):
        from easytier_collector import _error, not_configured_easytier

        result = not_configured_easytier()
        result.update({
            "status": "unavailable",
            "source": self.source,
            "error": _error("command_failed", "easytier_reporter"),
        })
        return result


def receiver_from_config(config):
    try:
        return EasyTierReportReceiver.from_config(config)
    except CredentialRevocationPersistenceError:
        # Fail only this optional data source closed; other Client domains keep running.
        return UnavailableEasyTierReportReceiver()
    except (OSError, ValueError, SecureFileError):
        # Invalid/missing Reporter material is a module-level unavailable
        # state, not a reason to stop the site's independent Client domains.
        return UnavailableEasyTierReportReceiver()

