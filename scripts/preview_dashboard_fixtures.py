#!/usr/bin/env python3
"""Generate a schema-valid, network-free dashboard preview with synthetic data."""

from __future__ import annotations

import argparse
import copy
import json
import re
import shutil
from datetime import date, datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BASE_STATS = ROOT / "testdata/multi_device/valid/stats-v2-single.json"
TOKENS_STATE = ROOT / "schemas/examples/global-tokens-available-zero.json"


def unifi_fixture(configured: bool) -> dict:
    return {
        "configured": configured,
        "profile": "udw" if configured else None,
        "transport": {
            "status": "not_collected" if configured else "disabled",
            "last_attempt": None,
            "last_success": None,
        },
        "system": None,
        "fans": [],
        "power_supplies": [],
        "storage": {
            key: {"supported": "unknown", "present": "unknown", "observed": False, "capacity_bytes": None}
            for key in ("emmc", "ssd", "hdd", "nvme", "sata_ssd", "tf")
        },
        "diagnostics": {"collection_status": "not_collected", "ignored_observations": []},
        "updated_at": None,
        "stale": not configured,
        "error": None,
    }


def make_device(base: dict, kind: str, number: int) -> dict:
    server = copy.deepcopy(base)
    virtual = kind == "virtual"
    device_id = f"preview-{kind}-{number:02d}"
    now = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
    server.update({
        "device_id": device_id,
        "display_name": f"Preview {'Virtual' if virtual else 'Physical'} Site {number:02d}",
        "name": f"Demo {'Virtual' if virtual else 'Physical'} {number:02d}",
        "type": "virtual_site" if virtual else "physical_host",
        "location": "synthetic-preview",
        "status": "online" if number % 4 else "degraded",
        "identity_status": "matched",
        "protocol_mode": "device_v2",
        "last_seen": now.isoformat().replace("+00:00", "Z"),
        "collected_at": now.isoformat().replace("+00:00", "Z"),
        "received_at": (now + timedelta(seconds=number)).isoformat().replace("+00:00", "Z"),
        "stale": False,
        "host": f"{device_id}.example.invalid",
        "configured_collectors": [],
        "unifi": unifi_fixture(configured=(number % 2 == 1)),
    })

    if virtual:
        allowed = ["unifi"]
        if number in (2, 4, 6):
            allowed.append("lucky")
        if number in (3, 5, 6):
            allowed.append("easytier")
        configured = [name for name in allowed if name == "unifi" or (number % 2 == 0)]
        server.update({
            "client_type": "virtual",
            "execution_location": "preview-container",
            "allowed_collectors": allowed,
            "configured_collectors": configured,
            "collection_context": {
                "client_type": "virtual",
                "execution_location": "preview-container",
                "collectors": {
                    "unifi": {"target_id": f"demo-udm-{number:02d}", "sources": ["remote_api"]},
                    **({"lucky": {"target_id": f"demo-lucky-{number:02d}", "sources": ["remote_api"]}} if "lucky" in allowed else {}),
                    **({"easytier": {"target_id": f"demo-et-{number:02d}", "sources": ["push"]}} if "easytier" in allowed else {}),
                },
            },
        })
        for key in (
            "host", "online4", "online6", "uptime", "uptime_seconds", "load_1", "load_5", "load_15",
            "tcp_count", "udp_count", "process_count", "thread_count", "network_rx", "network_tx",
            "network_in", "network_out", "cpu", "cpu_cores", "cpu_model", "memory_total", "memory_used",
            "swap_total", "swap_used", "hdd_total", "hdd_used", "hardware", "docker", "hermes",
            "lucky", "easytier", "client_build", "easytier_expectation", "collection_diagnostics",
        ):
            server.pop(key, None)
        if "lucky" in configured:
            server["lucky"] = copy.deepcopy(base["lucky"])
        if "easytier" in configured:
            server["easytier"] = {
                "status": "not_configured", "source": "unavailable",
                "node": {"state": "unknown", "instance_name": None, "network_name": None, "version": None, "peer_id": None},
                "peers": {"total": 0, "direct": 0, "relay": 0, "unknown_path": 0},
                "routes": {"total": 0},
                "connectors": {"total": 0, "tcp_configured": False, "tcp_active": False},
                "traffic": {"bytes_rx": 0, "bytes_tx": 0, "bytes_forwarded": 0},
                "command_status": {name: {"status": "not_configured", "error": None} for name in ("node_info", "peer_list", "route_list", "connector_list", "stats_show")},
                "updated_at": None, "stale": True, "error": None,
            }
    else:
        server["client_type"] = "physical"
        server["configured_collectors"] = ["hardware", "filesystem", "smart", "unifi"]
        if number % 2 == 0:
            server["configured_collectors"] += ["docker"]
        if number in (3, 6):
            server["configured_collectors"] += ["lucky", "easytier"]
        server["cpu"] = 22.5 + number
        server["cpu_cores"] = 8
        server["cpu_model"] = "Synthetic Preview CPU"
        server["memory_total"] = 16 * 1024**3
        server["memory_used"] = (5 + number % 4) * 1024**3
        server["hdd_total"] = 2 * 1024**4
        server["hdd_used"] = (700 + number * 20) * 1024**3
        server["uptime_seconds"] = 86400 * (number + 2)
        server["os"] = "Synthetic Linux Preview"
        server["online4"] = True
        server["online6"] = False
        server["docker"]["total"] = 18 + number
        server["docker"]["running"] = 8 + number
        if number == 1:
            server["unifi"]["stale"] = True
            server["collection_diagnostics"] = [
                {"domain": "unifi", "component": "api", "status": "unavailable", "code": "preview_timeout", "source": "synthetic_fixture"}
            ]
        elif number == 2:
            server["collection_diagnostics"] = [
                {"domain": "hardware", "component": "hardware", "status": "stale", "code": "preview_stale", "source": "synthetic_fixture"}
            ]
        elif number == 4:
            server["collection_diagnostics"] = [
                {"domain": "docker", "component": "docker", "status": "partial", "code": "preview_partial", "source": "synthetic_fixture"}
            ]
    return server


