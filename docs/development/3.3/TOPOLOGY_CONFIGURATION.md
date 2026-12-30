# Topology configuration

The Server reads an optional operator-owned JSON document at startup using
`--topology` / `HARDWARESTATUS_TOPOLOGY_PATH`. Relative paths resolve against
the Server configuration directory. See [the configuration contract](../../design/TOPOLOGY_3.3.md),
[schema](../../../schemas/topology-v1.schema.json) and [synthetic example](../../../config/examples/topology.example.json).
The example grants no access and is never loaded automatically.

Use stable IDs for nodes and targets. A site owns subnets; gateways, full clients
and services have logical parents. A service can attach directly to a site or
gateway. Independent nodes may omit a parent. Device nodes bind one Physical
Registry ID; services and gateways list reporting device IDs in priority order.
Virtual bindings must match the Registry's target authority. A device's single
collector domain cannot represent two targets. Physical reports do not identify
the remote target: the operator must verify each binding. Fresh data wins in
configured order; retained stale data is never proof of health.

Validation rejects unknown fields, duplicate IDs and targets, invalid references,
cycles, incompatible parents and ambiguous collector bindings. Version 0 `name`
is migrated in memory to version 1 `display_name`; the file is not rewritten.
An absent or empty configuration uses the legacy dashboard. Invalid configuration
reports `topology_error` and falls back to the device list. Keep a protected copy
before changes and restart the Server to apply or restore it. No online write API
is provided; a future editor needs authenticated, concurrent, backed-up writes.

## Optional Keystone export

The read-only `--keystone-status` / `HARDWARESTATUS_KEYSTONE_STATUS_PATH` option
accepts an operator-approved local export, not a Keystone URL. An example shape:

```json
{"version":1,"targets":[{"target_id":"example-keystone","observed_at":"2026-01-01T00:00:00Z","state":"running","cameras":{"online":2,"total":3},"components":{"reader":"running"}}]}
```

Use `scripts/collect_keystone_status.py --input INPUT --output OUTPUT` to validate
and atomically write a mode 0600 export. Alternatively use `--url
https://approved-host/api/status --target-id example-keystone --output OUTPUT`.
The independent one-shot collector verifies TLS, rejects redirects and proxies,
and accepts HTTP only for a literal loopback address. An optional `--ca-file`
provides a trusted CA. Schedule it separately only after approving the endpoint
and its access policy; failures leave the previous export to age out.
The Client image includes the script at `/app/collect_keystone_status.py`.
See the [export schema](../../../schemas/keystone-status-v1.schema.json).

The source audit covers `404404/keystone` commit
`6ebdb322f4e32b20f77bed5a690a3884baf63698`, version 0.1.11:
`web_ui.py` exposes `/api/status` subject to optional client allowlisting;
`app.py` supplies the status and `aiport.py` supplies paired camera relay state.
The collector accepts that version only. A successful response proves the
process answered, not that every camera or AI subsystem is healthy. Paired and
running relay counts are distinct from online and configured camera counts;
the latter remain unknown unless supplied by an independently verified export.
No live endpoint was contacted. The deployed version and source still require
field verification. States
are `running`, `stopped`, `disabled`, `unknown`; optional components are `reader`,
`relay`, `ai`. Missing counts stay absent. Snapshots older than three minutes
are stale; invalid files yield collection failure. No verified live source is
configured by default. Do not use a sample as production evidence.
