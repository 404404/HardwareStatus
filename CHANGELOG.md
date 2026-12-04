# Changelog

## Unreleased — HardwareStatus

### Proposed for 3.0 (not released)

- Add a fixed generic UniFi gateway collection strategy with optional
  Catalog-verified model adapters; profile values are hints, never hardware
  identity or capability authority.
- Consume the Catalog V2 UDM SE definition and distinguish eMMC, integrated
  SSD, HDD-bay capability, and runtime disk observations without inferring
  HDD installation.
- Keep old UDW/UCG Max profile hints compatible and preserve RC3 RPS, port,
  SMART, and other collector behavior.

These changes remain subject to PR review, full CI, protected candidate
publication, and field qualification. They do not announce a 3.0 release.

### Proposed for 3.0.1 security maintenance (not released)

- Rebuild the paired Server and Client from the reviewed 3.0 baseline with the
  BusyBox security package floor already pinned by the Dockerfiles:
  `busybox`, `busybox-binsh`, and `ssl_client` at `1.37.0-r32` or newer.
- Require runtime package-database verification, SPDX SBOMs, HIGH/CRITICAL
  vulnerability scans, and the existing Device v2 and compatibility gates for
  both images before any candidate is eligible for field qualification.

This is a proposed maintenance candidate only. It is not a published 3.0.1
release, does not move stable/latest, and does not authorize deployment.

### Changed

- Rename the public GitHub repository, source URLs, OCI title metadata, and
  documentation to HardwareStatus while retaining deployed `hermesstatus`
  runtime names, image packages, configuration paths, and protocol headers as
  compatibility contracts.

## Historical — HermesStatus 2.2 Multi-Device

- Add a startup-only manual Server Registry with a strict 16-device limit,
  registry-authoritative display names and no automatic registration or
  discovery.
- Add per-device 256-bit Bearer credentials stored as server-side SHA-256
  digests, current/next rotation slots, a read-only validator and an offline
  provisioning helper.
- Add verified HTTPS device ingestion behind a default-disabled,
  reverse-proxy-only public boundary while retaining explicit Legacy TCP
  mapping and ownership enforcement.
- Add persistence v2, bounded 64-entry orphan retention, multi-device
  `servers[]` projection and a shared Home/Docker/Lucky selector with one fetch
  path and one refresh timer.
- Add synthetic configuration, Compose and TLS proxy examples plus 4-device,
  16-device, 17-device rejection, lifecycle, compatibility, security and
  provenance qualification coverage.
- This is development-only: no production deployment, production secret, tag
  or GitHub Release is included.

## Unreleased — Release D Foundation

- Harden the Server and Client runtime with read-only root filesystems, bounded tmpfs mounts, `no-new-privileges`, and an explicit read-only Server config bind while retaining documented permissions that did not pass isolated removal tests.
- Archive the verified Release C feature and architecture baseline.
- Add release, deployment, upgrade, rollback, troubleshooting, validation, security, and limitation documentation.
- Add CI gates for Go, Python, migration contracts, frontend invariants, Compose, container builds, and repository secrets.
- Protect `2.0` with PR, current-head CI, conversation-resolution, administrator, force-push, and deletion gates; retain `1.0` as the legacy branch.
- Remove merged temporary branches for PRs #2 through #9 after PR, reachability, protection, and dependency checks.
- Record user-confirmed stable weekend operation while keeping the 72-hour and 7-day checkpoints Pending.
- Inventory the transitional `hardware_json`, `docker_json`, and `hermes_json` input compatibility without changing runtime behavior.
- Add consistent OCI build provenance for Server and Client images, including source revision, UTC build time, local validation, and deployment-record guidance.
- Move the default Server stats bind out of the WebUI tree, make its host directory configurable, add non-overwriting migration and persistence validation assets, and sanitize damaged-stats restore diagnostics.
- Complete the production stats migration to `/var/lib/hermesstatus/server`, including restart, down/up, recreation, same-bind rollback, checksums, and protected backups.
- Complete and deploy the Runtime Hardening baseline after isolated permission tests and a host-reboot recovery check.
- Retain the three Legacy JSON-string input fields as compatibility-only parsers with explicit removal gates.
- Archive the HermesStatus 1.0 runtime into a checksummed offline recovery package, remove its containers, network, images, ports, and online directory, and retain the Git `1.0` branch.
- No business feature, data-source, statistical-semantic, or page-layout changes.

## Release C — version pending confirmation

- Added the single-host Home and independent Docker views, responsive dashboard states, profile detail modal, ten-minute automatic refresh, and manual refresh.
- Consolidated browser reads on `/json/stats.json`; page navigation reuses the loaded snapshot.
- Removed Docker command data and presentation across the collection-to-browser path.
- Completed the Release A host/hardware/Docker and Release B Hermes profile foundations; see the [current architecture documentation](docs/ARCHITECTURE.md) for the supported system model.
