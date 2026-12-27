#!/usr/bin/env python3
"""Validate an operator-provided local Keystone status export for HardwareStatus.

This adapter does not discover, query or authenticate to Keystone. The export
producer and its provenance must be independently approved by the operator.
"""
import argparse
import datetime
import json
import os
import re
import stat
import tempfile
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
        if not isinstance(t, dict) or set(t) - {"target_id", "observed_at", "state", "cameras", "components"}:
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
            if not isinstance(cameras, dict) or set(cameras) != {"online", "total"}:
                raise ValueError("invalid camera counts")
            online, total = cameras["online"], cameras["total"]
            if type(online) is not int or type(total) is not int or not 0 <= online <= total <= 10000:
                raise ValueError("invalid camera counts")
        components = t.get("components", {})
        if not isinstance(components, dict) or set(components) - {"reader", "relay", "ai"} or any(v not in STATES for v in components.values()):
            raise ValueError("invalid components")
    return doc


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
    doc = validate(json.loads(data))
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    try:
        collect(args.input, args.output)
    except (OSError, ValueError, TypeError):
        parser.exit(1, "Keystone export unavailable or invalid\n")


if __name__ == "__main__":
    main()
