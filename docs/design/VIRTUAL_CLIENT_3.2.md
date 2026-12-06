# HardwareStatus 3.2 Virtual Client MVP

This is a proposal for the isolated 3.2 development branch, not a production release qualification. All example identifiers, credentials, addresses, and keys are synthetic.

## Scope and identity model

One logical site uses one independent Client container and one Device v2 identity. Physical remains the default when `mode` is omitted. Virtual reuses the Python Client lifecycle, existing UniFi API/SSH transports, generic gateway collector, Catalog identity resolver, port/RPS normalization, and Device v2 endpoint.

Virtual uses a dedicated `VirtualExtensionCollector`; it does not instantiate `HostExtensionCollector` or initialize the execution container's hostname, CPU, memory, load, uptime, disk/filesystem, SMART/RAID, network/I/O, process/thread, Docker, or Hermes readers. The Client rejects local-host Collector configuration; the Server independently enforces Registry scope and rejects host fields and unauthorized domains. Missing measurements stay absent/null rather than being represented as observed zero.

Each Collector has its own configured `target_id` and source in `collection_context`; there is no implicit shared `remote_host`. The MVP implements remote UniFi (`remote_api` and/or `remote_ssh`). The config contract also allows Lucky local/remote API and EasyTier fixed-local-CLI/push sources. Remote host, remote SMART/Docker, EasyTier network control, SSH tunnels, and centralized multi-site workers are out of scope.

| Scope | Authority | Meaning |
| --- | --- | --- |
| Logical site | Registry `id` and `display_name` | Dashboard and Device v2 identity |
| Client type | Registry `client_type` | Physical/Virtual; client claims cannot override it |
| Execution location | Registry plus report context | Where the container runs, not site hardware identity |
| Observed object | Per-Collector `target_id` | Exact pre-registered object; never guessed from name/IP/online status |
| Data source | Per-Collector `sources` | E.g. UniFi `remote_api`, `remote_ssh`; EasyTier `push` |
| Runtime/target health | Separate Client and module diagnostics | Client online does not prove target reachable, configured, or fresh |

Remote timeout, TLS/SSH identity failure, and authentication failure remain module-scoped; they do not exit the Client loop. Recovery retries at the Collector cadence. No local host data may fill a remote gap.

## Configuration and Registry

- Client sample: `config/examples/client-virtual-unifi.example.json`.
- Registry sample: `config/examples/device-registry-virtual.example.json`.
- Contracts: `schemas/client-config.schema.json`, `client-v2-config.schema.json`, `device-registry.schema.json`, `device-update-v2.schema.json`, `stats-v2.schema.json`, and `persistence-v2.schema.json`.
- Every enabled Virtual Collector needs an explicit target, and the report context must match Registry-authorized collector, target, and source. Virtual reports cannot include `device.hostname` or local host measurements.
- Existing Physical payloads without `client_type` remain Physical for backward compatibility. Device v2 authentication, generation/replay checks, and 3.1 persistence version remain unchanged.

UniFi credentials are materialized by the existing loader as 0600 files in the container's private tmpfs. The Device token is a separate read-only mount. TLS verification, UniFi certificate pinning, and SSH `known_hosts` remain strict; no insecure bypass is supported. Synthetic values in examples must be replaced through a protected operator process, not committed.

## EasyTier Reporter (optional)

The one-shot Reporter is a module-only channel, not a Device v2 Client. It invokes only the fixed read-only EasyTier CLI path and fixed `127.0.0.1:15888` RPC. It has no Device token, SSH, arbitrary CLI/config forwarding, or management endpoint. Its HTTPS receiver is scoped to one site/source, requires a separate Reporter token, enforces bounds and timestamp order/replay checks, and atomically retains last-good data. The receiver exposes no GET or configuration API.

