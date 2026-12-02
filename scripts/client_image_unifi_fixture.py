#!/usr/bin/env python3
"""Run a sanitized mixed-site UniFi fixture through the Client and optional Server path."""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
from pathlib import Path
import stat
import sys
import tempfile
from types import SimpleNamespace


CLIENT_ROOT = Path("/app")
if CLIENT_ROOT.is_dir():
    sys.path.insert(0, str(CLIENT_ROOT))
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "clients"))

from host_collector import HostExtensionCollector
from multi_device_contracts import build_envelope
from device_client_transport import DeviceHTTPSClient
from device_client_config import load_client_selection
from unifi_api import APIError, UniFiAPICollector
from unifi_collector import UniFiDomainCollector
from unifi_raw_collector import _sensor_fans, parse_core


def _utc_now():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _load_json(path):
    with Path(path).open("r", encoding="utf-8") as stream:
        return json.load(stream)


def _site_payloads(fixture_directory, *, total_power_override=None):
    root = Path(fixture_directory)
    rps_capture = _load_json(root / "usp-rps-raw.json")
    raw_ssh = _load_json(root / "ucg-max-raw.json")
    collected_at = _utc_now()
    target = {
        "id": "fixture-ucg-max", "model": "UCG Max", "name": "Fixture UCG Max",
        "type": "gateway", "state": "ONLINE", "management_ip": "192.0.2.10",
    }
    ethernet_devices = [
        {"id": "fixture-udw", "model": "UniFi Dream Wall", "name": "Fixture UDW", "type": "gateway", "state": "ONLINE", "management_ip": "192.0.2.11"},
        {"id": "fixture-pro-hd", "model": "USW Pro HD 24", "name": "Fixture Pro HD", "type": "switch", "state": "ONLINE"},
        {"id": "fixture-promax24", "model": "USW Pro Max 24 PoE", "name": "Fixture Pro Max 24", "type": "switch", "state": "ONLINE"},
        {"id": "fixture-u6-mesh", "model": "U6 Mesh", "name": "Fixture Mesh AP", "type": "ap", "state": "ONLINE"},
        {"id": "fixture-unknown", "model": "Uncatalogued Test Device", "name": "Fixture Unknown", "type": "switch", "state": "ONLINE"},
    ]
    devices = [target] + copy.deepcopy(rps_capture["devices"]) + ethernet_devices
    legacy = copy.deepcopy(rps_capture["legacy_stat_device"])
    legacy_rps = legacy["data"][0]
    legacy_rps["last_seen"] = collected_at
    if total_power_override is not None:
        if total_power_override not in (99, 101):
            raise ValueError("unsupported fixture power vector")
        # The repository capture is 101 W. A separate synthetic 99 W vector
        # changes only the same-snapshot measured bus field; it is not labeled
        # as a new live observation.
        legacy_rps["rps"]["rps_port_table"][5]["power_54v_power"] = str(total_power_override - 34)
    for device in [target] + ethernet_devices:
        is_promax = device["id"] == "fixture-promax24"
        legacy["data"].append({
            "device_id": device["id"],
            "model": device["model"],
            "port_table": [{
                "port_idx": 1, "name": "Port 1", "up": True,
                "speed": 1000, "rx_bytes": 1000, "tx_bytes": 2000,
                "port_poe": is_promax, "poe_power": "3.25" if is_promax else "0",
            }],
        })
    raw_ssh["collected_at"] = collected_at
    raw_ssh["target_id"] = "ucg-max"
    raw_ssh["profile_id"] = "ucg-max"
    return target, devices, legacy, raw_ssh, collected_at


class _FixtureRawCollector:
    def __init__(self, payload):
        self.payload = payload

    def collect(self):
        return copy.deepcopy(self.payload)

    def diagnostics(self, expected_hwmon_name=None):
        return copy.deepcopy(self.payload.get("diagnostics", {}))


