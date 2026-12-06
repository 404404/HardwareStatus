# HardwareStatus documentation

[中文文档](zh-CN/README.md) · [Repository](https://github.com/404404/HardwareStatus)

These documents describe the current `2.0` main branch after the 2.7 release
and the first collection-diagnostics work merged in PR #37. They describe
current source behavior. PR #40 carries proposed HardwareStatus 3.0 work; it is
not merged or released by this documentation change. Nothing here replaces
candidate provenance or protected publication requirements.

The canonical product, new deployment resources, and future GHCR packages are
HardwareStatus. Compatibility interfaces remain available during migration;
see [Rename compatibility](RENAME_COMPATIBILITY.md) and the root [README](../README_EN.md).

| Document | Purpose |
| --- | --- |
| [Architecture](ARCHITECTURE.md) | Components, one-projection data flow, identity, diagnostics, and boundaries. |
| [Configuration](CONFIGURATION.md) | Server, Device v2, unified Client, optional collectors, and compatibility names. |
| [Device configuration](DEVICE_CONFIGURATION.md) | Registry identity, credential files, strict config, and reviewed mounts. |
| [Deployment](DEPLOYMENT.md) | Immutable images, upgrade sequence, verification, persistence, and rollback. |
| [Security](SECURITY.md) | Trust boundaries, secrets, TLS/SSH, and least privilege. |
| [Operations](OPERATIONS.md) | Freshness, diagnostics, backup/recovery, and troubleshooting. |
| [Development](DEVELOPMENT.md) | Checks, documentation expectations, and PR workflow. |
| [Rename compatibility](RENAME_COMPATIBILITY.md) | Canonical names, retained aliases, and safe single-writer migration. |
| [HardwareStatus 3.0 integration](HARDWARESTATUS_3.0.md) | Generic UniFi gateway behavior, UDM SE evidence, storage semantics, and compatibility limits for the proposed candidate. |
| [2.8 Candidate publication](CANDIDATE_PUBLICATION_2_8.md) | Exact-SHA source trust, CI gates, immutable images, and protected approval. |
| [EasyTier design](design/EASYTIER_MONITORING.md) | Read-only collection, aggregate/display bounds, and uncertainty. |
| [Hardware design](design/HARDWARE_MONITORING.md) | SMART, filesystems, resource diagnostics, and safe fallbacks. |
| [Client runtime compatibility](design/CLIENT_RUNTIME_COMPATIBILITY.md) | Historical 2.8 Python 3.8 contract, proposed 3.0 Python 3.14/Alpine 3.24 baseline, and DSM qualification boundary. |
| [UniFi design](design/UNIFI_MONITORING.md) | Catalog authority, runtime identity, WAN/port ownership, and read-only transport. |
| [Tokens.ci global module](TOKENSCI_GLOBAL_MODULE.md) | Server-only public-profile collector, privacy boundary, cached API, and Global-scope UI. |
| [Virtual Client 3.2 design](design/VIRTUAL_CLIENT_3.2.md) | Draft per-site Client mode, per-collector targets, Registry authority, dashboard scope, persistence, and preview qualification. |

Keep English and Chinese documents semantically synchronized in one change.
