import io
import datetime
import importlib.util
import json
import os
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from pathlib import Path

from host_collector import (
    EXTENSION_VERSION,
    HostExtensionCollector,
    VirtualExtensionCollector,
    _docker_request,
    add_extension_payload,
    atomic_write_json,
    build_block_device_graph,
    collect_client_build,
    _status_dir_from_environment,
    _hermes_status_file_from_environment,
    collect_cpu_details,
    collect_cpu_model,
    collect_cpu_usage,
    collect_docker,
    collect_filesystems,
    collect_hardware,
    collect_host_os,
    collect_hwmon_temperatures,
    collect_memory_details,
    collect_smart,
    collect_smart_devices,
    not_reported_docker,
    not_reported_hardware,
    not_reported_hermes,
    preferred_filesystem_usage,
    read_hermes_snapshot,
    resolve_backing_physical_disks,
    smart_candidates,
    _smart_transport_candidates,
    _smart_probe_is_usable,
)
from lucky_collector import not_configured_lucky
from easytier_collector import EasyTierCollector, collector_from_unified_config, not_configured_easytier


CLIENT_DIR = Path(__file__).resolve().parent
ROOT = CLIENT_DIR.parent
FIXTURES = CLIENT_DIR / "testdata"
FIXED_NOW = datetime.datetime(2026, 7, 15, 0, 0, tzinfo=datetime.timezone.utc)


