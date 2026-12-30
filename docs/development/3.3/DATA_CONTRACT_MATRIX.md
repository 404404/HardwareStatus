# Data contract matrix

Status: PASS for source audit; field availability varies by collector. Device reports use the configured collection interval; server projection is evaluated on request. Domain freshness follows existing server policy, not browser time alone.

| Field | Source / path | Physical / Virtual | Missing / stale | Extension and compatibility |
| --- | --- | --- | --- | --- |
| Identity/name | Registry id, display_name → servers[].device_id/display_name | both | disabled/never_seen/stale retained | existing; topology IDs separate |
| Lifecycle | servers[].status, stale, last_seen | both | unknown until report; restored stale | existing |
| Management IP | servers[].host (Physical), Registry topology binding; UniFi telemetry where present | Physical host only; Virtual target only | absent, never infer from execution host | add explicit topology addresses if needed |
| CPU | servers[].cpu, hardware.cpu_details | Physical only | missing unknown; stale device | existing |
| Memory | memory_used/total | Physical only | zero total unknown | existing |
| Disk | hdd_used/total, hardware.storage | Physical only | missing unknown; retain existing homeDiskUsage semantics | existing |
| RX/TX | network_rx/tx bytes per second; network_in/out cumulative | Physical only | legacy zeros ambiguous; stale suppressed | optional native fields; new client sampling and presence tracking |
| WAN | unifi.api.telemetry.wans[]: name/id/interface, isp, role, link_state, online, sla_status | both when authorized | absent unknown; stale not current | existing; role independent of link |
| EasyTier | easytier.node.instance_name, overlay_ipv4, state | both when configured | missing unknown; stale separate | existing |
| Lucky | lucky.service.state, web_services, dynamic_dns | both when configured | disabled/failed/stale distinct | existing |
| Hermes | hermes.profiles[].service_status | Physical only | not configured vs not observed | existing |
| Keystone | optional local export; audited 0.1.11 `/api/status` via independent collector | independent | missing unknown; 3 min stale | paired / relay counts do not imply online counts; live qualification pending |
| Collector | configured_collectors, collection_context.collectors, collection_diagnostics | Virtual target/source scoped | absent configured list does not imply old client | existing |
| Topology | separate operator file: stable id, type, site, parent, order, visibility, bindings | both | empty → legacy; invalid → diagnostic fallback | versioned additive projection; no Registry mutation |

Sources: server/app.go snapshotStatsAt; server/contracts/contracts.go; server/device_ingestion.go; server/device_persistence.go; server/unifi_model.go; clients/runtime_sampling.py and client entrypoints; web/js/app.js. See docs/design/VIRTUAL_CLIENT_3.2.md and docs/ARCHITECTURE.md.
