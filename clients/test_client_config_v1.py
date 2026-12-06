import json
import io
import os
import runpy
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

CLIENT_DIR = Path(__file__).resolve().parent
if str(CLIENT_DIR) not in sys.path:
    sys.path.insert(0, str(CLIENT_DIR))

from client_config_v1 import (
    CANONICAL_DEVICE_TOKEN_PATH,
    CANONICAL_PRIVATE_RUNTIME_DIR,
    LEGACY_DEVICE_TOKEN_PATH,
    LEGACY_PRIVATE_RUNTIME_DIR,
    default_device_token_path,
    default_private_runtime_dir,
    materialize_unified_collectors,
    _validate_easytier_receiver,
)
from multi_device_contracts import ClientContractError, parse_config_json, resolve_client_config


def document():
    return {
        "schema_version": 1,
        "server": {
            "url": "https://status.example.invalid:21443",
            "verify_tls": True,
            "connect_timeout_seconds": 10,
            "read_timeout_seconds": 30,
            "ca_file": "/run/secrets/preview-ca.crt",
        },
        "device": {"id": "gk50", "display_name": "GK50", "platform": "linux"},
        "collection": {"interval_seconds": 30},
        "collectors": {
            "hardware": {"enabled": True},
            "filesystem": {"enabled": True, "probes": [
                {"mountpoint": "/home/hermes", "probe_path": "/home/hermes"},
            ]},
            "smart": {"enabled": True, "devices": [{"path": "/dev/sda"}], "primary_device": "/dev/sda"},
            "docker": {"enabled": True},
            "hermes": {"enabled": True},
            "lucky": {
                "enabled": True, "base_url": "http://127.0.0.1:16601",
                "auth_mode": "open_token", "verify_tls": True,
                "timeout_seconds": 5, "warning_days": 30,
                "version_check_ttl": 21600, "open_token": "synthetic-token",
            },
            "easytier": {
                "enabled": True, "cli_path": "/usr/local/bin/easytier-cli",
                "rpc_portal": "127.0.0.1:15888", "timeout_seconds": 5,
                "interval_seconds": 30, "administrative_role": "site_router",
            },
            "unifi": {"enabled": False},
        },
    }


