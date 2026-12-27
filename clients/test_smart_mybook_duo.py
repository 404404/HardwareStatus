"""My Book Duo 25F6 SAT regression.

The JSON and text are field-filtered captures from both LUNs. The text
attribute header and example row are normalized to avoid retaining raw
attribute strings. Identifiers and serials are excluded. The bridge returned
identical counters for the sampled LUNs.
"""
import json
import unittest
from pathlib import Path

import host_collector as hc

DATA = Path(__file__).parent / "testdata"


class MyBookDuoTests(unittest.TestCase):
    def setUp(self):
        self.text = (DATA / "smart-mybook-duo-lun0.txt").read_text()
        self.data = json.loads((DATA / "smart-mybook-duo-lun1.json").read_text())

    def test_logical_size_formats_and_conflicts(self):
        for text, expected in [
            ("Sector Size: 512 bytes logical/physical", 512),
            ("Sector Sizes: 512 bytes logical, 4096 bytes physical", 512),
            ("Sector Size: 4096 bytes logical/physical", 4096),
            ("Logical block size: 4096 bytes", 4096),
            ("Physical block size: 4096 bytes", None),
            ("Sector Sizes: 4096 bytes logical, 4096 bytes physical", 4096),
        ]:
            with self.subTest(text=text):
                self.assertEqual(hc._logical_sector_size({}, text), expected)
        self.assertIsNone(hc._logical_sector_size({}, "Physical block size: 4096 bytes"))
        self.assertIsNone(hc._logical_sector_size(
            {"logical_block_size": 512, "logical_sector_size": 4096}, ""))
        self.assertIsNone(hc._logical_sector_size({"logical_block_size": 512},
                                                  "Sector Sizes: 4096 bytes logical, 4096 bytes physical"))

    def test_json_bit_two_and_text_fallback_keep_attribute_verdict(self):
        for lun in (0, 1):
            data = (DATA / ("smart-mybook-duo-lun%d.json" % lun)).read_text()
            text = (DATA / ("smart-mybook-duo-lun%d.txt" % lun)).read_text()
            for json_status, json_text in [(4, data), (2, "not-json")]:
                def runner(command, timeout):
                    return (json_status, json_text) if "-j" in command else (4, text)
                with self.subTest(lun=lun, json_status=json_status):
                    smart, error = hc._collect_smart_candidate("/dev/example", "sat", runner)
                    self.assertEqual(error["code"], "smart_return_status_unavailable")
                    self.assertEqual((smart["health"], smart["health_source"],
                                      smart["native_status"], smart["completeness"]),
                                     ("passed", "attribute_check", "unavailable", "partial"))
                    self.assertEqual(smart["written_bytes"], 85899433510 * 512)
                    self.assertEqual(smart["read_bytes"], 111597591524 * 512)

    def test_independent_disks_and_storage_projection(self):
        def runner(command, timeout):
            if command[0] == "lsblk":
                return 0, json.dumps({"blockdevices": [
                    {"name": d, "kname": d, "type": "disk", "size": 8001531412480}
                    for d in ("sdu", "sdv")]})
            if command[1] in ("--scan", "--scan-open"):
                return 0, ""
            if "-j" in command:
                return (2, "not-json") if command[-1] == "/dev/sdu" else (4, json.dumps(self.data))
            return 4, self.text
        payload = hc.collect_hardware("fixture", smart_devices=[
            {"path": "/dev/sdu", "type": "sat"}, {"path": "/dev/sdv", "type": "sat"}],
            command_runner=runner, sys_block_root="/no-sys-block")
        self.assertEqual(payload["disk_smart_status"], "passed")
        disks = payload["storage"]["physical_disks"]
        self.assertEqual([d["id"] for d in disks], ["sdu", "sdv"])
        for disk in disks:
            self.assertEqual(disk["collection_status"], "partial")
            self.assertEqual(disk["error"]["code"], "smart_return_status_unavailable")
            self.assertEqual(disk["written_bytes"], 85899433510 * 512)
            self.assertEqual(disk["native_status"], "unavailable")
        self.assertEqual(payload["storage"]["summary"]["smart_passed"], 2)

    def test_conflict_and_failed_health_remain_visible(self):
        def runner(command, timeout):
            if "-j" in command:
                return 4, json.dumps(self.data)
            return 4, self.text.replace("512 bytes logical", "4096 bytes logical").replace("result: PASSED", "result: FAILED")
        smart, error = hc._collect_smart_candidate("/dev/sdu", "sat", runner)
        self.assertEqual(smart["health"], "failed")
        self.assertIsNone(smart["written_bytes"])
        self.assertEqual(error["code"], "sector_size_unknown")

    def test_failed_health_is_not_hidden_by_conflicting_queries(self):
        self.assertEqual(hc._smart_health({"smart_status": {"passed": False}}, self.text), "failed")
        self.assertEqual(hc._smart_health(
            {"smart_status": {"passed": True}}, self.text.replace("result: PASSED", "result: FAILED")),
            "failed")


if __name__ == "__main__":
    unittest.main()
