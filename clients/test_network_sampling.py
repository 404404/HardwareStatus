import tempfile
import unittest
from pathlib import Path

from runtime_sampling import NetworkRateSampler, read_linux_network_snapshot


class NetworkSamplingTests(unittest.TestCase):
    def sampler(self, snapshots, times):
        return NetworkRateSampler(iter(snapshots).__next__, iter(times).__next__)

    def test_rates_zero_and_reset(self):
        sampler = self.sampler(
            [{"a": (10, 20)}, {"a": (110, 220)}, {"a": (110, 220)},
             {"a": (1, 2)}, {"a": (11, 12)}, None, {"a": (15, 16)}],
            [0, 2, 3, 4, 5, 6, 7])
        self.assertIsNone(sampler.sample_once())
        self.assertEqual((50, 100), sampler.sample_once())
        self.assertEqual((0, 0), sampler.sample_once())
        self.assertIsNone(sampler.sample_once())
        self.assertEqual((10, 10), sampler.sample_once())
        self.assertIsNone(sampler.sample_once())
        self.assertIsNone(sampler.sample_once())

    def test_hotplug_time_and_wrap(self):
        limit = 1 << 64
        sampler = self.sampler(
            [{"a": (limit - 5, 10)}, {"a": (5, 20)}, {"b": (5, 20)},
             {"b": (6, 21)}, {"b": (7, 22)}, {"b": (8, 23)}],
            [0, 1, 2, 500, 500.001, 501.001])
        self.assertIsNone(sampler.sample_once())
        self.assertEqual((10, 10), sampler.sample_once())
        self.assertIsNone(sampler.sample_once())
        self.assertIsNone(sampler.sample_once())
        self.assertIsNone(sampler.sample_once())
        self.assertEqual((1, 1), sampler.sample_once())

    def test_linux_filters_layers_and_bond_members(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, index in (("lo", 1), ("eth0", 2), ("eth1", 3), ("bond0", 4),
                                ("bond0.10", 5), ("veth0", 6), ("eth2", 7)):
                path = root / name
                (path / "statistics").mkdir(parents=True)
                (path / "ifindex").write_text(str(index))
                (path / "statistics/rx_bytes").write_text("10")
                (path / "statistics/tx_bytes").write_text("20")
                if name in ("eth0", "eth1", "eth2"):
                    (path / "device").mkdir()
            (root / "bond0/bonding").mkdir()
            (root / "bond0/bonding/slaves").write_text("eth0 eth1")
            self.assertEqual({("bond0", 4): (10, 20), ("eth2", 7): (10, 20)},
                             read_linux_network_snapshot(root))
            (root / "eth2/statistics/rx_bytes").unlink()
            self.assertIsNone(read_linux_network_snapshot(root))


if __name__ == "__main__":
    unittest.main()