class UnifiedClientConfigTests(unittest.TestCase):
    def test_reporter_receiver_bind_must_be_private_lan_or_overlay_address(self):
        value = {
            "enabled": True, "site_id": "site-68", "source_id": "site-68-easytier",
            "listen_host": "172.30.68.2", "listen_port": 19443,
            "certificate_file": "/run/secrets/reporter.crt", "private_key_file": "/run/secrets/reporter.key",
            "reporter_token": "synthetic-reporter-token-value-0123456789",
            "state_file": "/var/lib/client/reporter.json", "stale_seconds": 180,
        }
        for host in ("10.68.0.2", "172.30.68.2", "192.168.8.2", "100.96.0.2"):
            self.assertEqual(_validate_easytier_receiver({**value, "listen_host": host})["listen_host"], host)
        for host in ("8.8.8.8", "192.0.2.10", "0.0.0.0", "127.0.0.1", "169.254.1.1", "224.0.0.1", "fd00::1"):
            with self.subTest(host=host), self.assertRaises(ClientContractError):
                _validate_easytier_receiver({**value, "listen_host": host})

    def test_strict_schema_and_mapping(self):
        with patch("client_config_v1.os.path.isfile", return_value=False):
            config = resolve_client_config(file_values=parse_config_json(json.dumps(document())))
        self.assertEqual(config.device_id, "gk50")
        self.assertEqual(config.collection_interval_seconds, 30)
        self.assertEqual(config.token_file, CANONICAL_DEVICE_TOKEN_PATH)
        self.assertEqual(config.filesystem_probes[0].probe_path, "/home/hermes")
        self.assertTrue(config.unified_collectors["lucky"]["enabled"])

    def test_omitted_mode_remains_physical(self):
        config = resolve_client_config(file_values=parse_config_json(json.dumps(document())))
        self.assertEqual(config.mode, "physical")

    def test_virtual_site_config_is_uni_only_and_builds_explicit_source_context(self):
        value = document()
        value["mode"] = "virtual"
        value["execution_location"] = "synthetic-runner"
        for name in ("hardware", "filesystem", "smart", "docker", "hermes", "lucky", "easytier"):
            value["collectors"][name] = {"enabled": False}
        value["collectors"]["filesystem"] = {"enabled": False}
        value["collectors"]["unifi"] = {
            "enabled": True, "target_id": "udw-test", "host": "192.0.2.10",
            "port": 22, "interval_seconds": 60,
            "ssh": {
                "enabled": True, "username": "root", "password": "synthetic-secret",
                "known_hosts": ["192.0.2.10 ssh-ed25519 AAAATEST"], "port": 22,
            },
            "api": {"enabled": False},
        }
        config = resolve_client_config(file_values=parse_config_json(json.dumps(value)))
        self.assertEqual((config.mode, config.execution_location), ("virtual", "synthetic-runner"))
        from multi_device_contracts import build_envelope
        envelope = build_envelope(
            config,
            collected_at="2026-12-06T00:00:00Z",
            stats={"extension_version": "1.0-draft", "unifi": {"synthetic": True}},
        )
        self.assertNotIn("hostname", envelope["device"])
        self.assertEqual(envelope["collection_context"], {
            "client_type": "virtual",
            "execution_location": "synthetic-runner",
            "collectors": {"unifi": {"target_id": "udw-test", "sources": ["remote_ssh"]}},
        })

    def test_virtual_config_rejects_host_collectors_and_missing_target_identity(self):
        value = document()
        value["mode"] = "virtual"
        value["execution_location"] = "synthetic-runner"
        value["collectors"]["unifi"] = {
            "enabled": True, "host": "192.0.2.10", "port": 22, "interval_seconds": 60,
            "ssh": {"enabled": True, "username": "root", "password": "synthetic-secret",
                    "known_hosts": ["192.0.2.10 ssh-ed25519 AAAATEST"], "port": 22},
            "api": {"enabled": False},
        }
        with self.assertRaises(ClientContractError):
            resolve_client_config(file_values=parse_config_json(json.dumps(value)))

    def test_virtual_lucky_may_use_an_explicit_local_target(self):
        value = document()
        value["mode"] = "virtual"
        value["execution_location"] = "synthetic-runner"
        for name in ("hardware", "filesystem", "smart", "docker", "hermes", "unifi", "easytier"):
            value["collectors"][name] = {"enabled": False}
        value["collectors"]["filesystem"] = {"enabled": False}
        value["collectors"]["lucky"] = {
            "enabled": True, "source": "local", "target_id": "lucky-site-local",
            "base_url": "https://127.0.0.1:16601", "auth_mode": "none",
            "verify_tls": True, "timeout_seconds": 5, "warning_days": 30,
            "version_check_ttl": 21600,
        }
        config = resolve_client_config(file_values=parse_config_json(json.dumps(value)))
        self.assertEqual(config.unified_collectors["lucky"]["source"], "local")
        value["collectors"]["unifi"]["target_id"] = "udw-test"
        with self.assertRaises(ClientContractError):
            resolve_client_config(file_values=parse_config_json(json.dumps(value)))

    def test_unknown_fields_and_version_fail_closed(self):
        value = document()
        value["unexpected"] = True
        with self.assertRaises(ClientContractError):
            parse_config_json(json.dumps(value))

    def test_unifi_profile_hint_is_optional_and_accepts_safe_future_model_slug(self):
        value = document()
        value["collectors"]["unifi"] = {
            "enabled": True, "host": "192.0.2.1", "port": 22, "interval_seconds": 60,
            "ssh": {"enabled": True, "username": "root", "password": "synthetic-password",
                    "known_hosts": ["192.0.2.1 ssh-ed25519 AAAATEST"], "port": 22},
            "api": {"enabled": False},
        }
        parsed = parse_config_json(json.dumps(value))
        self.assertEqual(parsed["unified_collectors"]["unifi"]["profile"], "auto")
        self.assertEqual(parsed["unified_collectors"]["unifi"]["profile"], "auto")

        value["collectors"]["unifi"]["profile"] = "udm-se"
        parsed = parse_config_json(json.dumps(value))
        self.assertEqual(parsed["unified_collectors"]["unifi"]["profile"], "udm-se")

        value["collectors"]["unifi"]["profile"] = "../udm-se"
        with self.assertRaises(ClientContractError) as ctx:
            parse_config_json(json.dumps(value))
        self.assertEqual(ctx.exception.code, "invalid_unifi_profile")

    def test_entrypoint_reports_sanitized_unifi_profile_error_code(self):
        value = document()
        value["collectors"]["unifi"] = {
            "enabled": True, "profile": "UDM-SE", "host": "192.0.2.1", "port": 22,
            "interval_seconds": 60, "ssh": {"enabled": False}, "api": {"enabled": False},
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "client-config.json"
            path.write_text(json.dumps(value), encoding="utf-8")
            path.chmod(0o600)
            stderr = io.StringIO()
            with patch.dict(os.environ, {"HARDWARESTATUS_CONFIG_FILE": str(path)}, clear=True), \
                    patch.object(sys, "argv", ["client-linux.py"]), redirect_stderr(stderr):
                with self.assertRaises(SystemExit) as exit_status:
                    runpy.run_path(str(CLIENT_DIR / "client-linux.py"), run_name="__main__")
        self.assertEqual(exit_status.exception.code, 2)
        self.assertEqual(stderr.getvalue().strip(), "Client configuration error: invalid_unifi_profile")
        self.assertNotIn("UDM-SE", stderr.getvalue())
        value = document()
        value["collectors"]["filesystem"]["probes"][0]["probe_path"] = "/tmp/../etc"
        with self.assertRaises(ClientContractError):
            parse_config_json(json.dumps(value))
        value = document()
        value["schema_version"] = 2
        with self.assertRaises(ClientContractError):
            parse_config_json(json.dumps(value))

    def test_disabled_collectors_have_no_target_fields(self):
        value = document()
        value["collectors"]["filesystem"] = {"enabled": False, "probes": []}
        with self.assertRaises(ClientContractError):
            parse_config_json(json.dumps(value))
        value["collectors"]["filesystem"] = {"enabled": True, "probes": []}
        value["collectors"]["lucky"] = {"enabled": False}
        config = resolve_client_config(file_values=parse_config_json(json.dumps(value)))
        self.assertFalse(config.unified_collectors["lucky"]["enabled"])

    def test_materialize_secrets_uses_private_files(self):
        parsed = parse_config_json(json.dumps(document()))
        with tempfile.TemporaryDirectory() as tmp:
            runtime = materialize_unified_collectors(parsed["unified_collectors"], tmp)
            token_path = runtime["lucky"]["token_file"]
            self.assertEqual(Path(token_path).read_text(), "synthetic-token")
            self.assertTrue(stat.S_IMODE(os.stat(token_path).st_mode) == 0o600)
            self.assertFalse(Path(token_path).is_symlink()
            )
        self.assertFalse(Path(token_path).exists())

    def test_private_runtime_path_prefers_new_default_and_falls_back_to_old_mount(self):
        self.assertEqual(
            default_private_runtime_dir(lambda path: path == CANONICAL_PRIVATE_RUNTIME_DIR),
            CANONICAL_PRIVATE_RUNTIME_DIR,
        )
        self.assertEqual(
            default_private_runtime_dir(lambda path: path == LEGACY_PRIVATE_RUNTIME_DIR),
            LEGACY_PRIVATE_RUNTIME_DIR,
        )
        self.assertEqual(default_private_runtime_dir(lambda _path: False), CANONICAL_PRIVATE_RUNTIME_DIR)

    def test_device_token_default_supports_old_compose_mounts_during_upgrade(self):
        self.assertEqual(default_device_token_path(lambda _path: False), CANONICAL_DEVICE_TOKEN_PATH)
        self.assertEqual(
            default_device_token_path(lambda path: path == LEGACY_DEVICE_TOKEN_PATH),
            LEGACY_DEVICE_TOKEN_PATH,
        )
        self.assertEqual(
            default_device_token_path(lambda path: path == CANONICAL_DEVICE_TOKEN_PATH),
            CANONICAL_DEVICE_TOKEN_PATH,
        )
        with patch(
            "client_config_v1.os.path.isfile",
            side_effect=lambda path: path == LEGACY_DEVICE_TOKEN_PATH,
        ):
            config = resolve_client_config(file_values=parse_config_json(json.dumps(document())))
        self.assertEqual(config.token_file, LEGACY_DEVICE_TOKEN_PATH)

    def test_source_and_path_allowlist(self):
        value = document()
        value["collectors"]["easytier"]["cli_path"] = "/bin/sh"
        with self.assertRaises(ClientContractError):
            parse_config_json(json.dumps(value))

    def test_api_only_unifi_configuration_is_rejected(self):
        value = document()
        value["collectors"]["unifi"] = {
            "enabled": True, "profile": "udw", "host": "192.0.2.1", "port": 22,
            "interval_seconds": 60, "ssh": {"enabled": False},
            "api": {"enabled": True, "base_url": "https://192.0.2.1", "api_key": "key", "tls_sha256": "a" * 64, "timeout_seconds": 5},
        }
        with self.assertRaises(ClientContractError):
            parse_config_json(json.dumps(value))

    def test_unifi_with_no_enabled_transport_is_rejected(self):
        value = document()
        value["collectors"]["unifi"] = {
            "enabled": True, "profile": "udw", "host": "192.0.2.1", "port": 22,
            "interval_seconds": 60,
            "ssh": {"enabled": False},
            "api": {"enabled": False},
        }
        with self.assertRaises(ClientContractError):
            parse_config_json(json.dumps(value))

    def test_hardware_cannot_be_disabled_with_storage_collectors(self):
        value = document()
        value["collectors"]["hardware"] = {"enabled": False}
        with self.assertRaises(ClientContractError):
            parse_config_json(json.dumps(value))

    def test_malformed_unifi_api_port_is_rejected(self):
        value = document()
        value["collectors"]["unifi"] = {
            "enabled": True, "profile": "udw", "host": "192.0.2.1", "port": 22,
            "interval_seconds": 60,
            "ssh": {"enabled": True, "username": "root", "password": "secret", "known_hosts": ["192.0.2.1 ssh-ed25519 AAAA"], "port": 22},
            "api": {"enabled": True, "base_url": "https://192.0.2.1:bad", "api_key": "key", "tls_sha256": "a" * 64, "timeout_seconds": 5},
        }
        with self.assertRaises(ClientContractError):
            parse_config_json(json.dumps(value))

    def test_unifi_api_hostname_comparison_is_case_insensitive(self):
        value = document()
        value["collectors"]["unifi"] = {
            "enabled": True, "profile": "udw", "host": "UDW.Example.INVALID", "port": 22,
            "interval_seconds": 60,
            "ssh": {"enabled": True, "username": "root", "password": "secret", "known_hosts": ["UDW.Example.INVALID ssh-ed25519 AAAA"], "port": 22},
            "api": {"enabled": True, "base_url": "https://udw.example.invalid", "api_key": "key", "tls_sha256": "a" * 64, "timeout_seconds": 5},
        }
        parsed = parse_config_json(json.dumps(value))
        self.assertEqual(parsed["unified_collectors"]["unifi"]["host"], "UDW.Example.INVALID")


if __name__ == "__main__":
    unittest.main()
