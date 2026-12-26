# HardwareStatus

**3.2.1 maintenance development** corrects component configuration, Docker runtime and disabled Hermes status display. See the [3.2.1 maintenance notes](docs/RELEASE_NOTES_3.2.1.md). The production baseline remains 3.2. The maintenance release is unpublished.

[中文 README](README.md) · [中文 documentation](docs/zh-CN/README.md) · [English docs](docs/README.md) · [GitHub](https://github.com/404404/HardwareStatus)

HardwareStatus is a self-hosted, multi-device status and hardware observability system. Python Clients collect only explicitly authorized local or remote observations; the Go Server validates Device v2 reports, persists JSON state, and serves a read-only dashboard. The Server Registry and strict configuration define identity, collection sources, and data ownership.

> **3.2 documentation-freeze candidate (not released):** this branch contains Physical and Virtual Client modes, component-status overview, EasyTier Reporter Push, Lucky Remote API, and the Tokens.ci Global page. No 3.2 candidate image has been published as of this documentation-freeze baseline. Deployment still requires protected qualification of the exact source and paired images plus applicable field acceptance. Screenshots below use isolated synthetic data; they are not production or field evidence.

## What it does

- **Physical Client** collects enabled host, filesystem, SMART/RAID, Docker, and Hermes observations, plus configured Lucky, EasyTier, and UniFi data, at the host boundary. A Device ID must have only one active writer.
- **Virtual Client** runs as one independent Client container and Device v2 identity per logical site. It does not attribute the container host's CPU, memory, disk, Docker, or other local telemetry to the remote site. Registry-authorized Virtual collectors may each use their own target and source.
- **Remote collection modes:** UniFi uses fixed API/SSH transports; Lucky can use a fixed-policy remote HTTPS API; EasyTier can deliver a read-only snapshot through a separate HTTPS Reporter Push channel. Targets, credentials, timeouts, and failures remain scoped per source.
- **Read-only dashboard:** Physical and Virtual device groups, plus applicable Home, Hardware, UniFi, Docker, Lucky, EasyTier, and Diagnostics views. Runtime status, collection status, freshness, and device health are distinct signals.
- **Tokens.ci Global module:** an optional Server-side cache of a public profile, not a Client collector or per-device aggregate. It is disabled by default. When enabled, readers of the existing Dashboard JSON endpoints can see the selected public account's statistics.
- **Identity and compatibility:** Device v2 TLS, per-device credentials, Registry-authoritative names, replay protection, and persistence; legacy Physical reports remain covered by the compatibility contract.

## 3.2 interface (synthetic data)

These are real Chromium renders from the isolated fixture in PR #61 CI. The sample contains six Physical and six Virtual devices and synthetic Tokens statistics; it makes no request to production or tokens.ci. See the [screenshot notes](docs/README.md#hardwarestatus-32-browser-captures) for the CI Artifact and SHA-256 values.

![HardwareStatus 3.2 Physical and Virtual overview using synthetic data](docs/images/3.2/dashboard-six-each-1920.png)

## Architecture

```text
local Physical hosts ─┐
remote UniFi/Lucky ───┼→ independent Python Client / HTTPS Reporter
                     │                    ↓ Device v2 / scoped report
                     └──────────────→ Go Server + Registry + JSON persistence
                                                ↓
                                  /json/stats.json · Web UI
                                                ↑
                                  optional Tokens.ci cache collector
```

Virtual Client execution location is not the observed object. Every Collector must use its registered target/source. The Server rejects Virtual reports with unauthorized domains or local-host telemetry. HardwareStatus is not a remote shell, arbitrary command runner, network scanner, device-configuration manager, alerting service, or time-series database.

## Quick start

1. Choose an approved 3.2 paired candidate from the [deployment and recovery guide](docs/DEPLOYMENT.md), and pin both Server and Client to the OCI digests recorded for that candidate. Do not substitute `latest`, a version tag alone, or an unqualified local build.
2. Prepare the Server Registry, Client JSON, and separate credential files from the [configuration examples](config/examples/). Validate configuration and render Compose first; enabled collectors, targets, and sources must match the Registry contract.
3. Start or upgrade the Server first, then switch Clients one at a time. Verify image revisions, TLS, single-writer state, persistence health, and multiple natural reports before proceeding.

Starting points: [`deploy/compose/server.example.yml`](deploy/compose/server.example.yml), [`deploy/compose/client-linux.example.yml`](deploy/compose/client-linux.example.yml), and [`deploy/compose/client-virtual.example.yml`](deploy/compose/client-virtual.example.yml). They contain placeholders and require a protected site-specific review; they are not production-ready Compose files.

## Documentation

- [Architecture](docs/ARCHITECTURE.md) · [Configuration](docs/CONFIGURATION.md) · [Device configuration](docs/DEVICE_CONFIGURATION.md) · [Unified Client config](docs/UNIFIED_CLIENT_CONFIG.md)
- [Deployment, upgrade, and recovery](docs/DEPLOYMENT.md) · [Security](docs/SECURITY.md) · [Operations and troubleshooting](docs/OPERATIONS.md)
- [Virtual Client 3.2 design and qualification boundary](docs/design/VIRTUAL_CLIENT_3.2.md) · [Tokens.ci Global](docs/TOKENSCI_GLOBAL_MODULE.md)
- [3.2 Release Notes draft (unreleased)](docs/RELEASE_NOTES_3.2.md) · [Documentation index and screenshots](docs/README.md)

## API and data contracts

Primary read endpoints are `GET /api/health`, `GET /api/schema`, `GET /api/openapi.json`, `GET /json/stats.json`, and Global module `GET /json/global/modules.json` and `GET /json/global/tokens.json`. Device v2 ingestion uses authenticated `POST /api/v2/device-updates`; the EasyTier Reporter receiver uses its separate authenticated `POST /api/v1/reports/easytier`. Server administration endpoints require the Server admin credential; never send that credential to the browser. `schemas/` and the runtime OpenAPI document are authoritative for exact contracts.

A missing observation is not numeric zero. Device online/offline, Collector configuration, success/failure, partial availability, stale, unsupported, and not-observed states are separate fields; one report receive time does not prove every Collector succeeded.

## Platforms, security, and compatibility

- Published-image qualification currently targets exact `linux/amd64` OCI digests and checks revision, Catalog identity, SBOM, Trivy HIGH/CRITICAL gate, and actual-image smoke. Other CPU architectures require separate qualification.
- Physical Clients target Linux and Synology DSM, subject to platform-specific Collector support, host mounts, and permissions. A macOS/Windows value accepted by the configuration schema does not mean full collection support or qualification.
- Virtual Client is a single-site container process and does not default to host PID, Docker socket, `SYS_RAWIO`, device nodes, or privileged mode. Its real-target field qualification is separate from the Physical release track; do not call Virtual production-ready before it passes.
- Keep strict TLS verification, UniFi certificate pinning, SSH `known_hosts`, and least privilege. Repair trust configuration instead of disabling validation.
- `HERMESSTATUS_*`, historical paths, and protocol compatibility remain available; new deployments should prefer `HARDWARESTATUS_*` and canonical HardwareStatus paths. Compatibility never permits concurrent writers for the same identity.

## License

[MIT License](LICENSE)
