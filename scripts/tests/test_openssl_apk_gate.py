import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch


SCRIPT = pathlib.Path(__file__).parents[1] / "validate_candidate_images.py"
sys.path.insert(0, str(SCRIPT.parent))
SPEC = importlib.util.spec_from_file_location("validate_candidate_images", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def valid_probe():
    return (
        "ALPINE_RELEASE=3.24.4\n"
        "libcrypto3\t3.5.9-r2\t=\n"
        "libssl3\t3.5.9-r3\t>\n"
    )


def valid_busybox_probe():
    return (
        "ALPINE_RELEASE=3.24.4\n"
        "busybox\t1.37.0-r32\t=\n"
        "busybox-binsh\t1.37.0-r33\t>\n"
        "ssl_client\t1.37.0-r32\t=\n"
    )


class OpenSSLAPKGateTests(unittest.TestCase):
    def test_probe_requires_both_fixed_or_newer_apk_revisions(self):
        report = MODULE.parse_openssl_apk_probe("server", valid_probe())
        self.assertEqual(report["packages"]["libcrypto3"]["version"], "3.5.9-r2")
        self.assertEqual(report["packages"]["libssl3"]["version"], "3.5.9-r3")
        self.assertEqual(report["packages"]["libssl3"]["apk_version_comparison"], ">")

    def test_probe_rejects_old_or_unknown_version_comparison(self):
        for output in (
            valid_probe().replace("3.5.9-r2\t=", "3.5.9-r0\t<"),
            valid_probe().replace("3.5.9-r3\t>", "3.5.9-r0\t<"),
            valid_probe().replace("3.5.9-r3\t>", "3.5.9-r3\t?"),
        ):
            with self.subTest(output=output):
                with self.assertRaises(MODULE.QualificationError):
                    MODULE.parse_openssl_apk_probe("client", output)

    def test_probe_rejects_missing_duplicate_and_wrong_alpine_packages(self):
        with self.assertRaises(MODULE.QualificationError):
            MODULE.parse_openssl_apk_probe("server", "ALPINE_RELEASE=3.24.4\n")
        with self.assertRaises(MODULE.QualificationError):
            MODULE.parse_openssl_apk_probe(
                "server", valid_probe() + "libcrypto3\t3.5.9-r2\t=\n"
            )
        with self.assertRaises(MODULE.QualificationError):
            MODULE.parse_openssl_apk_probe("server", valid_probe().replace("3.24.4", "3.24.3"))

    def test_runtime_probe_is_networkless_and_uses_apk_version_comparison(self):
        result = SimpleNamespace(returncode=0, stdout=valid_probe(), stderr="")
        with patch.object(MODULE.subprocess, "run", return_value=result) as run:
            report = MODULE.inspect_openssl_apk_runtime("image@sha256:" + "a" * 64, "server")
        command = run.call_args.args[0]
        self.assertIn("--network", command)
        self.assertEqual(command[command.index("--network") + 1], "none")
        self.assertIn("/lib/apk/db/installed", command[-1])
        self.assertIn('apk version -t "$version" "3.5.9-r2"', command[-1])
        self.assertEqual(report["component"], "server")

    def test_runtime_probe_timeout_and_nonzero_exit_fail_closed(self):
        with patch.object(MODULE.subprocess, "run", side_effect=subprocess.TimeoutExpired("docker", 30)):
            with self.assertRaisesRegex(MODULE.QualificationError, "timed out"):
                MODULE.inspect_openssl_apk_runtime("image", "server")
        with patch.object(
            MODULE.subprocess, "run",
            return_value=SimpleNamespace(returncode=1, stdout="", stderr="not echoed"),
        ):
            with self.assertRaisesRegex(MODULE.QualificationError, "version check failed"):
                MODULE.inspect_openssl_apk_runtime("image", "client")

    def test_busybox_probe_requires_all_three_security_packages_at_or_above_r32(self):
        report = MODULE.parse_busybox_apk_probe("server", valid_busybox_probe())
        self.assertEqual(
            set(report["packages"]),
            {"busybox", "busybox-binsh", "ssl_client"},
        )
        self.assertEqual(report["packages"]["busybox-binsh"]["version"], "1.37.0-r33")
        for output in (
            valid_busybox_probe().replace("1.37.0-r32\t=", "1.37.0-r31\t<", 1),
            valid_busybox_probe().replace("ssl_client\t1.37.0-r32\t=", "ssl_client\t1.37.0-r31\t<"),
            valid_busybox_probe().replace("busybox-binsh\t1.37.0-r33\t>", "busybox-binsh\t1.37.0-r33\t?"),
            valid_busybox_probe().replace("ssl_client\t1.37.0-r32\t=\n", ""),
        ):
            with self.subTest(output=output), self.assertRaises(MODULE.QualificationError):
                MODULE.parse_busybox_apk_probe("client", output)

    def test_busybox_runtime_probe_is_networkless_and_uses_apk_version_comparison(self):
        result = SimpleNamespace(returncode=0, stdout=valid_busybox_probe(), stderr="")
        with patch.object(MODULE.subprocess, "run", return_value=result) as run:
            report = MODULE.inspect_busybox_apk_runtime("image@sha256:" + "a" * 64, "server")
        command = run.call_args.args[0]
        self.assertIn("--network", command)
        self.assertEqual(command[command.index("--network") + 1], "none")
        self.assertIn('/lib/apk/db/installed', command[-1])
        self.assertIn('apk version -t "$version" "$minimum"', command[-1])
        self.assertEqual(report["component"], "server")

    def test_busybox_floor_covers_supported_release_lines_with_the_security_floor(self):
        self.assertEqual(MODULE.BUSYBOX_APK_MIN_VERSION, "1.37.0-r32")
        self.assertEqual(MODULE.BUSYBOX_GATED_RELEASES, {"3.0.1", "3.1", "3.2", "3.2.1", "3.2.2"})
        self.assertNotIn("3.0", MODULE.BUSYBOX_GATED_RELEASES)
        main_source = SCRIPT.read_text(encoding="utf-8")
        self.assertIn("if args.version in BUSYBOX_GATED_RELEASES:", main_source)
        self.assertIn("inspect_busybox_apk_runtime(image, component)", main_source)

    def test_both_dockerfiles_require_fixed_libs_and_upgrade_instruction(self):
        root = pathlib.Path(__file__).parents[2]
        for name in ("Dockerfile.server", "Dockerfile.client"):
            content = (root / name).read_text(encoding="utf-8")
            lines = content.splitlines()
            upgrade_index = next(i for i, line in enumerate(lines) if "apk add --no-cache --upgrade" in line)
            self.assertLess(
                next(i for i, line in enumerate(lines) if "apk add --no-cache " in line),
                upgrade_index,
            )
            expected_security_floors = [
                "'libcrypto3>=3.5.9-r2' \\",
                "'libssl3>=3.5.9-r2' \\",
                "'busybox>=1.37.0-r32' \\",
                "'busybox-binsh>=1.37.0-r32' \\",
                "'ssl_client>=1.37.0-r32' \\",
            ]
            self.assertEqual(
                [line.strip() for line in lines[upgrade_index + 1:upgrade_index + 6]],
                expected_security_floors,
            )
            self.assertIn("&& mkdir", lines[upgrade_index + 6])
            self.assertNotIn("/edge/", content)
            self.assertNotIn("3.13", content)

    def test_trivy_metadata_must_identify_pinned_version_and_database_snapshot(self):
        payload = {
            "Version": "0.76.2",
            "VulnerabilityDB": {
                "Version": 2,
                "UpdatedAt": "2026-12-01T06:00:00Z",
                "DownloadedAt": "2026-12-01T06:10:00Z",
                "NextUpdate": "2026-12-02T06:00:00Z",
            },
        }
        report = MODULE.validate_trivy_database_metadata(json.dumps(payload))
        self.assertEqual(report["version"], "0.76.2")
        self.assertEqual(report["vulnerability_db"]["Version"], 2)
        payload["Version"] = "0.76.1"
        with self.assertRaises(MODULE.QualificationError):
            MODULE.validate_trivy_database_metadata(json.dumps(payload))
        payload["Version"] = "0.76.2"
        payload["VulnerabilityDB"].pop("DownloadedAt")
        with self.assertRaises(MODULE.QualificationError):
            MODULE.validate_trivy_database_metadata(json.dumps(payload))

    def test_security_gate_attempts_client_even_when_server_scan_fails(self):
        called = []

        def fake_run(name, command):
            called.append(name)
            if name == "server-high-critical-vulnerability-gate":
                raise subprocess.CalledProcessError(1, command)

        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            report_path = root / "hardwarestatus-client-runtime.json"
            report_path.write_text(json.dumps({"python": "3.14.10"}), encoding="utf-8")
            with patch.object(MODULE, "_run", side_effect=fake_run), patch.object(
                MODULE, "record_trivy_database",
                return_value={"version": "0.76.2", "vulnerability_db": {"Version": 2}},
            ):
                with self.assertRaisesRegex(MODULE.QualificationError, "server-high-critical"):
                    MODULE.run_image_security_gates(
                        "trivy", root,
                        {"server": "server@sha256:" + "a" * 64,
                         "client": "client@sha256:" + "b" * 64},
                        report_path,
                    )
            self.assertEqual(called, [
                "server-spdx-sbom",
                "server-high-critical-vulnerability-gate",
                "client-spdx-sbom",
                "client-high-critical-vulnerability-gate",
            ])
            stored = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(stored["trivy"]["version"], "0.76.2")

    def test_runtime_report_keeps_smoke_data_and_both_package_revisions(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "runtime.json"
            path.write_text(json.dumps({"python": "3.14.10", "openssl": "OpenSSL 3.5.9"}), encoding="utf-8")
            package_report = {
                "server": MODULE.parse_openssl_apk_probe("server", valid_probe()),
                "client": MODULE.parse_openssl_apk_probe("client", valid_probe()),
            }
            MODULE.update_runtime_report(path, openssl_apk_runtime=package_report)
            stored = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(stored["python"], "3.14.10")
            self.assertEqual(
                stored["openssl_apk_runtime"]["client"]["packages"]["libcrypto3"]["version"],
                "3.5.9-r2",
            )
            self.assertEqual(
                stored["openssl_apk_runtime"]["server"]["packages"]["libssl3"]["version"],
                "3.5.9-r3",
            )


if __name__ == "__main__":
    unittest.main()
