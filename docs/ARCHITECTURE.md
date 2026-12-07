# Architecture

HardwareStatus is a read-only observability system with one Server-owned browser projection. The public project and canonical image/config names are HardwareStatus; retained `hermesstatus` paths and protocol inputs are compatibility interfaces.

```text
Physical host inputs ───────────────→ Physical Python Client ─┐
UniFi API/SSH / Lucky remote API ───→ site-scoped Client ──────┼─→ Go Server
EasyTier node ─→ HTTPS Reporter Push ─────────────────────────┘    │
                                                                  ├─ Registry + auth/replay checks
Tokens.ci public profile ─→ optional background cache collector ─┤
                                                                  ↓
                                                JSON persistence → Web UI/API
```

The Device v2 and EasyTier Reporter endpoints are separate contracts and identities. The browser reads the Server projection/cache; it does not directly poll collectors or Tokens.ci.

## Physical and Virtual clients

Physical remains the default when Client `mode` is absent. Its host collectors observe only configured sources and approved mounts/devices. Optional integrations are isolated so a failure in one component does not reclassify the Client lifecycle or suppress unrelated observations.

Virtual is one independent Client process/container per logical site and Device v2 ID. Its runtime does not initialize or report execution-host hostname, CPU, memory, load, uptime, filesystem, SMART/RAID, network/I/O, process/thread, Docker, or Hermes data. Registry policy, not a Client claim, determines the device type and permitted collection scope.

Virtual does not imply one shared remote host. Each enabled Collector binds its own Registry-authorized target and source:

| Collector | Current source modes | Typical boundary |
| --- | --- | --- |
| UniFi | `remote_api`, `remote_ssh` | Fixed read-only controller/device transport; verified runtime identity and Catalog control static capabilities. |
| Lucky | `remote_api` (Virtual); local API for Physical | Fixed HTTPS target, strict TLS, independently scoped credentials. |
| EasyTier | `push` (Virtual); fixed local CLI for Physical | Separate site/source-scoped HTTPS Reporter and bearer credential. |
| Host / filesystem / SMART / Docker / Hermes | Physical only | Not valid Virtual telemetry domains. |

Remote timeout, TLS/SSH identity failure, and authentication failure stay scoped to that target and Collector. They do not terminate the Client loop; retry follows that Collector's schedule. An unavailable route never authorizes fabricated telemetry.

## Identity, target, and data ownership

| Concept | Authority | Meaning |
| --- | --- | --- |
| Logical device/site | Registry `id`, `display_name` | Dashboard identity and Device v2 credential subject. |
| Client type | Registry `client_type` | Physical/Virtual classification; client report cannot change it. Missing type on legacy Physical records remains compatible. |
| Execution location | Registry/report context | Where a Virtual Client runs; not the observed site's hardware identity. |
| Observed object | Per-Collector `target_id` | Exact pre-registered gateway/service/node; never inferred from name, IP, or online status. |
| Source | Per-Collector `sources` | For example UniFi `remote_api`, Lucky `remote_api`, EasyTier `push`. |
| Credential | Separate per-device, API, SSH, or Reporter secret | Credentials are not interchangeable across channels. |

The Server validates report mode, target/source context, authorized collectors, identity, and fields against the Registry. Virtual reports cannot contain host identity or Physical host measurements. Missing numeric measurements remain absent/null; they are not converted to observed zero.

Device v2 uses TLS, per-device credentials, generation/replay checks, and a Server lifecycle clock. Accepted state writes are atomic. Invalid, stale, conflicting, or unauthorized reports do not replace the last accepted state. Restored data is diagnostic history and remains stale/offline until a new natural report is accepted.

## Collection and status semantics

The following signals must not be conflated:

| Signal | Meaning |
| --- | --- |
| Device lifecycle | Authenticated Client seen by Server lifecycle rules. |
| Collector configuration | Enabled/configured, disabled/not configured, not installed, or not applicable under the authoritative mode. |
| Runtime/target state | Whether the Client process or an observed remote target has a confirmed runtime state. |
| Collection result | Domain-specific success, partial result, failure/unavailable, unsupported, not observed, or stale. |
| Freshness | Whether the relevant observation remains within its own collection policy. |
| Health | Hardware/service/network interpretation; successful collection does not imply healthy hardware. |
| Diagnostics | Bounded resource/source/field evidence attached to the current projection. |

Diagnostic status values are defined by the current schema (including `available`, `degraded`, `unavailable`, `stale`, `not_reported`, `not_configured`, `not_installed`, `unsupported`, `partial`, and `not_observed`). They are not substitutes for device lifecycle. A legal empty set, optional unconfigured component, or valid partial reading is not automatically a Client failure.

## Server projection and APIs

The Server validates Device v2 extensions, persists accepted device state, and produces `/json/stats.json`, the shared input for device pages and component Diagnostics. Global Tokens.ci has its own optional background collector, persistence envelope, module discovery and cached API. Browser refresh reads the cache and never triggers an upstream Tokens.ci request.

| Endpoint | Use / boundary |
| --- | --- |
| `GET /api/health` | Process and independent persistence health. HTTP 200 alone does not prove state files are writable. |
| `GET /api/schema`, `GET /api/openapi.json` | Runtime API contract description. |
| `GET /json/stats.json` | Normalized device/dashboard projection. |
| `POST /api/v2/device-updates` | Authenticated Device v2 ingestion over the configured trusted transport. |
| `GET /json/global/modules.json`, `GET /json/global/tokens.json` | Enabled Global modules and cached Tokens state; Tokens returns 404 when explicitly disabled. |
| `POST /api/v1/reports/easytier` | Optional scoped EasyTier Reporter endpoint on the Client receiver, with its independent token and TLS contract. |

Server administration endpoints use the admin credential and are not browser tokens. The Server does not read the Client Docker socket, raw Client config, collector credentials, raw EasyTier output, or raw UniFi responses.

## UniFi authority

The Client uses fixed read-only transports and generic normalization. A configured profile is a hint, never hardware identity. Runtime identity must be resolved against the frozen Catalog before model-specific adapters/static capabilities are selected. Unknown or ambiguous identity does not acquire guessed static capabilities. Port, WAN/uplink, RPS peer, storage, power, and model observations remain associated with their verified device/resource identity.

## Explicit exclusions

HardwareStatus is not a remote shell, network scanner, automatic-registration service, configuration manager, fan/PWM controller, alerting service, time-series database, or arbitrary command/path runner. Virtual mode does not implement remote host, SMART, Docker, SSH tunneling, or centralized multi-site scheduling.
