#!/usr/bin/env python3
"""One-shot EasyTier Reporter for Cron/systemd timer use.

This tool only runs the fixed read-only EasyTier CLI projection and POSTs one
module-scoped snapshot over verified HTTPS with a separate bearer token. It
does not present a TLS client certificate and has no Device-v2 endpoint,
Device token, SSH, or general command/config forwarding surface.
"""

from __future__ import annotations

import argparse
import datetime as dt
import http.client
import json
import os
import re
import ssl
import stat
import sys
import time
import uuid
from urllib.parse import urlsplit

from easytier_collector import EasyTierCollector
from secure_file import SecureFileError, secure_read_bounded_regular_file


MAX_CONFIG_BYTES = 16 * 1024
MAX_REPORT_BYTES = 64 * 1024
MAX_RESPONSE_BYTES = 4096
ALLOWED_CLI_PATHS = {
    "/usr/local/bin/easytier-cli",
    "/usr/local/libexec/hermesstatus/easytier-cli",
}
ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,62}$")


def _strict_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def _read_json(path: str, maximum: int) -> dict:
    raw = secure_read_bounded_regular_file(path, maximum)
    value = json.loads(raw.decode("utf-8"), object_pairs_hook=_strict_object, parse_constant=lambda _x: (_ for _ in ()).throw(ValueError("non-finite JSON")))
    if not isinstance(value, dict):
        raise ValueError("configuration root must be an object")
    return value


def load_config(path: str) -> dict:
    value = _read_json(path, MAX_CONFIG_BYTES)
    required = {
        "schema_version", "site_id", "source_id", "receiver_url",
        "reporter_token_file", "cli_path", "rpc_portal", "timeout_seconds",
        "interval_seconds", "stale_seconds",
    }
    optional = {"tls_ca_file", "administrative_role"}
    if set(value) - (required | optional) or not required.issubset(value):
        raise ValueError("Reporter configuration fields are invalid")
    if value["schema_version"] != 1:
        raise ValueError("Reporter configuration version is unsupported")
    for name in ("site_id", "source_id"):
        if not isinstance(value[name], str) or not ID_RE.fullmatch(value[name]):
            raise ValueError("Reporter identity is invalid")
    url = value["receiver_url"]
    if not isinstance(url, str) or len(url) > 2048:
        raise ValueError("Reporter endpoint is invalid")
    parsed = urlsplit(url)
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Reporter endpoint is invalid") from exc
    if (
        parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
        or parsed.query or parsed.fragment or parsed.path != "/api/v1/reports/easytier"
        or port is not None and not 1 <= port <= 65535
    ):
        raise ValueError("Reporter endpoint must use the fixed verified HTTPS route")
    if value["cli_path"] not in ALLOWED_CLI_PATHS:
        raise ValueError("Reporter CLI path is not approved")
    if value["rpc_portal"] != "127.0.0.1:15888":
        raise ValueError("Reporter only permits the fixed local EasyTier RPC")
    for name, low, high in (("timeout_seconds", 1, 30), ("interval_seconds", 10, 3600), ("stale_seconds", 60, 3600)):
        item = value[name]
        if isinstance(item, bool) or not isinstance(item, int) or not low <= item <= high:
            raise ValueError("Reporter timing configuration is invalid")
    if value["stale_seconds"] < value["interval_seconds"]:
        raise ValueError("Reporter stale threshold must cover at least one interval")
    for name in ("reporter_token_file", "tls_ca_file"):
        item = value.get(name)
        if item is not None and (not isinstance(item, str) or not item.startswith("/") or ".." in item.split("/")):
            raise ValueError("Reporter file path is invalid")
    if value.get("administrative_role") not in (None, "", "site_router", "endpoint", "bootstrap_listener", "relay_capable", "observer"):
        raise ValueError("Reporter role is invalid")
    return value


def _read_token(path: str) -> bytes:
    token = secure_read_bounded_regular_file(path, 4096).strip()
    if not 32 <= len(token) <= 4096 or any(byte < 0x21 or byte > 0x7E for byte in token):
        raise ValueError("Reporter token file is invalid")
    return token


