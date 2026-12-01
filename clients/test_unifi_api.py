import hashlib
import json
import os
import ssl
import tempfile
import unittest
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from unifi_api import API_COLLECTION_MAX_SECONDS, API_ENDPOINTS, APIError, MODEL_CATALOG, UniFiAPICollector, _annotate_wan_payload, _context, _read_key, _request, _port_record, _ports, _device_descriptor, _device_name, _device_summary, _identity, _merge_wans, _network_groups, _statistics_wans, _site_records, _target_device, _v2_site_path, _legacy_site_path, _rps_projection, _rps_state, _telemetry, _wans_and_uplinks
from unifi_model_catalog import resolve_model


class UniFiAPITests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.key = Path(self.tmp.name) / "api-key"
        self.key.write_text("redacted-test-key\n", encoding="ascii")
        os.chmod(self.key, 0o600)
        self.config = SimpleNamespace(
            base_url="https://192.168.68.1:443", api_key_file=str(self.key),
            ca_file=None, tls_sha256=None, timeout_seconds=3
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_rps_projection_uses_verified_models_and_exact_peer_identity(self):
        fixture = json.loads((ROOT / "unifi_fixtures" / "usp-rps-raw.json").read_text(encoding="utf-8"))
        result = _rps_projection(fixture["legacy_stat_device"], fixture["devices"], fixture["collected_at"])
        self.assertEqual(result["source"], "legacy_stat_device")
        self.assertEqual((result["collection_status"], result["observed"]), ("available", True))
        self.assertEqual(len(result["devices"]), 1)
        rps = result["devices"][0]
        self.assertEqual((rps["device_id"], rps["model"], rps["legacy_model"]), ("rps-device-01", "USP RPS", "USPRPS"))
        self.assertEqual((rps["model_id"], rps["model_profile_status"]), ("USP-RPS", "known"))
        self.assertEqual(len(rps["capabilities"]["dc_outputs"]["items"]), 6)
        self.assertEqual([rail["max_capacity_w"] for rail in rps["capabilities"]["dc_power_rails"]], [350, 600])
        self.assertTrue(rps["telemetry_observed"])
        self.assertEqual(len(rps["ports"]), 6)
        self.assertEqual(rps["ports"][4]["connection_state"], "delivering_power")
        self.assertTrue(rps["ports"][4]["power_delivering"])
        self.assertEqual(rps["ports"][4]["protected_device_id"], "protected-device-hd24")
        self.assertEqual(rps["ports"][5]["protected_device_id"], "protected-device-promax24")
        self.assertEqual(rps["ports"][4]["output_12v"]["power_w"], 21)
        self.assertEqual(rps["ports"][5]["output_12v"]["power_w"] + rps["ports"][5]["output_54v"]["power_w"], 80)
        self.assertNotIn("rails", rps)
        self.assertEqual(rps["total_output_power_w"], 101)
        self.assertEqual(rps["total_output_power_quality"], "same_sample_port_sum")
        self.assertNotIn("power_source", repr(result))
        self.assertNotIn("identity-", repr(result))

    def test_rps_unobserved_or_missing_source_is_component_scoped(self):
        fixture = json.loads((ROOT / "unifi_fixtures" / "usp-rps-raw.json").read_text(encoding="utf-8"))
        no_rps = _rps_projection(fixture["legacy_stat_device"], [], fixture["collected_at"])
        self.assertEqual((no_rps["collection_status"], no_rps["observed"], no_rps["devices"]), ("not_observed", False, []))
        missing_source = _rps_projection(None, fixture["devices"], fixture["collected_at"])
        self.assertEqual(missing_source["collection_status"], "unavailable")
        self.assertTrue(missing_source["observed"])
        self.assertEqual(missing_source["devices"][0]["total_output_power_w"], None)
        self.assertIsNotNone(missing_source["error"])

    def test_rps_partial_disconnected_and_invalid_observations_remain_bounded(self):
        fixture = json.loads((ROOT / "unifi_fixtures" / "usp-rps-raw.json").read_text(encoding="utf-8"))
        partial = json.loads(json.dumps(fixture["legacy_stat_device"]))
        partial["data"][0]["rps"]["rps_port_table"].pop()
        result = _rps_projection(partial, fixture["devices"], fixture["collected_at"])
        self.assertEqual(result["collection_status"], "partial")
        self.assertEqual(len(result["devices"][0]["ports"]), 5)
        self.assertIsNone(result["devices"][0]["total_output_power_w"])

        no_ports = json.loads(json.dumps(fixture["legacy_stat_device"]))
        no_ports["data"][0]["rps"]["rps_port_table"] = []
        result = _rps_projection(no_ports, fixture["devices"], fixture["collected_at"])
        self.assertEqual(result["collection_status"], "partial")
        self.assertEqual(result["devices"][0]["ports"], [])
        self.assertIsNone(result["devices"][0]["total_output_power_w"])

        invalid = json.loads(json.dumps(fixture["legacy_stat_device"]))
        invalid_port = invalid["data"][0]["rps"]["rps_port_table"][4]
        invalid_port["power_12v_power"] = "not-a-number"
        result = _rps_projection(invalid, fixture["devices"], fixture["collected_at"])
        disconnected = result["devices"][0]["ports"][0]
        self.assertEqual(disconnected["connection_state"], "disconnected")
        self.assertFalse(disconnected["power_delivering"])
        bad_measurement = result["devices"][0]["ports"][4]
        self.assertIsNone(bad_measurement["output_12v"]["power_w"])
        self.assertEqual(bad_measurement["output_54v"]["power_w"], 0)
        self.assertEqual(bad_measurement["power_quality"], "unavailable")
        self.assertIsNone(result["devices"][0]["total_output_power_w"])

    def test_rps_unverified_api_model_does_not_claim_rps_or_static_capabilities(self):
        fixture = json.loads((ROOT / "unifi_fixtures" / "usp-rps-raw.json").read_text(encoding="utf-8"))
        fixture["devices"][0]["model"] = "Unverified RPS Variant"
        result = _rps_projection(fixture["legacy_stat_device"], fixture["devices"], fixture["collected_at"])
        self.assertEqual(result["collection_status"], "not_observed")
        self.assertEqual(result["devices"], [])

    def test_full_collect_keeps_rps_dc_and_ethernet_site_projections_separate(self):
        captured = json.loads((ROOT / "unifi_fixtures" / "usp-rps-raw.json").read_text(encoding="utf-8"))
        rps_model = resolve_model(MODEL_CATALOG, "USP RPS", kind="api_model")
        self.assertEqual((rps_model["schema_version"], rps_model["device_type"]), (2, "rps"))
        self.assertNotIn("ports", rps_model)
        target = {"id": "ucg-max-target", "model": "UCG Max", "name": "UCG Max", "type": "gateway", "state": "ONLINE"}
        ethernet_devices = [
            {"id": "udw-device", "model": "UniFi Dream Wall", "name": "Dream Wall", "type": "gateway", "state": "OFFLINE"},
            {"id": "pro-hd-device", "model": "USW Pro HD 24", "name": "Pro HD", "type": "switch", "state": "ONLINE"},
            {"id": "promax24-device", "model": "USW Pro Max 24 PoE", "name": "Pro Max 24", "type": "switch", "state": "ONLINE"},
            {"id": "u6-mesh-device", "model": "U6 Mesh", "name": "Mesh AP", "type": "ap", "state": "ONLINE"},
            {"id": "unknown-device", "model": "Uncatalogued Test Device", "name": "Unknown", "type": "switch", "state": "ONLINE"},
        ]
        devices = [target] + captured["devices"] + ethernet_devices
        legacy = json.loads(json.dumps(captured["legacy_stat_device"]))
        for device in [target] + ethernet_devices:
            legacy["data"].append({
                "device_id": device["id"], "model": device["model"],
                "port_table": [{
                    "port_idx": 1, "name": "Port 1", "up": True,
                    "speed": 1000, "rx_bytes": 1000, "tx_bytes": 2000,
                    "port_poe": device["id"] == "promax24-device",
                    "poe_power": "3.25" if device["id"] == "promax24-device" else "0",
                }],
            })

        def collect_site(legacy_payload, *, identity_available=True):
            calls = []
            def request(_config, path, _key):
                calls.append(path)
                if path.endswith("/info"):
                    return {"applicationVersion": "10.5.67"}, 200
                if path.endswith("/sites"):
                    return {"data": [{"id": "site-test", "internalReference": "default", "name": "Test Site"}]}, 200
                if path.endswith("/devices"):
                    return {"data": devices}, 200
                if path.endswith("/devices/ucg-max-target/statistics/latest"):
                    return {"cpuUtilizationPct": 12.5, "memoryUtilizationPct": 41.0, "uptimeSec": 1234}, 200
                if path.endswith("/devices/ucg-max-target"):
                    return {"id": target["id"], "model": target["model"], "interfaces": {"ports": []}}, 200
                if path.endswith("/clients") or path.endswith("/networks") or path.endswith("/switching/lags") or path.endswith("/topology") or path.endswith("/ports/port-anomalies") or path.endswith("/wans") or path.endswith("/enriched-configuration") or path.endswith("/load-balancing/status") or path.endswith("/load-balancing/configuration") or path.endswith("/wan-slas"):
                    return {"data": []}, 200
                if path.endswith("/stat/device"):
                    return legacy_payload, 200
                if path.endswith("/stat/health") or path.endswith("/stat/sysinfo"):
                    return {"data": []}, 200
                raise AssertionError("unexpected API fixture route")
            collector = UniFiAPICollector(
                self.config, request=request, target_profile="ucg-max",
                ssh_target_host=None if identity_available else "192.0.2.99",
            )
            result = collector.collect()
            self.assertEqual(len(calls), len(set(calls)), "fixture API route was requested more than once")
            return result

        result = collect_site(legacy)
        self.assertEqual(result["status"], "available")
        self.assertIsNone(result["error"])
        self.assertTrue(all(item["status"] == "ok" for item in result["endpoints"]))
        telemetry = result["telemetry"]
        self.assertEqual(telemetry["rps"]["collection_status"], "available")
        self.assertEqual(len(telemetry["rps"]["devices"][0]["ports"]), 6)
        self.assertEqual(telemetry["rps"]["devices"][0]["total_output_power_w"], 101)
        self.assertNotIn("rps-device-01", {item["device_id"] for item in telemetry["ports"]})
        self.assertEqual(telemetry["port_summary"]["poe_total_power_w"], 3.25)
        self.assertEqual(telemetry["identity"]["model"], "UCG Max")
        ports_per_device = {}
        for item in telemetry["ports"]:
            ports_per_device[item["device_id"]] = ports_per_device.get(item["device_id"], 0) + 1
        self.assertEqual(ports_per_device, {
            "ucg-max-target": 5,
            "udw-device": 20,
            "pro-hd-device": 28,
            "promax24-device": 26,
            "u6-mesh-device": 1,
            "unknown-device": 1,
            "protected-device-hd24": 28,
            "protected-device-promax24": 26,
        })
        promax_ports = [item for item in telemetry["ports"] if item["device_id"] == "promax24-device"]
        self.assertEqual(len(promax_ports), 26)
        self.assertEqual({item["model_id"] for item in promax_ports}, {"USW-Pro-Max-24-PoE"})

        unresolved = collect_site(legacy, identity_available=False)
        self.assertEqual(unresolved["status"], "partial")
        self.assertEqual(next(item for item in unresolved["endpoints"] if item["name"] == "devices")["status"], "ok")
        target_identity = next(item for item in unresolved["endpoints"] if item["name"] == "target_identity")
        self.assertEqual(target_identity["error"]["code"], "api_target_identity_unresolved")
        unresolved_telemetry = unresolved["telemetry"]
        self.assertEqual(unresolved_telemetry["rps"]["devices"][0]["total_output_power_w"], 101)
        self.assertNotIn("rps-device-01", {item["device_id"] for item in unresolved_telemetry["ports"]})
        self.assertEqual(len([item for item in unresolved_telemetry["ports"] if item["device_id"] == "promax24-device"]), 26)
        self.assertIsNone(unresolved_telemetry["identity"])
        self.assertEqual(next(item for item in promax_ports if item["port_idx"] == 1)["poe"]["power_w"], 3.25)
        unknown = next(item for item in telemetry["ports"] if item["device_id"] == "unknown-device")
        self.assertNotIn("model_id", unknown)
        self.assertEqual(unknown["port_idx"], 1)

        # A deterministic synthetic 99 W vector checks same-snapshot summing
        # without changing the committed captured 101 W observation.
        expected_99 = json.loads(json.dumps(legacy))
        expected_99["data"][0]["rps"]["rps_port_table"][5]["power_54v_power"] = "65"
        result_99 = collect_site(expected_99)
        self.assertEqual(result_99["telemetry"]["rps"]["devices"][0]["total_output_power_w"], 99)

    def test_live_udm_se_snapshot_runs_full_collect_and_telemetry_pipeline(self):
        fixture_root = ROOT.parent / "reports" / "udm-se-discovery" / "sanitized"
        def read_fixture(name):
            return json.loads((fixture_root / name).read_text(encoding="utf-8"))

        inventory = read_fixture("site-inventory.json")
        detail_fixture = read_fixture("integration-device-detail.json")
        legacy_fixture = read_fixture("legacy-port-telemetry.json")
        rps_fixture = read_fixture("rps-stat-device.json")
        self.assertEqual(inventory["count"], len(inventory["data"]))
        self.assertEqual(rps_fixture["derived_same_response_sum"]["total"], 126)
        self.assertEqual(rps_fixture["captured_at_utc"], legacy_fixture["captured_at_utc"])

        devices = []
        for entry in inventory["data"]:
            # Sanitized stable references replace device IDs and MAC values;
            # equality relationships are retained so the exact RPS peer join
            # can be exercised without retaining a real identifier.
            devices.append({
                "id": entry["id"], "model": entry["model"],
                "state": entry["state"], "macAddress": entry["id"],
            })
        gateways = [item for item in devices if item["model"] == "UniFi Dream Machine PRO SE" and item["state"] == "ONLINE"]
        self.assertEqual(len(gateways), 1)
        gateway = gateways[0]
        rps_device = next(item for item in devices if item["model"] == "USP RPS")

        rps_ports = []
        for source_port in rps_fixture["rps_port_table"]:
            port = dict(source_port)
            peer = source_port.get("peer")
            if isinstance(peer, dict):
                port["peer"] = {"mac": peer["device_ref"]}
            rps_ports.append(port)
        legacy_payload = {"data": [
            {
                "device_id": gateway["id"], "mac": gateway["macAddress"],
                "model": legacy_fixture["model"],
                "port_table": legacy_fixture["port_table"],
                "wan1": legacy_fixture["wan1"], "wan2": legacy_fixture["wan2"],
                "last_wan_interfaces": legacy_fixture["last_wan_interfaces"],
            },
            {"mac": rps_device["macAddress"], "model": "USPRPS", "rps": {"rps_port_table": rps_ports}},
        ]}
        site = {"id": "fixture-site", "internal_reference": "fixture-default", "name": "sanitized site"}
        detail = {
            "id": gateway["id"], "model": detail_fixture["model"],
            "interfaces": detail_fixture["interfaces"],
        }
        payloads = {
            "info": {"applicationVersion": "11.0.104"},
            "sites": {"data": [{"id": site["id"], "internalReference": site["internal_reference"], "name": site["name"]}]},
            "devices": {"data": devices}, "device_detail": detail,
            "device_stats": {"cpuUtilizationPct": None, "memoryUtilizationPct": None},
            "clients": {"data": []}, "networks": {"data": []},
            "lags": {"data": []}, "legacy_stat_device": legacy_payload,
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
            if path.endswith("/devices/" + gateway["id"]):
                return detail, 200
            for endpoint, suffix in (
                ("legacy_stat_device", "/stat/device"),
                ("legacy_stat_health", "/stat/health"),
                ("legacy_stat_sysinfo", "/stat/sysinfo"),
            ):
                if path.endswith(suffix):
                    return payloads[endpoint], 200
            if any(path.endswith(suffix) for suffix in (
                "/clients", "/networks", "/switching/lags", "/topology",
                "/ports/port-anomalies", "/wans", "/wan/enriched-configuration",
                "/wan/load-balancing/status", "/wan/load-balancing/configuration", "/wan-slas",
            )):
                endpoint = next((name for name, suffix in (
                    ("clients", "/clients"), ("networks", "/networks"), ("lags", "/switching/lags"),
                    ("topology", "/topology"), ("port_anomalies", "/ports/port-anomalies"),
                    ("wan_official", "/wans"), ("wan_enriched", "/wan/enriched-configuration"),
                    ("wan_load_balance", "/wan/load-balancing/status"),
                    ("wan_load_balance_config", "/wan/load-balancing/configuration"), ("wan_slas", "/wan-slas"),
                ) if path.endswith(suffix)), None)
                return payloads[endpoint], 200
            raise AssertionError("unexpected sanitized UDM SE fixture route")

        with patch("unifi_api._now", return_value=rps_fixture["captured_at_utc"]):
            expected_payloads = dict(payloads)
            expected_payloads.pop("device_detail", None)
            expected_payloads.pop("device_stats", None)
            expected = _telemetry(
                expected_payloads, site=site, target=None,
                previous_samples={}, sample_time=1.0,
            )
            result = UniFiAPICollector(
                self.config, request=request, ssh_target_host="192.0.2.10",
                clock=lambda: 1.0,
            ).collect()
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["error"]["code"], "api_partial_failure")
        self.assertEqual(result["telemetry"], expected)
        self.assertIsNone(result["telemetry"]["identity"])
        target_identity = next(item for item in result["endpoints"] if item["name"] == "target_identity")
        self.assertEqual(target_identity["error"]["code"], "api_target_identity_unresolved")
        self.assertEqual(next(item for item in result["endpoints"] if item["name"] == "devices")["status"], "ok")
        self.assertFalse(any(item["name"] in {"device_detail", "device_stats"} for item in result["endpoints"]))

        telemetry = result["telemetry"]
        rps = telemetry["rps"]["devices"][0]
        self.assertEqual(rps["model_id"], "USP-RPS")
        self.assertEqual(rps["total_output_power_w"], 126)
        self.assertEqual([rps["ports"][i]["measured_power_w"] for i in (2, 4, 5)], [24, 23, 79])
        self.assertEqual([rps["ports"][i]["relationship_status"] for i in (2, 4, 5)], ["matched"] * 3)
        self.assertEqual([rps["ports"][i]["protected_device_model"] for i in (2, 4, 5)], [
            "UniFi Dream Machine PRO SE", "USW Pro HD 24", "USW Pro Max 24 PoE",
        ])
        self.assertNotIn("power_source", rps)

        ports = telemetry["ports"]
        keys = [(item["device_id"], item["port_idx"]) for item in ports]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertTrue(all(item["device_id"] in {device["id"] for device in devices} for item in ports))
        self.assertNotIn(rps["device_id"], {item["device_id"] for item in ports})
        counts = {device["model"]: sum(1 for item in ports if item["device_id"] == device["id"]) for device in devices}
        self.assertEqual(counts["UniFi Dream Machine PRO SE"], 11)
        self.assertEqual(counts["USW Pro HD 24"], 28)
        self.assertEqual(counts["USW Pro Max 24 PoE"], 26)

    def test_rps_never_enters_ethernet_table_when_matched_or_static_only(self):
        captured = json.loads((ROOT / "unifi_fixtures" / "usp-rps-raw.json").read_text(encoding="utf-8"))
        target = {"id": "ucg-max-target", "model": "UCG Max"}
        rps = captured["devices"][0]
        matched = json.loads(json.dumps(captured["legacy_stat_device"]))
        matched["data"][0]["device_id"] = rps["id"]
        matched["data"][0]["port_table"] = [{"port_idx": 1, "up": True, "port_poe": True, "poe_power": "99"}]
        for legacy in (matched, {"data": []}):
            ports, summary = _ports(
                legacy, target, {}, 1.0, devices=[target, rps],
            )
            self.assertFalse(any(item["device_id"] == rps["id"] for item in ports or []))
            self.assertFalse(any(item.get("device_id") == rps["id"] for item in (ports or [])))
            if summary is not None:
                self.assertNotEqual(summary.get("poe_total_power_w"), 99)

    def test_rps_relationship_never_falls_back_to_peer_name(self):
        fixture = json.loads((ROOT / "unifi_fixtures" / "usp-rps-raw.json").read_text(encoding="utf-8"))
        fixture["legacy_stat_device"]["data"][0]["rps"]["rps_port_table"][4]["peer"]["mac"] = "unmatched-peer"
        result = _rps_projection(fixture["legacy_stat_device"], fixture["devices"], fixture["collected_at"])
        port = result["devices"][0]["ports"][4]
        self.assertEqual(port["relationship_status"], "not_observed")
        self.assertIsNone(port["protected_device_id"])
        self.assertEqual(port["protected_device_model"], None)
        self.assertTrue(port["power_delivering"])

    def test_rps_state_vocabulary_does_not_conflate_unknown_with_standby(self):
        expected = {
            "Disconnected": "disconnected",
            "Connecting": "connecting",
            "Connected (Standby)": "connected_standby",
            "Delivering Power": "delivering_power",
            "Insufficient Power Availability": "insufficient_power",
            "Power Overload": "power_overload",
            "PSU Power Overload": "psu_power_overload",
            "Disabled": "disabled",
        }
        for raw, normalized in expected.items():
            with self.subTest(raw=raw):
                self.assertEqual(_rps_state(raw), normalized)
        self.assertEqual(_rps_state("connected"), "unknown")

    def test_explicit_pin_uses_pin_only_context_without_implicit_fallback(self):
        context = _context(None, "a" * 64)
        self.assertFalse(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_NONE)
        verified = _context(None, None)
        self.assertTrue(verified.check_hostname)
        self.assertEqual(verified.verify_mode, ssl.CERT_REQUIRED)

    def test_certificate_pin_is_verified_before_api_key_is_sent(self):
        events = []
        certificate = b"test-certificate"

        class Socket:
            def getpeercert(self, *, binary_form=False):
                events.append("certificate")
                return certificate if binary_form else {}

        class Response:
            status = 200
            def read(self, limit):
                return b"{}"
            def getheader(self, name, default=""):
                return "application/json"

        class Connection:
            def __init__(self, *args, **kwargs):
                self.sock = None
            def connect(self):
                events.append("connect")
                self.sock = Socket()
            def request(self, method, path, headers):
                events.append("request")
                self.assert_key = "X-API-Key" in headers
            def getresponse(self):
                return Response()
            def close(self):
                pass

        self.config.tls_sha256 = hashlib.sha256(certificate).hexdigest()
        with patch("unifi_api.HTTPSConnection", Connection):
            payload, status = _request(self.config, "/proxy/network/integration/v1/info", "redacted-test-key")
        self.assertEqual((payload, status), ({}, 200))
        self.assertEqual(events, ["connect", "certificate", "request"])

    def test_pin_mismatch_never_transmits_api_key(self):
        events = []

        class Socket:
            def getpeercert(self, *, binary_form=False):
                events.append("certificate")
                return b"wrong-certificate"

        class Connection:
            def __init__(self, *args, **kwargs):
                self.sock = None
            def connect(self):
                events.append("connect")
                self.sock = Socket()
            def request(self, method, path, headers):
                events.append("request")
            def close(self):
                pass

        self.config.tls_sha256 = "a" * 64
        with patch("unifi_api.HTTPSConnection", Connection), self.assertRaises(APIError) as captured:
            _request(self.config, "/proxy/network/integration/v1/info", "redacted-test-key")
        self.assertEqual(captured.exception.code, "api_tls_failure")
        self.assertEqual(events, ["connect", "certificate"])

    def test_key_is_file_backed_and_not_returned_by_payload(self):
        self.assertEqual(_read_key(str(self.key)), "redacted-test-key")
        result = UniFiAPICollector(self.config, request=lambda config, path, key: ({}, 200), target_profile="udw").collect()
        self.assertNotIn("redacted-test-key", repr(result))

    def test_symlink_and_insecure_key_are_rejected(self):
        link = Path(self.tmp.name) / "link"
        link.symlink_to(self.key)
        with self.assertRaises(APIError) as ctx:
            _read_key(str(link))
        self.assertEqual(ctx.exception.code, "api_key_file_error")
        os.chmod(self.key, 0o644)
        with self.assertRaises(APIError):
            _read_key(str(self.key))

    def _fixture_request(self, calls, *, sites=None, devices=None, fail=None):
        sites = sites or [{"id": "site-a", "internalReference": "default", "name": "Default"}]
        devices = devices or [
            {"id": "ap-1", "model": "U6-Pro", "name": "Access Point", "state": "ONLINE"},
            {"id": "switch-1", "model": "USW", "name": "Switch", "state": "ONLINE"},
            {"id": "udw-1", "model": "UDW", "name": "UDW", "type": "gateway", "firmwareVersion": "5.0", "state": "ONLINE"},
        ]

        def request(config, path, key):
            calls.append(path)
            if fail and path.endswith(fail):
                raise APIError("api_endpoint_unsupported", status=404)
            if path.endswith("/info"):
                return {"applicationVersion": "10.5.67"}, 200
            if path.endswith("/sites"):
                return {"offset": 0, "limit": 25, "count": len(sites), "data": sites}, 200
            if "/devices/" in path and path.endswith("/statistics/latest"):
                return {"cpuUtilizationPct": 12.5, "memoryUtilizationPct": 41.0,
                        "loadAverage1Min": 1.1, "loadAverage5Min": 1.2,
                        "loadAverage15Min": 1.3, "uptimeSec": 1234,
                        "lastHeartbeatAt": "2026-01-01T00:00:00Z",
                        "uplink": {"rxRateBps": 100, "txRateBps": 200},
                        "wans": [{"id": "wan1", "status": {"state": "ONLINE", "isp": "Example ISP", "linkSpeedMbps": 2500},
                                  "metrics": {"latencyMs": 2.5, "packetLossPercent": 0.0, "jitterMs": 0.1}}]}, 200
            if "/devices/" in path:
                return {"id": "udw-1", "model": "UDW", "name": "UDW", "type": "gateway", "firmwareVersion": "5.0", "state": "ONLINE",
                        "interfaces": {"ports": [{"idx": 1, "state": "UP", "speedMbps": 2500, "maxSpeedMbps": 2500}, {"idx": 2, "state": "DOWN", "maxSpeedMbps": 1000}]}}, 200
            if path.endswith("/devices"):
                return {"data": devices}, 200
            if path.endswith("/clients"):
                return {"data": [{"id": "c1", "type": "WIRED"}, {"id": "c2", "type": "WIRELESS"}]}, 200
            if path.endswith("/networks"):
                return {"data": [{"id": "n1", "vlanId": 10}, {"id": "n2", "management": True}]}, 200
            if path.startswith("/proxy/network/api/s/") and path.endswith("/stat/device"):
                return {"data": [{"device_id": "udw-1", "model": "UDW", "port_table": [{"port_idx": 1, "name": "Port 1", "media": "GE", "up": True, "enable": True, "speed": 1000, "full_duplex": True, "autoneg": True, "is_uplink": True, "rx_bytes": 1000, "tx_bytes": 2000, "rx_packets": 10, "tx_packets": 20, "rx_errors": 0, "tx_errors": 1, "rx_dropped": 2, "tx_dropped": 3, "port_poe": False, "poe_power": "0.00", "last_connection": {"connected": True}}]}]}, 200
            if path.startswith("/proxy/network/api/s/") and path.endswith("/stat/health"):
                return {"data": [{"device_id": "udw-1", "wan_status": [{"id": "wan1", "isp_name": "Example ISP", "asn": 64500, "alive": True}]}]}, 200
            if path.startswith("/proxy/network/api/s/") and path.endswith("/stat/sysinfo"):
                return {"data": []}, 200
            if path.endswith("/switching/lags"):
                return {"data": []}, 200
            if path.endswith("/topology") or path.endswith("/ports/port-anomalies"):
                raise APIError("api_endpoint_unsupported", status=404)
            if path.endswith("/wans"):
                return {"data": [{"id": "wan1", "name": "Primary", "interface": "WAN"}, {"id": "wan2", "name": "WAN2", "interface": "WAN2"}]}, 200
            if path.endswith("/enriched-configuration"):
                return {"data": [{"id": "wan1", "networkGroup": "wan"}, {"id": "wan2", "networkGroup": "wan2"}]}, 200
            if path.endswith("/load-balancing/status"):
                return {"data": [{"id": "wan1", "role": "active"}, {"id": "wan2", "role": "backup"}]}, 200
            if path.endswith("/load-balancing/configuration"):
                return {"data": [{"id": "wan1", "priority": 1}, {"id": "wan2", "priority": 2}]}, 200
            if path.endswith("/wan-slas"):
                return {"data": []}, 200
            if path.endswith("/isp-status"):
                return {"data": [{"id": "wan1", "networkGroup": "wan", "speedtestHistory": [{"timestamp": "2026-01-01T00:00:00Z", "latencyMs": 2.5, "downloadMbps": 900, "uploadMbps": 100}]}]}, 200
            raise AssertionError(f"unexpected request path: {path}")

        return request

    def test_single_site_selection_and_site_scoped_paths(self):
        calls = []
        result = UniFiAPICollector(self.config, request=self._fixture_request(calls), target_profile="udw").collect()
        self.assertEqual(result["status"], "available")
        self.assertIsNone(result["error"])
        self.assertEqual([x["name"] for x in result["endpoints"]], [
            "info", "sites", "devices", "device_detail", "device_stats", "clients", "networks",
            "lags", "legacy_stat_device", "legacy_stat_health", "legacy_stat_sysinfo", "topology", "port_anomalies", "wan_official", "wan_enriched", "wan_load_balance", "wan_load_balance_config", "wan_slas", "wan_isp_status", "normalization"
        ])
        by_name = {item["name"]: item for item in result["endpoints"]}
        self.assertTrue(by_name["device_detail"]["required"])
        self.assertTrue(by_name["device_stats"]["required"])
        self.assertFalse(by_name["clients"]["required"])
        self.assertTrue(by_name["normalization"]["required"])
        self.assertIn("/proxy/network/integration/v1/sites/site-a/devices", calls)
        self.assertIn("/proxy/network/integration/v1/sites/site-a/clients", calls)
        self.assertIn("/proxy/network/integration/v1/sites/site-a/networks", calls)
        self.assertIn("/proxy/network/v2/api/site/default/topology", calls)
        self.assertIn("/proxy/network/api/s/default/stat/health", calls)
        self.assertNotIn("/proxy/network/integration/v1/devices", calls)
        self.assertNotIn("/proxy/network/integration/v1/clients", calls)
        self.assertNotIn("/proxy/network/integration/v1/networks", calls)
        telemetry = result["telemetry"]
        self.assertEqual(telemetry["wans"][0]["id"], "wan1")
        self.assertEqual(telemetry["wans"][0]["isp"], "Example ISP")
        self.assertEqual(telemetry["wans"][0]["role"], "active")
        self.assertEqual(telemetry["wans"][0]["asn"], "64500")
        self.assertEqual(telemetry["wans"][0]["speedtest"]["download_mbps"], 900.0)
        self.assertEqual(telemetry["wans"][0]["latency_ms"], 2.5)
        self.assertEqual(telemetry["wans"][0]["packet_loss_percent"], 0.0)
        self.assertEqual(telemetry["identity"]["model"], "UDW")
        self.assertEqual(telemetry["devices"]["total"], 3)
        self.assertEqual(telemetry["clients"], {"total": 2, "wired": 1, "wireless": 1, "observed": True})
        self.assertEqual(telemetry["networks"], {"total": 2, "vlan": 1})
        # The API's legacy UDW token is not a verified Catalog alias. The
        # runtime observation remains preserved and cannot unlock static
        # catalog ports.
        self.assertEqual(len(telemetry["ports"]), 1)
        self.assertEqual(telemetry["ports"][0]["port_idx"], 1)
        self.assertNotIn("max_speed_mbps", telemetry["ports"][0])
        self.assertNotIn("model_id", telemetry["ports"][0])
        self.assertNotIn("connector", telemetry["ports"][0])
        self.assertEqual(telemetry["ports"][0]["rx_bytes"], 1000)
        self.assertNotIn("rx_bps", telemetry["ports"][0])
        self.assertEqual(telemetry["port_summary"]["up"], 1)
        self.assertEqual(telemetry["port_summary"]["down"], 0)
        self.assertEqual(telemetry["lags"], [])
        self.assertIsNone(telemetry["topology"])
        self.assertIsNone(telemetry["anomalies"])
        # Latest-statistics rates are intentionally not projected into the
        # strict Device v2 uplink model (which only accepts link metadata).
        self.assertTrue(telemetry["uplinks"])
        self.assertTrue(all(set(item) <= {"device_id", "name", "model", "model_id", "model_profile_status", "device_type", "management_ip", "online", "link_state", "speed_mbps", "duplex", "wan_id"}
                            for item in telemetry["uplinks"]))
        target_uplink = next(item for item in telemetry["uplinks"] if item.get("name") == "UDW")
        # Port negotiation is not a WAN link-speed source.
        self.assertNotIn("speed_mbps", target_uplink)
        self.assertEqual(telemetry["wans"][0]["link_speed_mbps"], 2500)

    def test_site_model_keeps_integration_and_internal_namespaces(self):
        sites = _site_records({"data": [{"id": "uuid-123", "internalReference": "default", "name": "Main"}]})
        self.assertEqual(sites, [{"id": "uuid-123", "internal_reference": "default", "name": "Main"}])
        self.assertEqual(_v2_site_path("default", "wan/enriched-configuration"), "/proxy/network/v2/api/site/default/wan/enriched-configuration")
        self.assertEqual(_legacy_site_path("default", "stat/health"), "/proxy/network/api/s/default/stat/health")
        self.assertNotIn("uuid-123", _v2_site_path("default", "topology"))

    def test_verified_pro_max_24_api_identity_resolves_in_runtime_descriptor(self):
        descriptor = _device_descriptor(
            {"id": "synthetic-device", "model": "USW Pro Max 24 PoE", "type": "switch"},
            include_capabilities=True,
        )
        self.assertEqual(descriptor["model"], "USW Pro Max 24 PoE")
        self.assertEqual(descriptor["model_id"], "USW-Pro-Max-24-PoE")
        self.assertEqual(descriptor["model_profile_status"], "known")
        self.assertEqual(
            descriptor["capabilities"]["poe"]["absolute_max_poe_budget_w"],
            400,
        )

    def test_shared_device_name_extraction_uses_priority_and_skips_invalid_values(self):
        cases = (
            ({"label": "Label Only"}, "Label Only"),
            ({"name": "", "label": "Label Fallback"}, "Label Fallback"),
            ({"name": "   ", "display_name": "  Display Name  ", "label": "Label"}, "Display Name"),
            ({"name": 123, "display_name": [], "displayName": "Camel Name", "label": "Label"}, "Camel Name"),
            ({"name": None, "display_name": "", "displayName": " ", "hostname": "Host Name", "label": "Label"}, "Host Name"),
            ({"name": "Preferred", "display_name": "Second", "displayName": "Third", "hostname": "Fourth", "label": "Last"}, "Preferred"),
            ({"name": {"value": "not a string"}, "display_name": None, "displayName": False, "hostname": "", "label": "  Final Label  "}, "Final Label"),
            ({"name": "  ", "display_name": 9, "displayName": None, "hostname": [], "label": ""}, None),
        )
        for record, expected in cases:
            with self.subTest(record=record):
                self.assertEqual(_device_name(record), expected)

    def test_identity_descriptor_and_uplink_share_label_only_name(self):
        target_id = "udm-se-target"
        model = "UniFi Dream Machine PRO SE"
        inventory = [
            {"id": target_id, "name": "", "label": "UDM SE", "model": model, "type": "gateway"},
            {"id": "second-udm-se", "name": "UDM SE", "model": model, "type": "gateway"},
        ]
        target = {"id": target_id, "name": "   ", "label": "UDM SE", "model": model, "type": "gateway"}
        identity = _identity({"name": "Controller Name", "model": "UCG Max"}, inventory, target)
        descriptors = [_device_descriptor(device) for device in inventory]
        _, uplinks = _wans_and_uplinks(inventory, target)

        self.assertEqual(identity["display_name"], "UDM SE")
        self.assertEqual(identity["model"], model)
        self.assertEqual([item["name"] for item in descriptors], ["UDM SE", "UDM SE"])
        self.assertEqual([item["name"] for item in uplinks], ["UDM SE", "UDM SE"])
        self.assertEqual([item["device_id"] for item in descriptors], [target_id, "second-udm-se"])

    def test_identity_name_fallback_requires_resolved_exact_target(self):
        controller = {"name": "Controller Name", "model": "UCG Max"}
        inventory = [{"id": "another-device", "label": "Do Not Borrow", "model": "UCG Max"}]
        unresolved = _identity(controller, inventory, None) or {}
        self.assertNotIn("display_name", unresolved)
        self.assertNotIn("model", unresolved)
        self.assertNotIn(
            "display_name",
            _identity(controller, inventory, {"model": "UniFi Dream Machine PRO SE"}) or {},
        )
        self.assertNotIn(
            "model",
            _identity(controller, inventory, {"id": "unresolved", "model": None}) or {},
        )

    def test_target_inventory_label_beats_gateway_name_using_shared_field_priority(self):
        identity = _identity(
            {},
            [{"id": "gateway-1", "name": "", "display_name": "Inventory Display", "label": "Inventory Label"}],
            {"id": "gateway-1", "name": "Gateway Name", "label": "Gateway Label", "model": "UDW"},
        )
        self.assertEqual(identity["display_name"], "Inventory Display")

    def test_full_telemetry_preserves_custom_name_across_identity_inventory_and_uplink(self):
        gateway_id = "gateway-custom-name"
        custom_name = "Warehouse Gateway"
        model = "UniFi Dream Machine PRO SE"
        inventory = [{"id": gateway_id, "name": "", "label": custom_name, "model": model, "type": "gateway", "state": "ONLINE"}]
        telemetry = _telemetry(
            {
                "info": {"name": "Controller Name", "model": "UCG Max"},
                "devices": {"data": inventory},
                "device_detail": {"id": gateway_id, "model": model, "interfaces": {"ports": []}},
                "clients": {"data": []}, "networks": {"data": []},
            },
            target={"id": gateway_id, "model": model},
        )
        self.assertEqual(telemetry["identity"]["display_name"], custom_name)
        self.assertEqual(telemetry["devices"]["items"][0]["name"], custom_name)
        self.assertEqual(telemetry["uplinks"][0]["name"], custom_name)
        self.assertEqual(telemetry["identity"]["model"], model)

    def test_gateway_display_name_comes_from_exact_inventory_identity(self):
        info = {"name": "Network Controller", "firmwareVersion": "11.0.104"}
        devices = [
            {"id": "gateway-1", "name": "UDM SE", "model": "UniFi Dream Machine PRO SE", "type": "gateway"},
            {"id": "gateway-2", "name": "UDM SE", "model": "UCG Max", "type": "gateway"},
        ]
        identity = _identity(
            info,
            devices,
            {"id": "gateway-1", "name": "Stale detail label", "model": "UniFi Dream Machine PRO SE"},
        )
        self.assertEqual(identity["display_name"], "UDM SE")
        self.assertEqual(identity["model"], "UniFi Dream Machine PRO SE")
        self.assertNotEqual(identity["display_name"], info["name"])

    def test_gateway_identity_never_fabricates_display_name_from_controller_or_model(self):
        identity = _identity(
            {"name": "Network Controller"},
            [{"id": "another-gateway", "name": "Renamed Device", "model": "UCG Max"}],
            {"id": "selected-gateway", "model": "UniFi Dream Machine PRO SE"},
        )
        self.assertNotIn("display_name", identity)
        self.assertEqual(identity["model"], "UniFi Dream Machine PRO SE")

    def test_controller_wide_model_never_falls_back_without_verified_target_model(self):
        info = {"model": "UCG Max", "firmwareVersion": "11.0.104"}
        inventory = [{
            "id": "selected-gateway", "name": "Renamed Gateway",
            "model": "UCG Max", "type": "gateway",
        }]
        cases = {
            "target_missing": None,
            "target_model_missing": {"id": "selected-gateway"},
            "target_model_null": {"id": "selected-gateway", "model": None},
        }
        for label, target in cases.items():
            with self.subTest(label=label):
                identity = _identity(info, inventory, target)
                self.assertNotIn("model", identity or {})
                if target is not None:
                    self.assertEqual((identity or {}).get("firmware"), "11.0.104")
                    self.assertEqual((identity or {}).get("display_name"), "Renamed Gateway")

    def test_verified_target_model_is_retained_without_controller_fallback(self):
        identity = _identity(
            {"model": "UDW", "firmwareVersion": "11.0.104"},
            [],
            {"id": "selected-gateway", "model": "UniFi Dream Machine PRO SE"},
        )
        self.assertEqual(identity["model"], "UniFi Dream Machine PRO SE")

    def test_device_descriptor_does_not_copy_model_into_observed_name(self):
        descriptor = _device_descriptor({"id": "device-without-name", "model": "UniFi Dream Machine PRO SE"})
        self.assertNotIn("name", descriptor)
        self.assertEqual(descriptor["model"], "UniFi Dream Machine PRO SE")

    def test_missing_internal_reference_never_guesses_default(self):
        sites = _site_records({"data": [{"id": "uuid-123", "name": "Main"}]})
        self.assertEqual(sites, [{"id": "uuid-123", "name": "Main"}])

    def test_explicit_wan_runtime_fields_are_projected(self):
        merged = _merge_wans({"data": [{"id": "wan1", "latencyMs": 4, "packetLossPercent": 0, "jitterMs": 1, "uptimeSeconds": 5}]})
        self.assertEqual(merged[0]["role"], "unknown")
        self.assertEqual(merged[0]["latency_ms"], 4.0)
        self.assertEqual(merged[0]["packet_loss_percent"], 0.0)
        self.assertEqual(merged[0]["jitter_ms"], 1.0)
        self.assertNotIn("uptime_seconds", merged[0])

    def test_legacy_target_accepts_exact_external_id_alias(self):
        from unifi_api import _legacy_target
        target = {"id": "target-1"}
        self.assertIsNotNone(_legacy_target({"data": [{"external_id": "target-1", "port_table": []}]}, target))
        self.assertIsNone(_legacy_target({"data": [{"external_id": "other", "name": "target-1"}]}, target))

    def test_port_counter_delta_and_reset_are_bounded(self):
        previous = {}
        base = {"port_idx": 7, "up": True, "speed": 1000, "rx_bytes": 1000, "tx_bytes": 2000}
        first = _port_record(base, device_id="device", previous_samples=previous, sample_time=10.0)
        self.assertNotIn("rx_bps", first)
        second = _port_record({**base, "rx_bytes": 3000, "tx_bytes": 6000}, device_id="device", previous_samples=previous, sample_time=11.0)
        self.assertEqual(second["rx_bps"], 16000)
        self.assertEqual(second["tx_bps"], 32000)
        self.assertEqual(second["rx_utilization_pct"], 0.0)
        reset = _port_record({**base, "rx_bytes": 10, "tx_bytes": 20}, device_id="device", previous_samples=previous, sample_time=12.0)
        self.assertNotIn("rx_bps", reset)

    def test_port_utilization_uses_bits_per_second_once_for_each_direction(self):
        previous = {}
        base = {"port_idx": 10, "up": True, "speed": 1000, "rx_bytes": 0, "tx_bytes": 0}
        _port_record(base, device_id="device", previous_samples=previous, sample_time=10.0)
        item = _port_record(
            {**base, "rx_bytes": 12_500_000, "tx_bytes": 12_500_000},
            device_id="device", previous_samples=previous, sample_time=11.0,
        )
        self.assertEqual(item["rx_bps"], 100_000_000)
        self.assertEqual(item["tx_bps"], 100_000_000)
        self.assertEqual(item["rx_utilization_pct"], 10.0)
        self.assertEqual(item["tx_utilization_pct"], 10.0)

    def test_counter_directions_are_validated_independently(self):
        previous = {}
        base = {"port_idx": 8, "up": True, "speed": 1000, "rx_bytes": 1000, "tx_bytes": 2000}
        _port_record(base, device_id="device", previous_samples=previous, sample_time=10.0)
        item = _port_record({**base, "rx_bytes": 2000, "tx_bytes": 10_000_000_000}, device_id="device", previous_samples=previous, sample_time=11.0)
        self.assertEqual(item["rx_bps"], 8000)
        self.assertIn("rx_utilization_pct", item)
        self.assertNotIn("tx_bps", item)
        self.assertNotIn("tx_utilization_pct", item)

    def test_malformed_speedtest_timestamp_is_omitted(self):
        merged = _merge_wans({"data": [{"id": "wan1", "speedtestHistory": [{"timestamp": "not-a-date", "downloadMbps": 10}]}]})
        self.assertNotIn("speedtest", merged[0])

    def test_unqualified_speedtest_is_rejected_without_positional_association(self):
        merged = _merge_wans({"data": [
            {"speedtestHistory": [{"timestamp": "2026-01-01T00:00:00Z", "downloadMbps": 900}]},
            {"speedtestHistory": [{"timestamp": "2026-01-01T00:00:01Z", "downloadMbps": 100}]},
        ]})
        self.assertIsNone(merged)

    def test_generic_speed_field_never_becomes_wan_link_speed(self):
        merged = _merge_wans({"data": [{"id": "wan1", "role": "active", "speedMbps": 1000}]})
        self.assertNotIn("link_speed_mbps", merged[0])

    def test_speedtest_never_becomes_wan_link_speed(self):
        merged = _merge_wans({"data": [{
            "id": "wan1", "role": "active", "link_speed_mbps": 1000,
            "speedtestHistory": [{"timestamp": "2026-01-01T00:00:00Z", "downloadMbps": 900}],
        }]})
        self.assertEqual(merged[0]["link_speed_mbps"], 1000.0)
        self.assertEqual(merged[0]["speedtest"]["download_mbps"], 900.0)

    def test_speed_change_and_invalid_interval_discard_rates(self):
        previous = {}
        base = {"port_idx": 9, "up": True, "speed": 1000, "rx_bytes": 1000, "tx_bytes": 2000}
        _port_record(base, device_id="device", previous_samples=previous, sample_time=10.0)
        changed = _port_record({**base, "speed": 2500, "rx_bytes": 3000, "tx_bytes": 4000}, device_id="device", previous_samples=previous, sample_time=11.0)
        self.assertNotIn("rx_bps", changed)
        invalid_dt = _port_record({**base, "rx_bytes": 4000, "tx_bytes": 5000}, device_id="device", previous_samples=previous, sample_time=10.5)
        self.assertNotIn("rx_bps", invalid_dt)

    def test_port_link_fields_and_poe_active_are_preserved(self):
        item = _port_record({"port_idx": 4, "name": "PoE", "media": "GE", "up": True, "enable": True, "full_duplex": True, "autoneg": True, "is_uplink": False, "speed": 1000, "max_speed": 2500, "port_poe": True, "poe_enable": True, "poe_power": "6.8", "poe_max_power": "30"}, device_id="device", previous_samples={}, sample_time=1.0)
        self.assertEqual(item["media"], "GE")
        self.assertTrue(item["duplex"] and item["autoneg"] and item["enabled"] and item["up"])
        self.assertFalse(item["uplink"])
        self.assertEqual(item["poe"]["power_w"], 6.8)
        # An unknown model cannot claim a static hardware maximum from its
        # runtime port record.
        self.assertNotIn("max_speed_mbps", item)
        self.assertEqual(item["poe"]["max_power_w"], 30)
        self.assertTrue(item["poe"]["active"])

    def test_udw_wan_speed_uses_explicit_wan_record_not_target_ports(self):
        from unifi_api import _wans_and_uplinks
        devices = [{"id": "udw-1", "model": "UDW", "name": "UDW", "type": "gateway", "state": "ONLINE"}]
        target_detail = {"id": "udw-1", "interfaces": {"ports": [{"idx": 1, "speedMbps": 2500, "maxSpeedMbps": 10000}]}}
        wans, _ = _wans_and_uplinks(
            devices,
            target_detail,
            [{"data": [{"id": "wan-main", "name": "WAN", "interface": "eth3", "role": "active", "link_speed_mbps": 1000}]}],
        )
        self.assertEqual(wans[0]["link_speed_mbps"], 1000)
        self.assertNotIn("speedtest", wans[0])

    def test_per_device_poe_current_and_catalog_budget_are_isolated(self):
        summary = _device_summary([
            {"id": "udw-1", "model": "UniFi Dream Wall", "name": "UDW", "type": "gateway", "state": "ONLINE"},
            {"id": "xg-1", "model": "US XG 6 PoE", "name": "XG", "type": "switch", "state": "ONLINE"},
        ], ports=[
            {"device_id": "udw-1", "poe": {"power_w": 4.0}},
            {"device_id": "udw-1", "poe": {"power_w": 5.0}},
            {"device_id": "xg-1", "poe": {"power_w": 7.0}},
            {"device_id": "not-in-inventory", "poe": {"power_w": 99.0}},
        ])
        by_id = {item["device_id"]: item for item in summary["items"]}
        self.assertEqual(by_id["udw-1"]["capabilities"]["poe"]["absolute_max_poe_budget_w"], 420)
        self.assertEqual(by_id["udw-1"]["poe"], {"current_source": "port_sum", "current_power_w": 9.0})
        self.assertEqual(by_id["xg-1"]["capabilities"]["poe"]["absolute_max_poe_budget_w"], 170)
        self.assertEqual(by_id["xg-1"]["poe"], {"current_source": "port_sum", "current_power_w": 7.0})
        self.assertNotIn("not-in-inventory", by_id)

    def test_per_device_explicit_poe_current_wins_only_for_matching_target(self):
        summary = _device_summary([
            {"id": "udw-1", "model": "UniFi Dream Wall", "type": "gateway", "state": "ONLINE"},
            {"id": "xg-1", "model": "US XG 6 PoE", "type": "switch", "state": "ONLINE"},
        ], target={"id": "udw-1", "model": "UniFi Dream Wall"}, target_detail={"id": "udw-1", "poe_total_power_w": 20.0}, ports=[
            {"device_id": "udw-1", "poe": {"power_w": 4.0}},
            {"device_id": "xg-1", "poe": {"power_w": 7.0}},
        ])
        by_id = {item["device_id"]: item for item in summary["items"]}
        self.assertEqual(by_id["udw-1"]["poe"], {"current_source": "device_reported", "current_power_w": 20.0})
        self.assertEqual(by_id["xg-1"]["poe"]["current_power_w"], 7.0)

    def test_device_reported_poe_total_wins_over_port_sum(self):
        legacy = {"data": [{"device_id": "device", "port_table": [
            {"port_idx": 1, "up": True, "port_poe": True, "poe_power": "4.0"},
            {"port_idx": 2, "up": True, "port_poe": True, "poe_power": "5.0"},
        ]}]}
        records, summary = _ports(legacy, {"id": "device"}, {}, 1.0, {"poe_total_power_w": 20.0, "poe_max_power_w": 420.0})
        self.assertEqual(len(records), 2)
        self.assertEqual(summary["poe_total_power_w"], 20.0)
        self.assertEqual(summary["poe_total_source"], "device_reported")
        self.assertEqual(summary["poe_max_power_w"], 420.0)

    def test_udw_v2_wan_shape_maps_nested_identity_and_top_level_speedtest(self):
        enriched = [
            {"configuration": {"_id": "wan-primary-id", "name": "WAN", "wan_networkgroup": "WAN"},
             "details": {"service_provider": {"name": "Example ISP", "asn": 64500}}},
            {"configuration": {"_id": "wan-backup-id", "name": "WAN2", "wan_networkgroup": "WAN2"},
             "details": {"service_provider": {"name": "Backup ISP", "asn": 64501}}},
        ]
        load_balance = {"wan_interfaces": [
            {"name": "WAN", "state": "ACTIVE", "wan_networkgroup": "WAN"},
            {"name": "WAN2", "state": "BACKUP", "wan_networkgroup": "WAN2"},
        ]}
        isp_status = [
            {"speedtest_historical": [
                {"download_mbps": 900, "interface_name": "WAN", "latency_ms": 2.5,
                 "time": 1704067200, "upload_mbps": 100, "wan_networkgroup": "WAN"},
                {"download_mbps": 910, "interface_name": "WAN", "latency_ms": 2.4,
                 "time": 1704067205, "upload_mbps": 101, "wan_networkgroup": "WAN"},
            ]},
            {"speedtest_historical": [
                {"download_mbps": 300, "interface_name": "WAN2", "latency_ms": 8,
                 "time": 1704067200, "upload_mbps": 40, "wan_networkgroup": "WAN2"},
            ]},
        ]

        self.assertEqual(_network_groups(enriched), ["WAN", "WAN2"])
        result = _merge_wans(enriched, load_balance, isp_status)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["id"], "wan-primary-id")
        self.assertEqual(result[0]["isp"], "Example ISP")
        self.assertEqual(result[0]["asn"], "64500")
        self.assertEqual(result[0]["role"], "active")
        self.assertEqual(result[0]["speedtest"]["download_mbps"], 910.0)
        self.assertTrue(result[0]["speedtest"]["timestamp"].startswith("2024-01-01T00:00:05"))
        self.assertEqual(result[1]["id"], "wan-backup-id")
        self.assertEqual(result[1]["role"], "backup")
        self.assertEqual(result[1]["speedtest"]["upload_mbps"], 40.0)
        self.assertEqual(_statistics_wans({"data": [{"model": "UDW", "name": "UDW", "state": "ONLINE"}]}), [])

    def test_supplemental_speedtest_keeps_request_network_group_identity(self):
        payload = {"data": [{"speedtest_historical": [{"timestamp": "2026-01-01T00:00:00Z", "downloadMbps": 300}]}]}
        merged = _merge_wans(
            {"data": [{"id": "wan1", "networkGroup": "WAN"}, {"id": "wan2", "networkGroup": "WAN2"}]},
            [_annotate_wan_payload(payload, "WAN2")],
        )
        self.assertNotIn("speedtest", merged[0])
        self.assertEqual(merged[1]["speedtest"]["download_mbps"], 300.0)

    def test_wan_merge_preserves_identity_and_historical_speedtest(self):
        result = _merge_wans(
            {"data": [{"id": "wan1", "name": "Primary", "online": True}]},
            {"data": [{"id": "wan1", "role": "active", "asn": 64500, "speedtestHistory": [{"timestamp": "2026-01-01T00:00:00Z", "latencyMs": 2.5, "downloadMbps": 900, "uploadMbps": 100}]}]},
        )
        self.assertEqual(result[0]["name"], "Primary")
        self.assertEqual(result[0]["role"], "active")
        self.assertEqual(result[0]["asn"], "64500")
        self.assertEqual(result[0]["speedtest"]["latency_ms"], 2.5)
        self.assertNotIn("packet_loss_percent", result[0])

    def test_wan_merge_excludes_device_uplink_records(self):
        result = _merge_wans({"data": [
            {"id": "wan1", "name": "WAN1", "networkGroup": "WAN"},
            {"name": "UDW", "model": "UniFi Dream Wall", "state": "ONLINE"},
            {"name": "USW Flex Mini", "model": "USW Flex Mini", "state": "ONLINE"},
        ]})
        self.assertEqual([item.get("id") for item in result], ["wan1"])

    def test_down_port_does_not_emit_rates_or_utilization(self):
        previous = {}
        _port_record({"port_idx": 1, "up": False, "speed": 1000, "rx_bytes": 10, "tx_bytes": 20}, device_id="device", previous_samples=previous, sample_time=1.0)
        item = _port_record({"port_idx": 1, "up": False, "speed": 1000, "rx_bytes": 100, "tx_bytes": 200}, device_id="device", previous_samples=previous, sample_time=2.0)
        self.assertNotIn("rx_bps", item)
        self.assertNotIn("tx_utilization_pct", item)

    def test_poe_missing_is_not_fabricated(self):
        item = _port_record({"port_idx": 2, "up": True, "speed": 1000}, device_id="device", previous_samples={}, sample_time=1.0)
        self.assertNotIn("poe", item)
        item = _port_record({"port_idx": 3, "up": True, "speed": 1000, "port_poe": False, "poe_power": "0.00"}, device_id="device", previous_samples={}, sample_time=1.0)
        self.assertEqual(item["poe"]["supported"], False)
        self.assertNotIn("power_w", item["poe"])

    def test_multiple_sites_fail_closed_without_selector(self):
        calls = []
        sites = [{"id": "site-a", "name": "A"}, {"id": "site-b", "name": "B"}]
        result = UniFiAPICollector(self.config, request=self._fixture_request(calls, sites=sites), target_profile="udw").collect()
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["error"]["code"], "api_partial_failure")
        sites_endpoint = next(item for item in result["endpoints"] if item["name"] == "sites")
        self.assertEqual(sites_endpoint["error"]["code"], "api_site_ambiguity")
        self.assertFalse(any(path.endswith("/devices") for path in calls))

    def test_explicit_site_selector_is_deterministic(self):
        calls = []
        sites = [{"id": "site-a", "name": "A"}, {"id": "site-b", "name": "B"}]
        self.config.site_id = "site-b"
        result = UniFiAPICollector(self.config, request=self._fixture_request(calls, sites=sites), target_profile="udw").collect()
        self.assertEqual(result["status"], "available")
        self.assertIsNone(result["error"])
        self.assertIn("/proxy/network/integration/v1/sites/site-b/devices", calls)
        self.assertFalse(any("/proxy/network/v2/api/site/" in path for path in calls))

    def test_port_tables_are_bound_to_exact_device_ids_when_arrays_are_shuffled(self):
        from unifi_api import _ports
        devices = [
            {"id": "ap-1", "model": "U6 Mesh", "name": "AP", "state": "ONLINE"},
            {"id": "switch-1", "model": "USW", "name": "Switch", "state": "OFFLINE"},
            {"id": "udw-1", "model": "UDW", "name": "UDW", "type": "gateway", "state": "ONLINE"},
        ]
        legacy = {"data": [
            {"device_id": "switch-1", "port_table": [{"port_idx": 8, "up": False}]},
            {"device_id": "udw-1", "port_table": [{"port_idx": 1, "up": True}]},
        ]}
        records, _ = _ports(legacy, devices[2], {}, 1.0, devices=devices)
        self.assertEqual([(item["device_id"], item["port_idx"]) for item in records], [("ap-1", 1), ("switch-1", 8), ("udw-1", 1)])
        self.assertEqual(records[0]["device_id"], "ap-1")
        self.assertEqual(records[1]["device_id"], "switch-1")
        self.assertEqual(records[2]["device_id"], "udw-1")

    def test_verified_catalog_ports_join_by_device_id_and_physical_index(self):
        import copy
        from unifi_api import MODEL_CATALOG, _ports
        from unifi_model_catalog import load_catalog
        model = copy.deepcopy(load_catalog()["UDW"])
        model["runtime_identifiers"]["api_model"] = [{
            "value": "qualified-udw-api", "status": "verified",
            "provenance": "qualified_controller", "evidence_id": "synthetic-qualified"
        }]
        catalog = dict(MODEL_CATALOG)
        catalog["UDW"] = model
        devices = [
            {"id": "device-b", "model": "qualified-udw-api", "name": "B", "state": "ONLINE"},
            {"id": "device-a", "model": "qualified-udw-api", "name": "A", "state": "ONLINE"},
        ]
        legacy = {"data": [
            {"device_id": "device-b", "port_table": [{"port_idx": 20, "up": True}]},
            {"device_id": "device-a", "port_table": [{"port_idx": 1, "up": True}]},
        ]}
        with patch("unifi_api.MODEL_CATALOG", catalog):
            records, _ = _ports(legacy, devices[0], {}, 1.0, devices=devices)
        self.assertEqual(
            [(item["device_id"], item["port_idx"]) for item in records],
            [(device_id, index) for device_id in ("device-a", "device-b") for index in range(1, 21)],
        )
        a_port = next(item for item in records if item["device_id"] == "device-a" and item["port_idx"] == 1)
        b_port = next(item for item in records if item["device_id"] == "device-b" and item["port_idx"] == 20)
        self.assertEqual(a_port["name"], "Port 1")
        self.assertEqual(b_port["name"], "Port 20")
        self.assertEqual(a_port["model_id"], "UDW")
        self.assertEqual(b_port["model_id"], "UDW")
        self.assertEqual(a_port["device_id"], "device-a")
        self.assertEqual(b_port["device_id"], "device-b")

        duplicate = {"data": [{
            "device_id": "device-a",
            "port_table": [
                {"port_idx": 1, "up": True, "speed": 1000},
                {"port_idx": 1, "up": False, "speed": 100},
            ],
        }]}
        with patch("unifi_api.MODEL_CATALOG", catalog):
            duplicate_records, _ = _ports(duplicate, devices[0], {}, 1.0, devices=devices)
        matching = [item for item in duplicate_records if item["device_id"] == "device-a" and item["port_idx"] == 1]
        self.assertEqual(len(matching), 1)
        self.assertEqual(matching[0]["speed_mbps"], 100)

    def test_catalog_uplink_role_remaps_explicit_runtime_uplink_index(self):
        devices = [{"id": "ap-1", "model": "U6 IW", "name": "AP", "state": "ONLINE"}]
        legacy = {"data": [{"device_id": "ap-1", "port_table": [
            {"port_idx": 99, "up": True, "is_uplink": True, "speed": 1000}
        ]}]}
        records, _ = _ports(legacy, devices[0], {}, 1.0, devices=devices)
        runtime = next(item for item in records if item.get("speed_mbps") == 1000)
        self.assertEqual(runtime["port_idx"], 5)
        self.assertEqual(runtime["roles"], ["lan", "uplink", "data_in"])

    def test_uplink_without_catalog_role_uses_exact_index(self):
        from unifi_api import _static_port_for_runtime
        static_ports = {5: {"index": 5, "roles": ["lan"]}}
        self.assertEqual(
            _static_port_for_runtime({"port_idx": 5, "is_uplink": True}, static_ports),
            static_ports[5],
        )

    def test_single_port_ap_projects_only_explicit_wired_uplink(self):
        devices = [
            {"id": "mesh-1", "model": "U6 Mesh", "name": "Mesh", "state": "ONLINE",
             "uplink": {"connection_type": "ethernet", "up": True, "speed_mbps": 1000}},
            {"id": "ac-1", "model": "AC Mesh", "name": "AC", "state": "ONLINE",
             "uplink": {"connection_type": "wireless", "up": True}},
        ]
        legacy = {"data": [
            {"device_id": "mesh-1", "port_table": []},
            {"device_id": "ac-1", "port_table": []},
        ]}
        records, _ = _ports(legacy, devices[0], {}, 1.0, devices=devices)
        mesh = next(item for item in records if item["device_id"] == "mesh-1")
        ac = next(item for item in records if item["device_id"] == "ac-1")
        self.assertTrue(mesh["up"])
        self.assertEqual(mesh["speed_mbps"], 1000)
        self.assertNotIn("up", ac)
        self.assertNotIn("speed_mbps", ac)

    def test_ambiguous_catalog_uplink_does_not_fallback_to_runtime_index(self):
        from unifi_api import _static_port_for_runtime
        static_ports = {
            5: {"index": 5, "roles": ["lan", "uplink", "data_in"]},
            6: {"index": 6, "roles": ["lan", "uplink", "data_in"]},
        }
        self.assertIsNone(_static_port_for_runtime({"port_idx": 5, "is_uplink": True}, static_ports))

    def test_passthrough_runtime_boolean_is_projected_only_when_mode_is_qualified(self):
        devices = [{"id": "ap-1", "model": "U6 IW", "name": "AP", "state": "ONLINE"}]
        for enabled, expected in ((True, True), (False, False)):
            legacy = {"data": [{"device_id": "ap-1", "port_table": [
                {"port_idx": 1, "poe_enable": enabled, "poe_mode": "passthrough"}
            ]}]}
            records, _ = _ports(legacy, devices[0], {}, 1.0, devices=devices)
            port = next(item for item in records if item["port_idx"] == 1)
            self.assertEqual(port["poe_passthrough_enabled"], expected)
        legacy = {"data": [{"device_id": "ap-1", "port_table": [
            {"port_idx": 1, "poe_enable": True}
        ]}]}
        records, _ = _ports(legacy, devices[0], {}, 1.0, devices=devices)
        port = next(item for item in records if item["port_idx"] == 1)
        self.assertNotIn("poe_passthrough_enabled", port)

    def test_unknown_runtime_model_keeps_runtime_port_without_static_capabilities(self):
        from unifi_api import _ports
        devices = [
            {"id": "unknown-1", "model": "Unmaintained Switch", "name": "Unknown", "state": "ONLINE"},
            {"id": "udw-1", "model": "UniFi Dream Wall", "name": "UDW", "state": "ONLINE"},
        ]
        legacy = {"data": [
            {"device_id": "unknown-1", "port_table": [{"port_idx": 1, "up": True, "speed": 1000, "port_poe": True}]},
            {"device_id": "udw-1", "port_table": [{"port_idx": 1, "up": True, "speed": 1000}]},
        ]}
        records, _ = _ports(legacy, devices[1], {}, 1.0, devices=devices)
        unknown = next(item for item in records if item["device_id"] == "unknown-1" and item["port_idx"] == 1)
        known = next(item for item in records if item["device_id"] == "udw-1" and item["port_idx"] == 1)
        self.assertNotIn("model_id", unknown)
        self.assertNotIn("max_speed_mbps", unknown)
        self.assertNotIn("connector", unknown)
        self.assertIn("poe", unknown)
        self.assertEqual(known["model_id"], "UDW")
        self.assertIn("max_speed_mbps", known)

    def test_catalog_ports_are_emitted_when_runtime_record_is_absent(self):
        from unifi_api import _ports
        devices = [{"id": "mesh-1", "model": "U6 Mesh", "name": "Mesh", "state": "ONLINE"}]
        records, _ = _ports({"data": []}, devices[0], {}, 1.0, devices=devices)
        self.assertEqual(records, [{
            "device_id": "mesh-1", "port_idx": 1, "name": "Port 1", "connector": "rj45",
            "model_profile_status": "known", "media": "rj45", "roles": ["lan"], "poe_in": True, "poe_out": False,
            "model_id": "U6-Mesh", "max_speed_mbps": 1000.0,
            "poe_standard": "poe", "poe": {"supported": False, "class": "poe"},
        }])

    def test_target_resolution_does_not_depend_on_device_order(self):
        calls = []
        devices = [
            {"id": "ap-1", "model": "U6", "name": "AP", "state": "ONLINE"},
            {"id": "udw-1", "model": "UDW", "name": "UDW", "type": "gateway", "state": "ONLINE"},
            {"id": "switch-1", "model": "USW", "name": "Switch", "state": "ONLINE"},
        ]
        result = UniFiAPICollector(self.config, request=self._fixture_request(calls, devices=devices), target_profile="udw").collect()
        self.assertEqual(result["status"], "available")
        self.assertIsNone(result["error"])
        self.assertEqual(result["telemetry"]["identity"]["model"], "UDW")

    def test_target_uses_runtime_gateway_evidence_not_hint_or_name(self):
        historical_name_only = {"id": "old", "model": "unknown", "name": "UDW", "state": "OFFLINE"}
        observed_gateway = {"id": "current", "model": "UCG Max", "type": "gateway", "state": "ONLINE"}
        for devices in ([historical_name_only, observed_gateway], [observed_gateway, historical_name_only]):
            selected = _target_device(devices, "udw")
            self.assertEqual(selected["id"], "current")

    def test_catalog_gateway_alias_can_qualify_role_but_multiple_live_gateways_are_ambiguous(self):
        selected = _target_device([{"id": "gw", "model": "UniFi Dream Wall", "state": "ONLINE"}])
        self.assertEqual(selected["id"], "gw")
        with self.assertRaisesRegex(APIError, "api_target_ambiguity"):
            _target_device([
                {"id": "gw1", "model": "UCG Max", "state": "ONLINE"},
                {"id": "gw2", "type": "gateway", "model": "Future Console", "state": "ONLINE"},
            ])

    def test_udm_se_runtime_catalog_identity_wins_over_legacy_config_hint(self):
        resolved = resolve_model(MODEL_CATALOG, "UniFi Dream Machine PRO SE", kind="api_model")
        self.assertEqual(resolved["canonical_sku"], "UDM-SE")
        devices = [
            {"id": "old", "model": "UniFi Dream Wall", "type": "gateway", "managementIp": "192.0.2.10", "state": "OFFLINE"},
            {"id": "current", "model": "UniFi Dream Machine PRO SE", "managementIp": "192.0.2.11", "state": "ONLINE"},
        ]
        target = _target_device(devices, "udw", target_host="192.0.2.11")
        self.assertEqual(target["id"], "current")

    def test_multiple_live_gateways_require_exact_configured_ip_match(self):
        devices = [
            {"id": "old", "model": "UCG Max", "managementIp": "192.0.2.10", "state": "ONLINE"},
            {"id": "current", "type": "gateway", "model": "Future Gateway", "managementIp": "192.0.2.11", "state": "ONLINE"},
        ]
        self.assertEqual(_target_device(devices, "ucg-max", target_host="192.0.2.11")["id"], "current")
        with self.assertRaisesRegex(APIError, "api_target_ambiguity"):
            _target_device(devices, target_host="192.0.2.12")

    def test_runtime_ssh_interface_mac_proves_gateway_when_management_ip_differs(self):
        devices = [{
            "id": "current", "type": "gateway", "model": "UniFi Dream Wall",
            "managementIp": "10.10.0.1", "macAddress": "02:11:22:33:44:55", "state": "ONLINE",
        }]
        selected = _target_device(
            devices, target_host="192.0.2.1",
            ssh_identity={"local_addresses": ["192.0.2.1/24"], "interface_macs": ["02:11:22:33:44:55"]},
        )
        self.assertEqual(selected["id"], "current")

    def test_sanitized_live_udw_multi_address_fixture_resolves_by_authenticated_interface_mac(self):
        fixture = json.loads((ROOT / "unifi_fixtures" / "udw-live-multi-address-identity.json").read_text(encoding="utf-8"))
        self.assertEqual(fixture["fixture_kind"], "sanitized_live_identity_observation")
        self.assertFalse(fixture["observed_identity_relations"]["api_management_ip_equals_configured_target"])
        self.assertFalse(fixture["observed_identity_relations"]["api_management_ip_in_ssh_local_addresses"])
        self.assertTrue(fixture["observed_identity_relations"]["api_mac_in_ssh_interface_macs"])
        self.assertEqual(fixture["live_projection_summary"]["physical_port_count"], 20)
        selected = _target_device(
            [fixture["api_gateway_inventory"]],
            target_host=fixture["configured_ssh_target"],
            ssh_identity=fixture["ssh_authenticated_host"],
        )
        self.assertEqual(selected["id"], fixture["legacy_stat_device_gateway_ref"])
        self.assertEqual(selected["model"], "UniFi Dream Wall")

    def test_target_identity_conflicting_ip_and_mac_proofs_fail_closed(self):
        devices = [
            {"id": "ip-match", "type": "gateway", "model": "Future Gateway", "managementIp": "192.0.2.1", "macAddress": "02:00:00:00:00:01", "state": "ONLINE"},
            {"id": "mac-match", "type": "gateway", "model": "Future Gateway", "managementIp": "192.0.2.2", "macAddress": "02:00:00:00:00:02", "state": "ONLINE"},
        ]
        with self.assertRaisesRegex(APIError, "api_target_identity_mismatch"):
            _target_device(
                devices, target_host="192.0.2.1",
                ssh_identity={"interface_macs": ["02:00:00:00:00:02"]},
            )

    def test_exact_target_ip_disambiguates_live_and_unknown_state_gateways(self):
        selected = _target_device([
            {"id": "live-other", "type": "gateway", "model": "Future Gateway", "managementIp": "192.0.2.10", "state": "ONLINE"},
            {"id": "ssh-target", "type": "gateway", "model": "Future Gateway", "managementIp": "192.0.2.11"},
        ], target_host="192.0.2.11")
        self.assertEqual(selected["id"], "ssh-target")

    def test_offline_historical_gateway_does_not_beat_one_live_gateway(self):
        selected = _target_device([
            {"id": "old", "model": "UCG Max", "state": "OFFLINE"},
            {"id": "current", "type": "gateway", "model": "Future Gateway", "state": "ONLINE"},
        ], "ucg-max")
        self.assertEqual(selected["id"], "current")

    def test_online_gateway_is_not_selected_over_an_unknown_state_candidate(self):
        with self.assertRaisesRegex(APIError, "api_target_ambiguity"):
            _target_device([
                {"id": "online", "type": "gateway", "model": "Future Gateway", "state": "ONLINE"},
                {"id": "unknown-state", "type": "gateway", "model": "Future Gateway"},
            ])

    def test_configured_ip_does_not_fall_back_to_unmatched_gateway_with_missing_addresses(self):
        with self.assertRaisesRegex(APIError, "api_target_ambiguity"):
            _target_device([
                {"id": "online", "type": "gateway", "model": "Future Gateway", "state": "ONLINE"},
                {"id": "unqualified", "type": "gateway", "model": "Future Gateway", "state": "ONLINE"},
            ], target_host="192.0.2.11")

    def test_unverified_gateway_keeps_site_observations_and_reports_identity_separately(self):
        calls = []
        devices = [{"id": "gateway", "type": "gateway", "model": "UCG Max", "managementIp": "192.0.2.99", "state": "ONLINE"}]
        collector = UniFiAPICollector(
            self.config, request=self._fixture_request(calls, devices=devices),
            target_profile="udw", ssh_target_host="192.0.2.1",
        )
        result = collector.collect()
        self.assertEqual(result["status"], "partial")
        devices_endpoint = next(item for item in result["endpoints"] if item["name"] == "devices")
        self.assertEqual(devices_endpoint["status"], "ok")
        endpoint = next(item for item in result["endpoints"] if item["name"] == "target_identity")
        self.assertEqual(endpoint["error"]["code"], "api_target_identity_unresolved")
        self.assertFalse(any("/statistics/latest" in path for path in calls))
        self.assertNotIn("model", result["telemetry"]["identity"] or {})
        self.assertTrue(any(path.endswith("/clients") for path in calls))
        self.assertTrue(any(path.endswith("/stat/device") for path in calls))
        self.assertEqual(result["telemetry"]["devices"]["total"], 1)

    def test_detail_model_conflict_is_diagnosed_and_target_identity_is_withheld(self):
        calls = []
        devices = [{"id": "udw-1", "model": "UCG Max", "type": "gateway", "state": "ONLINE"}]
        request = self._fixture_request(calls, devices=devices)

        def mismatched_detail(config, path, key):
            payload, status = request(config, path, key)
            if path.endswith("/devices/udw-1"):
                payload = dict(payload)
                payload["model"] = "UniFi Dream Wall"
            return payload, status

        result = UniFiAPICollector(
            self.config, request=mismatched_detail,
        ).collect()
        endpoint = next(item for item in result["endpoints"] if item["name"] == "device_detail")
        self.assertEqual(endpoint["error"]["code"], "api_target_identity_mismatch")
        self.assertNotIn("model", result["telemetry"]["identity"] or {})
        self.assertFalse(any(path.endswith("/statistics/latest") for path in calls))

    def test_missing_target_is_explicit_error(self):
        calls = []
        devices = [{"id": "ap-1", "model": "U6", "name": "AP", "state": "ONLINE"}]
        result = UniFiAPICollector(self.config, request=self._fixture_request(calls, devices=devices), target_profile="udw").collect()
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["error"]["code"], "api_partial_failure")
        self.assertEqual(next(item for item in result["endpoints"] if item["name"] == "target_identity")["error"]["code"], "api_target_resolution")
        self.assertTrue(any(path.endswith("/clients") for path in calls))

    def test_optional_endpoint_404_is_unsupported_without_degrading_status(self):
        calls = []
        result = UniFiAPICollector(self.config, request=self._fixture_request(calls, fail="/clients"), target_profile="udw").collect()
        self.assertEqual(result["status"], "available")
        self.assertIsNone(result["error"])
        clients = next(item for item in result["endpoints"] if item["name"] == "clients")
        self.assertFalse(clients["required"])
        self.assertEqual(clients["status"], "unsupported")
        self.assertEqual(clients["http_status"], 404)
        self.assertEqual(clients["error"]["code"], "api_endpoint_unsupported")
        self.assertIsNotNone(result["telemetry"]["devices"])

    def test_optional_endpoint_timeout_is_partial(self):
        calls = []
        base = self._fixture_request(calls)

        def request(config, path, key):
            if path.endswith("/clients"):
                raise APIError("api_timeout")
            return base(config, path, key)

        result = UniFiAPICollector(self.config, request=request, target_profile="udw").collect()
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["error"]["code"], "api_partial_failure")
        clients = next(item for item in result["endpoints"] if item["name"] == "clients")
        self.assertFalse(clients["required"])
        self.assertEqual(clients["status"], "error")
        self.assertEqual(clients["error"]["code"], "api_timeout")
        self.assertIsNotNone(result["telemetry"]["devices"])

    def test_optional_fanout_404_remains_unsupported_diagnostic(self):
        calls = []
        base = self._fixture_request(calls)

        def request(config, path, key):
            if path.endswith("/wan2/isp-status"):
                raise APIError("api_endpoint_unsupported", status=404)
            return base(config, path, key)

        result = UniFiAPICollector(self.config, request=request, target_profile="udw").collect()
        self.assertEqual(result["status"], "available")
        endpoint = next(item for item in result["endpoints"] if item["name"] == "wan_isp_status")
        self.assertFalse(endpoint["required"])
        self.assertEqual(endpoint["status"], "unsupported")
        self.assertEqual(endpoint["http_status"], 404)
        self.assertEqual(endpoint["error"]["code"], "api_endpoint_unsupported")
        self.assertIsNotNone(result["telemetry"]["wans"])

    def test_required_auth_failure_is_unavailable(self):
        result = UniFiAPICollector(self.config, request=lambda config, path, key: (_ for _ in ()).throw(APIError("api_auth_failure", status=401)), target_profile="udw").collect()
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["error"]["code"], "api_auth_failure")
        self.assertEqual(result["error"]["http_status"], 401)

    def test_collection_deadline_stops_later_requests(self):
        class Clock:
            value = 0.0
            def __call__(self):
                return self.value

        clock = Clock()
        calls = []
        self.config.timeout_seconds = 30

        def request(config, path, key):
            calls.append(path)
            self.assertLessEqual(config.timeout_seconds, API_COLLECTION_MAX_SECONDS)
            clock.value = API_COLLECTION_MAX_SECONDS + 1
            return {}, 200

        result = UniFiAPICollector(self.config, request=request, target_profile="udw", clock=clock).collect()
        self.assertEqual(calls, ["/proxy/network/integration/v1/info"])
        self.assertEqual(result["status"], "partial")
        sites = next(item for item in result["endpoints"] if item["name"] == "sites")
        self.assertEqual(sites["error"]["code"], "api_timeout")

    def test_invalid_api_shape_becomes_api_status(self):
        def request(config, path, key):
            if path.endswith("/info"):
                return "unexpected-scalar", 200
            if path.endswith("/sites"):
                return {"data": []}, 200
            raise AssertionError(path)

        result = UniFiAPICollector(self.config, request=request, target_profile="udw").collect()
        self.assertEqual(result["status"], "unavailable")
        info = next(item for item in result["endpoints"] if item["name"] == "info")
        self.assertEqual(info["error"]["code"], "api_parse_failure")

    def test_http_json_decode_failure_remains_distinct_from_normalization_failure(self):
        class Response:
            status = 200
            def read(self, _limit):
                return b"{not-json"
            def getheader(self, name, default=""):
                return "application/json" if name == "Content-Type" else default

        class Connection:
            def __init__(self, *args, **kwargs):
                self.sock = SimpleNamespace(getpeercert=lambda **kwargs: b"fixture-cert")
            def connect(self):
                pass
            def request(self, method, path, headers):
                pass
            def getresponse(self):
                return Response()
            def close(self):
                pass

        with patch("unifi_api.HTTPSConnection", Connection), self.assertRaises(APIError) as captured:
            _request(self.config, "/proxy/network/integration/v1/info", "fixture-only-key")
        self.assertEqual(captured.exception.code, "api_parse_failure")

    def test_telemetry_normalization_failure_is_contained(self):
        calls = []
        with patch("unifi_api._telemetry", side_effect=ValueError("unexpected shape")):
            result = UniFiAPICollector(self.config, request=self._fixture_request(calls), target_profile="udw").collect()
        self.assertEqual(result["status"], "partial")
        self.assertIsNone(result["telemetry"])
        self.assertEqual(result["error"]["code"], "api_partial_failure")
        normalization = next(item for item in result["endpoints"] if item["name"] == "normalization")
        self.assertTrue(normalization["required"])
        self.assertEqual(normalization["status"], "error")
        self.assertEqual(normalization["error"]["code"], "api_normalization_failure")

    def test_api_endpoint_registry_has_no_root_resources(self):
        self.assertEqual(API_ENDPOINTS, (
            ("info", "/proxy/network/integration/v1/info"),
            ("sites", "/proxy/network/integration/v1/sites"),
        ))


if __name__ == "__main__":
    unittest.main()
