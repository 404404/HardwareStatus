import datetime
import json
import os
import tempfile
import unittest
from pathlib import Path
from scripts.collect_keystone_status import collect, validate


class KeystoneStatusTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime.datetime.now(datetime.timezone.utc)
        self.doc = {"version": 1, "targets": [{"target_id": "site-a",
            "observed_at": self.now.isoformat(), "state": "running",
            "cameras": {"online": 2, "total": 3}, "components": {"reader": "running"}}]}

    def test_export_and_permissions(self):
        with tempfile.TemporaryDirectory() as directory:
            source, output = Path(directory)/"source", Path(directory)/"output"
            source.write_text(json.dumps(self.doc))
            collect(source, output)
            self.assertEqual(json.loads(output.read_text()), self.doc)
            self.assertEqual(os.stat(output).st_mode & 0o777, 0o600)

    def test_reject_invalid(self):
        self.doc["targets"][0]["cameras"]["online"] = 4
        with self.assertRaises(ValueError):
            validate(self.doc, self.now)
        self.doc["targets"][0]["cameras"]["online"] = 2
        self.doc["targets"].append(self.doc["targets"][0])
        with self.assertRaises(ValueError):
            validate(self.doc, self.now)
