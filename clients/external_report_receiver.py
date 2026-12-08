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
import ipaddress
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
# Keep the externally received projection within the Server's displayed-detail
# bounds so accepted snapshots are also decodable by Device v2.
MAX_CONNECTOR_ITEMS = 16
MAX_METRIC_SAMPLES = 64
MAX_REPORTED_COLLECTION_TOTAL = 256
STATUSES = {"healthy", "degraded", "unavailable", "stale", "unsupported_version", "invalid_data"}
REPORT_ID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
METRIC_LABEL_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
METRIC_SAMPLE_NAME_RE = re.compile(r"^[a-z0-9_]{1,64}$")
SECRET_VALUE_RE = re.compile(
    r"(?i)(?:authorization\s*:|\bbearer\s+\S+|"
    r"(?:api[_-]?key|apikey|access[_-]?token|refresh[_-]?token|password|passwd|secret|credential|token)\s*[:=]|"
    r"--(?:token|password)(?:=|\s+)|[?&](?:api[_-]?key|key|token|password)=|(?:^|/)\.env(?:$|[./]))"
)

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

_OBJECT_FIELD_CONTRACTS = {
    (): ({"status", "source", "node", "peers", "routes", "connectors", "traffic", "command_status", "updated_at", "stale", "error"},
         {"status", "source", "node", "peers", "routes", "connectors", "traffic", "command_status", "updated_at", "stale", "error"}),
    ("node",): ({"state", "instance_name", "network_name", "version", "peer_id"},
                 {"state", "instance_name", "network_name", "version", "peer_id", "overlay_ipv4", "proxy_cidrs", "administrative_role", "hostname", "inst_id", "listeners", "stun_info", "schema_compatibility"}),
    ("node", "stun_info"): (set(), {"udp_nat_type", "tcp_nat_type", "public_ips", "last_update_time"}),
    ("peers",): ({"total", "direct", "relay", "unknown_path"},
                  {"total", "displayed_total", "truncated", "direct", "relay", "unknown_path", "ipv6_udp_direct", "items"}),
    ("peers", "items"): ({"peer_id", "overlay_ipv4", "hostname", "version", "path_state", "transport", "address_family", "locally_initiated", "latency_ms", "loss_rate", "rx_bytes", "tx_bytes", "rx_packets", "tx_packets", "closed"},
                           {"peer_id", "overlay_ipv4", "hostname", "version", "path_state", "transport", "address_family", "locally_initiated", "latency_ms", "loss_rate", "rx_bytes", "tx_bytes", "rx_packets", "tx_packets", "closed", "cost", "established_tunnels", "nat_type", "rx_display", "tx_display"}),
    ("routes",): ({"total"}, {"total", "items", "displayed_total", "truncated"}),
    ("routes", "items"): ({"peer_id", "overlay_ipv4", "hostname", "version", "next_hop_peer_id", "cost", "path_latency_ms", "proxy_cidrs", "path_state", "is_local"},
                            {"peer_id", "overlay_ipv4", "hostname", "version", "next_hop_peer_id", "cost", "path_latency_ms", "proxy_cidrs", "path_state", "is_local"}),
    ("connectors",): ({"total", "tcp_configured", "tcp_active"},
                       {"total", "displayed_total", "truncated", "tcp_configured", "tcp_active", "tcp_listener_available", "items"}),
    ("connectors", "items"): ({"transport", "address_family", "port", "status"},
                                {"url", "endpoint", "transport", "address_family", "port", "raw_status", "status"}),
    ("traffic",): ({"bytes_rx", "bytes_tx", "bytes_forwarded"},
                    {"bytes_rx", "bytes_tx", "bytes_forwarded", "packets_rx", "packets_tx", "rx_bps", "tx_bps", "by_instance", "by_instance_total", "by_instance_displayed", "by_instance_truncated", "samples", "samples_total", "samples_displayed", "samples_truncated"}),
    ("traffic", "by_instance"): (set(), {"network_name", "from_instance_id", "to_instance_id", "bytes_rx", "bytes_tx", "packets_rx", "packets_tx"}),
    ("traffic", "samples"): ({"name", "value", "labels"}, {"name", "value", "labels"}),
    ("command_status",): ({"node_info", "peer_list", "route_list", "connector_list", "stats_show"},
                            {"node_info", "peer_list", "route_list", "connector_list", "stats_show"}),
    ("command_status", "node_info"): ({"status", "error"}, {"status", "last_success_at", "collected_at", "duration_ms", "error"}),
    ("command_status", "peer_list"): ({"status", "error"}, {"status", "last_success_at", "collected_at", "duration_ms", "error"}),
    ("command_status", "route_list"): ({"status", "error"}, {"status", "last_success_at", "collected_at", "duration_ms", "error"}),
    ("command_status", "connector_list"): ({"status", "error"}, {"status", "last_success_at", "collected_at", "duration_ms", "error"}),
    ("command_status", "stats_show"): ({"status", "error"}, {"status", "last_success_at", "collected_at", "duration_ms", "error"}),
    ("error",): ({"code", "message", "source"}, {"code", "message", "source", "retryable", "http_status"}),
    ("command_status", "node_info", "error"): ({"code", "message", "source"}, {"code", "message", "source", "retryable", "http_status"}),
    ("command_status", "peer_list", "error"): ({"code", "message", "source"}, {"code", "message", "source", "retryable", "http_status"}),
    ("command_status", "route_list", "error"): ({"code", "message", "source"}, {"code", "message", "source", "retryable", "http_status"}),
    ("command_status", "connector_list", "error"): ({"code", "message", "source"}, {"code", "message", "source", "retryable", "http_status"}),
    ("command_status", "stats_show", "error"): ({"code", "message", "source"}, {"code", "message", "source", "retryable", "http_status"}),
}

