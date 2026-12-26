# Configuration

Configuration is explicit and fail-closed. New deployments use `HARDWARESTATUS_*`; matching `HERMESSTATUS_*` aliases remain accepted. Conflicting aliases are rejected. Existing state and secret paths are not migrated automatically.

## Server and Registry

The Go Server reads its startup configuration and Device Registry, validates a digest-only Device credential directory, and writes JSON persistence under its dedicated writable data mount. Keep config, Registry, credential material, and Tokens config read-only in the container; do not share a writable data directory with Preview. Validate the Registry before start using the documented CLI and current config contract; exact options are exposed by `hardwarestatus-server --help` and the runtime API schema.

The Registry is authoritative for device ID, display name, enablement, Physical/Virtual type, execution location, allowed/configured collectors, targets, and sources. A Client cannot self-authorize a Virtual mode or change its display identity. For a Virtual record, the schema requires the Virtual policy fields; do not copy those fields into a Physical record.

For Physical devices, optional `configured_collectors` declares enabled components and should match the effective Client configuration. Its absence does not indicate an old Client version. Check `client_build` for version and revision. Without a declaration the dashboard displays only components with independent evidence. A fresh successful Docker API response with valid counts establishes daemon availability. Stale or failed observations do not. Explicitly disabled Hermes is shown as disabled; an unreported legacy value remains unobserved.

## Unified Client JSON

Use the strict document validated by [`schemas/client-config.schema.json`](../schemas/client-config.schema.json), selected with `HARDWARESTATUS_CONFIG_FILE` (legacy alias `HERMESSTATUS_CONFIG_FILE`). The schema version is `1`; the document contains `server`, `device`, `collection`, and all eight `collectors` entries (`hardware`, `filesystem`, `smart`, `docker`, `hermes`, `lucky`, `easytier`, `unifi`). State disabled components explicitly with `{"enabled": false}`. Unknown fields, sources, commands, or arbitrary paths are rejected.

If `mode` is omitted, Client behavior remains Physical. Physical configuration uses approved local allowlists/mounts and may enable supported local integrations. Virtual requires `execution_location`; host-oriented collectors (`hardware`, `filesystem`, `smart`, `docker`, `hermes`) must remain disabled and must have no filesystem probes. An enabled Virtual UniFi, Lucky, or EasyTier Collector requires its own `target_id`; source and target must also be permitted by the matching Registry record.

| Virtual Collector | Supported source in Client config | Target/source ownership |
| --- | --- | --- |
| UniFi | `remote_api`, `remote_ssh` | Per-target host, API TLS pin and/or SSH `known_hosts`/credential. |
| Lucky | `remote_api` | Per-target HTTPS base URL, strict TLS, optional CA and its own API token. |
| EasyTier | `push` | Per-target/site HTTPS Reporter receiver with an independent Reporter token. |

Sources are allowlisted, not arbitrary plugin URLs. Physical defaults do not silently turn on optional collectors; keep each component's `enabled` setting explicit. The schema acceptance of `macos` or `windows` platform identifiers is not proof of collector parity.

## Identity and credential files

Mount the Client config read-only at `/run/secrets/hardwarestatus/client-config.json` and its Device v2 token separately at `/run/secrets/hardwarestatus-device-token`. Keep source files root-owned and mode `0600` (or stricter). At startup, supported collector values are materialized only into the Client's private `/run/hardwarestatus` tmpfs; they must not appear in env values, command arguments, telemetry, logs, fixtures, labels, or UI. Existing `/run/secrets/hermesstatus` aliases remain compatible.

UniFi uses the existing strict API/SSH transport configuration; profile is a hint only, never an identity, target, command, or static capability selector. Lucky remote API requires HTTPS with TLS verification. EasyTier Reporter uses a separate credential and TLS identity; the checked-in reporter configuration is synthetic. Do not reuse the Device token for UniFi, Lucky, or Reporter authentication.

## Hardware and local Docker access

Physical hardware collection requires explicit SMART device and filesystem probe allowlists. Map only each approved block device read-only. Grant `SYS_RAWIO` only where a qualified SMART operation requires it. Do not use `privileged`, `SYS_ADMIN`, full `/dev`, `/dev/sg*`, or host-root mounts. A read-only Docker socket mount still exposes a sensitive control API; Client code uses a bounded fixed query contract, and Virtual Client must not receive the socket.

## Server-global Tokens.ci

Tokens configuration is a Server-only `tokens-config.json`, separate from Client config and Device v2. It is disabled when missing or `enabled: false`. It accepts the fixed public Tokens.ci profile source only; no arbitrary upstream URL, OAuth/session, Tokens CLI credential, or local AI session is read. When enabled, the selected public account's normalized usage is visible to Dashboard JSON readers. Configure the exposure intentionally. The browser reads only the cached Server endpoint, never the upstream API.

See [`deploy/config/tokens-config.example.json`](../deploy/config/tokens-config.example.json) and [Tokens.ci Global](TOKENSCI_GLOBAL_MODULE.md). Missing metrics remain unknown/null; observed zero remains numeric zero. Do not treat a failed/expired cache as a live zero snapshot.

## Schemas and examples

- Physical Client: [`config/examples/client-config.example.json`](../config/examples/client-config.example.json), [`device-registry.example.json`](../config/examples/device-registry.example.json).
- Virtual UniFi-only: [`client-virtual-unifi.example.json`](../config/examples/client-virtual-unifi.example.json), [`device-registry-virtual.example.json`](../config/examples/device-registry-virtual.example.json).
- Virtual UniFi + Lucky + EasyTier: [`client-virtual-mixed.example.json`](../config/examples/client-virtual-mixed.example.json), [`device-registry-virtual-mixed.example.json`](../config/examples/device-registry-virtual-mixed.example.json), [`client-virtual.example.yml`](../deploy/compose/client-virtual.example.yml).
- EasyTier Reporter: [`easytier-reporter.example.json`](../config/examples/easytier-reporter.example.json), [`schemas/easytier-reporter.schema.json`](../schemas/easytier-reporter.schema.json).
- Device v2 envelope: [`schemas/device-update-v2.schema.json`](../schemas/device-update-v2.schema.json); Registry: [`schemas/device-registry.schema.json`](../schemas/device-registry.schema.json).

Every checked-in address, credential, key, Device ID, and target in preview examples is synthetic. Schema-valid does not mean reachable, authenticated, or field-qualified.