See `schemas/easytier-reporter.schema.json` and the synthetic `config/examples/easytier-reporter.example.json`. Runtime enforces `stale_seconds >= interval_seconds`. Reports omit network secrets, tokens, command lines, stderr, and raw configuration. Never reuse a Device token as a Reporter token.

`deploy/compose/client-virtual.example.yml` demonstrates a separate bridge, read-only root filesystem, dropped capabilities, no-new-privileges, bounded tmpfs, and a site-local state volume. It does not mount host PID, Docker socket, devices, or host filesystems and does not use privileged mode. The Reporter port is not published by default; any external mapping needs a separate source-address/TLS review.

## Server projection, persistence, and UI

Registry is authoritative for Client type, display name, execution location, configured/allowed collectors, targets, and sources. Ingestion and dashboard projection reject unknown identities, mismatched contexts, host data, and unauthorized domains. Virtual browser-facing stats omit `host`, local interfaces, and Physical resource telemetry. Restore validates every configured Virtual collector; restored devices remain offline/stale until a fresh report arrives. Existing device identities and orphan records are retained.

The global device overview groups Physical and Virtual cards. Virtual detail pages show the logical site, Client freshness, execution location, and per-Collector target/source/status but no execution-host hardware/RAID cards. Existing UniFi/RPS panels are reused. Tokens remains Global scope and independent of selected Device. Static frontend tests do not constitute browser rendering or .68 field acceptance.

| Compatibility | Qualification status |
| --- | --- |
| 3.0.1 Physical Client → 3.2 Server | Legacy Physical contract preserved; exact image interop still requires final CI |
| 3.2 Physical Client → 3.2 Server | Same-version authenticated Device v2 and persistence tests |
| 3.2 Virtual Client → 3.2 Server | Registry scope, source context, host-telemetry rejection, projection and restore tests |
| Mixed Collector targets/sources | Config/Registry/restore contracts; real endpoint authentication still needs isolated field testing |
| Production | Not qualified by this branch or local tests |

A Physical-to-Virtual identity transition must stop the old writer and rotate/revoke its credential before activating the Virtual writer. Two processes with the same valid token still constitute concurrent writers; credential rotation is not a distributed lease.

## .68 isolated preview plan

1. Wait for exact-source CI and image qualification of an independently authorized preview Server; this feature PR does not trigger the formal Publisher.
2. On RS820+, use a separate directory, Compose project, bridge, Registry, test token, and state volume. Do not alter production projects or Clients.
3. Configure only the UniFi Collector under a synthetic preview Device ID and Registry target. Verify any real address at the site; do not infer reachability from historical notes.
4. Keep Client online status separate from UniFi target health. Verify TLS pin/SSH host key, target identity, Catalog SKU, port/RPS facts, and diagnostics without placing credentials in Git, artifacts, logs, or reports.
5. Confirm no RS820 host metrics appear in the Virtual overview and Global Tokens is unaffected by device selection.
6. Record PASS/FAIL/NOT_TESTED separately. If routes or authentication are unavailable, preserve an unavailable state rather than fabricating telemetry.
7. After operator acceptance, revoke test credentials and stop the isolated preview. Do not touch the GK50 Physical Client.

## Required checks and rollback

Test Physical-default compatibility; absence of host reads/reports; missing-vs-zero semantics; Registry authorization; independent targets; TLS pin and SSH host-key enforcement; credential separation; Reporter bounds, replay, last-good and restart restore; old state/orphan preservation; dashboard Physical/Virtual/Global scopes; Tokens regression; and independent Client restart behavior. Run gofmt, Go test/race/vet/build, govulncheck, Python, JSON Schema, frontend, Compose, image, and security checks against the exact PR head. Local tests do not replace remote CI, actual containers, or browser/field acceptance.

Each Virtual Client has an independent config, token, state directory, and Compose project. Upgrade by immutable digest after protecting config, Registry, and state. Rollback only the site Client after stopping its Virtual writer; preserve Server state. Never operate Physical and Virtual writers concurrently for the same identity.
