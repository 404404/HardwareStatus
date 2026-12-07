# HardwareStatus 3.2 Virtual Client: implementation and qualification guide

This guide documents the implemented Virtual Client contract on the 3.2 candidate branch; it is not a production release or real-target qualification. All example identifiers, credentials, addresses, and keys are synthetic.

## Scope and identity model

One logical site uses one independent Client container and one Device v2 identity. Physical remains the default when `mode` is omitted. Virtual reuses the Python Client lifecycle, existing UniFi API/SSH transports, generic gateway collector, Catalog identity resolver, port/RPS normalization, and Device v2 endpoint.

Virtual uses a dedicated `VirtualExtensionCollector`; it does not instantiate `HostExtensionCollector` or initialize the execution container's hostname, CPU, memory, load, uptime, disk/filesystem, SMART/RAID, network/I/O, process/thread, Docker, or Hermes readers. The Client rejects local-host Collector configuration; the Server independently enforces Registry scope and rejects host fields and unauthorized domains. Missing measurements stay absent/null rather than being represented as observed zero.

Each Collector has its own configured `target_id` and source in `collection_context`; there is no implicit shared `remote_host`. Final Virtual Client field qualification covers **UniFi Pull + EasyTier Push + Lucky Remote API**. Implementation reuses the existing UniFi transports/collector, EasyTier module-scoped Reporter receiver/cache, and Lucky remote API collector. Remote host, remote SMART/Docker, EasyTier network control, SSH tunnels, and centralized multi-site workers remain out of scope.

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

- UniFi-only samples: `config/examples/client-virtual-unifi.example.json` and `config/examples/device-registry-virtual.example.json`.
- Complete three-module synthetic samples: `config/examples/client-virtual-mixed.example.json` and `config/examples/device-registry-virtual-mixed.example.json`. UniFi, Lucky, and EasyTier each bind independently registered targets and credentials.
- Contracts: `schemas/client-config.schema.json`, `client-v2-config.schema.json`, `device-registry.schema.json`, `device-update-v2.schema.json`, `stats-v2.schema.json`, and `persistence-v2.schema.json`.
- Every enabled Virtual Collector needs an explicit target, and the report context must match Registry-authorized collector, target, and source. Virtual reports cannot include `device.hostname` or local host measurements.
- Existing Physical payloads without `client_type` remain Physical for backward compatibility. Device v2 authentication, generation/replay checks, and 3.1 persistence version remain unchanged.

UniFi credentials are materialized by the existing loader as 0600 files in the container's private tmpfs. The Device token is a separate read-only mount. TLS verification, UniFi certificate pinning, and SSH `known_hosts` remain strict; no insecure bypass is supported. Synthetic values in examples must be replaced through a protected operator process, not committed.

## EasyTier Reporter (optional)

The one-shot Reporter is a module-only channel, not a Device v2 Client. It invokes only the fixed read-only EasyTier CLI path and fixed `127.0.0.1:15888` RPC. The reference Reporter uses normal CA/hostname-verified HTTPS and a separate bearer token; it does not load or present a client certificate. Receiver-side `client_ca_file` optionally enables mTLS for a different Reporter implementation that explicitly supports client certificates, and must remain unset for this reference Reporter. The receiver is scoped to one site/source, enforces bounds and timestamp order/replay checks, and atomically retains last-good data. It exposes no GET or configuration API.

See `schemas/easytier-reporter.schema.json` and the synthetic `config/examples/easytier-reporter.example.json`. Runtime enforces `stale_seconds >= interval_seconds`. Reports omit network secrets, tokens, command lines, stderr, and raw configuration. The receiver `listen_host` is an address assigned inside the Client container (the example bridge assigns `172.30.68.2`); Compose publishes it separately on the host using an explicit `REPORTER_HOST_BIND_IP`. Never bind the host-published address from inside a bridge container. Receiver bind validation accepts only RFC1918 or `100.64.0.0/10` IPv4 addresses. Never reuse a Device token as a Reporter token.

`deploy/compose/client-virtual.example.yml` is the three-module Preview Compose example. It demonstrates a dedicated bridge/subnet, fixed container receiver address, explicit host-side port binding, read-only root filesystem, dropped capabilities, no-new-privileges, bounded tmpfs, and a site-local state volume. Check subnet overlap before use. It does not mount host PID, Docker socket, devices, or host filesystems and does not use privileged mode. Limit the host-side publish address and firewall access to the intended Reporter sources.

The synthetic config keeps trust and credentials independent: Device v2 token is a separate read-only secret file; Server HTTPS uses its own CA; UniFi has its own API pin plus SSH `known_hosts`/credential; Lucky has a separate API token and CA; EasyTier Push uses verified server-side HTTPS plus a separate Reporter token. The default reference Reporter does not present a client certificate. Receiver-side `client_ca_file` is an optional mTLS mode only for a separately implemented Reporter that supports client certificates; do not enable it with the reference Reporter. All checked-in values are placeholders, not usable credentials. Never copy a production credential into Preview or reuse one token across these channels.

