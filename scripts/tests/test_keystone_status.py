import datetime
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from scripts.collect_keystone_status import collect, validate, project_status, fetch_status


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

    def test_status_projection_preserves_uncertainty(self):
        status = {"app": "Keystone", "version": "0.1.11", "aiport": {"pairedCameras": [
            {"deviceId": "a", "relayRunning": True}, {"deviceId": "b", "relayRunning": False}]}}
        result = project_status(status, "site-a", self.now)["targets"][0]
        self.assertEqual(result["cameras"], {"paired": 2, "relay_running": 1})
        self.assertNotIn("online", result["cameras"])
        del status["aiport"]["pairedCameras"][1]["relayRunning"]
        self.assertEqual(project_status(status, "site-a", self.now)["targets"][0]["cameras"], {"paired": 2})
        status["version"] = "other"
        with self.assertRaises(ValueError):
            project_status(status, "site-a", self.now)

    def test_project_frame_and_smart_event_counts(self):
        status = {"app": "Keystone", "version": "0.1.11", "aiport": {
            "pairedCameras": [{"deviceId": "a", "framesAnalyzed": 12, "framesDropped": 3},
                              {"deviceId": "b", "framesAnalyzed": 8, "framesDropped": 2}],
            "totalSmartEvents": 7}}
        target = project_status(status, "site-a", self.now)["targets"][0]
        self.assertEqual(target["frames"], {"analyzed": 20, "total": 25})
        self.assertEqual(target["smart_events"], 7)
        del status["aiport"]["pairedCameras"][0]["framesDropped"]
        self.assertNotIn("frames", project_status(status, "site-a", self.now)["targets"][0])
        target["frames"]["total"] = 1
        with self.assertRaises(ValueError):
            validate({"version": 1, "targets": [target]}, self.now)

    def test_explicit_local_status_and_redirect_rejection(self):
        class Handler(BaseHTTPRequestHandler):
            redirect = False
            def do_GET(self):
                if self.redirect:
                    self.send_response(302)
                    self.send_header("Location", "/elsewhere")
                    self.end_headers()
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"app":"Keystone","version":"0.1.11"}')
            def log_message(self, *args):
                pass
        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = "http://127.0.0.1:%d/api/status" % server.server_port
            self.assertEqual(fetch_status(url, "site-a")["targets"][0]["state"], "running")
            Handler.redirect = True
            with self.assertRaises(OSError):
                fetch_status(url, "site-a")
            for invalid in ("http://example.com/api/status", "https://user@example.com/api/status", url+"?x=1"):
                with self.assertRaises(ValueError):
                    fetch_status(invalid, "site-a")
        finally:
            server.shutdown()
            thread.join()
            server.server_close()
