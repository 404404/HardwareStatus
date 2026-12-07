# Security

HardwareStatus is designed for read-only observation. New deployments use `HARDWARESTATUS_*`; compatible `HERMESSTATUS_*` inputs remain accepted, and conflicting aliases fail closed. Existing paths and deployment artifacts remain compatibility inputs, not authorization to broaden access.

## Identity, scope, and credentials

Device v2 uses HTTPS/TLS and a per-device bearer credential; the Server stores a credential digest rather than the raw token. The Registry owns device ID, display name, client type, enabled collectors, and for Virtual devices the permitted target/source set. A report cannot self-promote Physical to Virtual or add a collector target. Old Physical reports without the new type context remain compatible under the existing contract.

Keep Device token, Server admin token, UniFi API key/password, Lucky token, EasyTier Reporter token, TLS keys, CA private keys, and SSH credentials in separate protected files or the designated secret manager. Do not put secrets in source, command arguments, environment diagnostics, labels, report payloads, logs, fixtures, screenshots, or public issue text. Never reuse Device token as Reporter or integration credential.

Tokens.ci is an optional Server-side public-profile cache. When enabled, its selected public account statistics are readable by anyone allowed to read existing Dashboard JSON endpoints. It does not read Tokens CLI credentials, OAuth sessions, or local AI sessions. Treat enabling as a deliberate data disclosure; do not send the Server admin token to the browser.

## Transport and remote targets

- Device v2, Lucky Remote API, and EasyTier Reporter HTTPS require normal certificate/hostname verification. Use the appropriate CA where necessary; do not use `verify_tls: false`, `curl -k`, or ignore certificate errors.
- UniFi API additionally verifies the configured TLS certificate pin; UniFi SSH strictly checks the pinned/managed `known_hosts` entries. Key or certificate rotation must be reviewed, not silently accepted.
- The reference EasyTier Reporter authenticates with its separate bearer token over verified server TLS and does not present a client certificate. Optional receiver-side mTLS is for a different Reporter implementation that supports client certificates; do not configure it as though the reference Reporter supported mTLS.
- Each Virtual Collector has an independent target, source, credential, timeout, and diagnostic state. A remote timeout or authentication error is module-scoped and must not cause an unbounded restart loop or fabricated data.

Collectors use fixed allowlisted sources and bounded inputs. No arbitrary command, path, target URL, redirect, host scan, network scan, SSH tunnel, remote configuration change, fan/PWM control, or general Docker API is exposed. HardwareStatus does not install keys on observed systems.

## Runtime and filesystem boundaries

Do not use privileged containers, `SYS_ADMIN`, full `/dev`, broad host-root mounts, or an unrestricted Docker socket. Physical collection uses reviewed read-only mounts and only necessary device/capability grants. Virtual Client must not receive host PID, Docker socket, SMART devices, or host filesystem mounts. The EasyTier Receiver binds an address inside its own container/network namespace; Compose host publication is configured separately and restricted to intended sources.

Keep the Server root filesystem read-only and write only to its dedicated data directory. Configuration and secret files are read-only mounts with restrictive ownership/modes. State snapshots contain data only; Registry, credentials, TLS materials, Compose and configuration require separately protected backups.

## Status and incident handling

Online/offline lifecycle, Collector enabled/configured state, runtime/target state, collection result, freshness, and hardware health are separate signals. `not_configured`, `not_installed`, `unsupported`, `not_observed`, `unavailable`, `partial`, and `stale` are not interchangeable. Missing numeric data is not zero. A successful collection does not prove the device or remote service is healthy.

Deploy only exact immutable Server/Client digests that passed source trust, compatibility, runtime, SBOM, vulnerability and required field gates. A README, schema-valid config, unit test, synthetic browser screenshot, or HTTP 200 alone is not release qualification. Keep production, Preview and test IDs, credentials, Registries and writable state isolated.

## Reporting vulnerabilities

Do not include secrets or live infrastructure identifiers in a public issue. Use the private maintainer/security channel with the smallest sanitized reproduction.