## Server projection, persistence, and compatibility

Registry is authoritative for Client type, display name, execution location, configured/allowed collectors, targets, and sources. Ingestion and dashboard projection reject unknown identities, mismatched contexts, host data, and unauthorized domains. Virtual browser-facing stats omit `host`, local interfaces, and Physical resource telemetry. Restore validates every configured Virtual collector; restored devices remain offline/stale until a fresh report arrives. Existing device identities and orphan records are retained.

| Compatibility | Qualification status |
| --- | --- |
| 3.0.1 Physical Client → 3.2 Server | Legacy Physical contract preserved; PR CI runs a pinned-image authenticated smoke, while the exact release candidate still needs its own CI and image qualification |
| 3.2 Physical Client → 3.2 Server | Same-version authenticated Device v2 and persistence tests |
| 3.2 Virtual Client → 3.2 Server | Registry scope, source context, host-telemetry rejection, projection and restore tests |
| Mixed Collector targets/sources | Config/Registry/restore contracts; real endpoint authentication still needs isolated field testing |
| Production | Not qualified by this branch or local tests |

A Physical-to-Virtual identity transition must stop the old writer and rotate/revoke its credential before activating the Virtual writer. Two processes with the same valid token still constitute concurrent writers; credential rotation is not a distributed lease.

## Dashboard

The overview groups Physical and Virtual device cards. Virtual detail pages show logical site identity, Client freshness, execution location, and per-Collector target/source/status, but no execution-host hardware or RAID cards. Existing UniFi, port, and RPS projections are reused. Tokens remains Global scope and independent of the selected Device. Static frontend tests do not constitute real browser rendering or .68 field acceptance.

## State, upgrade, and rollback

Each Virtual Client has its own read-only config, separate token file, local state volume, and Compose project. Upgrade by immutable image digest after backing up config, relevant Registry changes, and state. A Virtual Client rollback must not delete the Server's Device v2 state. If a local Reporter cache schema changes, use its own schema and backup procedure.

Before switching an identity back to Physical, stop the Virtual writer and revoke/rotate its credential before restoring the Physical writer. Never let both write the same Device ID concurrently. First-time Preview uses a dedicated test Device ID/token, synthetic integration credentials, and independent Registry/persistence; it must not contact production 21443 or report under a production identity. Revoke Preview credentials and stop the isolated Preview before removing its test data.

## Isolated Preview and final field qualification

1. Wait for exact-source CI and isolated image qualification to produce `3.2-preview-<full-source-sha>` Server/Client artifacts. This identity is for Preview only and is not a formal Publisher input or release tag.
2. On RS820+, use a separate directory, Compose project, bridge, config, state volume, test Registry, and test credentials. Do not alter production projects or Clients.
3. Configure the three modules under a synthetic Preview Device ID: UniFi Pull to its registered gateway, Lucky Remote API to its separately registered target, and EasyTier Push to the site/source-scoped TLS Reporter. Verify target addresses and trust material at the site; do not infer reachability from historical notes.
4. Keep Client online status separate from UniFi target status. Verify TLS pin, SSH host key, ports, identity, Catalog SKU, the relevant 11/20-port projection, and RPS only if observed. Never place real credentials in Git, artifacts, logs, or reports.
5. Confirm the Virtual overview shows no RS820 host hardware metrics, device navigation behaves correctly, and Global Tokens is unaffected by device selection.
6. Record PASS/FAIL/NOT_TESTED separately for **UniFi Pull**, **EasyTier Push**, and **Lucky Remote API**. Perform actual .68 connectivity, browser visual acceptance, and status checks in the target environment. If routing or credentials are unavailable, preserve `unavailable`; do not fabricate data.
7. After operator acceptance, revoke test credentials, stop the isolated Preview, retain the qualification record, and do not touch the GK50 Physical Client.

## Qualification checklist

Test Physical-default compatibility; absence of host reads/reports; missing-vs-zero semantics; Registry authorization; independent targets; TLS pin and SSH host-key enforcement; credential separation; Reporter bounds, replay, last-good and restart restore; old state/orphan preservation; dashboard Physical/Virtual/Global scopes; Tokens regression; and independent Client restart behavior. Run gofmt, Go test/race/vet/build, govulncheck, Python, JSON Schema, frontend, Compose, image, and security checks against the exact PR head. Local tests do not replace remote CI, actual containers, or browser/field acceptance.

Each Virtual Client has an independent config, token, state directory, and Compose project. Upgrade by immutable digest after protecting config, Registry, and state. Rollback only the site Client after stopping its Virtual writer; preserve Server state. Never operate Physical and Virtual writers concurrently for the same identity.
