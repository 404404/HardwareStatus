# HardwareStatus 3.2.1 maintenance notes

Release and deployment qualification are described in [Deployment](DEPLOYMENT.md#321-paired-candidate-qualification).

- Do not infer an old Client version from a missing Physical Registry collector declaration.
- Show Docker daemon runtime availability from fresh, successful Docker observations with valid counts.
- Distinguish explicitly disabled Hermes from unreported, stale and failed collection.
- Preserve compatibility with 3.2 Physical Clients and Registries and keep Virtual telemetry isolated.

No production configuration or credentials are migrated automatically. Declare enabled Physical collectors in the Registry when known. Review the effective Client configuration before changing it.

## Final release and production qualification

- [HardwareStatus v3.2.1](https://github.com/404404/HardwareStatus/releases/tag/v3.2.1) was released from `b22ea0638ef667fea5632111df05a18e840c915e`.
- [Merge CI](https://github.com/404404/HardwareStatus/actions/runs/51957205330) passed. [Publisher](https://github.com/404404/HardwareStatus/actions/runs/51957918894) passed on attempt 1.
- Paired qualification artifact `17916818488` has SHA-256 `a8e0686acf91399a9078c4c42d59e90d9bba1de2faca9f1253b80b8d9fedbd44`.
- Server image `ghcr.io/404404/hardwarestatus-server@sha256:2c65f1ed138b5076959688c1498b7ccd8ce5c181c0d4a41447787d369b2dd050`.
- Client image `ghcr.io/404404/hardwarestatus-client@sha256:d25220a3c6d1417070b524471b9e6966d881ed036b12e89a3857c713c2184464`.
- RS820 production qualification passed with the old 3.2 Physical Client and the new 3.2.1 Client. Five natural reports, persistence, Tokens, device and orphan continuity, and desktop and mobile Chromium checks passed. GK50 remained unchanged. Virtual live qualification remains deferred.
- The candidate verification CLI omitted a `pathlib` import. The same verifier was run with the standard-library module supplied; its checks were unchanged.
