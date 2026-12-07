# Deployment

Deploy only immutable GitHub-CI images from a recorded candidate. New candidate
packages use the canonical HardwareStatus namespace:

```yaml
image: ghcr.io/404404/hardwarestatus-server@sha256:<approved-server-digest>
image: ghcr.io/404404/hardwarestatus-client@sha256:<approved-client-digest>
```

Do not replace these with `latest`, a broad version tag, or a local build.
Before any change, verify each image OCI revision equals the approved source
SHA. For a Client with UniFi support, also verify the recorded Catalog revision
and bundle hash.

## Prepare a rollback set

Record the current Server/Client image digests, Compose/configuration revision,
mounts, network/PID/security options, and Device v2 identities. Make a private,
checksummed copy of the Server state file and its `~` backup while avoiding a
concurrent write. Retain the old images and configuration until the candidate
is accepted.

Do not share writable Server state between qualification and production
projects. Preserve existing read-only mounts, tmpfs, device mappings, TLS/SSH
material, and the single-writer identity contract.

Keep the Server root filesystem read-only and mount its dedicated writable
state directory at `/app/data`. Set both
`HARDWARESTATUS_STATS_PATH=/app/data/stats.json` and
`HARDWARESTATUS_PERSISTENCE_PATH=/app/data/state-v2.json`; do not write the
stats projection under `/app/web`. Startup verifies that the stats directory
supports atomic writes. A failure of the legacy stats projection is reported
separately and does not prevent an independent Device v2 state write.
`GET /api/health` reports HTTP/Agent process availability separately from
`persistence.stats` and `persistence.device_v2_state` (`not_yet_checked`, `ok`,
`error`, or `not_configured`); an HTTP 200 is not proof that either file was
written.

## Normal sequence

1. Validate the rendered Compose configuration without starting containers.
2. Update/recreate the Server using only the approved image reference; verify
   image digest/revision, health, dashboard, and stats while the old Client
   remains the sole writer.
3. Stop the old Client for one Device v2 identity and confirm no Client writer
   remains for that identity.
4. Recreate only that Client with the matching immutable image. Confirm the
   intended digest/revision, `restart_count=0`, and exactly one writer.
5. Observe natural Client reports; do not count browser refreshes or Server
   reads as collection cycles. Verify online/non-stale lifecycle, enabled
   component freshness, and relevant resource diagnostics.

For a controlled Server restart, verify restored state is diagnosed as stale
until a natural new report is accepted. Do not manufacture failures on live
hardware merely to exercise a diagnostic branch.

## Synology DSM

The DSM host normally needs only the Client image. The operator edits only the
image reference in the existing Compose service after preserving its current
configuration and state. Keep host network/PID mode, read-only rootfs, bounded
tmpfs, reviewed device mappings, and protected token/configuration mounts. Do
not run an old and new Client concurrently with the same Device v2 token.

Use the templates in `deploy/compose/` as a reviewed starting point, not as a
reason to broaden mounts or privileges.

## HardwareStatus 3.2 Physical production qualification

Qualify the existing Physical Server/Client rollout as its own release track. Real-target Virtual Client field qualification is a separate status and is not a prerequisite for this Physical rollout. Do not mark the Virtual field track PASS based on automated tests or a Physical deployment.

The 3.2 production candidate remains blocked until all of these pass: the exact reviewed PR source has the full required CI; the protected candidate-publish environment approval is granted; immutable Server and Client image digests pass provenance, compatibility, runtime, SBOM, and HIGH/CRITICAL security gates; migration, restore, restart persistence, API/UI/Tokens, and existing Physical Collector regression checks pass; and the operator has a consistent pre-upgrade backup plus a tested rollback set. Confirm the 3.1 Server accepts current 3.0.1 Physical reports before upgrading Server alone. Upgrade one writer at a time, preserving each Device ID, token, configuration, trust material, and data directory; require at least five distinct natural reports after each Client upgrade.

Keep Virtual identities and Virtual collectors disabled in production for this rollout. UDM UniFi Pull, Lucky Remote API, EasyTier Reporter Push, and mixed Virtual collection remain separately marked NOT_TESTED until their own field qualification is complete. The Virtual Client design may remain in the candidate without enabling those collectors on existing Physical devices.

For database rollback, retain the consistent pre-upgrade snapshot and old immutable images/configuration. A schema version label by itself is not a downgrade guarantee: never assume the old Server can read state written by the new Server unless that exact downgrade is qualified. If it is not, stop writers and restore the captured pre-upgrade state with the old Server/Client set.

## Rollback

Rollback is a versioned set, not simply stopping the new Client:

1. Stop the newer Client and confirm the identity has no writer.
2. Stop the newer Server.
3. Restore the matching prior Server/Client images, Compose/configuration, and
   the pre-upgrade state plus its `~` backup.
4. Validate Compose, start the prior Server, then start the matching Client.
5. Confirm one writer, fresh accepted reports, and expected diagnostics.

The state format still uses `version: 2`, but that string is not a downgrade
guarantee. The first collection-diagnostics state written after 2.7 is not a
qualified input for an exact pre-change 2.7 Server. Never clear persistence or
replay protection to force a downgrade; use the captured pre-upgrade state.
