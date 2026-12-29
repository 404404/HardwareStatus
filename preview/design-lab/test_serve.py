import importlib.util
import json
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("design_lab_serve", HERE / "serve.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class PreviewSafetyTests(unittest.TestCase):
    def test_allowed_networks(self):
        for address in ("127.0.0.1", "192.168.88.1", "192.168.68.1", "192.168.8.1", "10.250.250.1"):
            self.assertTrue(module.RestrictedHTTPServer.verify_request(None, None, (address, 1)))

    def test_other_sources_are_rejected(self):
        for address in ("192.168.22.1", "192.168.110.1", "203.0.113.1", "invalid"):
            self.assertFalse(module.RestrictedHTTPServer.verify_request(None, None, (address, 1)))

    def test_fixture_has_unique_objects(self):
        data = json.loads((HERE / "synthetic-global.json").read_text())
        nodes = data["topology"]["nodes"]
        ids = [node["id"] for node in nodes]
        self.assertTrue(ids)
        self.assertEqual(len(ids), len(set(ids)))
        names = [server["name"] for server in data["servers"]]
        self.assertEqual(len(names), len(set(names)))

    def test_fixture_has_no_credential_values(self):
        data = json.loads((HERE / "synthetic-global.json").read_text())
        sensitive = {"password", "passwd", "secret", "token", "api_key", "apikey", "authorization", "private_key", "access_token"}
        def check(value):
            if isinstance(value, dict):
                for key, child in value.items():
                    if key.lower() in sensitive:
                        self.assertTrue(child is None or child == "" or child == [] or child == {})
                    check(child)
            elif isinstance(value, list):
                for child in value:
                    check(child)
        check(data)


if __name__ == "__main__":
    unittest.main()
