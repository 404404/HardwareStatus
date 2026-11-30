import os
import stat
import tempfile
import unittest
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from unifi_ssh_transport import ASKPASS_PATH, TransportError, _askpass, _run_fixed, _validate_file
from unifi_raw_collector import parse_core, parse_diagnostics, parse_udw_filesystem
from unifi_source_registry import REMOTE_CORE_SCRIPT, REMOTE_DIAGNOSTICS_SCRIPT, REMOTE_UDW_FILESYSTEM_SCRIPT


class UniFiSSHTransportTests(unittest.TestCase):
    def _config(self, known_hosts):
        return SimpleNamespace(
            known_hosts_file=str(known_hosts),
            credential_file=str(known_hosts),
            connect_timeout_seconds=3,
            port=22,
            username="root",
            host="192.168.68.1",
        )

    def test_missing_known_hosts_is_configuration_error(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "missing")
            with self.assertRaises(TransportError) as captured:
                _run_fixed("printf fixed", self._config(path))
            self.assertEqual(str(captured.exception), "host_key_configuration")

    def test_optional_cpu_sensor_does_not_abort_fixed_core_collection(self):
        self.assertIn("cpu_temp=unknown", REMOTE_CORE_SCRIPT)
        self.assertIn("/sbin/ubnt-systool cputemp 2>/dev/null | head -n 1", REMOTE_CORE_SCRIPT)
        text = "\n".join([
            "__HS_CPU_TEMP__", "unknown", "__HS_PROC_STAT__", "cpu 1 0 1 8",
            "__HS_MEMINFO__", "MemTotal 1000 kB", "MemAvailable 500 kB", "MemFree 400 kB",
            "Buffers 50 kB", "Cached 50 kB", "SwapTotal 0 kB", "SwapFree 0 kB",
            "__HS_UPTIME__", "12.0 10.0", "__HS_LOADAVG__", "0.1 0.2 0.3 1/10 9",
            "__HS_END__",
        ])
        self.assertTrue(parse_core(text)["transport"]["ok"])

    def test_core_collection_parses_only_bounded_valid_ssh_identity_evidence(self):
        text = "\n".join([
            "__HS_CPU_TEMP__", "48.2", "__HS_PROC_STAT__", "cpu 1 0 1 8",
            "__HS_MEMINFO__", "MemTotal 1000 kB", "MemAvailable 500 kB",
            "MemFree 400 kB", "Buffers 50 kB", "Cached 50 kB",
            "SwapTotal 0 kB", "SwapFree 0 kB", "__HS_UPTIME__", "12.0 10.0",
            "__HS_LOADAVG__", "0.1 0.2 0.3 1/10 9",
            "__HS_LOCAL_ADDRESSES__", "192.0.2.1", "not-an-ip", "192.0.2.1",
            "__HS_INTERFACE_MACS__", "02:11:22:33:44:55", "secret=not-an-address",
            "__HS_END__",
        ])
        raw = parse_core(text)
        self.assertEqual(raw["ssh_identity"], {
            "local_addresses": ["192.0.2.1"],
            "interface_macs": ["02:11:22:33:44:55"],
        })
        legacy_text = "\n".join([
            "__HS_CPU_TEMP__", "unknown", "__HS_PROC_STAT__", "cpu 1 0 1 8",
            "__HS_MEMINFO__", "MemTotal 1000 kB", "MemAvailable 500 kB",
            "MemFree 400 kB", "Buffers 50 kB", "Cached 50 kB",
            "SwapTotal 0 kB", "SwapFree 0 kB", "__HS_UPTIME__", "12.0 10.0",
            "__HS_LOADAVG__", "0.1 0.2 0.3 1/10 9", "__HS_END__",
        ])
        self.assertNotIn("ssh_identity", parse_core(legacy_text))

    def test_root_accepts_strictly_private_host_file_owned_by_host_user(self):
        with tempfile.NamedTemporaryFile() as handle:
            os.chmod(handle.name, stat.S_IRUSR | stat.S_IWUSR)
            with patch("unifi_ssh_transport.os.geteuid", return_value=0):
                _validate_file(handle.name, "known_hosts_file", allow_root_readable=True)

    def test_host_key_mismatch_is_not_authentication_failure(self):
        with tempfile.NamedTemporaryFile() as handle:
            os.chmod(handle.name, stat.S_IRUSR | stat.S_IWUSR)
            result = SimpleNamespace(returncode=255, stderr="Host key verification failed.", stdout="")
            with patch("unifi_ssh_transport._run_bounded", return_value=result), patch(
                "unifi_ssh_transport._askpass", return_value=handle.name
            ):
                with self.assertRaises(TransportError) as captured:
                    _run_fixed("printf fixed", self._config(handle.name))
            self.assertEqual(str(captured.exception), "host_key_failure")

    def test_auth_rejection_before_challenge_is_distinct(self):
        with tempfile.NamedTemporaryFile() as handle:
            os.chmod(handle.name, stat.S_IRUSR | stat.S_IWUSR)
            result = SimpleNamespace(returncode=255, stderr="Next authentication method: keyboard-interactive\nuserauth_kbdint: disable: no info_req_seen", stdout="")
            with patch("unifi_ssh_transport._run_bounded", return_value=result):
                with self.assertRaises(TransportError) as captured:
                    _run_fixed("printf fixed", self._config(handle.name))
            self.assertEqual(str(captured.exception), "ssh_auth_failure")

    def test_keyboard_interactive_policy_disables_publickey_and_password(self):
        with tempfile.NamedTemporaryFile(mode="w+") as handle:
            handle.write("not-a-real-secret\n")
            handle.flush()
            os.chmod(handle.name, stat.S_IRUSR | stat.S_IWUSR)
            result = SimpleNamespace(returncode=0, stderr="", stdout="fixed\n")
            with patch("unifi_ssh_transport._run_bounded", return_value=result) as run:
                output = _run_fixed("printf fixed", self._config(handle.name))
            self.assertEqual(output, "fixed\n")
            command = run.call_args.args[0]
            self.assertEqual(command[0], "ssh")
            self.assertNotIn("setsid", command)
            self.assertIn("-o", command)
            self.assertIn("PubkeyAuthentication=no", command)
            self.assertIn("PasswordAuthentication=no", command)
            self.assertIn("KbdInteractiveAuthentication=yes", command)
            self.assertIn("PreferredAuthentications=keyboard-interactive", command)
            environment = run.call_args.kwargs["env"]
            self.assertNotIn("not-a-real-secret", " ".join(command))
            self.assertNotIn("not-a-real-secret", " ".join(str(value) for value in environment.values()))

    def test_askpass_uses_fixed_executable_and_path_only_environment(self):
        with tempfile.NamedTemporaryFile(mode="w+") as handle:
            handle.write("prompt-secret\n")
            handle.flush()
            os.chmod(handle.name, stat.S_IRUSR | stat.S_IWUSR)
            self.assertEqual(_askpass(handle.name), ASKPASS_PATH)
            result = SimpleNamespace(returncode=0, stderr="", stdout="fixed\n")
            with patch("unifi_ssh_transport._run_bounded", return_value=result) as run:
                _run_fixed("printf fixed", self._config(handle.name))
            environment = run.call_args.kwargs["env"]
            self.assertEqual(environment["SSH_ASKPASS"], ASKPASS_PATH)
            self.assertEqual(environment["HARDWARESTATUS_UNIFI_CREDENTIAL_FILE"], handle.name)
            self.assertEqual(environment["HERMESSTATUS_UNIFI_CREDENTIAL_FILE"], handle.name)
            self.assertNotIn("prompt-secret", " ".join(str(value) for value in environment.values()))

    def test_auth_rejection_is_distinct(self):
        with tempfile.NamedTemporaryFile() as handle:
            os.chmod(handle.name, stat.S_IRUSR | stat.S_IWUSR)
            result = SimpleNamespace(returncode=255, stderr="Permission denied (keyboard-interactive).", stdout="")
            with patch("unifi_ssh_transport._run_bounded", return_value=result), patch(
                "unifi_ssh_transport._askpass", return_value=handle.name
            ):
                with self.assertRaises(TransportError) as captured:
                    _run_fixed("printf fixed", self._config(handle.name))
            self.assertEqual(str(captured.exception), "ssh_auth_failure")

    def test_udw_filesystem_parser_accepts_only_bounded_ssd_row(self):
        text = "\n".join([
            "__HS_UDW_SSD_FILESYSTEM__",
            "Filesystem 1B-blocks Used Available Use% Mounted on",
            "/dev/sda5 109000000000 106000000000 3000000000 97% /ssd1",
            "__HS_END__",
        ])
        result = parse_udw_filesystem(text)
        self.assertEqual(result["device"], "/dev/sda5")
        self.assertEqual(result["filesystem_total_bytes"], 109000000000)
        self.assertEqual(result["used_bytes"], 106000000000)
        self.assertEqual(result["available_bytes"], 3000000000)
        self.assertEqual(result["usage_percent"], 97.0)

    def test_udw_filesystem_parser_keeps_missing_mount_optional(self):
        result = parse_udw_filesystem("__HS_UDW_SSD_FILESYSTEM__\n__HS_DF_UNAVAILABLE__\n__HS_END__")
        self.assertEqual(result, {"status": "unavailable", "mountpoint": "/ssd1"})

    def test_udw_filesystem_parser_rejects_malformed_or_other_mount(self):
        bad = [
            "__HS_UDW_SSD_FILESYSTEM__\nnot df\n__HS_END__",
            "__HS_UDW_SSD_FILESYSTEM__\nFilesystem 1B-blocks Used Available Use% Mounted on\n/dev/sda5 109 110 1 101% /ssd1\n__HS_END__",
            "__HS_UDW_SSD_FILESYSTEM__\nFilesystem 1B-blocks Used Available Use% Mounted on\n/dev/sda5 109 10 99 10% /\n__HS_END__",
        ]
        for text in bad:
            with self.assertRaises(ValueError):
                parse_udw_filesystem(text)

    def test_udw_filesystem_source_is_fixed_and_read_only(self):
        self.assertIn("df -B1 -P /ssd1", REMOTE_UDW_FILESYSTEM_SCRIPT)
        self.assertNotIn("config.", REMOTE_UDW_FILESYSTEM_SCRIPT)
        self.assertNotIn("rm ", REMOTE_UDW_FILESYSTEM_SCRIPT)
        self.assertNotIn("mount ", REMOTE_UDW_FILESYSTEM_SCRIPT)

    def test_diagnostics_parses_bounded_hardware_cache(self):
        text = "\n".join([
            "__HS_THERMAL__", "zone=0 type=cpu temp=64000", "__HS_HWMON__", "{\"lm63\":{}}",
            "__HS_HW_CACHE__", "{\"fans\":{\"fan1\":3820},\"power_supplies\":{\"psu1\":{\"present\":true,\"power_w\":42}}}", "__HS_END__"
        ])
        result = parse_diagnostics(text)
        self.assertEqual(result["hardware_cache_status"], "available")
        self.assertEqual(result["hardware_cache"]["fans"]["fan1"], 3820)

    def test_diagnostics_extracts_hwmon_rpm_and_preserves_zero(self):
        text = "\n".join([
            "__HS_THERMAL__", "__HS_HWMON__",
            '{"lm63-i2c-2-4c":{"fan1":{"fan1_input":0.000,"fan1_min":0.000},"fan2":{"fan2_input":1732.000},"pwm1":{"pwm1":75}}}',
            "__HS_HW_CACHE__", "__HS_END__",
        ])
        result = parse_diagnostics(text)
        self.assertEqual(result["fans"], {"fan1": 0, "fan2": 1732})

    def test_diagnostics_filters_fans_to_the_approved_hwmon_chip(self):
        text = "\n".join([
            "__HS_THERMAL__", "__HS_HWMON__",
            '{"other-chip":{"fan1":{"fan1_input":1732}}}',
            "__HS_HW_CACHE__", "__HS_END__",
        ])
        self.assertEqual(parse_diagnostics(text, "lm63")["fans"], {})

    def test_diagnostics_ignores_malformed_or_non_rpm_fan_values(self):
        text = "\n".join([
            "__HS_THERMAL__", "__HS_HWMON__",
            '{"lm63":{"fan1":{"fan1_input":"1732"},"fan2":{"fan2_input":-1.0},"fan3":{"fan3_input":1732.5},"pwm1":{"pwm1":50}}}',
            "__HS_HW_CACHE__", "__HS_END__",
        ])
        self.assertEqual(parse_diagnostics(text)["fans"], {})

    def test_diagnostics_script_separates_cache_from_end_marker(self):
        self.assertIn("head -c 12000 /var/run/ustd/hw_polling.cache\n  printf \"\\n\"", REMOTE_DIAGNOSTICS_SCRIPT)

    def test_read_only_known_hosts_permissions_are_accepted(self):
        with tempfile.NamedTemporaryFile() as handle:
            os.chmod(handle.name, 0o444)
            with patch("unifi_ssh_transport.os.geteuid", return_value=0):
                _validate_file(handle.name, "known_hosts_file", allow_root_readable=True)


    def test_diagnostics_marks_missing_hardware_cache_unavailable(self):
        text = "\n".join(["__HS_THERMAL__", "__HS_HWMON__", "__HS_HW_CACHE__", "__HS_END__"])
        self.assertEqual(parse_diagnostics(text)["hardware_cache_status"], "unavailable")


if __name__ == "__main__":
    unittest.main()