def collect_unifi_fixture(fixture_directory, *, total_power_override=None):
    """Exercise UniFiAPICollector.collect(), _telemetry(), and domain normalization."""
    target, devices, legacy, raw_ssh, collected_at = _site_payloads(
        fixture_directory, total_power_override=total_power_override
    )
    api_config = SimpleNamespace(
        enabled=True, base_url="https://fixture.invalid", ca_file=None,
        tls_sha256=None, timeout_seconds=3, site_id=None,
    )
    config = SimpleNamespace(
        profile_hint="ucg-max", host="192.0.2.10", port=22,
        username="fixture", credential_file="", known_hosts_file="",
        connect_timeout_seconds=3, interval_seconds=60, api=api_config,
    )

    with tempfile.TemporaryDirectory(prefix="hardwarestatus-unifi-fixture-") as temporary:
        key_path = Path(temporary) / "fixture-api-key"
        key_path.write_text("fixture-only-api-key\n", encoding="ascii")
        key_path.chmod(stat.S_IRUSR | stat.S_IWUSR)

        def request(_config, path, _key):
            if path.endswith("/info"):
                return {"applicationVersion": "fixture"}, 200
            if path.endswith("/sites"):
                return {"data": [{"id": "fixture-site", "internalReference": "fixture", "name": "Fixture Site"}]}, 200
            if path.endswith("/devices"):
                return {"data": devices}, 200
            if path.endswith("/statistics/latest"):
                return {"cpuUtilizationPct": 10.0, "memoryUtilizationPct": 25.0, "uptimeSec": 1000}, 200
            if path.endswith("/devices/fixture-ucg-max"):
                return {"id": target["id"], "model": target["model"], "interfaces": {"ports": []}}, 200
            if path.endswith("/stat/device"):
                return legacy, 200
            if path.endswith("/stat/health") or path.endswith("/stat/sysinfo"):
                return {"data": []}, 200
            if path.endswith("/clients") or path.endswith("/networks") or path.endswith("/switching/lags") or path.endswith("/topology") or path.endswith("/ports/port-anomalies") or path.endswith("/wans") or path.endswith("/enriched-configuration") or path.endswith("/load-balancing/status") or path.endswith("/load-balancing/configuration") or path.endswith("/wan-slas"):
                return {"data": []}, 200
            raise AssertionError("unexpected fixed API route in fixture test")

        api_config.api_key_file = str(key_path)
        api_collector = UniFiAPICollector(
            api_config, request=request, target_profile="ucg-max",
            ssh_target_host=config.host,
        )
        domain = UniFiDomainCollector(config, raw_collector=_FixtureRawCollector(raw_ssh))
        domain.api_collector = api_collector
        normalized = domain.collect()
    return normalized, collected_at


def _send_fixture_report(fixture_directory):
    unifi, collected_at = collect_unifi_fixture(fixture_directory)
    if unifi.get("stale") is not False or unifi.get("transport", {}).get("status") != "available":
        raise RuntimeError("fixture UniFi normalization did not produce a fresh observation")
    _send_normalized_unifi_report(unifi)
    print("UNIFI_FIXTURE_NORMALIZATION=PASS")
    print("UNIFI_FIXTURE_REPORT=ACCEPTED")
    print("UNIFI_RPS_OUTPUT_W=" + str(unifi["rps"]["devices"][0]["total_output_power_w"]))
    print("UNIFI_PROMAX24_PORTS=" + str(sum(
        1 for port in unifi["api"]["telemetry"]["ports"]
        if port.get("device_id") == "fixture-promax24"
    )))


def _send_normalized_unifi_report(unifi):
    from host_collector import collect_client_build

    extension = HostExtensionCollector(
        collect_build_metadata=False, unifi_collector=None,
        hardware_enabled=False, filesystem_enabled=False,
        docker_enabled=False, hermes_enabled=False,
    )
    stats = extension.extension_payload()
    stats["client_build"] = collect_client_build(protocol="device_v2")
    stats["unifi"] = unifi
    stats.update({
        "uptime": 1, "load_1": 0.1, "load_5": 0.1, "load_15": 0.1,
        "tcp": 0, "udp": 0, "process": 1, "thread": 1,
        "memory_total": 1024, "memory_used": 128, "swap_total": 0, "swap_used": 0,
        "hdd_total": 1024, "hdd_used": 128, "cpu": 1, "cpu_cores": 1,
        "network_rx": 0, "network_tx": 0, "network_in": 0, "network_out": 0,
        "io_read": 0, "io_write": 0, "cpu_model": "CI fixture", "os": "CI fixture",
    })
    selection = load_client_selection([])
    envelope = build_envelope(
        selection.device_v2, collected_at=_utc_now(), stats=stats,
        hostname="hardwarestatus-unifi-fixture",
    )
    response = DeviceHTTPSClient(selection.device_v2).send(envelope)
    if response.get("accepted") is not True:
        raise RuntimeError("isolated Server did not accept the normalized UniFi fixture report")