_OBJECT_FIELD_TYPES = {
    (): {"status": "string", "source": "string", "node": "object", "peers": "object", "routes": "object", "connectors": "object", "traffic": "object", "command_status": "object", "updated_at": "nullable_string", "stale": "boolean", "error": "nullable_object"},
    ("node",): {"state": "string", "instance_name": "nullable_string", "network_name": "nullable_string", "version": "nullable_string", "peer_id": "nullable_string", "overlay_ipv4": "nullable_string", "proxy_cidrs": "array", "administrative_role": "nullable_string", "hostname": "nullable_string", "inst_id": "nullable_string", "listeners": "array", "stun_info": "object", "schema_compatibility": "string"},
    ("node", "stun_info"): {"udp_nat_type": "nullable_string", "tcp_nat_type": "nullable_string", "public_ips": "array", "last_update_time": "nullable_string"},
    ("peers",): {"total": "integer", "displayed_total": "integer", "truncated": "boolean", "direct": "integer", "relay": "integer", "unknown_path": "integer", "ipv6_udp_direct": "nullable_boolean", "items": "array"},
    ("peers", "items"): {"peer_id": "nullable_string", "overlay_ipv4": "nullable_string", "hostname": "nullable_string", "version": "nullable_string", "path_state": "string", "transport": "string", "address_family": "string", "locally_initiated": "boolean", "latency_ms": "nullable_number", "loss_rate": "nullable_number", "rx_bytes": "integer", "tx_bytes": "integer", "rx_packets": "integer", "tx_packets": "integer", "closed": "boolean", "cost": "nullable_string", "established_tunnels": "array", "nat_type": "nullable_string", "rx_display": "nullable_string", "tx_display": "nullable_string"},
    ("routes",): {"total": "integer", "items": "array", "displayed_total": "integer", "truncated": "boolean"},
    ("routes", "items"): {"peer_id": "nullable_string", "overlay_ipv4": "nullable_string", "hostname": "nullable_string", "version": "nullable_string", "next_hop_peer_id": "nullable_string", "cost": "nullable_integer", "path_latency_ms": "nullable_number", "proxy_cidrs": "array", "path_state": "string", "is_local": "boolean"},
    ("connectors",): {"total": "integer", "displayed_total": "integer", "truncated": "boolean", "tcp_configured": "boolean", "tcp_active": "boolean", "tcp_listener_available": "nullable_boolean", "items": "array"},
    ("connectors", "items"): {"url": "nullable_string", "endpoint": "nullable_string", "transport": "string", "address_family": "string", "port": "nullable_integer", "raw_status": "nullable_integer", "status": "string"},
    ("traffic",): {"bytes_rx": "integer", "bytes_tx": "integer", "bytes_forwarded": "integer", "packets_rx": "integer", "packets_tx": "integer", "rx_bps": "nullable_number", "tx_bps": "nullable_number", "by_instance": "array", "by_instance_total": "integer", "by_instance_displayed": "integer", "by_instance_truncated": "boolean", "samples": "array", "samples_total": "integer", "samples_displayed": "integer", "samples_truncated": "boolean"},
    ("traffic", "by_instance"): {"network_name": "nullable_string", "from_instance_id": "nullable_string", "to_instance_id": "nullable_string", "bytes_rx": "nullable_integer", "bytes_tx": "nullable_integer", "packets_rx": "nullable_integer", "packets_tx": "nullable_integer"},
    ("traffic", "samples"): {"name": "string", "value": "integer", "labels": "object"},
    ("command_status",): {"node_info": "object", "peer_list": "object", "route_list": "object", "connector_list": "object", "stats_show": "object"},
    ("command_status", "node_info"): {"status": "string", "last_success_at": "nullable_string", "collected_at": "nullable_string", "duration_ms": "nullable_integer", "error": "nullable_object"},
    ("command_status", "peer_list"): {"status": "string", "last_success_at": "nullable_string", "collected_at": "nullable_string", "duration_ms": "nullable_integer", "error": "nullable_object"},
    ("command_status", "route_list"): {"status": "string", "last_success_at": "nullable_string", "collected_at": "nullable_string", "duration_ms": "nullable_integer", "error": "nullable_object"},
    ("command_status", "connector_list"): {"status": "string", "last_success_at": "nullable_string", "collected_at": "nullable_string", "duration_ms": "nullable_integer", "error": "nullable_object"},
    ("command_status", "stats_show"): {"status": "string", "last_success_at": "nullable_string", "collected_at": "nullable_string", "duration_ms": "nullable_integer", "error": "nullable_object"},
    ("error",): {"code": "string", "message": "string", "source": "string", "retryable": "boolean", "http_status": "nullable_integer"},
    ("command_status", "node_info", "error"): {"code": "string", "message": "string", "source": "string", "retryable": "boolean", "http_status": "nullable_integer"},
    ("command_status", "peer_list", "error"): {"code": "string", "message": "string", "source": "string", "retryable": "boolean", "http_status": "nullable_integer"},
    ("command_status", "route_list", "error"): {"code": "string", "message": "string", "source": "string", "retryable": "boolean", "http_status": "nullable_integer"},
    ("command_status", "connector_list", "error"): {"code": "string", "message": "string", "source": "string", "retryable": "boolean", "http_status": "nullable_integer"},
    ("command_status", "stats_show", "error"): {"code": "string", "message": "string", "source": "string", "retryable": "boolean", "http_status": "nullable_integer"},
}


