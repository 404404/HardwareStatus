# Operations and troubleshooting

## Interpret the current projection

The Server lifecycle clock determines whether an authenticated Client is online/offline and whether its last accepted report is stale. A restored state remains historical/stale until a new natural report is accepted. Collection success, data freshness, and hardware/service health are separate signals.

For each component, read configuration/enablement, runtime state, collection result, timestamp/freshness, and diagnostics together. A recent `device.received_at` only proves that the Server received a report; it is not evidence that every Collector succeeded in that report.

Diagnostic status values include `available`, `degraded`, `unavailable`, `stale`, `not_reported`, `not_configured`, `not_installed`, `unsupported`, `partial`, and `not_observed`. Use the current API schema as the enum authority. Missing numeric observations are not zero. A valid empty set or an optional component that is unconfigured is not automatically an error. A SMART failure, malformed observation, TLS/SSH identity failure, authentication rejection, or required-transport failure is fault evidence.

## Physical and Virtual scope

For Physical devices, compare accepted collection time, Server receive time, exact image digest/revision, and relevant per-domain diagnostics. Local SMART/filesystem/Docker observations are only available when explicitly configured and correctly mounted.

For Virtual devices, check three independent layers: Client online/freshness; network/target reachability; and each Collector's configured, collection, and stale state. UniFi, Lucky, and EasyTier targets have separate identities and credentials. A remote target outage should remain a scoped module condition, not make the Client exit or cause host telemetry to be substituted. The execution container's resources do not describe the remote site.

## Troubleshooting checklist

1. Confirm the exact Device ID and Registry display name/type; do not use an observed hostname to repair identity.
2. Verify one active Client writer per Device ID and matching digest/revision. Never run old and new instances concurrently with the same identity/token.
3. Check TLS CA/name validation; for UniFi also check the configured certificate pin and SSH `known_hosts`. Do not disable verification.
4. Compare the specific Collector's last attempt/success and diagnostic source/target; do not infer module success from another Collector or the overall receive time.
5. For `not_configured`, verify the config and Registry policy; for `unsupported`, verify platform and mode; for `not_observed`, verify the target/field actually returned evidence; for `stale`, check the relevant collection interval and last successful timestamp.
6. For Tokens Global, distinguish explicit disabled (module absent/endpoint 404) from transient module-discovery/API failure and stale last-good data. Dashboard refresh reads cache only and does not force an upstream request.

Use fixed read-only diagnostics. Do not scan arbitrary networks, execute ad hoc remote commands, change a router/disk setting, or trigger hardware self-tests to explain a dashboard value.

## Snapshot and recovery

Use the reviewed [state snapshot and rollback procedure](DEPLOYMENT.md#state-snapshot-and-qualification-preflight). Metadata inventory is non-consistent and is not a backup. A consistent snapshot/restore requires the target Server stopped, automatic restart and scheduled deploys suspended, no conflicting writers, and the operator lifecycle boundary maintained through completion. `--lifecycle-frozen` is an operator attestation, not a lock or process supervisor. Target paths are checked against other Server state roots; unknown or overlapping paths fail closed.

The archive preserves and verifies UID/GID, mode, and readable xattrs. That alone does not qualify DSM ACL inheritance/permission semantics; actual isolated DSM ACL round-trip must pass before production restoration is qualified. Configuration, Registry, credentials, TLS, and Compose are separate backup inputs. Restoring an older state can lose reports accepted after the snapshot point; retain the newer state separately before rollback.
