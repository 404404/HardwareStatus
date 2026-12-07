# Device configuration

Device configuration defines identity and least-privilege observation, not remote control. The strict Client schema is [`schemas/client-config.schema.json`](../schemas/client-config.schema.json); the Server-owned Registry is [`schemas/device-registry.schema.json`](../schemas/device-registry.schema.json). All repository examples use synthetic IDs and credentials.

## Identity and compatibility

The Registry owns Device ID, display name, enablement, Physical/Virtual mode, collector scope, and (for Virtual) target/source authorization. Use one active Device v2 writer per ID. A report hostname is an observation, not a way to rename the Registry record. Existing Physical reports without an explicit `client_type` remain compatible as Physical.

New Client configuration uses `HARDWARESTATUS_CONFIG_FILE` (legacy alias `HERMESSTATUS_CONFIG_FILE`) and schema version 1. Omitting `mode` retains Physical behavior. A Virtual record must explicitly declare the allowed/configured collectors, execution location, allowed sources, and targets; each enabled Virtual Collector in Client config must carry its own `target_id` and match the Registry. The Server rejects mismatched scope and local host data rather than trusting a Client claim.

Examples:

- [Physical Client](../config/examples/client-config.example.json) and [Physical Registry](../config/examples/device-registry.example.json)
- [Virtual UniFi Client](../config/examples/client-virtual-unifi.example.json) and [Registry](../config/examples/device-registry-virtual.example.json)
- [Three-module Virtual Client](../config/examples/client-virtual-mixed.example.json), [Registry](../config/examples/device-registry-virtual-mixed.example.json), and [Compose](../deploy/compose/client-virtual.example.yml)

The three-module example demonstrates distinct target/source assignments: UniFi Pull (`remote_api`/`remote_ssh`), Lucky Remote API (`remote_api`), and EasyTier Reporter Push (`push`). It is a schema/configuration example, not proof those endpoints or credentials work at a real site.

## Protected files and transport

Mount the Client JSON read-only at `/run/secrets/hardwarestatus/client-config.json`, the Device token at `/run/secrets/hardwarestatus-device-token`, and any CA/SSH/API/Reporter trust material at the fixed paths in the reviewed Compose/config. Keep files root-owned, regular, and mode `0600` (or stricter). Do not display secret contents during diagnosis. Existing `/run/secrets/hermesstatus` inputs remain compatibility paths.

Use HTTPS with `verify_tls: true` and an approved CA as needed. UniFi API also uses a fixed TLS pin; UniFi SSH requires strict `known_hosts`. Lucky Remote API uses its independent TLS/CA and token. The EasyTier reference Reporter uses server-authenticated HTTPS plus its own bearer token; it does not present a client certificate. Never disable verification to make a target reachable and never reuse the Device token across integrations.

## Physical host access

Physical host metrics use the Client's execution host and are allowed only in Physical mode. SMART and filesystem inputs are explicit allowlists. Map only the specific approved disk read-only; grant `SYS_RAWIO` only when the reviewed SMART path needs it. Never use privileged mode, whole `/dev`, broad host-root mounts, or host PID unless a separately reviewed Physical deployment contract requires it.

Virtual mode must not mount host PID, Docker socket, SMART devices, or host filesystems. It must not report the runner/container hostname, CPU, memory, disks, Docker, or other execution-host telemetry as remote-site data.

## Preflight

1. Validate Client and Registry JSON against the current schemas and cross-record checks.
2. Review every enabled collector's mode, target, source, credentials, trust roots, timeout, and collection interval.
3. Verify file types, ownership, permissions, and read-only secret mounts without printing secret data.
4. Render Compose and check network/subnet/port conflicts before starting a container.
5. Pin the exact approved Server and Client digests and check OCI revisions.
6. Before any identity cutover, stop the old writer and verify no process remains; never overlap old/new Client instances using the same ID/token.
