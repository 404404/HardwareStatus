#!/usr/bin/env python3
"""Validate an operator-provided local Keystone status export for HardwareStatus.

This adapter does not discover, query or authenticate to Keystone. The export
producer and its provenance must be independently approved by the operator.
"""
import argparse
import datetime
import ipaddress
import json
import os
import re
import ssl
import stat
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

LIMIT = 128 * 1024
STATES = {"running", "stopped", "unknown", "disabled"}
ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,62}$")


def validate(doc, now=None):
    now = now or datetime.datetime.now(datetime.timezone.utc)
    if not isinstance(doc, dict) or set(doc) != {"version", "targets"} or doc["version"] != 1:
        raise ValueError("invalid document")
    targets = doc["targets"]
    if not isinstance(targets, list) or len(targets) > 64:
        raise ValueError("invalid targets")
    seen = set()
    for t in targets:
        if not isinstance(t, dict) or set(t) - {"target_id", "observed_at", "state", "cameras", "components", "frames", "smart_events"}:
            raise ValueError("invalid target")
        ident = t.get("target_id")
        if not isinstance(ident, str) or not ID.fullmatch(ident) or ident in seen or t.get("state") not in STATES:
            raise ValueError("invalid target identity or state")
        seen.add(ident)
        try:
            stamp = datetime.datetime.fromisoformat(t["observed_at"].replace("Z", "+00:00"))
            if stamp.tzinfo is None or stamp > now + datetime.timedelta(seconds=30):
                raise ValueError("invalid timestamp")
        except (KeyError, AttributeError, TypeError, ValueError):
            raise ValueError("invalid timestamp") from None
        if "cameras" in t:
            cameras = t["cameras"]
            if not isinstance(cameras, dict) or set(cameras) - {"online", "total", "paired", "relay_running"}:
                raise ValueError("invalid camera counts")
            for a, b in (("online", "total"), ("relay_running", "paired")):
                if a in cameras or (b in cameras and b != "paired"):
                    x, y = cameras.get(a), cameras.get(b)
                    if type(x) is not int or type(y) is not int or not 0 <= x <= y <= 10000:
                        raise ValueError("invalid camera counts")
            if "paired" in cameras and (type(cameras["paired"]) is not int or not 0 <= cameras["paired"] <= 10000):
                raise ValueError("invalid paired count")
            if not cameras:
                raise ValueError("empty camera counts")
        def valid_count(value):
            return type(value) is int and 0 <= value <= 9007199254740991
        if "frames" in t:
            frames = t["frames"]
            if (not isinstance(frames, dict) or set(frames) != {"analyzed", "total"}
                    or not all(valid_count(v) for v in frames.values()) or frames["analyzed"] > frames["total"]):
                raise ValueError("invalid frame counts")
        if "smart_events" in t and not valid_count(t["smart_events"]):
            raise ValueError("invalid smart event count")
        components = t.get("components", {})
        if not isinstance(components, dict) or set(components) - {"reader", "relay", "ai"} or any(v not in STATES for v in components.values()):
            raise ValueError("invalid components")
    return doc


def write_export(doc, output):
    output = Path(output).absolute()
    validate(doc)
    fd, temporary = tempfile.mkstemp(prefix=".keystone-status-", dir=output.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(doc, handle, separators=(",", ":"), ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, output)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def collect(source, output):
    source, output = Path(source).absolute(), Path(output).absolute()
    if source == output:
        raise ValueError("input and output must differ")
    fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > LIMIT:
            raise ValueError("invalid input file")
        data = handle.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("input exceeds limit")
    write_export(json.loads(data), output)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def project_status(status, target_id, now=None):
    # Keystone 0.1.11 status contract: an answering process is not proof
    # that cameras are online or that every AI subsystem is healthy.
    if not isinstance(status, dict) or status.get("app") != "Keystone" or status.get("version") != "0.1.11":
        raise ValueError("unsupported Keystone status")
    now = now or datetime.datetime.now(datetime.timezone.utc)
    target = {"target_id": target_id, "observed_at": now.isoformat(), "state": "running"}
    cameras = status.get("aiport", {}).get("pairedCameras") if isinstance(status.get("aiport"), dict) else None
    if isinstance(cameras, list) and len(cameras) <= 10000 and all(isinstance(c, dict) and isinstance(c.get("deviceId"), str) and c["deviceId"] for c in cameras):
        if len({c["deviceId"] for c in cameras}) != len(cameras):
            raise ValueError("duplicate paired camera")
        counts = {"paired": len(cameras)}
        if all(type(c.get("relayRunning")) is bool for c in cameras):
            counts["relay_running"] = sum(c["relayRunning"] for c in cameras)
        target["cameras"] = counts
        # Analyzer input plus explicitly dropped sampled frames, not camera sensor frames.
        if all(type(c.get("framesAnalyzed")) is int and c["framesAnalyzed"] >= 0
               and type(c.get("framesDropped")) is int and c["framesDropped"] >= 0 for c in cameras):
            analyzed = sum(c["framesAnalyzed"] for c in cameras)
            total = analyzed + sum(c["framesDropped"] for c in cameras)
            if total <= 9007199254740991:
                target["frames"] = {"analyzed": analyzed, "total": total}
    smart_events = status.get("aiport", {}).get("totalSmartEvents") if isinstance(status.get("aiport"), dict) else None
    if type(smart_events) is int and 0 <= smart_events <= 9007199254740991:
        target["smart_events"] = smart_events
    return validate({"version": 1, "targets": [target]}, now)


def fetch_status(url, target_id, ca_file=None):
    parsed = urllib.parse.urlsplit(url)
    try:
        loopback = ipaddress.ip_address(parsed.hostname or "").is_loopback
    except ValueError:
        loopback = False
    if (parsed.scheme != "https" and not (parsed.scheme == "http" and loopback)) or not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment or parsed.path != "/api/status":
        raise ValueError("invalid status URL")
    context = ssl.create_default_context(cafile=ca_file)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect(), urllib.request.HTTPSHandler(context=context))
    try:
        with opener.open(url, timeout=8) as response:
            if response.status != 200:
                raise ValueError("status unavailable")
            data = response.read((1 << 20) + 1)
    except urllib.error.HTTPError as exc:
        exc.close()
        raise
    if len(data) > 1 << 20:
        raise ValueError("status exceeds limit")
    return project_status(json.loads(data), target_id)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input")
    source.add_argument("--url", help="explicit Keystone /api/status URL")
    parser.add_argument("--target-id")
    parser.add_argument("--ca-file", help="optional trusted CA bundle for HTTPS")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    try:
        if args.url:
            if not args.target_id:
                raise ValueError("target ID required")
            write_export(fetch_status(args.url, args.target_id, args.ca_file), args.output)
        else:
            collect(args.input, args.output)
    except (OSError, ValueError, TypeError, urllib.error.URLError):
        parser.exit(1, "Keystone export unavailable or invalid\n")


if __name__ == "__main__":
    main()
