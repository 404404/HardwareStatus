import unittest
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import collector_client
from device_client_config import ClientMode, load_client_selection
from multi_device_contracts import ClientContractError


class StandaloneCollectorTests(unittest.TestCase):
    def selection(self, mode="virtual", collectors=None):
        config = SimpleNamespace(mode=mode, unified_collectors=collectors)
        return SimpleNamespace(mode=ClientMode.DEVICE_V2, device_v2=config)

    def test_only_site_collectors_are_allowed(self):
        selected = self.selection(collectors={"unifi": {"enabled": True}, "easytier": {"enabled": True}})
        self.assertIs(collector_client.validate_collector_selection(selected), selected.device_v2)
        for invalid in (self.selection(mode="physical", collectors={}), self.selection(collectors={}),
                        self.selection(collectors={"lucky": {"enabled": True}}),
                        SimpleNamespace(mode=ClientMode.LEGACY, device_v2=None)):
            with self.assertRaises(ClientContractError):
                collector_client.validate_collector_selection(invalid)

    def test_standalone_examples_validate_without_host_collection(self):
        examples = Path(__file__).resolve().parents[1] / "config" / "examples"
        for name in ("client-virtual-unifi.example.json", "client-virtual-easytier.example.json"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "config.json"
                shutil.copy(examples / name, path)
                path.chmod(0o600)
                selection = load_client_selection([], environ={"HARDWARESTATUS_CONFIG_FILE": str(path)})
                config = collector_client.validate_collector_selection(selection)
                self.assertEqual(config.mode, "virtual")

    def test_runner_uses_only_virtual_payload(self):
        selected = self.selection(collectors={"unifi": {"enabled": True}})
        collector = SimpleNamespace(virtual_extension_payload=lambda: {"extension_version": 1})
        with patch.object(collector_client, "load_client_selection", return_value=selected), \
             patch.object(collector_client, "build_virtual_collector", return_value=collector), \
             patch.object(collector_client, "create_device_v2_runner") as runner, \
             patch.object(collector_client, "run_device_v2_with_collector") as run:
            self.assertEqual(collector_client.main([]), 0)
            self.assertIs(runner.call_args.kwargs["collect_stats"], collector.virtual_extension_payload)
            self.assertIs(run.call_args.args[1], collector)

    def test_configuration_failure_does_not_start_transport(self):
        with patch.object(collector_client, "load_client_selection", side_effect=ValueError()), \
             patch.object(collector_client, "create_device_v2_runner") as runner, \
             patch("sys.stderr"):
            self.assertEqual(collector_client.main([]), 1)
            runner.assert_not_called()


if __name__ == "__main__":
    unittest.main()