def _matches_json_type(value: Any, value_type: str) -> bool:
    if value_type == "string":
        return isinstance(value, str)
    if value_type == "nullable_string":
        return value is None or isinstance(value, str)
    if value_type == "boolean":
        return isinstance(value, bool)
    if value_type == "nullable_boolean":
        return value is None or isinstance(value, bool)
    if value_type == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if value_type == "nullable_integer":
        return value is None or isinstance(value, int) and not isinstance(value, bool)
    if value_type == "nullable_number":
        return value is None or isinstance(value, (int, float)) and not isinstance(value, bool)
    if value_type == "array":
        return isinstance(value, list)
    if value_type == "object":
        return isinstance(value, dict)
    if value_type == "nullable_object":
        return value is None or isinstance(value, dict)
    return False


def _is_internal_ipv4(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    return address.version == 4 and any(address in network for network in (
        ipaddress.ip_network("10.0.0.0/8"),
        ipaddress.ip_network("172.16.0.0/12"),
        ipaddress.ip_network("192.168.0.0/16"),
    ))


def _valid_internal_cidrs(values: list[Any]) -> bool:
    if len(values) > 16:
        return False
    allowed = (
        ipaddress.ip_network("10.0.0.0/8"),
        ipaddress.ip_network("172.16.0.0/12"),
        ipaddress.ip_network("192.168.0.0/16"),
        ipaddress.ip_network("fc00::/7"),
    )
    for value in values:
        if not isinstance(value, str):
            return False
        try:
            prefix = ipaddress.ip_network(value, strict=False)
        except ValueError:
            return False
        if not any(
            prefix.version == network.version
            and prefix.prefixlen >= network.prefixlen
            and prefix.subnet_of(network)
            for network in allowed
        ):
            return False
    return True


def _valid_listener(value: str) -> bool:
    if not isinstance(value, str) or not value or len(value) > 128:
        return False
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return False
    return bool(
        parsed.scheme in {"udp", "tcp", "quic", "wg", "wss"}
        and parsed.hostname and port is not None and 1 <= port <= 65535
        and parsed.username is None and parsed.password is None
        and not parsed.path and not parsed.query and not parsed.fragment
    )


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


def _validate_tree(value: Any, *, depth: int = 0, budget: list[int] | None = None, path: tuple[str, ...] = ()) -> None:
    if budget is None:
        budget = [MAX_TREE_NODES]
    budget[0] -= 1
    if budget[0] < 0 or depth > MAX_TREE_DEPTH:
        raise ValueError("EasyTier report exceeds structural limits")
    if isinstance(value, dict):
        if len(value) > 128:
            raise ValueError("EasyTier object exceeds field limit")
        object_contract = _OBJECT_FIELD_CONTRACTS.get(path)
        if object_contract is not None:
            required_fields, allowed_fields = object_contract
            if not required_fields.issubset(value) or set(value) - allowed_fields:
                raise ValueError("EasyTier object fields do not match the Server contract")
        field_types = _OBJECT_FIELD_TYPES.get(path, {})
        for key, expected_type in field_types.items():
            if key in value and not _matches_json_type(value[key], expected_type):
                raise ValueError("EasyTier field type does not match the Server contract: " + ".".join(path + (key,)))
        if path == ():
            if value.get("status") not in STATUSES or value.get("source") not in {"easytier_cli", "easytier_reporter", "unavailable"}:
                raise ValueError("EasyTier status or source is invalid")
        elif path == ("node",):
            if not isinstance(value.get("state"), str) or not value["state"]:
                raise ValueError("EasyTier node state is invalid")
            role = value.get("administrative_role")
            if role is not None and role not in {"site_router", "endpoint", "bootstrap_listener", "relay_capable", "observer"}:
                raise ValueError("EasyTier administrative role is invalid")
            compatibility = value.get("schema_compatibility")
            if compatibility is not None and compatibility not in {"supported", "unsupported", "unknown"}:
                raise ValueError("EasyTier schema compatibility is invalid")
            overlay = value.get("overlay_ipv4")
            if overlay is not None and not _is_internal_ipv4(overlay):
                raise ValueError("EasyTier overlay address is invalid")
            proxy_cidrs = value.get("proxy_cidrs", [])
            if not isinstance(proxy_cidrs, list) or not _valid_internal_cidrs(proxy_cidrs):
                raise ValueError("EasyTier proxy CIDRs are invalid")
            listeners = value.get("listeners", [])
            if not isinstance(listeners, list) or len(listeners) > 16 or not all(_valid_listener(item) for item in listeners):
                raise ValueError("EasyTier listeners are invalid")
        elif path == ("node", "stun_info"):
            addresses = value.get("public_ips", [])
            if not isinstance(addresses, list) or len(addresses) > 16:
                raise ValueError("EasyTier STUN addresses are invalid")
            try:
                for address in addresses:
                    if not isinstance(address, str):
                        raise ValueError("EasyTier STUN addresses are invalid")
                    ipaddress.ip_address(address)
            except ValueError as exc:
                raise ValueError("EasyTier STUN addresses are invalid") from exc
        elif path in {("peers", "items"), ("routes", "items")}:
            if path == ("peers", "items"):
                if value.get("path_state") not in {"direct", "relayed", "unknown"} or value.get("transport") not in {"udp", "tcp", "quic", "wg", "wss", "unknown"} or value.get("address_family") not in {"ipv4", "ipv6", "unknown"}:
                    raise ValueError("EasyTier peer enums are invalid")
                overlay = value.get("overlay_ipv4")
                if overlay is not None and not _is_internal_ipv4(overlay):
                    raise ValueError("EasyTier peer overlay address is invalid")
                if value.get("loss_rate") is not None and value["loss_rate"] > 100:
                    raise ValueError("EasyTier peer loss rate is invalid")
                if value.get("latency_ms") is not None and value["latency_ms"] > 600000:
                    raise ValueError("EasyTier peer latency is invalid")
                tunnels = value.get("established_tunnels", [])
                if not isinstance(tunnels, list) or len(tunnels) > 8 or any(not isinstance(item, str) or not item or len(item) > 16 or not re.fullmatch(r"[a-z0-9_]+", item) for item in tunnels):
                    raise ValueError("EasyTier peer tunnels are invalid")
            else:
                if value.get("path_state") not in {"direct", "relayed", "unknown"}:
                    raise ValueError("EasyTier route state is invalid")
                overlay = value.get("overlay_ipv4")
                if overlay is not None and not _is_internal_ipv4(overlay):
                    raise ValueError("EasyTier route overlay address is invalid")
                cost = value.get("cost")
                if cost is not None and cost > 1000000:
                    raise ValueError("EasyTier route cost is invalid")
                latency = value.get("path_latency_ms")
                if latency is not None and latency > 600000:
                    raise ValueError("EasyTier route latency is invalid")
                proxy_cidrs = value.get("proxy_cidrs", [])
                if not isinstance(proxy_cidrs, list) or not _valid_internal_cidrs(proxy_cidrs):
                    raise ValueError("EasyTier route CIDRs are invalid")
        elif path == ("command_status",) or len(path) == 2 and path[0] == "command_status":
            if len(path) == 2 and value.get("status") not in STATUSES | {"not_configured"}:
                raise ValueError("EasyTier command status is invalid")
            if len(path) == 2 and value.get("duration_ms") is not None and value["duration_ms"] > 30000:
                raise ValueError("EasyTier command duration is invalid")
        elif path and path[-1] == "error":
            if (
                not value["code"] or len(value["code"]) > 64
                or not re.fullmatch(r"[a-z0-9_]+", value["code"])
                or not value["message"] or len(value["message"]) > 256
                or not value["source"] or len(value["source"]) > 64
                or not re.fullmatch(r"[A-Za-z0-9_.-]+", value["source"])
            ):
                raise ValueError("EasyTier error identity is invalid")
            status_code = value.get("http_status")
            if status_code is not None and not 100 <= status_code <= 599:
                raise ValueError("EasyTier error HTTP status is invalid")
        for time_field in ("updated_at", "last_success_at", "collected_at"):
            if time_field in value and value[time_field] is not None:
                _timestamp(value[time_field])
        if path == ("connectors", "items"):
            required_connector_fields = {"transport", "address_family", "port", "status"}
            optional_connector_fields = {"url", "endpoint", "raw_status"}
            if not required_connector_fields.issubset(value) or set(value) - required_connector_fields - optional_connector_fields:
                raise ValueError("EasyTier connector fields do not match the contract")
            if not isinstance(value["transport"], str) or value["transport"] not in {"udp", "tcp", "quic", "wg", "wss", "unknown"}:
                raise ValueError("EasyTier connector transport is invalid")
            if not isinstance(value["address_family"], str) or value["address_family"] not in {"ipv4", "ipv6", "unknown"}:
                raise ValueError("EasyTier connector address family is invalid")
            if not isinstance(value["status"], str) or value["status"] not in {"connected", "connecting", "disconnected", "unknown"}:
                raise ValueError("EasyTier connector status is invalid")
            port = value["port"]
            if port is not None and (isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535):
                raise ValueError("EasyTier connector port is invalid")
            endpoint = value.get("endpoint")
            if endpoint is not None and (not isinstance(endpoint, str) or len(endpoint) > 128):
                raise ValueError("EasyTier connector endpoint is invalid")
            connector_url = value.get("url")
            if connector_url is not None:
                if not isinstance(connector_url, str) or len(connector_url) > 128:
                    raise ValueError("EasyTier connector URL is invalid")
                try:
                    parsed_url = urlsplit(connector_url)
                    url_port = parsed_url.port
                except (TypeError, ValueError):
                    parsed_url, url_port = None, None
                if (
                    parsed_url is None or parsed_url.scheme not in {"udp", "tcp", "quic", "wg", "wss"}
                    or not parsed_url.hostname or parsed_url.username or parsed_url.password
                    or parsed_url.path or parsed_url.query or parsed_url.fragment or url_port is None or not 1 <= url_port <= 65535
                ):
                    raise ValueError("EasyTier connector URL is invalid")
        if path == ("traffic", "samples"):
            if set(value) != {"name", "value", "labels"}:
                raise ValueError("EasyTier metric sample fields do not match the contract")
            if not isinstance(value["name"], str) or not METRIC_SAMPLE_NAME_RE.fullmatch(value["name"]):
                raise ValueError("EasyTier metric sample name is invalid")
            metric_value = value["value"]
            if isinstance(metric_value, bool) or not isinstance(metric_value, int) or not 0 <= metric_value <= MAX_SAFE_INTEGER:
                raise ValueError("EasyTier metric sample value is invalid")
            labels = value["labels"]
            if not isinstance(labels, dict) or len(labels) > 8:
                raise ValueError("EasyTier metric sample labels are invalid")
            for label_value in labels.values():
                if not isinstance(label_value, str) or not label_value or len(label_value) > 128:
                    raise ValueError("EasyTier metric label value is invalid")
        for key, child in value.items():
            if key == "labels" and path != ("traffic", "samples"):
                raise ValueError("EasyTier report contains an unknown field")
            if path == ("traffic",) and key == "samples" and not isinstance(child, list):
                raise ValueError("EasyTier metric samples must be an array")
            if path == ("connectors",) and key == "items" and not isinstance(child, list):
                raise ValueError("EasyTier connector items must be an array")
            dynamic_metric_label = (
                path[-3:] == ("traffic", "samples", "labels")
                and isinstance(key, str)
                and METRIC_LABEL_NAME_RE.fullmatch(key) is not None
            )
            if not isinstance(key, str) or (key not in _ALLOWED_KEYS and not dynamic_metric_label):
                raise ValueError("EasyTier report contains an unknown field")
            lowered = key.lower()
            forbidden_markers = (
                "token", "secret", "password", "api_key", "apikey",
                "authorization", "cookie", "private_key", "credential",
                "command_line", "stderr",
            )
            if (
                any(marker in lowered for marker in forbidden_markers)
                or ("raw" in lowered and key != "raw_status")
                or lowered == "config"
            ):
                raise ValueError("EasyTier report contains a forbidden field")
            if key == "raw_status":
                connector_item = path[-2:] == ("connectors", "items")
                integer_or_null = child is None or (
                    isinstance(child, int) and not isinstance(child, bool) and 0 <= child <= 2147483647
                )
                if not connector_item or not integer_or_null:
                    raise ValueError("EasyTier raw_status does not match the connector contract")
            _validate_tree(child, depth=depth + 1, budget=budget, path=path + (key,))
    elif isinstance(value, list):
        if len(value) > 256:
            raise ValueError("EasyTier list exceeds item limit")
        if path == ("connectors", "items") and len(value) > MAX_CONNECTOR_ITEMS:
            raise ValueError("EasyTier connector items exceed the Server contract limit")
        if path == ("traffic", "samples") and len(value) > MAX_METRIC_SAMPLES:
            raise ValueError("EasyTier metric samples exceed the Server contract limit")
        if path == ("traffic", "samples"):
            identities = set()
            for sample in value:
                if not isinstance(sample, dict) or not isinstance(sample.get("labels"), dict):
                    raise ValueError("EasyTier metric sample fields do not match the contract")
                identity = (sample.get("name"), json.dumps(sample["labels"], sort_keys=True, separators=(",", ":")))
                if identity in identities:
                    raise ValueError("EasyTier metric samples contain a duplicate identity")
                identities.add(identity)
        for child in value:
            if path in {("peers", "items"), ("routes", "items"), ("connectors", "items"), ("traffic", "by_instance"), ("traffic", "samples")} and not isinstance(child, dict):
                raise ValueError("EasyTier collection items must be objects")
            _validate_tree(child, depth=depth + 1, budget=budget, path=path)
    elif isinstance(value, str):
        maximum_length = 256 if path and path[-1] == "message" and "error" in path else 40 if path and path[-1] in {"updated_at", "last_success_at", "collected_at"} else 128
        if len(value) > maximum_length or any(ord(char) < 0x20 and char not in "\t" for char in value) or "\x7f" in value:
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
    if set(data) != required:
        raise ValueError("EasyTier data fields do not match the module contract")
    required_sections = {
        "node": {"state", "instance_name", "network_name", "version", "peer_id"},
        "peers": {"total", "direct", "relay", "unknown_path"},
        "routes": {"total"},
        "connectors": {"total", "tcp_configured", "tcp_active"},
        "traffic": {"bytes_rx", "bytes_tx", "bytes_forwarded"},
        "command_status": {"node_info", "peer_list", "route_list", "connector_list", "stats_show"},
    }
    if any(not isinstance(data.get(key), dict) for key in required_sections):
        raise ValueError("EasyTier data sections must be objects")
    for key, required_fields in required_sections.items():
        if not required_fields.issubset(data[key]):
            raise ValueError("EasyTier data section is missing required fields")
    command_status = data["command_status"]
    expected_commands = {"node_info", "peer_list", "route_list", "connector_list", "stats_show"}
    if set(command_status) != expected_commands:
        raise ValueError("EasyTier command status fields do not match the module contract")
    for command in command_status.values():
        if not isinstance(command, dict) or not {"status", "error"}.issubset(command):
            raise ValueError("EasyTier command status is missing required fields")
    if data.get("source") not in {"easytier_cli", "easytier_reporter", "unavailable"}:
        raise ValueError("EasyTier source is invalid")
    if data.get("status") not in STATUSES or not isinstance(data.get("stale"), bool):
        raise ValueError("EasyTier status is invalid")
    _validate_tree(data)
    collections = (
        (data["peers"], "total", "displayed_total", "truncated", "items", 16),
        (data["routes"], "total", "displayed_total", "truncated", "items", 16),
        (data["connectors"], "total", "displayed_total", "truncated", "items", MAX_CONNECTOR_ITEMS),
        (data["traffic"], "by_instance_total", "by_instance_displayed", "by_instance_truncated", "by_instance", 16),
        (data["traffic"], "samples_total", "samples_displayed", "samples_truncated", "samples", MAX_METRIC_SAMPLES),
    )
    for container, total_key, displayed_key, truncated_key, items_key, limit in collections:
        total = container.get(total_key)
        displayed = container.get(displayed_key)
        truncated = container.get(truncated_key)
        items = container.get(items_key)
        if (
            isinstance(total, bool) or not isinstance(total, int)
            or not 0 <= total <= MAX_REPORTED_COLLECTION_TOTAL
            or isinstance(displayed, bool) or not isinstance(displayed, int)
            or not 0 <= displayed <= limit
            or not isinstance(truncated, bool)
            or not isinstance(items, list) or len(items) > limit
            or displayed != len(items) or displayed > total
            or truncated != (displayed < total)
        ):
            raise ValueError("EasyTier collection summary does not match its bounded items")
    peer_counts = data["peers"]
    for key in ("direct", "relay", "unknown_path"):
        count = peer_counts.get(key)
        if isinstance(count, bool) or not isinstance(count, int) or not 0 <= count <= MAX_REPORTED_COLLECTION_TOTAL:
            raise ValueError("EasyTier peer counts are invalid")
    if peer_counts["direct"] + peer_counts["relay"] + peer_counts["unknown_path"] != peer_counts["total"]:
        raise ValueError("EasyTier peer counts do not match the total")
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
