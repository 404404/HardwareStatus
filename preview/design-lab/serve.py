#!/usr/bin/env python3
"""Isolated UI preview. The only backend it can reach is its own loopback child."""
import argparse
import atexit
import http.server
import ipaddress
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import time
import urllib.error
import urllib.request

# Only the requested lab networks may reach the preview. Never trust proxy headers.
import ipaddress

LAB_NETWORKS = tuple(ipaddress.ip_network(n) for n in (
    "192.168.88.0/24", "192.168.68.0/24", "192.168.8.0/24", "10.250.250.0/24",
))

class RestrictedHTTPServer(http.server.ThreadingHTTPServer):
    def verify_request(self, request, client_address):
        try:
            address = ipaddress.ip_address(client_address[0])
        except ValueError:
            return False
        return address.is_loopback or any(address in network for network in LAB_NETWORKS)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--web-dir", required=True, type=Path)
    parser.add_argument("--fixture", required=True, type=Path)
    parser.add_argument("--state-dir", required=True, type=Path)
    parser.add_argument("--backend", required=True, type=Path)
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", default=24135, type=int)
    args = parser.parse_args()
    address = ipaddress.ip_address(args.bind)
    if not address.is_private or address.is_unspecified:
        raise SystemExit("Preview requires an explicit private address")
    args.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    token_path = args.state_dir / "admin-token"
    if not token_path.exists():
        fd = os.open(token_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as out:
            out.write(secrets.token_urlsafe(32))
    token = token_path.read_text().strip()
    config = args.state_dir / "config.json"
    if not config.exists():
        config.write_text('{"servers":[]}\n')
        config.chmod(0o600)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        backend_port = sock.getsockname()[1]
    env = {"PATH": os.defpath,
           "HARDWARESTATUS_ADMIN_TOKEN": token}
    command = [str(args.backend), "-config", str(config), "-stats", str(args.state_dir / "stats.json"),
               "-state", str(args.state_dir / "state.json"), "-tokens-state", str(args.state_dir / "tokens-state.json"),
               "-tokens-config", str(args.state_dir / "tokens-config.json"), "-web-dir", str(args.web_dir),
               "-http", "127.0.0.1:" + str(backend_port), "-agent", "127.0.0.1:0"]
    child = subprocess.Popen(command, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    def stop():
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
    atexit.register(stop)
    signal.signal(signal.SIGTERM, lambda *_: raise_exit())
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    backend = "http://127.0.0.1:" + str(backend_port)
    for _ in range(100):
        try:
            with opener.open(backend + "/json/background", timeout=1):
                break
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                break
        except OSError:
            pass
        if child.poll() is not None:
            raise SystemExit("Preview backend failed")
        time.sleep(.1)
    else:
        raise SystemExit("Preview backend unavailable")
    fixture = args.fixture.read_bytes()
    json.loads(fixture)
    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(args.web_dir), **kw)
        def log_message(self, *_):
            pass
        def reply(self, status, body=b"", content_type="application/octet-stream", etag=None):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            if etag:
                self.send_header("ETag", etag)
            self.end_headers()
            if body and self.command != "HEAD":
                self.wfile.write(body)
        def bridge(self):
            path = self.path.split("?", 1)[0]
            if path not in ("/json/background", "/api/background"):
                self.reply(404)
                return
            body = None
            if self.command == "PUT":
                try:
                    length = int(self.headers.get("Content-Length", "-1"))
                except ValueError:
                    length = -1
                if not 0 <= length <= 20 * 1024 * 1024:
                    self.reply(413)
                    return
                body = self.rfile.read(length)
            headers = {}
            for key in ("X-Admin-Token", "If-None-Match", "Content-Type"):
                if self.headers.get(key):
                    headers[key] = self.headers[key]
            req = urllib.request.Request(backend + path, data=body, headers=headers, method=self.command)
            try:
                response = opener.open(req, timeout=10)
            except urllib.error.HTTPError as exc:
                response = exc
            except OSError:
                self.reply(502)
                return
            with response:
                data = response.read(20 * 1024 * 1024 + 1)
                self.reply(response.status, data, response.headers.get("Content-Type", "application/octet-stream"),
                           response.headers.get("ETag"))
        def do_GET(self):
            if self.path.split("?", 1)[0] in ("/json/global/modules", "/json/global/modules.json"):
                body = b'{"modules":[{"id":"tokens","label":"Tokens"}]}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            path = self.path.split("?", 1)[0]
            if path in ("/json/global", "/json/stats", "/json/global.json", "/json/stats.json") or path.startswith("/json/global/"):
                self.reply(200, fixture, "application/json")
            elif path == "/json/background":
                self.bridge()
            elif path == "/lab-health":
                self.reply(200, b'{"preview":true}', "application/json")
            else:
                super().do_GET()
        def do_PUT(self):
            self.bridge()
        def do_DELETE(self):
            self.bridge()
    server = RestrictedHTTPServer((args.bind, args.port), Handler)
    server.daemon_threads = True
    try:
        server.serve_forever()
    finally:
        server.server_close()
        stop()

def raise_exit():
    raise SystemExit(0)

if __name__ == "__main__":
    main()
