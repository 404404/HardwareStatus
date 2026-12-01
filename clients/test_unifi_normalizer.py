import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from unifi_profile_loader import load_profile
from unifi_api import _rps_projection
from unifi_model_catalog import MODEL_DIRECTORY, load_catalog, resolve_model
from unifi_raw_collector import _sensor_fans, parse_core
from unifi_normalizer import normalize

def fixture(name):
    return json.loads((ROOT / "unifi_fixtures" / name).read_text(encoding="utf-8"))

class NormalizerTests(unittest.TestCase):
    def setUp(self):
        self.profiles = ROOT / "unifi_profiles"
        self.models = load_catalog(MODEL_DIRECTORY)

    def test_udw_normalization_and_fans(self):
        result = normalize(load_profile(self.profiles, "udw"), fixture("udw-raw.json"), model=self.models["UDW"])
        self.assertEqual(result["system"]["cpu_temperature_c"], 64.0)
        self.assertEqual(result["system"]["cpu_model"], "Annapurna AL324")
        self.assertEqual([x["id"] for x in result["fans"]], ["fan1", "fan2", "fan3", "fan4"])
        self.assertTrue(all(x["supported"] == "unknown" and x["present"] == "present" and x["observed"] for x in result["fans"]))
        self.assertEqual(result["diagnostics"]["ignored_observations"], [])
        self.assertEqual(result["storage"]["nvme"]["supported"], "unsupported")
        self.assertEqual(result["storage"]["nvme"]["present"], "not_present")
        self.assertEqual(result["storage"]["ssd"]["supported"], "supported")
        self.assertEqual(result["storage"]["ssd"]["capacity_bytes"], 128000000000)
        self.assertEqual(result["storage"]["tf"]["present"], "present")
        self.assertEqual(result["power"]["psu_slots"], 2)
        self.assertEqual(result["power"]["max_device_consumption_w"], 532)
        self.assertTrue(result["poe"]["supported"])
        self.assertEqual(result["system"]["cpu_usage_percent"], None)

    def test_ucg_max_zero_rpm_is_not_failure_and_nvme_unknown(self):
        result = normalize(load_profile(self.profiles, "ucg-max"), fixture("ucg-max-raw.json"), model=self.models["UCG-Max"])
        self.assertEqual(result["fans"][0]["rpm"], 0)
        self.assertEqual(result["fans"][0]["state"], "observed_zero_rpm")
        self.assertEqual(result["fans"][0]["supported"], "unknown")
        self.assertEqual(result["fans"][0]["present"], "present")
        self.assertEqual(result["storage"]["nvme"]["present"], "not_present")
        self.assertFalse(result["storage"]["nvme"]["observed"])
        self.assertEqual(result["storage"]["nvme"]["supported"], "supported")
        self.assertEqual(result["storage"]["sata_ssd"]["supported"], "unsupported")
        self.assertEqual(result["storage"]["tf"]["present"], "not_present")
        self.assertEqual(result["system"]["cpu_model"], "Qualcomm IPQ5322")
        self.assertFalse(result["power"]["supported"])

    def test_udm_se_catalog_storage_and_synthetic_generic_observations(self):
        model = self.models["UDM-SE"]
        profile = load_profile(self.profiles, "auto")
        raw = {
            "collected_at": "2026-11-29T12:00:00Z",
            "generic": {
                "cpu_temperature_raw": "48.2",
                "proc_stat_cpu": "cpu  1000 100 400 8000 200 0 0 0 0 0",
                "meminfo": {"MemTotal": "8192000", "MemAvailable": "4096000", "MemFree": "2048000", "Buffers": "200000", "Cached": "600000", "SwapTotal": "1024000", "SwapFree": "1024000"},
                "uptime_raw": "10000.00 9000.00",
                "loadavg_raw": "0.10 0.12 0.14 1/100 77",
            },
            "diagnostics": {"collection_status": "available", "fans": {"fan1": 1200}},
            "transport": {"ok": True, "error": None},
            "api": None,
        }
        first = normalize(profile, raw, model=model, profile_hint="udm-se")
        self.assertEqual(first["system"]["cpu_model"], "Annapurna AL324")
        self.assertIsNone(first["system"]["cpu_usage_percent"])
        self.assertEqual(first["system"]["cpu_usage_reason"], "insufficient_delta")
        self.assertEqual(first["system"]["cpu_temperature_c"], 48.2)
        self.assertEqual(first["fans"][0]["rpm"], 1200)
        self.assertEqual(first["fans"][0]["supported"], "unknown")
        self.assertEqual(first["fans"][0]["present"], "present")
        self.assertEqual(first["storage"]["emmc"]["present"], "present")
        self.assertEqual(first["storage"]["ssd"]["present"], "present")
        self.assertEqual(first["storage"]["hdd"], {
            "supported": "supported", "present": "unknown", "observed": False,
            "capacity_bytes": None,
        })
        self.assertEqual(first["power_supplies"][0]["present"], "unknown")
        self.assertFalse(first["power_supplies"][0]["observed"])

        second_raw = copy.deepcopy(raw)
        second_raw["collected_at"] = "2026-11-29T12:01:00Z"
        second_raw["generic"]["proc_stat_cpu"] = "cpu  1200 100 500 8600 200 0 0 0 0 0"
        second = normalize(profile, second_raw, first, model=model, profile_hint="udm-se")
        self.assertIsNotNone(second["system"]["cpu_usage_percent"])

    def test_live_udm_se_generic_sources_preserve_unknown_hardware_semantics(self):
        fixture_root = ROOT.parent / "reports" / "udm-se-discovery" / "sanitized"
        ssh = json.loads((fixture_root / "ssh-generic.json").read_text(encoding="utf-8"))
        thermal = json.loads((fixture_root / "thermal-hwmon.json").read_text(encoding="utf-8"))
        storage = json.loads((fixture_root / "storage.json").read_text(encoding="utf-8"))
        generic_sources = ssh["generic_sources"]
        core_output = "\n".join([
            "__HS_CPU_TEMP__", generic_sources["cpu_temperature"]["raw"],
            "__HS_PROC_STAT__", generic_sources["proc_stat_cpu"]["raw"],
            "__HS_MEMINFO__", *generic_sources["meminfo"]["raw_lines"],
            "__HS_UPTIME__", generic_sources["uptime_raw"],
            "__HS_LOADAVG__", generic_sources["loadavg_raw"], "__HS_END__",
        ])
        raw = parse_core(core_output, target_id="sanitized-target", profile_id="auto")
        raw["collected_at"] = ssh["captured_at_utc"]
        sensor = thermal["sensors_json"]["adt7475-i2c-4-2e"]
        raw["diagnostics"] = {
            "collection_status": "available",
            "fans": _sensor_fans(json.dumps(thermal["sensors_json"])),
        }
        raw["api"] = None
        result = normalize(load_profile(self.profiles, "auto"), raw, model=self.models["UDM-SE"])
        self.assertEqual(result["system"]["cpu_temperature_c"], 48.2)
        self.assertIsNone(result["system"]["cpu_usage_percent"])
        self.assertEqual(result["system"]["cpu_usage_reason"], "insufficient_delta")
        self.assertEqual(result["system"]["uptime_seconds"], 27920.82)
        self.assertEqual(result["system"]["memory"]["total_bytes"], 4040816 * 1024)

        # Sensor channels are observations, not a declared physical fan count.
        self.assertEqual(self.models["UDM-SE"]["fans"], {"status": "unknown", "count": None})
        self.assertEqual(len(result["fans"]), 4)
        self.assertEqual([item["rpm"] for item in result["fans"]], [0, 1200, 0, 0])
        self.assertTrue(all(item["supported"] == "unknown" for item in result["fans"]))
        self.assertEqual([item["state"] for item in result["fans"]], [
            "observed_zero_rpm", "observed", "observed_zero_rpm", "observed_zero_rpm",
        ])

        self.assertTrue(storage["findings"]["128gb_nonrotational_device_observed"])
        self.assertFalse(storage["findings"]["emmc_block_device_observed"])
        self.assertEqual(result["storage"]["ssd"]["capacity_bytes"], 128000000000)
        self.assertEqual(result["storage"]["ssd"]["observed"], False)
        self.assertEqual(result["storage"]["hdd"]["present"], "unknown")
        self.assertFalse(result["storage"]["hdd"]["observed"])
        self.assertIsNone(result["storage"]["hdd"]["capacity_bytes"])
        self.assertEqual(result["power_supplies"][0]["present"], "unknown")
        self.assertFalse(result["power_supplies"][0]["observed"])

    def test_rps_is_normalized_as_separate_component_with_static_and_measured_power(self):
        raw = fixture("ucg-max-raw.json")
        source = json.loads((ROOT / "unifi_fixtures" / "usp-rps-raw.json").read_text(encoding="utf-8"))
        rps = _rps_projection(source["legacy_stat_device"], source["devices"], source["collected_at"])
        raw["api"] = {
            "enabled": True, "status": "available", "last_attempt": source["collected_at"],
            "last_success": source["collected_at"], "endpoints": [], "summary": None, "error": None,
            "telemetry": {"rps": rps},
        }
        result = normalize(load_profile(self.profiles, "ucg-max"), raw, model=self.models["UCG-Max"])
        self.assertEqual(result["rps"]["collection_status"], "available")
        self.assertEqual(result["rps"]["devices"][0]["total_output_power_w"], 101)
        self.assertEqual(result["rps"]["devices"][0]["total_output_power_quality"], "same_sample_port_sum")
        caps = result["rps"]["devices"][0]["capabilities"]
        self.assertEqual(caps["canonical_sku"], "USP-RPS")
        self.assertEqual(resolve_model(self.models, "USP RPS", kind="api_model")["canonical_sku"], "USP-RPS")
        self.assertEqual(resolve_model(self.models, "USPRPS", kind="legacy_model")["canonical_sku"], "USP-RPS")
        self.assertEqual(resolve_model(self.models, "UCG Max", kind="api_model")["canonical_sku"], "UCG-Max")
        self.assertEqual([rail["max_capacity_w"] for rail in caps["dc_power_rails"]], [350, 600])
        self.assertNotIn("rails", result["rps"]["devices"][0])
        self.assertTrue(result["rps"]["devices"][0]["ports"][4]["power_delivering"])
        self.assertTrue(result["rps"]["devices"][0]["ports"][4]["power_active"])
        self.assertEqual(len(caps["dc_outputs"]["items"]), 6)
        self.assertTrue(all(item["kind"] == "dc_power_output" for item in caps["dc_outputs"]["items"]))
        self.assertTrue(all("supported_rail_ids" not in item for item in caps["dc_outputs"]["items"]))
        self.assertNotIn("rps", result["api"]["telemetry"])
        self.assertFalse(result["stale"])

        no_new_api_sample = fixture("ucg-max-raw.json")
        no_new_api_sample["api"] = None
        stale = normalize(load_profile(self.profiles, "ucg-max"), no_new_api_sample, result, model=self.models["UCG-Max"])
        self.assertTrue(stale["rps"]["stale"])
        self.assertTrue(stale["rps"]["devices"][0]["stale"])

    def test_memory_uptime_load_and_cpu_delta(self):
        profile = load_profile(self.profiles, "ucg-max")
        first = normalize(profile, fixture("ucg-max-raw.json"), model=self.models["UCG-Max"])
        second_raw = fixture("ucg-max-raw.json")
        second_raw["generic"]["proc_stat_cpu"] = "cpu  2100 210 850 16200 405 0 0 0 0 0"
        second = normalize(profile, second_raw, first, model=self.models["UCG-Max"])
        self.assertGreater(second["system"]["cpu_usage_percent"], 0)
        self.assertEqual(second["system"]["cpu_usage_reason"], None)
        self.assertEqual(second["system"]["memory"]["used_bytes"], 4194304000)
        self.assertEqual(second["system"]["uptime_seconds"], 23456.78)
        self.assertEqual(second["system"]["load_average"]["fifteen_minutes"], 0.39)

    def test_unavailable_optional_cpu_temperature_keeps_generic_observation(self):
        raw = fixture("ucg-max-raw.json")
        raw["generic"]["cpu_temperature_raw"] = "unknown"
        result = normalize(load_profile(self.profiles, "udm-se"), raw)
        self.assertIsNone(result["system"]["cpu_temperature_c"])
        self.assertEqual(result["system"]["uptime_seconds"], 23456.78)
        self.assertEqual(result["system"]["memory"]["total_bytes"], 8192000 * 1024)

    def test_udw_hw_polling_cache_maps_fan_psu_and_storage(self):
        raw = fixture("udw-raw.json")
        raw["diagnostics"] = {"collection_status": "available", "hardware_cache_status": "available", "hardware_cache": {
            "thermal": {"1": {"fan_speed": 1611}, "2": {"fan_speed": 2657}, "3": {"fan_speed": -1}},
            "flash": {"1": {"node": "sda", "present": True}},
            "flash_sysfs": {"1": {"node": "sda", "info": {"size": 64000000000}}},
            "sdcard": {"1": {"node": None, "present": False}},
            "psu": {"0": {"label": "psu1", "present": True, "power": 48.0, "fan": {"0": 3672}}, "1": {"label": "psu2", "present": False, "power": 0, "fan": {"0": 0}}}
        }}
        result = normalize(load_profile(self.profiles, "udw"), raw, model=self.models["UDW"])
        self.assertEqual([fan["rpm"] for fan in result["fans"]], [1611, 2657])
        self.assertEqual(result["power_supplies"][0]["present"], "present")
        self.assertEqual(result["power_supplies"][0]["power_w"], 48.0)
        self.assertEqual(result["power_supplies"][0]["fan_rpm"], 3672)
        self.assertTrue(result["power_supplies"][0]["observed"])
        self.assertEqual(result["storage"]["ssd"]["capacity_bytes"], 128000000000)
        self.assertTrue(result["storage"]["ssd"]["observed"])
        self.assertEqual(result["storage"]["tf"]["present"], "not_present")

    def test_udw_filesystem_usage_is_separate_from_static_capacity(self):
        raw = fixture("udw-raw.json")
        raw["filesystem"] = {
            "status": "available", "mountpoint": "/ssd1", "device": "/dev/sda5",
            "filesystem_total_bytes": 109000000000, "used_bytes": 106000000000,
            "available_bytes": 3000000000, "usage_percent": 97.25,
        }
        result = normalize(load_profile(self.profiles, "udw"), raw, model=self.models["UDW"])
        ssd = result["storage"]["ssd"]
        self.assertEqual(ssd["capacity_bytes"], 128000000000)
        self.assertEqual(ssd["filesystem_total_bytes"], 109000000000)
        self.assertEqual(ssd["used_bytes"], 106000000000)
        self.assertEqual(ssd["available_bytes"], 3000000000)
        self.assertEqual(ssd["usage_percent"], 97.25)
        self.assertTrue(ssd["observed"])

    def test_udw_missing_filesystem_observation_is_optional(self):
        raw = fixture("udw-raw.json")
        raw["filesystem"] = {"status": "unavailable", "mountpoint": "/ssd1"}
        result = normalize(load_profile(self.profiles, "udw"), raw, model=self.models["UDW"])
        self.assertNotIn("filesystem_total_bytes", result["storage"]["ssd"])
        self.assertEqual(result["storage"]["ssd"]["capacity_bytes"], 128000000000)

    def test_udm_se_ssd1_filesystem_usage_does_not_replace_static_capacity_or_expose_emmc(self):
        raw = fixture("udw-raw.json")
        raw["filesystem"] = {
            "status": "available", "mountpoint": "/ssd1", "device": "/dev/sda5",
            "filesystem_total_bytes": 119445724672, "used_bytes": 106000000000,
            "available_bytes": 13445724672, "usage_percent": 88.74,
        }
        result = normalize(load_profile(self.profiles, "auto"), raw, model=self.models["UDM-SE"])
        ssd = result["storage"]["ssd"]
        self.assertEqual(ssd["supported"], "supported")
        self.assertEqual(ssd["present"], "present")
        self.assertTrue(ssd["observed"])
        self.assertEqual(ssd["capacity_bytes"], 128000000000)
        self.assertEqual(ssd["filesystem_total_bytes"], 119445724672)
        self.assertEqual(ssd["used_bytes"], 106000000000)
        self.assertEqual(ssd["available_bytes"], 13445724672)
        self.assertEqual(ssd["usage_percent"], 88.74)
        self.assertEqual(result["storage"]["emmc"]["capacity_bytes"], 16000000000)

    def test_udm_se_missing_ssd1_filesystem_is_optional(self):
        raw = fixture("udw-raw.json")
        raw["filesystem"] = {"status": "unavailable", "mountpoint": "/ssd1"}
        result = normalize(load_profile(self.profiles, "auto"), raw, model=self.models["UDM-SE"])
        self.assertEqual(result["storage"]["ssd"]["capacity_bytes"], 128000000000)
        self.assertNotIn("filesystem_total_bytes", result["storage"]["ssd"])

    def test_ucg_max_missing_fan_rpm_is_not_observed(self):
        raw = fixture("ucg-max-raw.json")
        raw["diagnostics"]["fans"] = {}
        result = normalize(load_profile(self.profiles, "ucg-max"), raw, model=self.models["UCG-Max"])
        self.assertEqual(result["fans"], [])

    def test_unknown_fan_without_rpm_does_not_infer_absence(self):
        raw = fixture("ucg-max-raw.json")
        raw["diagnostics"]["fans"] = {"fan1": None}
        result = normalize(load_profile(self.profiles, "ucg-max"), raw, model=self.models["UCG-Max"])
        self.assertEqual(result["fans"], [{"id": "fan1", "supported": "unknown", "present": "unknown", "observed": False, "rpm": None, "state": "not_observed", "error": None}])

    def test_zero_psu_sensor_is_positive_presence_evidence(self):
        raw = fixture("udw-raw.json")
        raw["diagnostics"] = {"collection_status": "available", "hardware_cache_status": "available", "hardware_cache": {
            "psu": {"0": {"label": "psu1", "present": False, "power": 0, "fan": {"0": 0}}}
        }}
        result = normalize(load_profile(self.profiles, "udw"), raw, model=self.models["UDW"])
        self.assertEqual(result["power_supplies"][0]["present"], "present")
        self.assertTrue(result["power_supplies"][0]["observed"])


    def test_public_shape_exposes_catalog_power_and_poe_metadata(self):
        result = normalize(load_profile(self.profiles, "udw"), fixture("udw-raw.json"), model=self.models["UDW"])
        self.assertEqual(result["power"]["supported"], True)
        self.assertEqual(result["power"]["psu_slots"], 2)
        self.assertEqual(result["power"]["psu_unit_capacity_w"], 550)
        self.assertEqual(result["poe"]["total_max_power_w"], 420)
        self.assertNotIn("max_power_w", result["power_supplies"][0])

    def test_fan_observation_is_not_gated_by_configured_profile_hint(self):
        raw = fixture("ucg-max-raw.json")
        raw["target_id"] = "not-a-hardware-identity"
        result = normalize(load_profile(self.profiles, "udw"), raw, model=self.models["UCG-Max"])
        self.assertEqual(result["profile"], "udw")
        self.assertEqual(result["fans"][0]["rpm"], 0)
        self.assertEqual(result["fans"][0]["state"], "observed_zero_rpm")

    def test_optional_diagnostics_do_not_break_core(self):
        raw = fixture("ucg-max-raw.json")
        raw["diagnostics"] = {"collection_status": "unavailable"}
        result = normalize(load_profile(self.profiles, "ucg-max"), raw, model=self.models["UCG-Max"])
        self.assertEqual(result["system"]["cpu_temperature_c"], 67.1)
        self.assertFalse(result["stale"])

    def test_storage_and_power_capabilities_come_from_model_catalog(self):
        profile = load_profile(self.profiles, "udw")
        result = normalize(profile, fixture("udw-raw.json"), model=self.models["UDW"])
        self.assertTrue(result["power"]["supported"])
        self.assertEqual(result["power"]["psu_slots"], 2)
        self.assertEqual(result["power"]["psu_unit_capacity_w"], 550)
        self.assertEqual(result["power"]["controller_reference_capacity_w"], 550)
        self.assertEqual(result["power"]["max_device_consumption_w"], 532)
        self.assertEqual(result["power"]["absolute_max_poe_budget_w"], 420)
        self.assertEqual(result["storage"]["ssd"]["supported"], "supported")
        self.assertEqual(result["storage"]["ssd"]["present"], "present")

    def test_unknown_runtime_model_preserves_observations_without_static_capabilities(self):
        raw = fixture("ucg-max-raw.json")
        raw["diagnostics"]["hardware_cache"] = {
            "storage": {"1": {"category": "nvme", "capacity_bytes": 123456789}}
        }
        result = normalize(load_profile(self.profiles, "ucg-max"), raw)
        self.assertIsNone(result["power"])
        self.assertIsNone(result["poe"])
        self.assertIsNone(result["system"]["cpu_model"])
        self.assertEqual(result["fans"][0]["rpm"], 0)
        self.assertEqual(result["fans"][0]["supported"], "unknown")
        self.assertEqual(result["fans"][0]["present"], "present")
        self.assertEqual(result["storage"]["nvme"]["supported"], "unknown")
        self.assertEqual(result["storage"]["nvme"]["capacity_bytes"], 123456789)
        self.assertEqual(result["storage"]["nvme"]["present"], "present")
        self.assertTrue(result["storage"]["nvme"]["observed"])
        self.assertTrue(all(item["supported"] == "unknown" for name, item in result["storage"].items() if name != "nvme"))

    def test_complete_catalog_storage_enumeration_marks_absent_media_unsupported(self):
        result = normalize(load_profile(self.profiles, "ucg-max"), fixture("ucg-max-raw.json"), model=self.models["UCG-Max"])
        self.assertEqual(result["storage"]["nvme"]["supported"], "supported")
        self.assertEqual(result["storage"]["nvme"]["present"], "not_present")
        self.assertEqual(result["storage"]["sata_ssd"]["supported"], "unsupported")
        self.assertEqual(result["storage"]["sata_ssd"]["present"], "not_present")
        self.assertEqual(result["storage"]["tf"]["supported"], "unsupported")
        self.assertEqual(result["storage"]["tf"]["present"], "not_present")
