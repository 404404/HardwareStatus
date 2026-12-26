import pathlib
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import client_image_smoke as smoke
from client_compatibility_contract import CLIENT_3_2


class FixedClientStoreCompatibilityTests(unittest.TestCase):
    def test_classic_store_does_not_require_new_docker_platform_flags(self):
        with patch.object(smoke, "_docker_json", return_value=[{"Architecture": "amd64"}]) as inspect:
            result = smoke._inspect_platform_image(CLIENT_3_2["image"], "linux/amd64", "classic")
        self.assertEqual(result["Architecture"], "amd64")
        inspect.assert_called_once_with("image", "inspect", CLIENT_3_2["image"])

    def test_containerd_store_requires_explicit_platform(self):
        with patch.object(smoke, "_docker_json", return_value=[{}]) as inspect:
            smoke._inspect_platform_image(CLIENT_3_2["image"], "linux/amd64", "containerd")
        inspect.assert_called_once_with("image", "inspect", "--platform", "linux/amd64", CLIENT_3_2["image"])

    def test_fixed_baseline_cannot_substitute_a_different_image(self):
        with self.assertRaises(smoke.SmokeFailure):
            smoke._verify_fixed_3_0_1_registry_identity("other", CLIENT_3_2)

    def test_smoke_network_declares_allocated_subnet_and_cleans_probe(self):
        config = {"Subnet": "172.24.0.0/16", "Gateway": "172.24.0.1"}
        with patch.object(smoke, "_run") as run, patch.object(smoke, "_docker_json", return_value=[{"IPAM": {"Config": [config]}}]):
            smoke._create_smoke_network("test-network")
        self.assertEqual([call.args[0] for call in run.call_args_list], [
            ["docker", "network", "create", "--internal", "test-network-allocation"],
            ["docker", "network", "rm", "test-network-allocation"],
            ["docker", "network", "create", "--internal", "--subnet", "172.24.0.0/16",
             "--gateway", "172.24.0.1", "test-network"],
        ])


if __name__ == "__main__":
    unittest.main()
