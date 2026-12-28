#!/usr/bin/env python3
"""Serve two review UIs against the same read only synthetic preview data."""
import argparse
import copy
import ipaddress
import json
import sys
import threading
import urllib.error
import urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

UPSTREAM = "http://127.0.0.1:24133"
NETWORKS = tuple(ipaddress.ip_network(s) for s in (
    "127.0.0.1/32", "192.168.88.0/24", "192.168.68.0/24",
    "192.168.8.0/24", "10.250.250.0/24",
))
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def review_projection(snapshot):
    """Apply user supplied names and relationships to synthetic observations."""
    data = copy.deepcopy(snapshot)
    nodes = {n["id"]: n for n in data["topology"]["nodes"]}
    servers = {s["device_id"]: s for s in data["servers"]}
    names = {
        "host-a": ("RS820+", ["192.168.88.11", "192.168.88.12", "192.168.22.11"]),
        "host-b": ("GK50", ["192.168.68.11"]),
        "host-c": ("MQi12", ["192.168.88.13"]),
    }
    for identity, (name, addresses) in names.items():
        nodes[identity].update(display_name=name, addresses=addresses, parent={
            "host-a": "gateway-a", "host-b": "gateway-b", "host-c": "gateway-a",
        }[identity])
        servers[identity].update(display_name=name, host=addresses[0])
    for site, gateway, name, subnets in (
        ("site-a", "gateway-a", "UDM SE", ["192.168.88.0/24", "192.168.22.0/24"]),
        ("site-b", "gateway-b", "UCG Max", ["192.168.68.0/24"]),
        ("site-c", "gateway-c", "UDM", ["192.168.8.0/24"]),
    ):
        nodes[site].update(display_name=name, subnets=subnets)
        nodes[gateway].update(display_name=name, addresses=[])
    nodes["mesh-a"].update(display_name="EasyTier · RS820+", parent="host-a")
    nodes["mesh-b"].update(display_name="EasyTier · GK50")
    nodes["keystone"].update(display_name="Keystone", parent="host-c")
    nodes["lucky"].update(id="lucky-a", target_id="lucky-a", display_name="Lucky · RS820+", parent="host-a",
                          bindings=[{"device_id": "host-a"}])
    # The review shows only the three sites and physical machines supplied
    # by the user. Keep edge cases in the upstream fixture for other uses.
    data["topology"]["nodes"] = [
        n for n in data["topology"]["nodes"]
        if n["id"] not in {"site-d", "hermes"} and n.get("parent") != "site-d"
    ]
    data["topology"]["nodes"].extend([
        {"id": "lucky-b", "type": "service", "display_name": "Lucky · GK50",
         "parent": "host-b", "collector": "lucky", "target_id": "lucky-b",
         "bindings": [{"device_id": "host-b"}], "order": 14},
        {"id": "mesh-c", "type": "service", "display_name": "EasyTier · UDM",
         "parent": "gateway-c", "collector": "easytier", "target_id": "mesh-c",
         "bindings": [{"device_id": "host-c"}], "order": 22},
    ])
    lucky = servers["host-c"].get("lucky", {})
    for identity in ("host-a", "host-b"):
        servers[identity]["lucky"] = copy.deepcopy(lucky)
        configured = servers[identity].setdefault("configured_collectors", [])
        if "lucky" not in configured:
            configured.append("lucky")
    servers["host-c"].pop("lucky", None)
    servers["host-c"]["configured_collectors"] = [
        c for c in servers["host-c"].get("configured_collectors", []) if c != "lucky"
    ]
    servers["host-c"]["easytier"] = copy.deepcopy(servers["host-b"].get("easytier", {}))
    configured = servers["host-c"].setdefault("configured_collectors", [])
    if "easytier" not in configured:
        configured.append("easytier")
    for identity, address in (("host-a", "10.250.250.2"), ("remote", "10.250.250.2"),
                              ("host-b", "10.250.250.1"), ("host-c", "10.250.250.3")):
        servers[identity].setdefault("easytier", {}).setdefault("node", {})["overlay_ipv4"] = address
    # UniFi CPU percentages here are synthetic preview observations.
    for identity, cpu in (("remote", 18), ("host-a", 18), ("host-b", 24), ("host-c", 12)):
        system = servers[identity].get("unifi", {}).get("system")
        if isinstance(system, dict):
            system["cpu_usage_percent"] = cpu
    # Supply synthetic duration counters for the review when the fixture
    # only provides the current WAN state.
    for server in data["servers"]:
        telemetry = ((server.get("unifi") or {}).get("api") or {}).get("telemetry") or {}
        for wan in telemetry.get("wans") or []:
            if not isinstance(wan, dict) or not isinstance(wan.get("online"), bool):
                continue
            if wan.get("uptime_seconds") is None and wan.get("downtime_seconds") is None:
                wan["uptime_seconds"] = 86400 if wan["online"] else 82800
                wan["downtime_seconds"] = 0 if wan["online"] else 3600
    physical_ids = {
        binding["device_id"]
        for node in data["topology"]["nodes"] if node.get("type") == "device"
        for binding in node.get("bindings", [])
    }
    data["servers"] = [
        server for server in data["servers"]
        if server.get("client_type") == "virtual" or server["device_id"] in physical_ids
    ]
    return data


class ReviewHandler(SimpleHTTPRequestHandler):
    def send_body(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/json/stats.json" or path.startswith("/api/") or path.startswith("/json/"):
            try:
                with HTTP.open(UPSTREAM + self.path, timeout=5) as response:
                    body = response.read()
                    content_type = response.headers.get("Content-Type", "application/octet-stream")
                    if path == "/json/stats.json":
                        body = json.dumps(review_projection(json.loads(body)), ensure_ascii=False).encode()
                    self.send_body(response.status, content_type, body)
            except urllib.error.HTTPError as error:
                self.send_body(error.code, "text/plain", b"Preview endpoint unavailable")
            except (OSError, ValueError, KeyError) as error:
                print("Preview data unavailable:", type(error).__name__, file=sys.stderr)
                self.send_body(502, "text/plain", b"Preview data unavailable")
            return
        super().do_GET()

    def do_HEAD(self):
        self.do_GET() if urlsplit(self.path).path.startswith(("/api/", "/json/")) else super().do_HEAD()

    def log_message(self, _format, *_args):
        pass


class RestrictedServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def verify_request(self, request, client_address):
        address = ipaddress.ip_address(client_address[0])
        return any(address in network for network in NETWORKS)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--original-web", required=True, type=Path)
    parser.add_argument("--orbit-web", required=True, type=Path)
    parser.add_argument("--lan-address", default="192.168.88.13")
    args = parser.parse_args()
    servers = []
    try:
        for port, directory in ((24135, args.original_web), (24134, args.orbit_web)):
            if not (directory / "index.html").is_file():
                raise ValueError("Missing web directory: " + str(directory))
            handler = partial(ReviewHandler, directory=str(directory.resolve()))
            for address in ("127.0.0.1", args.lan_address):
                servers.append(RestrictedServer((address, port), handler))
        for server in servers:
            threading.Thread(target=server.serve_forever, daemon=True).start()
        threading.Event().wait()
    finally:
        for server in servers:
            server.server_close()


if __name__ == "__main__":
    main()
