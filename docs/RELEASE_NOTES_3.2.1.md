# HardwareStatus 3.2.1 maintenance notes

Release and deployment qualification are described in [Deployment](DEPLOYMENT.md#321-paired-candidate-qualification).

- Do not infer an old Client version from a missing Physical Registry collector declaration.
- Show Docker daemon runtime availability from fresh, successful Docker observations with valid counts.
- Distinguish explicitly disabled Hermes from unreported, stale and failed collection.
- Preserve compatibility with 3.2 Physical Clients and Registries and keep Virtual telemetry isolated.

No production configuration or credentials are migrated automatically. Declare enabled Physical collectors in the Registry when known. Review the effective Client configuration before changing it.