def collect_udm_se_fixture(fixture_directory):
    root = Path(fixture_directory)
    inventory = _load_json(root / "site-inventory.json")
    detail_fixture = _load_json(root / "integration-device-detail.json")
    legacy_fixture = _load_json(root / "legacy-port-telemetry.json")
    rps_fixture = _load_json(root / "rps-stat-device.json")
    ssh = _load_json(root / "ssh-generic.json")
    thermal = _load_json(root / "thermal-hwmon.json")

    devices = [{
        "id": item["id"], "model": item["model"], "state": item["state"],
        # Sanitized stable references preserve only the exact peer-join
        # relationship. They are not real MAC addresses.
        "macAddress": item["id"],
    } for item in inventory["data"]]
    gateways = [item for item in devices
                if item["model"] == "UniFi Dream Machine PRO SE" and item["state"] == "ONLINE"]
    if len(gateways) != 1:
        raise ValueError("sanitized UDM SE gateway identity is not unique")
    target = gateways[0]
    rps_device = next(item for item in devices if item["model"] == "USP RPS")
    rps_ports = []
    for source in rps_fixture["rps_port_table"]:
        port = copy.deepcopy(source)
        peer = port.get("peer")
        if isinstance(peer, dict):
            port["peer"] = {"mac": peer["device_ref"]}
        rps_ports.append(port)
    legacy = {"data": [{
        "device_id": target["id"], "mac": target["macAddress"],
        "model": legacy_fixture["model"], "port_table": legacy_fixture["port_table"],
        "wan1": legacy_fixture["wan1"], "wan2": legacy_fixture["wan2"],
        "last_wan_interfaces": legacy_fixture["last_wan_interfaces"],
    }, {
        "mac": rps_device["macAddress"], "model": "USPRPS",
        "rps": {"rps_port_table": rps_ports},
    }]}
    site = {"id": "fixture-site", "internal_reference": "fixture-default", "name": "sanitized site"}
    detail = {
        "id": target["id"], "model": detail_fixture["model"],
        "interfaces": detail_fixture["interfaces"],
    }
    payloads = {
        "info": {"applicationVersion": "fixture"},
        "sites": {"data": [{"id": site["id"], "internalReference": site["internal_reference"], "name": site["name"]}]},
        "devices": {"data": devices}, "device_detail": detail,
        "device_stats": {"cpuUtilizationPct": None, "memoryUtilizationPct": None},
        "clients": {"data": []}, "networks": {"data": []},
        "lags": {"data": []}, "legacy_stat_device": legacy,
        "legacy_stat_health": {"data": []}, "legacy_stat_sysinfo": {"data": []},
        "topology": {"data": []}, "port_anomalies": {"data": []},
        "wan_official": {"data": []}, "wan_enriched": {"data": []},
        "wan_load_balance": {"data": []}, "wan_load_balance_config": {"data": []},
        "wan_slas": {"data": []},
    }

    def request(_config, path, _key):
        if path.endswith("/info"):
            return payloads["info"], 200
        if path.endswith("/sites") and "/devices" not in path:
            return payloads["sites"], 200
        if path.endswith("/devices"):
            return payloads["devices"], 200
        if path.endswith("/statistics/latest"):
            return payloads["device_stats"], 200
        if path.endswith("/devices/" + target["id"]):
            return detail, 200
        for endpoint, suffix in (
            ("legacy_stat_device", "/stat/device"),
            ("legacy_stat_health", "/stat/health"),
            ("legacy_stat_sysinfo", "/stat/sysinfo"),
        ):
            if path.endswith(suffix):
                return payloads[endpoint], 200
        suffix_map = {
            "/clients": "clients", "/networks": "networks",
            "/switching/lags": "lags", "/topology": "topology",
            "/ports/port-anomalies": "port_anomalies", "/wans": "wan_official",
            "/wan/enriched-configuration": "wan_enriched",
            "/wan/load-balancing/status": "wan_load_balance",
            "/wan/load-balancing/configuration": "wan_load_balance_config",
            "/wan-slas": "wan_slas",
        }
        endpoint = next((name for suffix, name in suffix_map.items() if path.endswith(suffix)), None)
        if endpoint is not None:
            return payloads[endpoint], 200
        raise AssertionError("unexpected sanitized UDM SE fixture route")

    generic = ssh["generic_sources"]
    core = "\n".join([
        "__HS_CPU_TEMP__", generic["cpu_temperature"]["raw"],
        "__HS_PROC_STAT__", generic["proc_stat_cpu"]["raw"],
        "__HS_MEMINFO__", *generic["meminfo"]["raw_lines"],
        "__HS_UPTIME__", generic["uptime_raw"],
        "__HS_LOADAVG__", generic["loadavg_raw"], "__HS_END__",
    ])
    raw = parse_core(core, target_id=target["id"], profile_id="auto")
    raw["collected_at"] = rps_fixture["captured_at_utc"]
    raw["diagnostics"] = {
        "collection_status": "available",
        "fans": _sensor_fans(json.dumps(thermal["sensors_json"])),
        "hardware_cache": None,
        "hardware_cache_status": "unavailable",
    }
    api_config = SimpleNamespace(
        enabled=True, base_url="https://fixture.invalid", ca_file=None,
        tls_sha256=None, timeout_seconds=3, site_id=None,
    )
    config = SimpleNamespace(
        profile_hint="auto", host="192.0.2.10", port=22, username="fixture",
        credential_file="", known_hosts_file="", connect_timeout_seconds=3,
        interval_seconds=60, api=api_config,
    )
    with tempfile.TemporaryDirectory(prefix="hardwarestatus-udm-se-fixture-") as temporary:
        key_path = Path(temporary) / "fixture-api-key"
        key_path.write_text("fixture-only-api-key\n", encoding="ascii")
        key_path.chmod(stat.S_IRUSR | stat.S_IWUSR)
        api_config.api_key_file = str(key_path)
        domain = UniFiDomainCollector(config, raw_collector=_FixtureRawCollector(raw))
        domain.api_collector = UniFiAPICollector(
            api_config, request=request, ssh_target_host=config.host,
        )
        unifi = domain.collect()

    telemetry = unifi["api"]["telemetry"]
    rps_devices = unifi.get("rps", {}).get("devices", [])
    rps = rps_devices[0] if rps_devices else {}
    ports = telemetry["ports"]
    endpoints = unifi.get("api", {}).get("endpoints", [])
    identity_endpoint = next(
        (item for item in endpoints if item.get("name") == "target_identity"),
        None,
    )
    checks = {
        "fresh": unifi.get("stale") is False,
        "ssh": unifi.get("transport", {}).get("status") == "available",
        # This sanitized UDM SE evidence intentionally omits stable MAC/address
        # joins. Strict target binding must stay unresolved while site-level
        # inventory, Ethernet, and RPS observations remain usable.
        "api_partial": unifi.get("api", {}).get("status") == "partial",
        "identity_unresolved": (
            (telemetry.get("identity") is None)
            and isinstance(identity_endpoint, dict)
            and identity_endpoint.get("status") == "error"
            and identity_endpoint.get("error", {}).get("code") == "api_target_identity_unresolved"
        ),
        "rps_output": rps.get("total_output_power_w") == 126,
        "rps_ports": len(rps.get("ports", [])) == 6,
        "udm_ports": len([port for port in ports if port.get("model_id") == "UDM-SE"]) == 11,
        "promax_ports": len([port for port in ports if port.get("model_id") == "USW-Pro-Max-24-PoE"]) == 26,
        "rps_ethernet_isolation": not any(
            port.get("device_id") == rps.get("device_id") for port in ports
        ),
    }
    if not all(checks.values()):
        summary = ",".join(key + "=" + ("pass" if ok else "fail") for key, ok in checks.items())
        raise RuntimeError("UDM SE/RPS fixture checks: " + summary)

    return unifi, rps_fixture["captured_at_utc"]


