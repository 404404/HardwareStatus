"""Schema instances and negative regressions for Virtual Client contracts."""

import copy
import json
import sys
import unittest
from pathlib import Path
from urllib.parse import unquote, urlparse

import jsonschema
from jsonschema import Draft202012Validator, FormatChecker, RefResolver


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "clients"))
from unifi_collector import not_configured_unifi

FORMAT_CHECKER = FormatChecker()


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def local_file(uri):
    parsed = urlparse(uri)
    if parsed.scheme == "file":
        return load_json(Path(unquote(parsed.path)))
    if parsed.scheme == "https" and parsed.netloc == "github.com" and parsed.path.startswith("/404404/HardwareStatus/"):
        relative = unquote(parsed.path.removeprefix("/404404/HardwareStatus/"))
        local_path = ROOT / relative
        if not local_path.exists() and relative.startswith("schemas/"):
            local_path = ROOT / "docs/migration/schema" / Path(relative).name
        return load_json(local_path)
    raise ValueError("test schema resolver only permits checked-out repository files")


def validator_for(path):
    schema = load_json(path)
    # These repository schema IDs are intentionally non-routable placeholders.
    # Rebase refs to the checked-out tree so tests never reach the network.
    schema["$id"] = path.as_uri()
    Draft202012Validator.check_schema(schema)
    resolver = RefResolver(base_uri=path.as_uri(), referrer=schema, handlers={"file": local_file, "https": local_file})
    return Draft202012Validator(schema, resolver=resolver, format_checker=FORMAT_CHECKER)


class VirtualClientSchemaTests(unittest.TestCase):
    def test_virtual_client_and_registry_examples_match_schemas(self):
        client_validator = validator_for(ROOT / "schemas/client-config.schema.json")
        registry_validator = validator_for(ROOT / "schemas/device-registry.schema.json")
        reporter_validator = validator_for(ROOT / "schemas/easytier-reporter.schema.json")
        for validator, path in (
            (client_validator, ROOT / "config/examples/client-virtual-unifi.example.json"),
            (registry_validator, ROOT / "config/examples/device-registry-virtual.example.json"),
            (client_validator, ROOT / "config/examples/client-virtual-mixed.example.json"),
            (registry_validator, ROOT / "config/examples/device-registry-virtual-mixed.example.json"),
            (reporter_validator, ROOT / "config/examples/easytier-reporter.example.json"),
        ):
            with self.subTest(example=path.name):
                validator.validate(load_json(path))

    def test_omitted_collector_sources_keep_legacy_local_contract(self):
        validator = validator_for(ROOT / "schemas/client-config.schema.json")
        legacy = load_json(ROOT / "config/examples/client-config.example.json")
        lucky = legacy["collectors"]["lucky"]
        lucky["enabled"] = True
        lucky["base_url"] = "http://127.0.0.1:16601"
        lucky.update({
            "auth_mode": "open_token", "verify_tls": True,
            "timeout_seconds": 5, "warning_days": 30,
            "version_check_ttl": 21600, "open_token": "SYNTHETIC_LOCAL_TOKEN",
        })
        easytier = legacy["collectors"]["easytier"]
        easytier.update({
            "enabled": True, "cli_path": "/usr/local/bin/easytier-cli",
            "rpc_portal": "127.0.0.1:15888", "timeout_seconds": 5,
            "interval_seconds": 30, "administrative_role": "site_router",
        })
        validator.validate(legacy)

    def test_default_mixed_reporter_uses_token_over_server_verified_tls(self):
        mixed = load_json(ROOT / "config/examples/client-virtual-mixed.example.json")
        receiver = mixed["collectors"]["easytier"]["receiver"]
        self.assertNotIn("client_ca_file", receiver)
        compose = (ROOT / "deploy/compose/client-virtual.example.yml").read_text(encoding="utf-8")
        self.assertIn("reporter-server.crt", compose)
        self.assertIn("reporter-server.key", compose)
        self.assertNotIn("reporter-client-ca.crt", compose)
        reporter = load_json(ROOT / "config/examples/easytier-reporter.example.json")
        self.assertTrue(reporter["receiver_url"].startswith("https://"))
        self.assertIn("reporter_token_file", reporter)
        self.assertIn("tls_ca_file", reporter)

    def test_virtual_stats_omit_execution_host_but_physical_stats_require_it(self):
        schema_path = ROOT / "schemas/stats-v2.schema.json"
        validator = validator_for(schema_path)
        document = load_json(ROOT / "testdata/multi_device/valid/stats-v2-single.json")
        physical = copy.deepcopy(document)
        virtual = copy.deepcopy(document)
        virtual_server = virtual["servers"][0]
        virtual_server.update({
            "client_type": "virtual",
            "execution_location": "rs820-preview",
            "allowed_collectors": ["unifi"],
            "configured_collectors": ["unifi"],
            "collection_context": {
                "client_type": "virtual", "execution_location": "rs820-preview",
                "collectors": {"unifi": {"target_id": "udw-site-68", "sources": ["remote_ssh"]}},
            },
        })
        virtual_server["unifi"] = not_configured_unifi()
        for key in (
            "host", "online4", "online6", "uptime", "uptime_seconds", "load_1", "load_5", "load_15",
            "tcp_count", "udp_count", "process_count", "thread_count", "network_rx", "network_tx",
            "network_in", "network_out", "cpu", "cpu_cores", "cpu_model", "memory_total", "memory_used",
            "swap_total", "swap_used", "hdd_total", "hdd_used", "hardware", "docker", "hermes",
            "lucky", "easytier", "client_build", "easytier_expectation", "collection_diagnostics",
        ):
            virtual_server.pop(key, None)
        validator.validate(virtual)

        bad_virtual = copy.deepcopy(virtual)
        bad_virtual["servers"][0]["host"] = "container-host"
        self.assertTrue(list(validator.iter_errors(bad_virtual)))

        physical_server = physical["servers"][0]
        for key in ("hardware", "docker", "hermes", "lucky", "easytier", "client_build", "easytier_expectation", "collection_diagnostics"):
            physical_server.pop(key, None)
        physical_server.pop("host", None)
        self.assertTrue(list(validator.iter_errors(physical)))


if __name__ == "__main__":
    unittest.main()
