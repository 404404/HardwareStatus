import copy
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from unifi_collector import UniFiDomainCollector, _runtime_model_from_api, not_collected_unifi, not_configured_unifi
from unifi_model_catalog import MODEL_DIRECTORY, load_catalog
from unifi_normalizer import _parse_cpu, normalize
from unifi_profile_loader import adapter_for_model, load_profile
from unifi_api import _identity


def fixture(name):
    return json.loads((ROOT / "unifi_fixtures" / name).read_text(encoding="utf-8"))


class _Config:
    profile_hint = "ucg-max"
    profile_id = "ucg-max"


class _Raw:
    def __init__(self, results, *, diagnostic_payload=None, filesystem_result=None):
        self.results = iter(results)
        self.diagnostics_calls = 0
        self.expected_hwmon_names = []
        self.filesystem_calls = 0
        self.diagnostic_payload = diagnostic_payload or {"collection_status": "ok"}
        self.filesystem_result = filesystem_result or {"status": "unavailable", "mountpoint": "/ssd1"}
    def collect(self):
        return next(self.results)
    def diagnostics(self, expected_hwmon_name=None):
        self.diagnostics_calls += 1
        self.expected_hwmon_names.append(expected_hwmon_name)
        return copy.deepcopy(self.diagnostic_payload)
    def filesystem(self):
        self.filesystem_calls += 1
        return copy.deepcopy(self.filesystem_result)