def _send_udm_se_fixture_report(fixture_directory):
    unifi, _captured_at = collect_udm_se_fixture(fixture_directory)
    _send_normalized_unifi_report(unifi)
    print("UDM_SE_FIXTURE_NORMALIZATION=PASS")
    print("UDM_SE_FIXTURE_REPORT=ACCEPTED")
    print("UDM_SE_API_STATUS=partial")
    print("UDM_SE_TARGET_IDENTITY=unresolved_as_expected")
    print("UDM_SE_RPS_OUTPUT_W=126")
    print("UDM_SE_ETHERNET_PORTS=11")
    print("UDM_SE_PROMAX24_ETHERNET_PORTS=26")


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture-directory", required=True)
    parser.add_argument("--scenario", choices=("ucg-max", "udm-se"), default="ucg-max")
    parser.add_argument("--send-report", action="store_true")
    arguments = parser.parse_args(argv)
    try:
        if arguments.send_report:
            if arguments.scenario == "udm-se":
                _send_udm_se_fixture_report(arguments.fixture_directory)
            else:
                _send_fixture_report(arguments.fixture_directory)
        else:
            if arguments.scenario == "udm-se":
                normalized, _ = collect_udm_se_fixture(arguments.fixture_directory)
            else:
                normalized, _ = collect_unifi_fixture(arguments.fixture_directory)
            print("UNIFI_FIXTURE_STATUS=" + normalized["api"]["status"])
    except (APIError, OSError, ValueError, KeyError, TypeError, AssertionError, RuntimeError):
        print("UNIFI_FIXTURE=FAIL", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
