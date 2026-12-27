#!/usr/bin/env python3
"""Generate synthetic topology scenarios; never contacts a collector."""
import argparse
import copy
import json
from pathlib import Path
from preview_dashboard_fixtures import generate, write_json


def scenario(base, gateways=3, devices=3, services=6, degraded=False, virtual_only=False):
    result = copy.deepcopy(base)
    physical = [d for d in result["servers"] if d["client_type"] == "physical"]
    virtual = [d for d in result["servers"] if d["client_type"] == "virtual"]
    while len(physical) < devices:
        device = copy.deepcopy(physical[0])
        number = len(physical) + 1
        device["device_id"] = "preview-physical-%02d" % number
        device["display_name"] = "Preview Full Client %02d" % number
        physical.append(device)
    result["servers"] = physical + virtual
    sources = virtual + physical
    nodes = [{"id": "internet", "type": "internet", "display_name": "Internet", "order": 0}]
    for i in range(gateways):
        source = sources[i % len(sources)]
        target = "gateway-" + str(i)
        if source["client_type"] == "virtual":
            source.setdefault("collection_context", {}).setdefault("collectors", {})["unifi"] = {
                "target_id": target, "sources": ["remote_api"]}
        source["configured_collectors"] = sorted(set(source.get("configured_collectors", []) + ["unifi"]))
        source["unifi"] = {
            "configured": True, "stale": degraded and i % 2 == 0,
            "updated_at": "2026-12-07T10:00:00Z",
            "api": {"telemetry": {"identity": {"status": "online"}, "wans": [
                {"name": "WAN 1", "isp": "Example carrier with a long name", "role": "active",
                 "link_state": "up", "online": True},
                {"name": "WAN 2", "isp": None, "role": "backup", "link_state": "up", "online": False}
            ]}}}
        site = "site-" + str(i)
        nodes.append({"id": site, "type": "site", "display_name": "Site " + str(i),
                      "parent": "internet", "subnets": ["192.0.2.0/24", "2001:db8::/64"], "order": i * 100})
        nodes.append({"id": target, "type": "gateway", "display_name": "Gateway " + str(i),
                      "parent": site, "collector": "unifi", "target_id": target,
                      "bindings": [{"device_id": source["device_id"]}], "order": i * 100 + 1})
    if not virtual_only:
        for i in range(devices):
            host = physical[i]
            host["network_rx"], host["network_tx"] = 125000000 + i * 1000, 125000 + i
            nodes.append({"id": "host-" + str(i), "type": "device",
                          "display_name": "Full client " + str(i) + " with a long name",
                          "parent": "gateway-" + str(i % gateways) if gateways else "internet",
                          "addresses": ["192.0.2." + str(10 + i), "2001:db8::" + str(i + 10)],
                          "bindings": [{"device_id": host["device_id"]}], "order": i * 100 + 2})
    for i in range(services):
        source = sources[(i // 2) % len(sources)]
        collector = "easytier" if i % 2 == 0 else "lucky"
        target = collector + "-" + str(i)
        if source["client_type"] == "virtual":
            source.setdefault("collection_context", {}).setdefault("collectors", {})[collector] = {
                "target_id": target, "sources": ["push" if collector == "easytier" else "remote_api"]}
        source["configured_collectors"] = sorted(set(source.get("configured_collectors", []) + [collector]))
        source[collector] = ({"status": "healthy", "stale": False, "node": {
            "state": "running", "instance_name": "Mesh " + str(i), "overlay_ipv4": "198.51.100." + str(i + 1)}}
            if collector == "easytier" else {"status": "ok", "stale": False,
            "service": {"state": "running"}, "web_services": {"total": 3}})
        parent = ("gateway-" + str(i % gateways) if virtual_only or not devices
                  else "host-" + str(i % devices))
        nodes.append({"id": "service-" + str(i), "type": "service", "display_name": collector + " " + str(i),
                      "parent": parent, "collector": collector, "target_id": target,
                      "bindings": [{"device_id": source["device_id"]}], "order": i * 100 + 3})
    if degraded:
        for d in physical[::2]:
            d["stale"], d["status"] = True, "stale"
            d.pop("network_rx", None)
            d.pop("network_tx", None)
    result["topology"] = {"version": 1, "nodes": nodes}
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--revision", default="unknown")
    args = parser.parse_args()
    generate(args.output_dir, revision=args.revision)
    base = json.loads((args.output_dir / "json/stats.json").read_text())
    for name, options in {
        "normal": {}, "stress": {"gateways": 10, "devices": 10, "services": 24},
        "multiwan": {"gateways": 1, "devices": 1, "services": 2},
        "degraded": {"degraded": True}, "virtual-only": {"virtual_only": True},
    }.items():
        write_json(args.output_dir / "scenarios" / (name + ".json"), scenario(base, **options))
    write_json(args.output_dir / "json/stats.json", scenario(base))


if __name__ == "__main__":
    main()