class UniFiContractTests(unittest.TestCase):
    def setUp(self):
        self.ucg = load_profile(ROOT / "unifi_profiles", "ucg-max")
        self.udw = load_profile(ROOT / "unifi_profiles", "udw")
        self.models = load_catalog(MODEL_DIRECTORY)

    def test_disabled_domain_is_explicit_and_empty(self):
        result = not_configured_unifi()
        self.assertFalse(result["configured"])
        self.assertEqual(result["transport"]["status"], "disabled")
        self.assertFalse(result["storage"]["nvme"]["observed"])
        self.assertEqual(set(result["storage"]), {"emmc", "ssd", "hdd", "nvme", "sata_ssd", "tf"})
        self.assertEqual(result["fans"], [])
        pending = not_collected_unifi("udw")
        self.assertTrue(pending["configured"])
        self.assertEqual(pending["transport"]["status"], "not_collected")
        self.assertTrue(pending["stale"])
        self.assertNotIn("power", pending)
        self.assertNotIn("poe", pending)
        self.assertTrue(all(item["supported"] == "unknown" for item in pending["storage"].values()))

    def test_profile_names_never_resolve_static_model_identity(self):
        unknown_api = {"telemetry": {"identity": {"model": "not-a-catalog-model"}}}
        for profile_id in ("udw", "ucg-max"):
            with self.subTest(profile_id=profile_id):
                self.assertIsNone(_runtime_model_from_api(unknown_api))
                pending = not_collected_unifi(profile_id)
                self.assertNotIn("power", pending)
                self.assertNotIn("poe", pending)
        self.assertEqual(_runtime_model_from_api({"telemetry": {"identity": {"model": "UCG Max"}}})["canonical_sku"], "UCG-Max")

    def test_unresolved_target_with_controller_model_never_selects_catalog_or_adapter(self):
        controller_info = {"model": "UCG Max", "firmwareVersion": "11.0.104"}
        for target in (None, {"id": "selected-gateway"}, {"id": "selected-gateway", "model": None}):
            with self.subTest(target=target):
                identity = _identity(controller_info, [], target)
                api = {"telemetry": {"identity": identity}}
                model = _runtime_model_from_api(api)
                self.assertIsNone(model)
                self.assertIsNone(adapter_for_model(model))

    def test_verified_udm_se_identity_enables_fixed_ssd1_filesystem_collection(self):
        class _APIConfig:
            enabled = True

        class _UDMConfig:
            profile_hint = "auto"
            profile_id = "auto"
            host = "192.0.2.10"
            api = _APIConfig()

        class _API:
            def __init__(self, *args, **kwargs):
                pass

            def collect(self, *, ssh_identity=None):
                return {
                    "enabled": True, "status": "available", "endpoints": [],
                    "last_attempt": "2026-11-30T00:00:00Z", "last_success": "2026-11-30T00:00:00Z",
                    "telemetry": {"identity": {"model": "UniFi Dream Machine PRO SE"}},
                }

        raw = fixture("udw-raw.json")
        raw["target_id"] = "auto"
        raw["profile_id"] = "auto"
        filesystem = {
            "status": "available", "mountpoint": "/ssd1", "device": "/dev/sda5",
            "filesystem_total_bytes": 119445724672, "used_bytes": 106000000000,
            "available_bytes": 13445724672, "usage_percent": 88.74,
        }
        raw_collector = _Raw([raw], filesystem_result=filesystem, diagnostic_payload={
            "collection_status": "available", "hardware_cache_status": "available",
            "hardware_cache": {"psu": {"0": {"power": 99}}},
        })
        with patch("unifi_collector.UniFiAPICollector", _API):
            collector = UniFiDomainCollector(_UDMConfig(), raw_collector=raw_collector)
            result = collector.collect()

        self.assertEqual(collector.model["canonical_sku"], "UDM-SE")
        self.assertEqual(collector.adapter, {
            "expected_hwmon_name": None, "hardware_cache": False, "ssd_filesystem": True,
        })
        self.assertEqual(raw_collector.filesystem_calls, 1)
        self.assertEqual(raw_collector.expected_hwmon_names, [None])
        self.assertEqual(result["storage"]["ssd"]["capacity_bytes"], 128000000000)
        self.assertEqual(result["storage"]["ssd"]["filesystem_total_bytes"], 119445724672)
        self.assertEqual(result["storage"]["emmc"]["capacity_bytes"], 16000000000)
        self.assertTrue(result["power"]["supported"])
        self.assertTrue(all("power_w" not in item for item in result["power_supplies"]))

    def test_cpu_delta_invalid_cases_are_null_not_zero(self):
        first = normalize(self.ucg, fixture("ucg-max-raw.json"))
        cases = {
            "counter_reset": "cpu 1 1 1 1 0",
            "zero_delta": first["_cpu_baseline"],
        }
        reset_raw = fixture("ucg-max-raw.json")
        reset_raw["generic"]["proc_stat_cpu"] = cases["counter_reset"]
        reset = normalize(self.ucg, reset_raw, first)
        self.assertIsNone(reset["system"]["cpu_usage_percent"])
        self.assertEqual(reset["system"]["cpu_usage_reason"], "counter_reset")
        zero_raw = fixture("ucg-max-raw.json")
        baseline = first["_cpu_baseline"]
        zero_raw["generic"]["proc_stat_cpu"] = "cpu  %d 0 0 %d 0" % (baseline["total"] - baseline["idle"], baseline["idle"])
        zero = normalize(self.ucg, zero_raw, first)
        self.assertIsNone(zero["system"]["cpu_usage_percent"])
        self.assertEqual(zero["system"]["cpu_usage_reason"], "zero_delta")

    def test_cpu_delta_idle_busy_invalid_and_multicore_inputs(self):
        first = normalize(self.ucg, fixture("ucg-max-raw.json"))
        baseline = first["_cpu_baseline"]
        idle_raw = fixture("ucg-max-raw.json")
        idle_raw["generic"]["proc_stat_cpu"] = "cpu  %d 0 0 %d 0" % (baseline["total"] - baseline["idle"], baseline["idle"] + 100)
        idle = normalize(self.ucg, idle_raw, first)
        self.assertEqual(idle["system"]["cpu_usage_percent"], 0.0)
        busy_raw = fixture("ucg-max-raw.json")
        busy_raw["generic"]["proc_stat_cpu"] = "cpu  %d 0 0 %d 0" % (baseline["total"] - baseline["idle"] + 100, baseline["idle"])
        busy = normalize(self.ucg, busy_raw, first)
        self.assertEqual(busy["system"]["cpu_usage_percent"], 100.0)
        with self.assertRaises(ValueError):
            _parse_cpu("cpu 1 2")
        with self.assertRaises(ValueError):
            _parse_cpu("cpu0 1 2 3 4")
        with self.assertRaises(ValueError):
            _parse_cpu("cpu 1 2 3 4\ncpu0 1 2 3 4")

    def test_memory_fallback_is_explicit_and_never_negative(self):
        raw = fixture("ucg-max-raw.json")
        raw["generic"]["meminfo"].pop("MemAvailable")
        result = normalize(self.ucg, raw)
        memory = result["system"]["memory"]
        self.assertEqual(memory["available_source"], "fallback_memfree_buffers_cached")
        self.assertGreaterEqual(memory["used_bytes"], 0)
        self.assertEqual(memory["total_bytes"], memory["used_bytes"] + memory["available_bytes"])
        impossible = fixture("ucg-max-raw.json")
        impossible["generic"]["meminfo"]["MemAvailable"] = str(int(impossible["generic"]["meminfo"]["MemTotal"]) + 1)
        with self.assertRaises(ValueError):
            normalize(self.ucg, impossible)

    def test_capability_state_is_not_inferred_from_zero_or_tooling(self):
        ucg = normalize(self.ucg, fixture("ucg-max-raw.json"), model=self.models["UCG-Max"])
        self.assertEqual(ucg["fans"][0]["present"], "present")
        self.assertEqual(ucg["fans"][0]["supported"], "unknown")
        self.assertTrue(ucg["fans"][0]["observed"])
        self.assertEqual(ucg["fans"][0]["rpm"], 0)
        self.assertEqual(ucg["storage"]["nvme"], {"supported": "supported", "present": "not_present", "observed": False, "capacity_bytes": None})
        self.assertEqual(ucg["storage"]["sata_ssd"], {"supported": "unsupported", "present": "not_present", "observed": False, "capacity_bytes": None})
        self.assertEqual(ucg["storage"]["tf"], {"supported": "unsupported", "present": "not_present", "observed": False, "capacity_bytes": None})
        udw = normalize(self.udw, fixture("udw-raw.json"), model=self.models["UDW"])
        self.assertEqual([fan["id"] for fan in udw["fans"]], ["fan1", "fan2", "fan3", "fan4"])
        self.assertEqual(udw["diagnostics"]["ignored_observations"], [])
        self.assertEqual([psu["present"] for psu in udw["power_supplies"]], ["unknown", "unknown"])

    def test_failure_preserves_previous_values_and_marks_only_unifi_stale(self):
        raw = fixture("ucg-max-raw.json")
        raw["collected_at"] = "2026-08-23T00:00:00+00:00"
        failed = {"collected_at": "2026-08-23T00:01:00+00:00", "transport": {"ok": False, "error": "host_key_failure"}}
        collector = UniFiDomainCollector(_Config(), raw_collector=_Raw([raw, failed]))
        first, second = collector.collect(), collector.collect()
        self.assertFalse(first["stale"])
        self.assertTrue(second["stale"])
        self.assertEqual(second["error"]["code"], "host_key_failure")
        self.assertEqual(second["system"], first["system"])
        self.assertEqual(second["transport"]["last_success"], first["updated_at"])
        timeout = normalize(self.ucg, {"collected_at": "2026-08-23T00:02:00+00:00", "transport": {"ok": False, "error": "ssh_timeout"}}, first)
        self.assertEqual(timeout["error"]["code"], "ssh_timeout")

    def test_parse_failure_does_not_make_zero_metrics(self):
        raw = fixture("ucg-max-raw.json")
        raw["generic"]["proc_stat_cpu"] = "cpu invalid"
        collector = UniFiDomainCollector(_Config(), raw_collector=_Raw([raw]))
        result = collector.collect()
        self.assertTrue(result["stale"])
        self.assertIsNone(result["system"])
        self.assertEqual(result["error"]["code"], "parse_failure")

    def test_invalid_optional_temperature_is_unavailable_but_other_core_metrics_fail(self):
        raw = fixture("ucg-max-raw.json")
        raw["generic"]["cpu_temperature_raw"] = "nan"
        result = normalize(self.ucg, raw)
        self.assertIsNone(result["system"]["cpu_temperature_c"])
        cases = (
            ("uptime_raw", "inf 0"),
            ("loadavg_raw", "0.1 -inf 0.3 1/1 1"),
        )
        for field, value in cases:
            with self.subTest(field=field, value=value):
                raw = fixture("ucg-max-raw.json")
                raw["generic"][field] = value
                with self.assertRaisesRegex(ValueError, "invalid generic observation"):
                    normalize(self.ucg, raw)

    def test_failed_core_transport_skips_optional_diagnostics(self):
        failed = {"collected_at": "2026-08-23T00:03:00+00:00", "transport": {"ok": False, "error": "ssh_auth_failure"}}
        raw = _Raw([failed])
        result = UniFiDomainCollector(_Config(), raw_collector=raw).collect()
        self.assertEqual(raw.diagnostics_calls, 0)
        self.assertEqual(result["diagnostics"]["collection_status"], "unavailable")

    def test_unknown_runtime_model_uses_generic_collection_without_static_claims(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        class FakeAPI:
            def __init__(self, *_args, **_kwargs):
                pass
            def collect(self, *, ssh_identity=None):
                return {"telemetry": {"identity": {"model": "Future Gateway"}}}

        config = SimpleNamespace(
            profile_hint="udm-se", profile_id="udm-se", host="192.0.2.1",
            api=SimpleNamespace(enabled=True),
        )
        raw = _Raw([fixture("ucg-max-raw.json")], diagnostic_payload={"collection_status": "available", "fans": {"fan1": 0}})
        with patch("unifi_collector.UniFiAPICollector", FakeAPI):
            result = UniFiDomainCollector(config, raw_collector=raw).collect()
        self.assertFalse(result["stale"])
        self.assertEqual(result["profile"], "udm-se")
        self.assertIsNone(result["power"])
        self.assertIsNone(result["poe"])
        self.assertEqual(result["storage"]["nvme"]["supported"], "unknown")
        self.assertEqual(result["fans"][0]["supported"], "unknown")
        self.assertEqual(raw.expected_hwmon_names, [None])
        self.assertEqual(raw.filesystem_calls, 0)

    def test_api_failure_keeps_generic_ssh_observation(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        class FailedAPI:
            def __init__(self, *_args, **_kwargs):
                pass
            def collect(self, *, ssh_identity=None):
                return {
                    "enabled": True, "status": "unavailable", "last_attempt": "2026-11-29T00:00:00Z",
                    "last_success": None, "endpoints": [], "summary": None, "telemetry": None,
                    "error": {"code": "api_transport_failure", "message": "safe", "source": "unifi-api", "retryable": True, "http_status": None},
                }

        config = SimpleNamespace(
            profile_hint="auto", host="192.0.2.1", api=SimpleNamespace(enabled=True),
        )
        raw = _Raw([fixture("ucg-max-raw.json")], diagnostic_payload={"collection_status": "available"})
        with patch("unifi_collector.UniFiAPICollector", FailedAPI):
            result = UniFiDomainCollector(config, raw_collector=raw).collect()
        self.assertFalse(result["stale"])
        self.assertEqual(result["api"]["status"], "unavailable")
        self.assertEqual(result["system"]["uptime_seconds"], 23456.78)
        self.assertIsNone(result["power"])
        self.assertEqual(result["profile"], "auto")

    def test_ssh_identity_evidence_is_internal_and_not_projected_to_device_v2(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        observed = {}

        class CapturingAPI:
            def __init__(self, *_args, **_kwargs):
                pass
            def collect(self, *, ssh_identity=None):
                observed["ssh_identity"] = copy.deepcopy(ssh_identity)
                return {"telemetry": {"identity": {"model": "Future Gateway"}}}

        raw = fixture("ucg-max-raw.json")
        raw["ssh_identity"] = {
            "local_addresses": ["192.0.2.10"],
            "interface_macs": ["02:11:22:33:44:55"],
        }
        config = SimpleNamespace(profile_hint="auto", host="192.0.2.10", api=SimpleNamespace(enabled=True))
        with patch("unifi_collector.UniFiAPICollector", CapturingAPI):
            result = UniFiDomainCollector(config, raw_collector=_Raw([raw])).collect()
        self.assertEqual(observed["ssh_identity"], raw["ssh_identity"])
        self.assertNotIn("192.0.2.10", json.dumps(result))
        self.assertNotIn("02:11:22:33:44:55", json.dumps(result))

    def test_verified_runtime_model_selects_adapter_not_configured_hint(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        class FakeAPI:
            def __init__(self, *_args, **_kwargs):
                pass
            def collect(self, *, ssh_identity=None):
                return {"telemetry": {"identity": {"model": "UniFi Dream Wall"}}}

        config = SimpleNamespace(
            profile_hint="ucg-max", profile_id="ucg-max", host="192.0.2.1",
            api=SimpleNamespace(enabled=True),
        )
        raw = _Raw(
            [fixture("udw-raw.json")],
            diagnostic_payload={"collection_status": "available", "hardware_cache_status": "available", "hardware_cache": {"thermal": {}}},
            filesystem_result={"status": "available", "mountpoint": "/ssd1", "filesystem_total_bytes": 100, "used_bytes": 60, "available_bytes": 40, "usage_percent": 60},
        )
        with patch("unifi_collector.UniFiAPICollector", FakeAPI):
            result = UniFiDomainCollector(config, raw_collector=raw).collect()
        self.assertEqual(result["profile"], "ucg-max")
        self.assertEqual(result["storage"]["ssd"]["supported"], "supported")
        self.assertEqual(raw.expected_hwmon_names, [None])
        self.assertEqual(raw.filesystem_calls, 1)


if __name__ == "__main__":
    unittest.main()