def fixture_text(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


def fixture_json(name):
    return json.loads(fixture_text(name))


def set_smart_temperature(payload, value):
    for page in payload.get("ata_device_statistics", {}).get("pages", []):
        if page.get("number") != 5:
            continue
        for item in page.get("table", []):
            if item.get("offset") == 8:
                item["value"] = value
                return
    raise AssertionError("fixture has no current temperature")


class SmartRunner(object):
    def __init__(
        self,
        json_output=None,
        text_output=None,
        unavailable=False,
        json_returncode=0,
        text_returncode=0,
        scan_open_output=None,
        scan_output=None,
        scan_open_error=False,
    ):
        self.json_output = json_output
        self.text_output = text_output
        self.unavailable = unavailable
        self.json_returncode = json_returncode
        self.text_returncode = text_returncode
        self.scan_open_output = scan_open_output
        self.scan_output = scan_output
        self.scan_open_error = scan_open_error
        self.commands = []

    def __call__(self, command, timeout):
        self.commands.append(list(command))
        if self.unavailable:
            raise FileNotFoundError("smartctl")
        if command[:2] == ["smartctl", "--scan-open"]:
            if self.scan_open_error:
                raise OSError("scan-open unavailable")
            return 0, self.scan_open_output or "/dev/example -d sat # fixture\n"
        if command[:2] == ["smartctl", "--scan"]:
            return 0, self.scan_output or ""
        if "-j" in command:
            return self.json_returncode, self.json_output or ""
        return self.text_returncode, self.text_output or ""


class MultiSmartRunner(object):
    def __init__(self, payloads, unavailable=()):
        self.payloads = dict(payloads)
        self.unavailable = set(unavailable)
        self.commands = []

    def __call__(self, command, timeout):
        self.commands.append(list(command))
        if command[:2] in (["smartctl", "--scan-open"], ["smartctl", "--scan"]):
            return 0, ""
        if command[:1] == ["lsblk"]:
            return 0, json.dumps(
                {
                    "blockdevices": [
                        {"name": "sda", "kname": "sda", "type": "disk", "size": 1000},
                        {"name": "sdb", "kname": "sdb", "type": "disk", "size": 2000},
                    ]
                }
            )
        candidate = command[-1]
        if candidate in self.unavailable:
            raise OSError("synthetic unavailable")
        payload = self.payloads[candidate]
        return 0, payload if "-j" in command else "SMART overall-health self-assessment test result: PASSED\n"


class SemanticSmartRunner(object):
    """Model scan hints separately from the semantic SMART probe result."""

    def __init__(self, payloads, usable_types=(), invalid_types=(), failed_types=(), scan_type="scsi"):
        self.payloads = dict(payloads)
        self.usable_types = set(usable_types)
        self.invalid_types = set(invalid_types)
        self.failed_types = set(failed_types)
        self.scan_type = scan_type
        self.commands = []

    def __call__(self, command, _timeout):
        self.commands.append(list(command))
        if command[:2] in (["smartctl", "--scan-open"], ["smartctl", "--scan"]):
            return 0, "\n".join("%s -d %s" % (path, self.scan_type) for path in self.payloads) + "\n"
        path = command[-1]
        device_type = command[command.index("-d") + 1] if "-d" in command else ""
        key = (path, device_type)
        payload = json.loads(json.dumps(self.payloads[path]))
        if key in self.invalid_types:
            payload.pop("smart_status", None)
            if "-j" in command:
                return 0, json.dumps(payload)
            return 0, "=== START OF READ SMART DATA SECTION ===\n"
        if key not in self.usable_types:
            return 0, ""
        if key in self.failed_types:
            payload["smart_status"] = {"passed": False}
        if "-j" in command:
            return 0, json.dumps(payload)
        health = "FAILED" if key in self.failed_types else "PASSED"
        return 0, "SMART overall-health self-assessment test result: %s\n" % health


class HostCollectorTests(unittest.TestCase):
    def test_physical_collector_starts_and_stops_push_receiver(self):
        events = []

        class Receiver:
            config = {"interval_seconds": 60}
            source = "easytier_reporter"

            def start(self):
                events.append("receiver-start")

            def collect(self):
                events.append("receiver-collect")
                return not_configured_easytier()

            def stop(self):
                events.append("receiver-stop")

        class Collector:
            def collect(self):
                return not_configured_lucky()

        class FakeThread:
            def __init__(self, *, target=None, args=(), name=None, daemon=None):
                self.name = name

            def start(self):
                events.append("thread-start:" + self.name)

        with patch("host_collector.threading.Thread", FakeThread):
            collector = HostExtensionCollector(
                host_os_release_file=str(FIXTURES / "os-release"),
                status_dir="", collect_build_metadata=False,
                command_runner=lambda command, timeout: (0, ""), docker_request=lambda path: [],
                hardware_enabled=False, docker_enabled=False, hermes_enabled=False,
                lucky_collector=Collector(), easytier_collector=Receiver(),
            )
            collector.start()
            collector.stop()
        self.assertLess(events.index("receiver-start"), events.index("receiver-collect"))
        self.assertLess(events.index("receiver-collect"), events.index("receiver-stop"))
        self.assertEqual(events.count("receiver-start"), 1)
        self.assertEqual(events.count("receiver-stop"), 1)

    def test_explicit_disabled_easytier_is_not_replaced_from_legacy_environment(self):
        disabled = collector_from_unified_config(
            {"enabled": False}, {"EASYTIER_ENABLED": "false"}
        )
        with patch("host_collector.easytier_collector_from_environment", side_effect=AssertionError("legacy env fallback")):
            collector = HostExtensionCollector(
                host_os_release_file=str(FIXTURES / "os-release"),
                status_dir="", collect_build_metadata=False,
                command_runner=lambda command, timeout: (0, ""), docker_request=lambda path: [],
                hardware_enabled=False, docker_enabled=False, hermes_enabled=False,
                easytier_collector=disabled,
            )
        self.assertIs(collector.easytier_collector, disabled)
        self.assertEqual(collector.collect_easytier_once(), not_configured_easytier())

    def test_virtual_collector_never_initializes_host_collector_or_probes_host(self):
        started = []

        class FakeThread:
            def __init__(self, *, target=None, args=(), name=None, daemon=None):
                self.name = name

            def start(self):
                started.append(self.name)

        class RemoteUniFi:
            config = type("Config", (), {"profile_hint": "auto", "interval_seconds": 60})()

            def collect(self):
                return {"collection_status": "available", "observed": True}

        with patch("host_collector.collect_host_os", side_effect=AssertionError("host OS read")), \
             patch("host_collector.collect_system_identity", side_effect=AssertionError("host identity read")), \
             patch("host_collector.collect_cpu_model", side_effect=AssertionError("CPU read")), \
             patch("host_collector.collect_cpu_details", side_effect=AssertionError("CPU detail read")), \
             patch("host_collector.collector_from_environment", side_effect=AssertionError("local Lucky init")), \
             patch("host_collector.easytier_collector_from_environment", side_effect=AssertionError("local EasyTier init")), \
             patch("host_collector.threading.Thread", FakeThread):
            collector = VirtualExtensionCollector(
                collectors=("unifi",),
                unifi_collector=RemoteUniFi(),
            )
            collector.start()
        self.assertEqual(started, ["virtual-unifi-collector"])
        self.assertFalse(hasattr(collector, "host_os"))
        self.assertFalse(hasattr(collector, "cpu_model"))
        payload = collector.extension_payload()
        self.assertEqual(set(payload), {"extension_version", "unifi"})

    def test_virtual_collector_rejects_local_only_collectors(self):
        with self.assertRaisesRegex(ValueError, "collector scope is invalid"):
            VirtualExtensionCollector(collectors=("hardware",))
        with self.assertRaisesRegex(ValueError, "without a configured source"):
            VirtualExtensionCollector(collectors=("unifi",))

    def test_preferred_filesystem_usage_uses_largest_healthy_authorized_probe(self):
        hardware = {
            "storage": {
                "filesystems": [
                    {"mountpoint": "/volume1", "collection_status": "healthy", "total_bytes": 877_000_000_000, "used_bytes": 97_200_000_000},
                    {"mountpoint": "/volume2", "collection_status": "healthy", "total_bytes": 7_930_000_000_000, "used_bytes": 4_039_000_000_000},
                    {"mountpoint": "/missing", "collection_status": "unavailable", "total_bytes": 9_000_000_000_000, "used_bytes": 1},
                ]
            }
        }
        self.assertEqual(preferred_filesystem_usage(hardware), (7_930_000, 4_039_000))
        self.assertIsNone(preferred_filesystem_usage({"storage": {"filesystems": []}}))

    def test_easytier_uses_resolved_collector_interval(self):
        class EasyTierFixture(object):
            config = {"interval_seconds": 75}

            def collect(self):
                return {}

        collector = HostExtensionCollector(
            host_os_release_file=str(FIXTURES / "os-release"),
            status_dir="",
            command_runner=lambda command, timeout: (0, ""),
            docker_request=lambda path: [],
            easytier_collector=EasyTierFixture(),
        )
        self.assertEqual(collector.easytier_interval, 75)

    def test_configured_unifi_starts_not_collected_without_blocking_host_collection(self):
        class UniFiFixture(object):
            class config:
                profile_id = "udw"
                interval_seconds = 60
            def collect(self):
                raise AssertionError("must not run during host construction")
        collector = HostExtensionCollector(
            host_os_release_file=str(FIXTURES / "os-release"), status_dir="",
            command_runner=lambda command, timeout: (0, ""), docker_request=lambda path: [],
            unifi_collector=UniFiFixture(),
        )
        unifi = collector.extension_payload()["unifi"]
        self.assertTrue(unifi["configured"])
        self.assertEqual(unifi["profile"], "udw")
        self.assertEqual(unifi["transport"]["status"], "not_collected")
        self.assertTrue(unifi["stale"])

    def test_host_os_uses_mounted_pretty_name(self):
        name, error = collect_host_os(str(FIXTURES / "os-release"))
        self.assertEqual(name, "Example Linux 24.04 LTS")
        self.assertIsNone(error)

    def test_missing_host_os_does_not_fall_back_to_container(self):
        name, error = collect_host_os(str(FIXTURES / "missing-os-release"))
        self.assertEqual(name, "unknown")
        self.assertEqual(error["code"], "host_os_unavailable")

    def test_dsm_identity_does_not_degrade_hardware_when_os_release_is_absent(self):
        with tempfile.TemporaryDirectory() as root:
            version = Path(root) / "VERSION"
            version.write_text(
                "productversion=7.2.1\nbuildnumber=69057\nsmallfixnumber=1\n",
                encoding="utf-8",
            )
            collector = HostExtensionCollector(
                host_os_release_file=str(Path(root) / "missing-os-release"),
                dsm_version_file=str(version),
                status_dir="",
                command_runner=lambda command, timeout: (1, ""),
                docker_request=lambda path: [],
            )
            self.assertEqual(collector.system_identity["source"], "dsm-version")
            self.assertFalse(any(
                item.get("code") == "host_os_unavailable"
                for item in collector.identity_errors
            ))

    def test_cpu_model_prefers_lscpu(self):
        output = json.dumps(
            {"lscpu": [{"field": "Model name:", "data": "Example CPU from lscpu"}]}
        )
        model, error = collect_cpu_model(lambda command, timeout: (0, output), str(FIXTURES / "cpuinfo"))
        self.assertEqual(model, "Example CPU from lscpu")
        self.assertIsNone(error)

    def test_cpu_model_falls_back_to_cpuinfo(self):
        model, error = collect_cpu_model(
            lambda command, timeout: (1, ""), str(FIXTURES / "cpuinfo")
        )
        self.assertEqual(model, "Example Processor 4125 @ 2.00GHz")
        self.assertIsNone(error)

    def test_cpu_details_and_usage_are_bounded_and_include_iowait(self):
        lscpu = json.dumps({"lscpu": [
            {"field": "Architecture:", "data": "x86_64"},
            {"field": "Vendor ID:", "data": "ExampleVendor"},
            {"field": "Model name:", "data": "Example CPU"},
            {"field": "CPU(s):", "data": "4"},
            {"field": "Socket(s):", "data": "1"},
            {"field": "Core(s) per socket:", "data": "2"},
            {"field": "Thread(s) per core:", "data": "2"},
            {"field": "CPU max MHz:", "data": "3400.0"},
            {"field": "L3 cache:", "data": "4 MiB"},
            {"field": "Flags:", "data": "sse sse2 avx avx2 vmx"},
        ]})
        with tempfile.TemporaryDirectory() as root:
            cpuinfo = Path(root) / "cpuinfo"
            cpuinfo.write_text("cpu MHz\t\t: 1200.0\ncpu MHz\t\t: 1800.0\n", encoding="utf-8")
            details, error = collect_cpu_details(
                lambda command, timeout: (0, lscpu), str(cpuinfo)
            )
        self.assertIsNone(error)
        self.assertEqual(details["architecture"], "x86_64")
        self.assertEqual(details["logical_cpus"], 4)
        self.assertEqual(details["current_mhz"], 1500.0)
        self.assertEqual(details["l3_cache"], "4 MiB")
        self.assertEqual(details["instruction_sets"], "SSE, SSE2, AVX, AVX2, VT-x")
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "stat"
            path.write_text("cpu  100 10 20 800 30 4 6 2\n", encoding="utf-8")

            def advance(_seconds):
                path.write_text("cpu  130 10 40 860 45 5 10 5\n", encoding="utf-8")

            usage, usage_error = collect_cpu_usage(str(path), advance)
        self.assertIsNone(usage_error)
        self.assertGreater(usage["iowait_percent"], 0)
        self.assertAlmostEqual(usage["total_percent"], 100 - usage["idle_percent"], places=1)

    def test_memory_details_reports_buffers_cache_and_swap(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "meminfo"
            path.write_text(
                "MemTotal:       1000 kB\nMemAvailable:    400 kB\nMemFree: 200 kB\n"
                "Buffers: 100 kB\nCached: 250 kB\nSReclaimable: 50 kB\nShmem: 20 kB\n"
                "SwapTotal: 500 kB\nSwapFree: 300 kB\nSwapCached: 10 kB\n",
                encoding="utf-8",
            )
            memory, error = collect_memory_details(str(path))
        self.assertIsNone(error)
        self.assertEqual(memory["total_bytes"], 1000 * 1024)
        self.assertEqual(memory["used_bytes"], 600 * 1024)
        self.assertEqual(memory["buffers_bytes"], 100 * 1024)
        self.assertEqual(memory["cached_bytes"], 280 * 1024)
        self.assertEqual(memory["swap_used_bytes"], 200 * 1024)

    def test_hwmon_skips_damaged_sensor_and_selects_cpu(self):
        with tempfile.TemporaryDirectory() as root:
            chip = Path(root) / "hwmon0"
            chip.mkdir()
            (chip / "name").write_text("coretemp\n", encoding="utf-8")
            (chip / "temp1_label").write_text("Package id 0\n", encoding="utf-8")
            (chip / "temp1_input").write_text("42500\n", encoding="utf-8")
            (chip / "temp2_input").write_text("broken\n", encoding="utf-8")
            sensors = collect_hwmon_temperatures(root)
        self.assertEqual(len(sensors), 1)
        self.assertEqual(sensors[0]["value"], 42.5)
        self.assertEqual(sensors[0]["source"], "coretemp Package id 0")

    def test_hwmon_missing_returns_empty_list(self):
        self.assertEqual(collect_hwmon_temperatures("/does/not/exist"), [])

    def test_missing_hermes_snapshot_is_an_optional_agent_not_an_error(self):
        snapshot = read_hermes_snapshot("/does/not/exist", exporter_enabled=False)
        self.assertEqual(snapshot["profiles"], [])
        self.assertFalse(snapshot["stale"])
        self.assertEqual(snapshot["error"]["code"], "not_installed")

    def test_smart_json_uses_dynamic_logical_sector_size(self):
        runner = SmartRunner(json.dumps(fixture_json("smart-normal.json")))
        smart, error = collect_smart("/dev/example", runner)
        self.assertIsNone(error)
        self.assertEqual(smart["health"], "passed")
        self.assertEqual((smart["current"], smart["highest"], smart["lowest"]), (33, 48, 22))
        self.assertEqual(smart["hours"], 21399)
        self.assertEqual(smart["written_bytes"], 6302680682 * 4096)
        self.assertEqual(smart["read_bytes"], 3720709960 * 4096)
        self.assertIn(["smartctl", "-x", "-j", "-d", "sat", "/dev/example"], runner.commands)

    def test_smart_mg08_and_mg06_device_statistics_are_complete(self):
        expected = {
            "smart-mg08.json": (12345, 32, 46, 18, 987654321, 1234567890),
            "smart-mg06.json": (23456, 35, 50, 20, 123456789, 2345678901),
        }
        for fixture, values in expected.items():
            with self.subTest(fixture=fixture):
                hours, current, highest, lowest, written, read = values
                runner = SmartRunner(json.dumps(fixture_json(fixture)))
                smart, error = collect_smart(
                    [{"path": "/dev/sdX", "type": "sat"}], runner
                )
                self.assertIsNone(error)
                self.assertEqual(smart["health"], "passed")
                self.assertEqual(smart["completeness"], "complete")
                self.assertEqual(smart["hours"], hours)
                self.assertEqual(
                    (smart["current"], smart["highest"], smart["lowest"]),
                    (current, highest, lowest),
                )
                self.assertEqual(smart["written_bytes"], written * 512)
                self.assertEqual(smart["read_bytes"], read * 512)
                self.assertIsNone(error)

    def test_synology_path_only_allowlist_qualifies_sat_over_scsi_hint(self):
        paths = ("/dev/qualified-a", "/dev/qualified-b")
        payloads = {path: fixture_json("smart-mg08.json") for path in paths}
        runner = SemanticSmartRunner(
            payloads,
            usable_types={(path, "sat") for path in paths},
            scan_type="scsi",
        )
        cache = {}
        records, error = collect_smart_devices(
            [{"path": paths[0]}, {"path": paths[0]}, {"path": paths[1]}],
            runner,
            {"source": "dsm-version"},
            cache,
        )
        self.assertIsNone(error)
        self.assertEqual(len(records), 2)
        self.assertEqual(
            [record[1]["effective_type"] for record in records], ["sat", "sat"]
        )
        self.assertEqual(
            [record[1]["resolution_source"] for record in records],
            ["qualified_probe", "qualified_probe"],
        )
        self.assertEqual(_smart_transport_candidates("scsi"), ["sat", "ata", "scsi"])
        self.assertEqual(set(cache), set(paths))
        self.assertFalse(any("-d" in command and command[command.index("-d") + 1] == "scsi" for command in runner.commands))

    def test_synology_path_only_allowlist_qualifies_generic_ata_expansion(self):
        path = "/dev/expansion-disk"
        runner = SemanticSmartRunner(
            {path: fixture_json("smart-mg06.json")},
            usable_types={(path, "ata")},
            invalid_types={(path, "sat")},
            scan_type="scsi",
        )
        records, error = collect_smart_devices(
            [{"path": path}], runner, {"source": "dsm-version"}, {}
        )
        self.assertIsNone(error)
        self.assertEqual(records[0][1]["effective_type"], "ata")
        self.assertEqual(records[0][1]["resolution_source"], "qualified_probe")
        self.assertEqual(
            [command[command.index("-d") + 1] for command in runner.commands if "-j" in command],
            ["sat", "ata"],
        )

    def test_synology_path_only_allowlist_qualifies_generic_sas_scsi(self):
        path = "/dev/sas-disk"
        runner = SemanticSmartRunner(
            {path: fixture_json("smart-mg08.json")},
            usable_types={(path, "scsi")},
            scan_type="sat",
        )
        records, error = collect_smart_devices(
            [{"path": path}], runner, {"source": "dsm-version"}, {}
        )
        self.assertIsNone(error)
        self.assertEqual(records[0][1]["effective_type"], "scsi")
        self.assertEqual(records[0][1]["resolution_source"], "qualified_probe")

    def test_synology_transport_cache_skips_scan_on_later_cycle(self):
        path = "/dev/cached-disk"
        runner = SemanticSmartRunner(
            {path: fixture_json("smart-mg08.json")},
            usable_types={(path, "sat")},
            scan_type="scsi",
        )
        cache = {}
        collect_smart_devices([{"path": path}], runner, {"source": "dsm-version"}, cache)
        runner.commands = []
        records, error = collect_smart_devices(
            [{"path": path}], runner, {"source": "dsm-version"}, cache
        )
        self.assertIsNone(error)
        self.assertEqual(records[0][1]["resolution_source"], "cached_probe")
        self.assertFalse(any(command[:2] == ["smartctl", "--scan-open"] for command in runner.commands))

    def test_failed_smart_health_is_cached_without_reprobe(self):
        path = "/dev/failed-disk"
        runner = SemanticSmartRunner(
            {path: fixture_json("smart-mg08.json")},
            usable_types={(path, "sat")},
            failed_types={(path, "sat")},
        )
        cache = {}
        first, error = collect_smart_devices(
            [{"path": path}], runner, {"source": "dsm-version"}, cache
        )
        self.assertIsNone(error)
        self.assertEqual(first[0][1]["health"], "failed")
        runner.commands = []
        second, error = collect_smart_devices(
            [{"path": path}], runner, {"source": "dsm-version"}, cache
        )
        self.assertIsNone(error)
        self.assertEqual(second[0][1]["resolution_source"], "cached_probe")
        self.assertEqual(set(cache), {path})
        self.assertFalse(any("-d" in command and command[command.index("-d") + 1] == "ata" for command in runner.commands))

    def test_repeated_cached_availability_failure_invalidates_transport(self):
        path = "/dev/reprobe-disk"
        good = SemanticSmartRunner(
            {path: fixture_json("smart-mg08.json")}, usable_types={(path, "sat")}
        )
        cache = {}
        collect_smart_devices([{"path": path}], good, {"source": "dsm-version"}, cache)
        unavailable = SemanticSmartRunner({path: fixture_json("smart-mg08.json")})
        collect_smart_devices([{"path": path}], unavailable, {"source": "dsm-version"}, cache)
        self.assertEqual(cache[path]["failure_streak"], 1)
        collect_smart_devices([{"path": path}], unavailable, {"source": "dsm-version"}, cache)
        self.assertNotIn(path, cache)
        probe_types = [
            command[command.index("-d") + 1]
            for command in unavailable.commands
            if "-j" in command
        ]
        self.assertIn("sat", probe_types)
        self.assertIn("ata", probe_types)

    def test_smart_auto_scan_parses_device_and_type(self):
        runner = SmartRunner()
        self.assertEqual(smart_candidates("auto", runner)[0], ("/dev/example", "sat"))

    def test_smart_auto_scan_open_prefers_qualified_types_and_deduplicates_paths(self):
        runner = SmartRunner(
            scan_open_output=fixture_text("smart-scan-open.txt"),
            scan_output=fixture_text("smart-scan.txt"),
        )
        with patch(
            "builtins.open",
            return_value=io.StringIO("/dev/sdc /mnt ext4 rw 0 0\n/dev/sdd /data ext4 rw 0 0\n"),
        ), patch(
            "host_collector.glob.glob", return_value=["/dev/sdc"]
        ):
            candidates = smart_candidates("auto", runner)
        self.assertEqual(candidates, [("/dev/sdc", "sat"), ("/dev/sdd", "sat")])
        self.assertEqual(runner.commands, [["smartctl", "--scan-open"]])
        self.assertNotIn(("/dev/sdc", ""), candidates)
        self.assertNotIn(("/dev/sdd", ""), candidates)

    def test_smart_auto_scan_falls_back_when_scan_open_is_unavailable(self):
        runner = SmartRunner(
            scan_open_error=True,
            scan_output=fixture_text("smart-scan.txt"),
        )
        with patch("builtins.open", return_value=io.StringIO("")), patch(
            "host_collector.glob.glob", return_value=[]
        ):
            candidates = smart_candidates("auto", runner)
        self.assertEqual(candidates, [("/dev/sdc", "scsi"), ("/dev/sdd", "scsi")])
        self.assertEqual(
            runner.commands,
            [["smartctl", "--scan-open"], ["smartctl", "--scan"]],
        )

    def test_path_only_smart_allowlist_uses_scan_open_without_adding_devices(self):
        runner = SmartRunner(
            scan_open_output=(
                fixture_text("smart-scan-open.txt") + "/dev/sde -d sat\n"
            ),
            scan_output=fixture_text("smart-scan.txt"),
        )
        candidates = smart_candidates(
            [{"path": "/dev/sdc"}, {"path": "/dev/sdd"}], runner
        )
        self.assertEqual(candidates, [("/dev/sdc", "sat"), ("/dev/sdd", "sat")])
        self.assertNotIn(("/dev/sde", "sat"), candidates)

    def test_explicit_smart_type_remains_authoritative_without_scanning(self):
        runner = SmartRunner(scan_open_output="/dev/sda -d ata\n")
        self.assertEqual(
            smart_candidates([{"path": "/dev/sda", "type": "sat"}], runner),
            [("/dev/sda", "sat")],
        )
        self.assertEqual(runner.commands, [])

    def test_smart_text_fallback(self):
        runner = SmartRunner("not-json", fixture_text("smart-normal.txt"))
        smart, error = collect_smart("/dev/example", runner)
        self.assertIsNone(error)
        self.assertEqual(smart["source"], "smartctl-text")
        self.assertEqual(smart["health"], "passed")
        self.assertEqual(smart["written_bytes"], 6302680682 * 512)
        self.assertEqual(smart["read_bytes"], 3720709960 * 512)

    def test_unknown_sector_size_never_assumes_512(self):
        data = fixture_json("smart-normal.json")
        del data["logical_block_size"]
        runner = SmartRunner(json.dumps(data), "=== START OF READ SMART DATA SECTION ===\n")
        smart, error = collect_smart("/dev/example", runner)
        self.assertEqual(error["code"], "sector_size_unknown")
        self.assertIsNone(smart["written_bytes"])
        self.assertIsNone(smart["read_bytes"])

    def test_smartctl_unavailable_is_safe_degraded_data(self):
        smart, error = collect_smart("/dev/example", SmartRunner(unavailable=True))
        self.assertIsNone(smart)
        self.assertEqual(error["code"], "smartctl_unavailable")
        self.assertNotIn("/dev/example", error["message"])

    def test_smartctl_json_device_open_failure_is_not_reported_as_unknown(self):
        output = json.dumps(
            {
                "smartctl": {
                    "exit_status": 2,
                    "messages": [{"severity": "error", "string": "device open failed"}],
                }
            }
        )
        smart, error = collect_smart(
            "/dev/example", SmartRunner(output, json_returncode=2)
        )
        self.assertIsNone(smart)
        self.assertEqual(error["code"], "smartctl_unavailable")

    def test_smartctl_ata_command_warning_keeps_usable_json_snapshot(self):
        data = fixture_json("smart-normal.json")
        data["smartctl"] = {"exit_status": 4}
        smart, error = collect_smart(
            "/dev/example", SmartRunner(json.dumps(data), json_returncode=4)
        )
        self.assertIsNone(error)
        self.assertEqual(smart["source"], "smartctl-json")
        self.assertEqual(smart["health"], "passed")
        self.assertEqual(smart["completeness"], "complete")
        self.assertEqual(smart["health_source"], "native_status")
        self.assertEqual(smart["native_status"], "available")

    def test_smart_snapshot_without_health_is_invalid_not_healthy(self):
        data = fixture_json("smart-normal.json")
        data.pop("smart_status", None)
        runner = SmartRunner(json.dumps(data))
        smart, error = collect_smart("/dev/example", runner)
        self.assertIsNotNone(smart)
        self.assertEqual(smart["health"], "unknown")
        self.assertEqual(error["code"], "smart_value_invalid")
        self.assertEqual(smart["completeness"], "unavailable")
        self.assertEqual(smart["health_source"], "unknown")
        self.assertEqual(smart["native_status"], "unknown")

    def test_incomplete_bridge_attribute_fallback_is_partial_passed(self):
        data = fixture_json("smart-normal.json")
        data["ata_smart_attributes"] = {
            "table": [{"id": 5, "value": 100, "worst": 100, "thresh": 36}]
        }
        runner = SmartRunner(
            json.dumps(data),
            "SMART Status not supported: Incomplete response\n"
            "This result is based on an Attribute check.\n"
            "SMART overall-health self-assessment test result: PASSED\n",
        )
        smart, error = collect_smart("/dev/example", runner)
        self.assertIsNotNone(smart)
        self.assertEqual(smart["health"], "passed")
        self.assertEqual(smart["completeness"], "partial")
        self.assertEqual(smart["health_source"], "attribute_check")
        self.assertEqual(smart["native_status"], "unavailable")
        self.assertEqual(error["code"], "smart_return_status_unavailable")

    def test_attribute_fallback_keeps_an_invalid_temperature_as_the_primary_error(self):
        data = fixture_json("smart-normal.json")
        data["ata_smart_attributes"] = {
            "table": [{"id": 5, "value": 100, "worst": 100, "thresh": 36}]
        }
        set_smart_temperature(data, 999)
        runner = SmartRunner(
            json.dumps(data),
            "SMART Status not supported: Incomplete response\n"
            "This result is based on an Attribute check.\n"
            "SMART overall-health self-assessment test result: PASSED\n",
        )
        smart, error = collect_smart("/dev/example", runner)
        self.assertEqual(smart["health"], "passed")
        self.assertEqual(smart["health_source"], "attribute_check")
        self.assertEqual(smart["native_status"], "unavailable")
        self.assertIsNone(smart["current"])
        self.assertEqual(error["code"], "smart_value_invalid")
        self.assertTrue(_smart_probe_is_usable(smart, error))

    def test_attribute_fallback_failed_keeps_health_with_invalid_temperature(self):
        data = fixture_json("smart-normal.json")
        data["ata_smart_attributes"] = {
            "table": [{"id": 5, "value": 1, "worst": 1, "thresh": 36}]
        }
        set_smart_temperature(data, 999)
        runner = SmartRunner(
            json.dumps(data),
            "SMART Status not supported: Incomplete response\n"
            "This result is based on an Attribute check.\n"
            "SMART overall-health self-assessment test result: FAILED\n",
        )
        smart, error = collect_smart("/dev/example", runner)
        self.assertEqual(smart["health"], "failed")
        self.assertEqual(smart["health_source"], "attribute_check")
        self.assertEqual(smart["native_status"], "unavailable")
        self.assertIsNone(smart["current"])
        self.assertEqual(error["code"], "smart_value_invalid")
        self.assertTrue(_smart_probe_is_usable(smart, error))

    def test_attribute_fallback_keeps_unknown_sector_size_as_a_real_error(self):
        data = fixture_json("smart-normal.json")
        data["ata_smart_attributes"] = {
            "table": [{"id": 5, "value": 100, "worst": 100, "thresh": 36}]
        }
        del data["logical_block_size"]
        runner = SmartRunner(
            json.dumps(data),
            "SMART Status not supported: Incomplete response\n"
            "This result is based on an Attribute check.\n"
            "SMART overall-health self-assessment test result: PASSED\n",
        )
        smart, error = collect_smart("/dev/example", runner)
        self.assertEqual(smart["health"], "passed")
        self.assertEqual(smart["health_source"], "attribute_check")
        self.assertEqual(smart["native_status"], "unavailable")
        self.assertEqual(error["code"], "sector_size_unknown")
        self.assertTrue(_smart_probe_is_usable(smart, error))

    def test_smart_attribute_fallback_invalid_temperature_wire_fixture_is_current(self):
        data = fixture_json("smart-normal.json")
        data["ata_smart_attributes"] = {"table": [{"id": 5, "value": 100, "worst": 100, "thresh": 36}]}
        set_smart_temperature(data, 999)

        def runner(command, _timeout):
            if command[:1] == ["lsblk"]:
                return 0, json.dumps({"blockdevices": [{"name": "sdu", "kname": "sdu", "type": "disk", "size": 1000}]})
            if "-j" in command:
                return 0, json.dumps(data)
            return 0, (
                "SMART Status not supported: Incomplete response\n"
                "This result is based on an Attribute check.\n"
                "SMART overall-health self-assessment test result: PASSED\n"
            )

        hardware = collect_hardware(
            "Example CPU", smart_devices=[{"path": "/dev/sdu", "type": "sat"}], command_runner=runner,
            hwmon_root="/missing-hwmon", sys_block_root="/no-sys-block", cpu_stat_path="/missing-stat",
            meminfo_path="/missing-meminfo", system_identity={"distribution": None, "release_version": None, "pretty_name": None, "kernel_release": None, "architecture": None, "source": "unavailable"}, now=FIXED_NOW,
        )
        wire = {"cpu": 1, "extension_version": EXTENSION_VERSION, "hardware": hardware}
        expected = json.loads((ROOT / "testdata" / "smart-attribute-fallback-invalid-temperature.json").read_text(encoding="utf-8"))
        self.assertEqual(wire, expected)

    def test_attribute_fallback_keeps_storage_domain_healthy(self):
        data = fixture_json("smart-normal.json")
        data["ata_smart_attributes"] = {
            "table": [{"id": 5, "value": 100, "worst": 100, "thresh": 36}]
        }

        def runner(command, _timeout):
            if command[:1] == ["lsblk"]:
                return 0, json.dumps({"blockdevices": [
                    {"name": "sdu", "kname": "sdu", "type": "disk", "size": 1000},
                ]})
            if "-j" in command:
                return 0, json.dumps(data)
            return 0, (
                "SMART Status not supported: Incomplete response\n"
                "This result is based on an Attribute check.\n"
                "SMART overall-health self-assessment test result: PASSED\n"
            )

        payload = collect_hardware(
            "Example CPU",
            smart_devices=[{"path": "/dev/sdu", "type": "sat"}],
            command_runner=runner,
            hwmon_root="/missing-hwmon",
            sys_block_root="/no-sys-block",
            now=FIXED_NOW,
        )
        disk = payload["storage"]["physical_disks"][0]
        self.assertEqual(disk["collection_status"], "partial")
        self.assertEqual(disk["smart_status"], "passed")
        self.assertEqual(disk["error"]["code"], "smart_return_status_unavailable")
        self.assertIsNone(payload["storage"]["error"])
        self.assertEqual(payload["disk_smart_status"], "passed")

    def test_incomplete_bridge_attribute_fallback_can_be_failed(self):
        data = fixture_json("smart-normal.json")
        data["ata_smart_attributes"] = {
            "table": [{"id": 5, "value": 1, "worst": 1, "thresh": 36}]
        }
        runner = SmartRunner(
            json.dumps(data),
            "SMART Status not supported: Incomplete response\n"
            "This result is based on an Attribute check.\n"
            "SMART overall-health self-assessment test result: FAILED\n",
        )
        smart, error = collect_smart("/dev/example", runner)
        self.assertIsNotNone(smart)
        self.assertEqual(smart["health"], "failed")
        self.assertEqual(smart["completeness"], "partial")
        self.assertEqual(smart["health_source"], "attribute_check")
        self.assertEqual(smart["native_status"], "unavailable")
        self.assertEqual(error["code"], "smart_return_status_unavailable")

    def test_incomplete_bridge_without_attributes_is_unknown(self):
        data = fixture_json("smart-normal.json")
        data.pop("smart_status", None)
        runner = SmartRunner(
            json.dumps(data),
            "=== START OF READ SMART DATA SECTION ===\n"
            "SMART Status not supported: Incomplete response\n",
        )
        smart, error = collect_smart("/dev/example", runner)
        self.assertIsNotNone(smart)
        self.assertEqual(smart["health"], "unknown")
        self.assertEqual(smart["completeness"], "unavailable")
        self.assertEqual(smart["health_source"], "unknown")
        self.assertEqual(smart["native_status"], "unavailable")
        self.assertEqual(error["code"], "smart_value_invalid")

    def test_hardware_combines_hwmon_and_smart(self):
        with tempfile.TemporaryDirectory() as root:
            chip = Path(root) / "hwmon0"
            chip.mkdir()
            (chip / "name").write_text("coretemp\n", encoding="utf-8")
            (chip / "temp1_input").write_text("40000\n", encoding="utf-8")
            payload = collect_hardware(
                "Example CPU",
                [],
                root,
                "/dev/example",
                SmartRunner(json.dumps(fixture_json("smart-normal.json"))),
                FIXED_NOW,
            )
        self.assertEqual(payload["cpu_temperature"]["value"], 40.0)
        self.assertEqual(payload["disk_smart_status"], "passed")
        self.assertEqual(payload["updated_at"], "2026-07-15T00:00:00Z")
        self.assertFalse(payload["stale"])
        self.assertIsNone(payload["error"])

    def test_multiple_smart_devices_are_independent_and_do_not_pick_legacy_first(self):
        first = fixture_json("smart-normal.json")
        second = fixture_json("smart-normal.json")
        set_smart_temperature(second, 44)
        runner = MultiSmartRunner({
            "/dev/sda": json.dumps(first),
            "/dev/sdb": json.dumps(second),
        })
        records, error = collect_smart_devices(
            [{"path": "/dev/sda", "type": "sat"}, {"path": "/dev/sdb"}], runner
        )
        self.assertEqual(len(records), 2)
        self.assertIsNone(error)
        self.assertEqual([record[1]["device"] for record in records], ["/dev/sda", "/dev/sdb"])
        self.assertIn(["smartctl", "-x", "-j", "-d", "sat", "/dev/sda"], runner.commands)

        payload = collect_hardware(
            "Example CPU", smart_devices=[{"path": "/dev/sda"}, {"path": "/dev/sdb"}],
            command_runner=runner, sys_block_root="/no-sys-block", now=FIXED_NOW,
        )
        self.assertEqual(payload["disk_smart_status"], "passed")
        self.assertIsNone(payload["disk_device"])
        self.assertIsNone(payload["disk_temperature"])
        self.assertEqual(payload["storage"]["summary"]["physical_disk_count"], 2)
        self.assertEqual(payload["storage"]["summary"]["smart_passed"], 2)

    def test_explicit_smart_allowlist_keeps_usb_and_boot_but_excludes_zram(self):
        smart = fixture_json("smart-normal.json")

        def runner(command, timeout):
            if command[:1] == ["lsblk"]:
                return 0, json.dumps({"blockdevices": [
                    {"name": "sda", "kname": "sda", "type": "disk", "size": 1000},
                    {"name": "sdb", "kname": "sdb", "type": "disk", "size": 2000},
                    {"name": "zram0", "kname": "zram0", "type": "disk", "size": 3000},
                    {"name": "sdu", "kname": "sdu", "type": "disk", "size": 4000, "tran": "usb"},
                    {"name": "synoboot", "kname": "synoboot", "type": "disk", "size": 5000},
                ]})
            if "-j" in command:
                return 0, json.dumps(smart)
            return 0, "SMART overall-health self-assessment test result: PASSED\n"

        payload = collect_hardware(
            "Example CPU",
            smart_devices=[{"path": "/dev/sda"}],
            command_runner=runner,
            sys_block_root="/no-sys-block",
            now=FIXED_NOW,
        )
        self.assertEqual(
            [disk["id"] for disk in payload["storage"]["physical_disks"]],
            ["sda", "sdu", "synoboot"],
        )

    def test_explicit_empty_smart_allowlist_keeps_topology_without_an_error(self):
        runner = MultiSmartRunner({})
        records, error = collect_smart_devices([], runner)
        self.assertEqual(records, [])
        self.assertIsNone(error)

        payload = collect_hardware(
            "Example CPU", smart_devices=[], command_runner=runner,
            sys_block_root="/no-sys-block", now=FIXED_NOW,
        )
        self.assertIsNone(payload["storage"]["error"])
        self.assertEqual(payload["storage"]["summary"]["physical_disk_count"], 2)
        self.assertTrue(all(
            disk["collection_status"] == "unsupported"
            for disk in payload["storage"]["physical_disks"]
        ))

    def test_explicit_primary_smart_device_restores_legacy_projection(self):
        first = fixture_json("smart-normal.json")
        second = fixture_json("smart-normal.json")
        set_smart_temperature(second, 44)
        runner = MultiSmartRunner({
            "/dev/sda": json.dumps(first),
            "/dev/sdb": json.dumps(second),
        })
        payload = collect_hardware(
            "Example CPU", smart_devices=[{"path": "/dev/sda"}, {"path": "/dev/sdb"}],
            primary_smart_device="/dev/sdb", command_runner=runner,
            sys_block_root="/no-sys-block", now=FIXED_NOW,
        )
        self.assertEqual(payload["disk_device"], "/dev/sdb")
        self.assertEqual(payload["disk_temperature"]["current"], 44.0)

    def test_block_graph_resolves_synthetic_lvm_without_name_heuristics(self):
        graph = build_block_device_graph(
            {
                "blockdevices": [
                    {
                        "name": "sda", "kname": "sda", "type": "disk", "size": 1000,
                        "children": [{
                            "name": "sda3", "kname": "sda3", "pkname": "sda", "type": "part",
                            "children": [{
                                "name": "dm-0", "kname": "dm-0", "pkname": "sda3", "type": "lvm",
                            }],
                        }],
                    }
                ]
            },
            sys_block_root="/no-sys-block",
        )
        self.assertEqual(resolve_backing_physical_disks("/dev/dm-0", graph), ["sda"])

    def test_explicit_filesystem_probe_reports_usage_and_lvm_backing_disk(self):
        graph = build_block_device_graph(
            {
                "blockdevices": [
                    {
                        "name": "sda", "kname": "sda", "type": "disk", "size": 1000,
                        "children": [{
                            "name": "sda3", "kname": "sda3", "pkname": "sda", "type": "part",
                            "children": [{
                                "name": "dm-0", "kname": "dm-0", "pkname": "sda3", "type": "lvm",
                            }],
                        }],
                    }
                ]
            },
            sys_block_root="/no-sys-block",
        )

        def runner(command, timeout):
            self.assertEqual(command[:3], ["findmnt", "--json", "--target"])
            return 0, json.dumps({
                "filesystems": [{"source": "/dev/dm-0", "fstype": "ext4"}]
            })

        class SyntheticStatvfs(object):
            f_frsize = 1024
            f_bsize = 1024
            f_blocks = 1000
            f_bavail = 250
            f_bfree = 250

        filesystems, error = collect_filesystems(
            [{"mountpoint": "/", "probe_path": "/host-storage/root"}],
            graph,
            command_runner=runner,
            statvfs_func=lambda path: SyntheticStatvfs(),
        )
        self.assertIsNone(error)
        self.assertEqual(filesystems[0]["backing_disk_ids"], ["sda"])
        self.assertEqual(filesystems[0]["stack_type"], "lvm")
        self.assertEqual(filesystems[0]["used_bytes"], 750 * 1024)
        self.assertEqual(filesystems[0]["usage_percent"], 75.0)

    def test_filesystem_probe_normalizes_bind_mount_source_to_its_block_device(self):
        graph = build_block_device_graph(
            {
                "blockdevices": [
                    {
                        "name": "sda", "kname": "sda", "type": "disk", "size": 1000,
                        "children": [{"name": "sda1", "kname": "sda1", "pkname": "sda", "type": "part"}],
                    }
                ]
            },
            sys_block_root="/no-sys-block",
        )

        def runner(command, timeout):
            self.assertEqual(command[:3], ["findmnt", "--json", "--target"])
            return 0, json.dumps({
                "filesystems": [{"source": "/dev/sda1[/srv/data]", "fstype": "ext4"}]
            })

        class SyntheticStatvfs(object):
            f_frsize = 1024
            f_bsize = 1024
            f_blocks = 1000
            f_bavail = 250
            f_bfree = 250

        filesystems, error = collect_filesystems(
            [{"mountpoint": "/data", "probe_path": "/host-storage/data"}],
            graph,
            command_runner=runner,
            statvfs_func=lambda path: SyntheticStatvfs(),
        )
        self.assertIsNone(error)
        self.assertEqual(filesystems[0]["source"], "/dev/sda1")
        self.assertEqual(filesystems[0]["backing_disk_ids"], ["sda"])
        self.assertEqual(filesystems[0]["stack_type"], "plain")

    def test_filesystem_usage_counts_reserved_blocks_as_used(self):
        graph = build_block_device_graph(
            {"blockdevices": [{"name": "sda", "kname": "sda", "type": "disk", "size": 1000}]},
            sys_block_root="/no-sys-block",
        )

        class SyntheticStatvfs(object):
            f_frsize = 1024
            f_bsize = 1024
            f_blocks = 1000
            f_bavail = 250
            f_bfree = 300

        filesystems, error = collect_filesystems(
            [{"mountpoint": "/data", "probe_path": "/host-storage/data"}], graph,
            command_runner=lambda command, timeout: (0, json.dumps({"filesystems": [{"source": "/dev/sda", "fstype": "ext4"}]})),
            statvfs_func=lambda path: SyntheticStatvfs(),
        )
        self.assertIsNone(error)
        self.assertEqual(filesystems[0]["available_bytes"], 250 * 1024)
        self.assertEqual(filesystems[0]["used_bytes"], 700 * 1024)
        self.assertEqual(filesystems[0]["usage_percent"], 70.0)

    def test_filesystem_probe_retains_safe_nested_device_mapper_source(self):
        graph = build_block_device_graph(
            {
                "blockdevices": [
                    {
                        "name": "sda", "kname": "sda", "type": "disk", "size": 1000,
                        "children": [{
                            "name": "vg-root", "kname": "dm-0",
                            "path": "/dev/mapper/vg-root", "pkname": "sda", "type": "lvm",
                        }],
                    }
                ]
            },
            sys_block_root="/no-sys-block",
        )

        def runner(command, timeout):
            self.assertEqual(command[:3], ["findmnt", "--json", "--target"])
            return 0, json.dumps({
                "filesystems": [{"source": "/dev/mapper/vg-root", "fstype": "ext4"}]
            })

        class SyntheticStatvfs(object):
            f_frsize = 1024
            f_bsize = 1024
            f_blocks = 1000
            f_bavail = 250
            f_bfree = 250

        filesystems, error = collect_filesystems(
            [{"mountpoint": "/mnt/My Drive/数据", "probe_path": "/host-storage/data"}],
            graph,
            command_runner=runner,
            statvfs_func=lambda path: SyntheticStatvfs(),
        )
        self.assertIsNone(error)
        self.assertEqual(filesystems[0]["source"], "/dev/mapper/vg-root")
        self.assertEqual(filesystems[0]["backing_disk_ids"], ["sda"])
        self.assertEqual(filesystems[0]["stack_type"], "lvm")

    def test_filesystem_probe_caps_backing_disks_and_classifies_btrfs(self):
        graph = {
            "aliases": {"/dev/md0": "md0", "/dev/sda1": "sda1"},
            "nodes": {
                "md0": {"type": "raid1", "slaves": ["disk%02d" % index for index in range(17)]},
                "sda1": {"type": "part", "parent": "sda"},
                "sda": {"type": "disk"},
                **{"disk%02d" % index: {"type": "disk"} for index in range(17)},
            },
        }

        def runner(command, timeout):
            source = "/dev/md0" if command[-1].endswith("raid") else "/dev/sda1"
            fs_type = "ext4" if source == "/dev/md0" else "btrfs"
            return 0, json.dumps({"filesystems": [{"source": source, "fstype": fs_type}]})

        class SyntheticStatvfs(object):
            f_frsize = 1024
            f_bsize = 1024
            f_blocks = 1000
            f_bavail = 250
            f_bfree = 250

        filesystems, error = collect_filesystems(
            [
                {"mountpoint": "/raid", "probe_path": "/host-storage/raid"},
                {"mountpoint": "/btrfs", "probe_path": "/host-storage/btrfs"},
            ],
            graph,
            command_runner=runner,
            statvfs_func=lambda path: SyntheticStatvfs(),
        )
        self.assertIsNone(error)
        self.assertEqual(len(filesystems[0]["backing_disk_ids"]), 16)
        self.assertEqual(filesystems[0]["stack_type"], "mdraid")
        self.assertEqual(filesystems[1]["stack_type"], "btrfs")
        self.assertEqual(filesystems[1]["backing_disk_ids"], [])

    def test_filesystem_probe_preserves_configured_mountpoint_spacing(self):
        graph = build_block_device_graph(
            {"blockdevices": [{"name": "sda", "kname": "sda", "type": "disk"}]},
            sys_block_root="/no-sys-block",
        )

        class SyntheticStatvfs(object):
            f_frsize = 1024
            f_bsize = 1024
            f_blocks = 1000
            f_bavail = 250
            f_bfree = 250

        filesystems, error = collect_filesystems(
            [{"mountpoint": "/mnt/My  Drive", "probe_path": "/host-storage/data"}],
            graph,
            command_runner=lambda command, timeout: (0, json.dumps({"filesystems": [{
                "source": "/dev/sda", "fstype": "ext4"
            }]})),
            statvfs_func=lambda path: SyntheticStatvfs(),
        )
        self.assertIsNone(error)
        self.assertEqual(filesystems[0]["mountpoint"], "/mnt/My  Drive")

    def test_hardware_keeps_probed_backing_disk_inside_bounded_inventory(self):
        disks = [
            {"name": "disk%02d" % index, "kname": "disk%02d" % index, "type": "disk"}
            for index in range(65)
        ]

        def runner(command, timeout):
            if command[:1] == ["lsblk"]:
                return 0, json.dumps({"blockdevices": disks})
            if command[:3] == ["findmnt", "--json", "--target"]:
                return 0, json.dumps({"filesystems": [{
                    "source": "/dev/disk64", "fstype": "ext4"
                }]})
            raise AssertionError("unexpected command: %r" % (command,))

        class SyntheticStatvfs(object):
            f_frsize = 1024
            f_bsize = 1024
            f_blocks = 1000
            f_bavail = 250
            f_bfree = 250

        payload = collect_hardware(
            "Example CPU", smart_devices=[], command_runner=runner,
            filesystem_probes=[{"mountpoint": "/data", "probe_path": "/host-storage/data"}],
            sys_block_root="/no-sys-block", statvfs_func=lambda path: SyntheticStatvfs(),
            now=FIXED_NOW,
        )
        reported = {disk["id"] for disk in payload["storage"]["physical_disks"]}
        self.assertEqual(len(reported), 64)
        self.assertIn("disk64", reported)
        self.assertEqual(
            payload["storage"]["filesystems"][0]["backing_disk_ids"], ["disk64"]
        )

    def test_nvme_controller_smart_target_reuses_its_namespace_topology_disk(self):
        smart = fixture_json("smart-normal.json")

        def runner(command, timeout):
            if command[:1] == ["lsblk"]:
                return 0, json.dumps({
                    "blockdevices": [{
                        "name": "nvme0n1", "kname": "nvme0n1", "type": "disk", "size": 1000,
                    }]
                })
            if "-j" in command:
                return 0, json.dumps(smart)
            return 0, "SMART overall-health self-assessment test result: PASSED\n"

        payload = collect_hardware(
            "Example CPU", smart_devices=[{"path": "/dev/nvme0", "type": "nvme"}],
            command_runner=runner, sys_block_root="/no-sys-block", now=FIXED_NOW,
        )
        disks = payload["storage"]["physical_disks"]
        self.assertEqual([disk["id"] for disk in disks], ["nvme0n1"])
        self.assertEqual(disks[0]["device"], "/dev/nvme0n1")
        self.assertEqual(payload["storage"]["summary"]["physical_disk_count"], 1)
        self.assertEqual(payload["storage"]["summary"]["smart_passed"], 1)

    def test_client_build_only_projects_explicit_build_environment(self):
        self.assertIsNone(collect_client_build({}))
        self.assertEqual(
            collect_client_build({
                "HERMESSTATUS_CLIENT_VERSION": "2.5",
                "HERMESSTATUS_CLIENT_REVISION": "abcdef0123abcdef0123abcdef0123abcdef0123",
                "HERMESSTATUS_CLIENT_BUILD_TIME": "2026-08-11T00:00:00Z",
                "HERMESSTATUS_CLIENT_PROTOCOL": "device_v2",
            }),
            {
                "version": "2.5",
                "revision": "abcdef0123abcdef0123abcdef0123abcdef0123",
                "build_time": "2026-08-11T00:00:00Z",
                "protocol": "device_v2",
            },
        )
        self.assertIsNone(
            collect_client_build({
                "HERMESSTATUS_CLIENT_VERSION": "2.5",
                "HERMESSTATUS_CLIENT_REVISION": "unknown",
                "HERMESSTATUS_CLIENT_PROTOCOL": "device_v2",
            })
        )
        self.assertEqual(
            collect_client_build({
                "HARDWARESTATUS_CLIENT_VERSION": "2.8",
                "HARDWARESTATUS_CLIENT_REVISION": "a" * 40,
                "HARDWARESTATUS_CLIENT_BUILD_TIME": "2026-08-11T00:00:00Z",
                "HARDWARESTATUS_CLIENT_PROTOCOL": "device_v2",
            }),
            {
                "version": "2.8",
                "revision": "a" * 40,
                "build_time": "2026-08-11T00:00:00Z",
                "protocol": "device_v2",
            },
        )
        self.assertIsNone(
            collect_client_build({
                "HARDWARESTATUS_CLIENT_VERSION": "2.8",
                "HERMESSTATUS_CLIENT_VERSION": "2.7",
                "HARDWARESTATUS_CLIENT_REVISION": "a" * 40,
                "HARDWARESTATUS_CLIENT_PROTOCOL": "device_v2",
            })
        )

    def test_client_build_metadata_aliases_are_runtime_compatible_and_unambiguous(self):
        revision = "b" * 40
        canonical = {
            "HARDWARESTATUS_CLIENT_VERSION": "2.8",
            "HARDWARESTATUS_CLIENT_REVISION": revision,
            "HARDWARESTATUS_CLIENT_BUILD_TIME": "2026-11-24T00:00:00Z",
            "HARDWARESTATUS_CLIENT_PROTOCOL": "device_v2",
        }
        legacy = {
            key.replace("HARDWARESTATUS_", "HERMESSTATUS_", 1): value
            for key, value in canonical.items()
        }
        expected = {
            "version": "2.8",
            "revision": revision,
            "build_time": "2026-11-24T00:00:00Z",
            "protocol": "device_v2",
        }

        self.assertEqual(collect_client_build(canonical), expected)
        self.assertEqual(collect_client_build(legacy), expected)
        self.assertEqual(collect_client_build({**canonical, **legacy}), expected)

        conflicting = {**canonical, **legacy}
        conflicting["HERMESSTATUS_CLIENT_REVISION"] = "c" * 40
        self.assertIsNone(collect_client_build(conflicting))

    def test_new_status_defaults_reuse_legacy_mount_if_only_old_path_exists(self):
        legacy = "/var/lib/serverstatus-client"
        with patch("host_collector.os.path.isdir", side_effect=lambda path: path == legacy):
            self.assertEqual(
                _status_dir_from_environment({"CLIENT_STATUS_DIR": "/var/lib/hardwarestatus-client"}),
                legacy,
            )
            self.assertEqual(
                _hermes_status_file_from_environment({
                    "HERMES_STATUS_FILE": "/var/lib/hardwarestatus-client/hermes/hermes.json"
                }),
                legacy + "/hermes/hermes.json",
            )
        with patch("host_collector.os.path.isdir", return_value=True):
            self.assertEqual(
                _status_dir_from_environment({"CLIENT_STATUS_DIR": "/var/lib/hardwarestatus-client"}),
                "/var/lib/hardwarestatus-client",
            )

    def test_extension_payload_exposes_client_build_at_the_root(self):
        build = {"version": "2.5", "revision": "abcdef012345", "protocol": "device_v2", "build_time": None}
        collector = HostExtensionCollector(
            host_os_release_file=str(FIXTURES / "os-release"),
            client_build=build,
            status_dir="",
            command_runner=lambda command, timeout: (0, ""),
            docker_request=lambda path: [],
        )
        payload = collector.extension_payload()
        self.assertEqual(payload["client_build"], build)
        self.assertNotIn("client_build", payload["hardware"])

    def test_extension_payload_omits_unavailable_client_build(self):
        collector = HostExtensionCollector(
            host_os_release_file=str(FIXTURES / "os-release"),
            client_build=None,
            status_dir="",
            command_runner=lambda command, timeout: (0, ""),
            docker_request=lambda path: [],
        )
        self.assertNotIn("client_build", collector.extension_payload())

    def test_docker_normal_list_uses_release_c_allowlist(self):
        rows = fixture_json("docker-containers.json")
        payload = collect_docker(request_func=lambda path: rows, now=FIXED_NOW)
        self.assertEqual((payload["running"], payload["total"]), (1, 2))
        self.assertEqual(
            set(payload["containers"][0]),
            {"names", "image", "status", "ports"},
        )
        self.assertEqual(payload["updated_at"], "2026-07-15T00:00:00Z")

    def test_docker_empty_list(self):
        payload = collect_docker(request_func=lambda path: [], now=FIXED_NOW)
        self.assertEqual(payload["containers"], [])
        self.assertEqual(payload["total"], 0)
        self.assertFalse(payload["truncated"])

    def test_docker_unix_socket_uses_only_container_list_get(self):
        requests = []
        with tempfile.TemporaryDirectory() as root:
            socket_path = os.path.join(root, "docker.sock")
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            server.bind(socket_path)
            server.listen(1)

            def serve():
                connection, _ = server.accept()
                try:
                    requests.append(connection.recv(4096).decode("ascii"))
                    connection.sendall(
                        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                        b"Content-Length: 2\r\nConnection: close\r\n\r\n[]"
                    )
                finally:
                    connection.close()
                    server.close()

            thread = threading.Thread(target=serve)
            thread.start()
            response = _docker_request(socket_path, "/containers/json?all=1")
            thread.join(1)

        self.assertEqual(response, [])
        self.assertEqual(len(requests), 1)
        self.assertTrue(requests[0].startswith("GET /containers/json?all=1 HTTP/1.1\r\n"))
        self.assertNotIn("POST ", requests[0])

    def test_docker_socket_failure_is_degraded(self):
        def fail(_path):
            raise OSError("private socket path should not be returned")

        payload = collect_docker(request_func=fail)
        self.assertEqual(payload["containers"], [])
        self.assertTrue(payload["stale"])
        self.assertEqual(payload["error"]["code"], "docker_unavailable")
        self.assertNotIn("private socket", json.dumps(payload))

    def test_docker_limit_preserves_real_total(self):
        rows = fixture_json("docker-containers.json")
        payload = collect_docker(request_func=lambda path: rows, container_limit=1, now=FIXED_NOW)
        self.assertEqual(payload["total"], 2)
        self.assertEqual(len(payload["containers"]), 1)
        self.assertTrue(payload["truncated"])
        self.assertEqual(payload["limit"], 1)

    def test_atomic_snapshot_replaces_complete_json(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "hardware.json")
            atomic_write_json(path, {"state": "first"})
            atomic_write_json(path, {"state": "second"})
            self.assertEqual(json.loads(Path(path).read_text(encoding="utf-8")), {"state": "second"})
            self.assertEqual([item.name for item in Path(root).iterdir()], ["hardware.json"])

    def test_hermes_snapshot_reader_accepts_only_profile_projection(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "hermes.json"
            path.write_text(json.dumps({
                "extension_version": EXTENSION_VERSION,
                "received_at": "2026-07-15T00:00:01Z",
                "profiles": [{"profile": "alpha", "api_status": "ok"}],
                "updated_at": "2026-07-15T00:00:00Z",
                "stale": False,
                "error": None,
                "unexpected": "not-forwarded",
            }), encoding="utf-8")
            payload = read_hermes_snapshot(str(path))
        self.assertEqual(payload["profiles"], [{"profile": "alpha", "api_status": "ok"}])
        self.assertEqual(payload["updated_at"], "2026-07-15T00:00:00Z")
        self.assertNotIn("extension_version", payload)
        self.assertNotIn("received_at", payload)
        self.assertNotIn("unexpected", payload)

    def test_hermes_snapshot_reader_allows_missing_agent_but_degrades_corrupt_data(self):
        missing = read_hermes_snapshot("/does/not/exist", exporter_enabled=False)
        self.assertEqual(missing["profiles"], [])
        self.assertFalse(missing["stale"])
        self.assertEqual(missing["error"]["code"], "not_installed")
        unavailable = read_hermes_snapshot("/does/not/exist", exporter_enabled=True)
        self.assertEqual(unavailable["error"]["code"], "snapshot_unavailable")
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "hermes.json"
            path.write_text("{invalid", encoding="utf-8")
            corrupt = read_hermes_snapshot(str(path))
        self.assertEqual(corrupt["profiles"], [])
        self.assertEqual(corrupt["error"]["code"], "snapshot_unavailable")

    def test_collector_forwards_hermes_snapshot_without_source_access(self):
        with tempfile.TemporaryDirectory() as root:
            snapshot = Path(root) / "hermes.json"
            snapshot.write_text(json.dumps({
                "profiles": [{"profile": "alpha", "api_status": "ok"}],
                "updated_at": "2026-07-15T00:00:00Z",
                "stale": False,
                "error": None,
            }), encoding="utf-8")
            collector = HostExtensionCollector(
                host_os_release_file=str(FIXTURES / "os-release"),
                hermes_status_file=str(snapshot),
                status_dir="",
                command_runner=lambda command, timeout: (0, ""),
                docker_request=lambda path: [],
            )
            payload = collector.collect_hermes_once()
        self.assertEqual(payload["profiles"][0]["profile"], "alpha")
        self.assertEqual(collector.extension_payload()["hermes"], payload)

    def test_structured_payload_matches_schema_and_contains_no_legacy_or_secret(self):
        with tempfile.TemporaryDirectory() as root:
            chip = Path(root) / "hwmon0"
            chip.mkdir()
            (chip / "name").write_text("coretemp\n", encoding="utf-8")
            (chip / "temp1_input").write_text("40000\n", encoding="utf-8")
            hardware = collect_hardware(
                "Example CPU",
                [],
                root,
                "/dev/example",
                SmartRunner(json.dumps(fixture_json("smart-normal.json"))),
                FIXED_NOW,
            )
        docker_stats = collect_docker(
            request_func=lambda path: fixture_json("docker-containers.json"),
            now=FIXED_NOW,
        )
        payload = {
            "extension_version": EXTENSION_VERSION,
            "hardware": hardware,
            "docker": docker_stats,
            "hermes": not_reported_hermes(),
            "lucky": not_configured_lucky(),
            "easytier": not_configured_easytier(),
        }
        self.assertFalse(any(key.endswith("_json") for key in payload))
        serialized = json.dumps(payload)
        self.assertNotIn('"command"', serialized)

        spec = importlib.util.spec_from_file_location(
            "contract_validator", ROOT / "scripts" / "validate_migration_contracts.py"
        )
        validator = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(validator)
        schema_path = ROOT / "docs" / "migration" / "schema" / "agent-update-extension.schema.json"
        schema = validator.load_json(schema_path)
        validator.validate(payload, schema, schema_path)
        validator.validate_semantics(payload, CLIENT_DIR / "generated-payload.json")
        validator.scan_secrets(payload)

    def test_extension_failure_does_not_remove_native_update(self):
        class BrokenCollector(object):
            def extension_payload(self):
                raise RuntimeError("collector failed")

        update = {"cpu": 12.5, "memory_total": 1024}
        add_extension_payload(update, BrokenCollector())
        self.assertEqual(update["cpu"], 12.5)
        self.assertEqual(update["memory_total"], 1024)
        self.assertEqual(update["extension_version"], EXTENSION_VERSION)
        self.assertEqual(update["hardware"], not_reported_hardware())
        self.assertEqual(update["docker"], not_reported_docker())
        self.assertEqual(update["lucky"], not_configured_lucky())
        self.assertNotIn("client_build", update)

    def test_disabled_docker_and_hermes_are_explicit_without_collecting(self):
        def forbidden(*args):
            self.fail("disabled Docker collector accessed the daemon")

        collector = HostExtensionCollector(
            host_os_release_file=str(FIXTURES / "os-release"),
            smart_device="/dev/example",
            status_dir="",
            command_runner=lambda command, timeout: (0, ""),
            docker_request=forbidden,
            docker_enabled=False,
            hermes_enabled=False,
        )
        for payload in (collector.extension_payload(), {
            "docker": collector.collect_docker_once(),
            "hermes": collector.collect_hermes_once(),
        }):
            for name in ("docker", "hermes"):
                self.assertEqual(payload[name]["error"]["code"], "not_configured")
                self.assertIsNone(payload[name]["updated_at"])

    def test_collector_starts_with_stable_empty_hermes(self):
        collector = HostExtensionCollector(
            host_os_release_file=str(FIXTURES / "os-release"),
            smart_device="/dev/example",
            status_dir="",
            command_runner=lambda command, timeout: (
                (0, json.dumps({"lscpu": [{"field": "Model name:", "data": "Example CPU"}]}))
                if command == ["lscpu", "--json"]
                else (0, "")
            ),
            docker_request=lambda path: [],
        )
        payload = collector.extension_payload()
        self.assertEqual(payload["hermes"], not_reported_hermes())
        self.assertEqual(payload["hardware"], not_reported_hardware())
        self.assertEqual(payload["docker"], not_reported_docker())
        self.assertEqual(payload["lucky"], not_configured_lucky())

    def test_start_runs_collectors_immediately_and_payload_reads_are_cached(self):
        smart_json = json.dumps(fixture_json("smart-normal.json"))
        smart_text = fixture_text("smart-normal.txt")
        docker_calls = []

        def runner(command, timeout):
            if command == ["lscpu", "--json"]:
                return 0, json.dumps(
                    {"lscpu": [{"field": "Model name:", "data": "Example CPU"}]}
                )
            if "-j" in command:
                return 0, smart_json
            return 0, smart_text

        def docker_request(path):
            docker_calls.append(path)
            return []

        with tempfile.TemporaryDirectory() as root:
            chip = Path(root) / "hwmon0"
            chip.mkdir()
            (chip / "name").write_text("coretemp\n", encoding="utf-8")
            (chip / "temp1_input").write_text("40000\n", encoding="utf-8")
            collector = HostExtensionCollector(
                host_os_release_file=str(FIXTURES / "os-release"),
                hwmon_root=root,
                smart_device="/dev/example",
                hardware_interval=600,
                docker_interval=60,
                status_dir="",
                command_runner=runner,
                docker_request=docker_request,
            )
            collector.start()
            deadline = time.time() + 1
            payload = collector.extension_payload()
            while time.time() < deadline and (
                payload["hardware"]["updated_at"] is None
                or payload["docker"]["updated_at"] is None
            ):
                time.sleep(0.01)
                payload = collector.extension_payload()
            for _ in range(10):
                collector.extension_payload()
            collector.stop()

        self.assertIsNotNone(payload["hardware"]["updated_at"])
        self.assertIsNotNone(payload["docker"]["updated_at"])
        self.assertEqual(docker_calls, ["/containers/json?all=1"])

    def test_start_collects_every_extension_before_background_intervals(self):
        collector = HostExtensionCollector(status_dir="")
        calls = []
        for name in (
            "collect_hardware_once", "collect_docker_once", "collect_hermes_once",
            "collect_lucky_once", "collect_easytier_once",
        ):
            setattr(collector, name, lambda name=name: calls.append(name))
        collector.start()
        collector.stop()
        self.assertEqual(calls, [
            "collect_hardware_once", "collect_docker_once", "collect_hermes_once",
            "collect_lucky_once", "collect_easytier_once",
        ])


if __name__ == "__main__":
    unittest.main()