def make_tokens_state() -> dict:
    state = json.loads(TOKENS_STATE.read_text(encoding="utf-8"))
    now = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
    start = date(2026, 9, 9)
    records = []
    for offset in range(90):
        current = start + timedelta(days=offset)
        total = 120_000 + offset * 2_350
        records.append({
            "date": current.isoformat(),
            "usage": {
                "total_tokens": total, "input_tokens": total * 3 // 5,
                "output_tokens": total // 4, "cache_read_tokens": total // 10,
                "cache_write_tokens": total // 20, "reasoning_tokens": total // 20,
                "estimated_cost": round(total * 0.000012, 5),
            },
            "clients": [
                {"client": "preview-codex", "tokens": total * 2 // 3, "estimated_cost": round(total * 0.000008, 5), "models": [
                    {"model": "preview-model-alpha", "tokens": total // 2, "estimated_cost": round(total * 0.000006, 5)},
                    {"model": "preview-model-beta", "tokens": total // 6, "estimated_cost": round(total * 0.000002, 5)},
                ]},
                {"client": "preview-editor", "tokens": total // 3, "estimated_cost": round(total * 0.000004, 5), "models": [
                    {"model": "preview-model-beta", "tokens": total // 3, "estimated_cost": round(total * 0.000004, 5)},
                ]},
            ],
        })
    state["account_key"] = "a" * 64
    state["collector"] = {
        "status": "available", "last_attempt_at": now.isoformat().replace("+00:00", "Z"),
        "last_success_at": now.isoformat().replace("+00:00", "Z"), "retry_not_before_at": None,
        "upstream_updated_at": now.isoformat().replace("+00:00", "Z"),
        "upstream_last_submission_at": now.isoformat().replace("+00:00", "Z"),
        "upstream_is_stale": False, "last_error": None, "missing_fields": [],
        "retry_streak": 0, "rate_limit_streak": 0,
    }
    snapshot = state["last_good_snapshot"]
    snapshot.update({
        "collected_at": now.isoformat().replace("+00:00", "Z"),
        "upstream_updated_at": now.isoformat().replace("+00:00", "Z"),
        "upstream_last_submission_at": now.isoformat().replace("+00:00", "Z"),
        "upstream_is_stale": False,
        "account": {"username": "preview-demo", "visibility": "public", "rank": 42},
        "totals": {
            "total_tokens": sum(item["usage"]["total_tokens"] for item in records),
            "input_tokens": sum(item["usage"]["input_tokens"] for item in records),
            "output_tokens": sum(item["usage"]["output_tokens"] for item in records),
            "cache_read_tokens": sum(item["usage"]["cache_read_tokens"] for item in records),
            "cache_write_tokens": sum(item["usage"]["cache_write_tokens"] for item in records),
            "reasoning_tokens": sum(item["usage"]["reasoning_tokens"] for item in records),
            "estimated_cost": round(sum(item["usage"]["estimated_cost"] for item in records), 5),
        },
        "upstream_ranges": {
            "date_range": {"start": start.isoformat(), "end": records[-1]["date"]},
            "chart_range": {"start": start.isoformat(), "end": records[-1]["date"]},
        },
        "history_window_days": 90,
        "daily_records": records,
    })
    return {
        "collector": state["collector"],
        "last_good_snapshot": state["last_good_snapshot"],
        "display_options": {
            "show_cost_estimates": True,
            "show_rank": True,
            "show_model_distribution": True,
            "show_client_distribution": True,
            "show_daily_trend": True,
        },
    }


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def generate(output: Path, count: int = 6, revision: str = "unknown") -> None:
    if count != 6:
        raise ValueError("the qualification preview intentionally contains exactly six devices per scope")
    if revision != "unknown" and not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("preview source revision must be a full lowercase Git SHA or 'unknown'")
    if output.exists():
        raise FileExistsError(f"refusing to overwrite existing preview output: {output}")
    output.mkdir(parents=True)
    shutil.copytree(ROOT / "web", output / "web")
    base = json.loads(BASE_STATS.read_text(encoding="utf-8"))["servers"][0]
    devices = [make_device(base, kind, number) for kind in ("physical", "virtual") for number in range(1, 7)]
    write_json(output / "json/stats.json", {
        "schema_version": 2, "generated_at": "2026-12-07T10:00:00Z",
        "default_device_id": "preview-physical-01", "servers": devices,
        "sslcerts": [], "updated": "1796637600",
        "build": {"version": "3.2-preview", "revision": revision, "build_time": None, "deployment": "preview"},
    })
    write_json(output / "json/global/modules.json", {"modules": [{"id": "tokens", "label": "Tokens.ci"}]})
    write_json(output / "json/global/tokens.json", make_tokens_state())
    (output / "README.md").write_text(
        "# HardwareStatus 3.2 Dashboard Fixture Preview\n\n"
        "This bundle contains synthetic-only data: six Physical and six Virtual sample devices, "
        "varied enabled-collector combinations, and an enabled Tokens UI with fabricated statistics.\n\n"
        f"Source revision: `{revision}`.\n\n"
        "It performs no request to tokens.ci and contains no production identities, credentials, or reports. "
        "The source URL value in the schema-conforming sample is metadata only; all values are synthetic.\n\n"
        "Serve locally with `python3 -m http.server 4173 --directory <this-directory>` and open `http://127.0.0.1:4173/web/`.\n\n"
        "This is a browser/layout fixture, not a server, collector, image, or production compatibility qualification.\n",
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--count", default=6, type=int)
    parser.add_argument("--revision", default="unknown")
    args = parser.parse_args()
    generate(args.output_dir, args.count, args.revision)
    print(f"PREVIEW_FIXTURE_DIR={args.output_dir.resolve()}")
    print("SYNTHETIC_DEVICE_COUNTS=physical:6,virtual:6")
    print("TOKENS_UI_ENABLED=YES")
    print("UPSTREAM_REQUESTS=NONE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