def _tls_context(ca_file: str | None) -> ssl.SSLContext:
    context = ssl.create_default_context(cafile=ca_file)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.check_hostname = True
    context.verify_mode = ssl.CERT_REQUIRED
    return context


def _build_report(config: dict, collector: EasyTierCollector, *, now=None, report_id=None) -> bytes:
    observed = collector.collect()
    status = observed.get("status")
    if status in {"healthy", "degraded"} and isinstance(observed.get("updated_at"), str):
        collected_at = observed["updated_at"]
        data = observed
    else:
        status = status if status in {"unavailable", "stale", "unsupported_version", "invalid_data"} else "unavailable"
        collected_at = (now or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        data = None
    report = {
        "schema_version": 1,
        "module": "easytier",
        "site_id": config["site_id"],
        "source_id": config["source_id"],
        "report_id": report_id or str(uuid.uuid4()),
        "collected_at": collected_at,
        "status": status,
        "data": data,
    }
    encoded = json.dumps(report, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(encoded) > MAX_REPORT_BYTES:
        raise ValueError("Reporter snapshot exceeds size limit")
    return encoded


def _post(config: dict, token: bytes, body: bytes, *, connection_factory=http.client.HTTPSConnection):
    parsed = urlsplit(config["receiver_url"])
    context = _tls_context(config.get("tls_ca_file"))
    connection = connection_factory(parsed.hostname, parsed.port or 443, timeout=config["timeout_seconds"], context=context)
    try:
        connection.request("POST", parsed.path, body=body, headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": "Bearer " + token.decode("ascii"),
            "Connection": "close",
        })
        response = connection.getresponse()
        data = response.read(MAX_RESPONSE_BYTES + 1)
        if len(data) > MAX_RESPONSE_BYTES:
            raise ValueError("Reporter response exceeds size limit")
        if response.status in {301, 302, 303, 307, 308}:
            raise ValueError("Reporter endpoint redirects are forbidden")
        if response.status in {429, 500, 502, 503, 504}:
            raise OSError("Reporter endpoint is temporarily unavailable")
        if response.status != 200:
            raise ValueError("Reporter endpoint rejected the report")
        parsed_response = json.loads(data.decode("utf-8"), object_pairs_hook=_strict_object)
        if not isinstance(parsed_response, dict) or parsed_response.get("accepted") is not True:
            raise ValueError("Reporter endpoint response is invalid")
        return bool(parsed_response.get("duplicate"))
    finally:
        connection.close()


def send_report(config: dict, *, collector=None, connection_factory=http.client.HTTPSConnection, sleep=time.sleep) -> str:
    token = _read_token(config["reporter_token_file"])
    env = {
        "EASYTIER_ENABLED": "true",
        "EASYTIER_CLI_PATH": config["cli_path"],
        "EASYTIER_RPC_PORTAL": config["rpc_portal"],
        "EASYTIER_TIMEOUT_SECONDS": str(config["timeout_seconds"]),
        "EASYTIER_INTERVAL_SECONDS": str(config["interval_seconds"]),
        "EASYTIER_ADMINISTRATIVE_ROLE": config.get("administrative_role") or "",
    }
    collector = collector or EasyTierCollector(environ=env)
    body = _build_report(config, collector)
    for attempt, delay in enumerate((0.0, 1.0, 2.0), start=1):
        if delay:
            sleep(delay)
        try:
            duplicate = _post(config, token, body, connection_factory=connection_factory)
            return "duplicate" if duplicate else "accepted"
        except OSError:
            if attempt == 3:
                raise
    raise OSError("Reporter delivery failed")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, help="Path to a root/user-protected Reporter JSON file")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
        result = send_report(config)
    except (OSError, ValueError, SecureFileError, ssl.SSLError, http.client.HTTPException):
        print("easytier_reporter=unavailable", file=sys.stderr)
        return 1
    print("easytier_reporter=" + result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

