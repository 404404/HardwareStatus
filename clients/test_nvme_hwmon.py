import os
import tempfile
import unittest
from pathlib import Path

from host_collector import collect_nvme_hwmon_temperature


class NvmeHwmonTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.blocks = self.root / "blocks"
        self.sensors = self.root / "hwmon"
        self.controller = self.root / "controller"
        self.controller.mkdir()
        (self.blocks / "nvme0n1").mkdir(parents=True)
        (self.blocks / "nvme0n1" / "device").symlink_to(self.controller, target_is_directory=True)
        self.sensor = self.sensors / "hwmon0"
        self.sensor.mkdir(parents=True)
        (self.sensor / "device").symlink_to(self.controller, target_is_directory=True)
        (self.sensor / "name").write_text("nvme\n")
        (self.sensor / "temp1_label").write_text("Composite\n")
        (self.sensor / "temp1_input").write_text("42500\n")

    def read(self, disk="nvme0n1"):
        return collect_nvme_hwmon_temperature(disk, str(self.sensors), str(self.blocks))

    def test_mapped_composite(self):
        self.assertEqual(self.read(), 42.5)

    def test_rejects_unmapped_or_non_composite(self):
        (self.sensor / "temp1_label").write_text("Sensor 1\n")
        self.assertIsNone(self.read())
        (self.sensor / "temp1_label").write_text("Composite\n")
        (self.sensor / "device").unlink()
        other = self.root / "other"
        other.mkdir()
        (self.sensor / "device").symlink_to(other, target_is_directory=True)
        self.assertIsNone(self.read())

    def test_rejects_invalid_values_and_paths(self):
        for value in ("invalid", "999999", "-99000"):
            (self.sensor / "temp1_input").write_text(value)
            self.assertIsNone(self.read())
        self.assertIsNone(self.read("../nvme0n1"))
        self.assertIsNone(self.read("sda"))

    def test_conflicting_sensors_are_not_guessed(self):
        other = self.sensors / "hwmon1"
        other.mkdir()
        (other / "device").symlink_to(self.controller, target_is_directory=True)
        (other / "name").write_text("nvme\n")
        (other / "temp1_input").write_text("50000\n")
        self.assertIsNone(self.read())


if __name__ == "__main__":
    unittest.main()
