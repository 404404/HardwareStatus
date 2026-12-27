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

## 3.2.2 snapshot tool boundary

The released 3.2.2 images remain pinned to source
`bbed7567d97c584c4b204b91c76ac05db1e43252`. For stopped-writer snapshots use
the separately reviewed post-release snapshot tool from merge
`38dddab4a4b02362db8225297d734b72f5b8a7c3` or a reviewed descendant.
PR #67 fixes a temporary-file scan race. The original errno was not captured;
a live reproduction returned ENOENT. Only recognized vanished temporary files
trigger a bounded full rescan. Unknown paths, permission errors, changed
identities and real aliases remain fail-closed. Verify the tool source
independently of the product image digest.

## Prepare a rollback set

Record the current Server/Client image digests, Compose/configuration revision,
mounts, network/PID/security options, and Device v2 identities. Make a private,
checksummed JSON state snapshot of the complete Server data directory while
avoiding a concurrent write. This includes `stats.json`, `state-v2.json`,
`tokens-state-v1.json`, their `~` backups, Tokens revocation markers, and
quarantined corruption evidence when present. Registry, credentials, TLS
material, and configuration are separate deployment inputs and must be backed
up through their own protected procedure. Retain the old images and matching
configuration until the candidate is accepted.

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

For a Server version transition, freeze all Server state writers first, create
and verify the full JSON state snapshot, deploy the qualified Server while
retaining the existing Physical Client images, and check restored history,
Device IDs/replay generations, Tokens state, persistence health, and natural
reports before considering any Client upgrade. The JSON snapshot covers the
configured state data roots only; Compose, Device Registry, credential files,
legacy mapping, TLS keys/certificates, and Client-local configuration are
separate inputs with their own protected backup procedure. A state snapshot
alone is not a complete deployable rollback set.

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

For installations still on the 3.0 line, do not infer a direct persistent-state upgrade to 3.2 from Device v2 wire compatibility. Follow a separately qualified 3.0→3.1/3.0.1 path where applicable, then use the exact 3.1→3.2 state migration procedure. Any direct older-state migration requires its own exact-version restore/restart qualification; preserve the pre-upgrade snapshot and stop if that evidence is absent.

Keep Virtual identities and Virtual collectors disabled in production for this rollout. UDM UniFi Pull, Lucky Remote API, EasyTier Reporter Push, and mixed Virtual collection remain separately marked NOT_TESTED until their own field qualification is complete. The Virtual Client design may remain in the candidate without enabling those collectors on existing Physical devices.

For database rollback, retain the consistent pre-upgrade snapshot and old immutable images/configuration. A schema version label by itself is not a downgrade guarantee: never assume the old Server can read state written by the new Server unless that exact downgrade is qualified. If it is not, stop writers and restore the captured pre-upgrade state with the old Server/Client set.

## Rollback

### Server rollback

1. Stop the newer Server and every other writer for the same state roots; do
   not start the old Server against the new state.
2. Preserve the failed/newer state as a separate, checksummed snapshot for
   diagnosis. Never overwrite it with the pre-upgrade snapshot.
3. Verify the frozen pre-upgrade snapshot and restore the complete state set
   into an empty target. Do not restore only `stats.json` or only
   `state-v2.json`.
4. Restore the matching old Server image digest, Compose, configuration,
   Device Registry, credentials, legacy mapping, TLS/proxy contract, and
   service ownership from their separately protected backup set.
5. Validate the rendered Compose and restored state/permissions, start the old
   Server, and confirm persistence health, Device identities, replay state,
   history and Tokens state before allowing one matching Client writer.
6. Confirm fresh natural reports and expected diagnostics. If reports were
   accepted after the snapshot freeze point, restoring the old snapshot loses
   those later writes; rollback is not guaranteed lossless.

Do not treat a compatible JSON syntax or `version: 2` marker as proof that a
newer Server can be downgraded. Stop and retain the failed state if the exact
old image/configuration has not been qualified to read the restored snapshot.

### Independent Physical Client rollback (GK50 or RS820+)

If one Client upgrade fails while the Server remains healthy, roll back only
that host:

1. Stop that host's new Client and verify its Device ID has no active writer.
2. Restore that host's recorded prior Client digest, Compose/configuration,
   local collector state and trust material. Keep the same Device ID and its
   authorized Device Token unless rotation is independently required.
3. Start only that host's prior Client, verify its actual image/configuration,
   and wait for fresh natural reports.
4. Leave the other Client and Server untouched. Do not roll back the Server
   unless an independently verified Server incompatibility or state defect
   requires the separate Server rollback procedure above.

Never run old and new Clients concurrently with the same Device ID/token. The
rollback set must identify GK50 and RS820+ separately; a failure on one host
does not authorize changing the other host's writer.

The state format still uses `version: 2`, but that string is not a downgrade
guarantee. The first collection-diagnostics state written after 2.7 is not a
qualified input for an exact pre-change 2.7 Server. Never clear persistence or
replay protection to force a downgrade; use the captured pre-upgrade state.

The snapshot-tool code tests use representative synthetic JSON state, including
Physical identities, history projection, a non-empty Tokens last-good snapshot,
orphan evidence, backups, a revocation marker, and quarantined corruption
evidence. They prove the tool's archive round trip, not a live 3.1-to-3.2
Server migration. No authorized production-state copy was used for this
code-level qualification. Restoring and restarting the exact 3.1 production
dataset on the exact 3.2 image remains a field qualification prerequisite, not
an automated PASS.

## State snapshot and qualification preflight

The tool scopes Server detection to the requested state roots. It resolves
Server persistence paths from command-line flags/environment aliases, then
checks the process root, mount namespace metadata, device/inode ancestry and
file identities. Thus a live Production Server with a demonstrably separate
state tree does not block an isolated Preview operation. Shared, overlapping,
unresolvable, or unreadable paths fail closed. Docker bind mounts are evaluated
through the running process's effective mount namespace; open file descriptors
are supplementary only and are not treated as proof that no writer exists.

Mount identity is not reduced to a raw `stat.st_dev` versus mountinfo
`major:minor` comparison. Btrfs may expose a per-subvolume cooked device from
`stat` that differs from the raw mountinfo device. The tool accepts that
filesystem-specific difference only when the opened directory's `fdinfo`
`mnt_id` selects a unique matching mountinfo record and the selected mount
point reports the same cooked `st_dev`. The configured path and target objects
are still compared by device/inode and ancestry; mount IDs or a filesystem UUID
alone never prove that two state trees are separate. Missing/mismatched
`mnt_id`, inconsistent mountpoint metadata, or an unsupported filesystem
continues to fail closed. `mnt_id` exists in Linux since 3.15, but must be
confirmed on the exact DSM kernel; this code-level compatibility does not
constitute DSM field qualification.

The tool cannot disable a service-manager restart policy, serialize a Container
Manager deployment, or fence arbitrary legacy writers. Before any consistent
inventory, snapshot, or restore, the operator must stop the target Server,
disable its automatic restart, suspend scheduled/redeploy operations, and keep
that lifecycle freeze in force until the command completes. `--lifecycle-frozen`
is an explicit operator attestation, not a substitute for those controls. If
that boundary cannot be maintained, do not perform an apply operation. A
single process scan does not eliminate TOCTOU risk.

The default inventory and create dry-run are metadata-only and explicitly
non-consistent; they do not validate state JSON or establish a recoverable
backup. For example:

```sh
python3 scripts/server_state_snapshot.py inventory \
  --data-dir data=/absolute/path/to/server-data
python3 scripts/server_state_snapshot.py create \
  --data-dir data=/absolute/path/to/server-data \
  --output /absolute/path/inside-a-0700-directory/server-state.tar.gz
```

Metadata inventory reports path, type, size, mode, numeric owner and visible
xattr names only; it may observe a changing tree and is not a snapshot. A full
read-only check requires the same lifecycle freeze and two matching scans:

```sh
python3 scripts/server_state_snapshot.py inventory \
  --data-dir data=/absolute/path/to/server-data \
  --consistent --lifecycle-frozen
```

After the target lifecycle freeze is established, make an actual archive with
both explicit gates:

```sh
python3 scripts/server_state_snapshot.py create \
  --data-dir data=/absolute/path/to/server-data \
  --output /absolute/path/inside-a-0700-directory/server-state.tar.gz \
  --apply --lifecycle-frozen
```

The canonical `state-v2.json` and the derived `<stats-path>.state-v2` are
auto-detected. For any other custom Device v2 persistence filename, pass its
exact path relative to the labeled data root as
`--device-state-file LABEL=RELATIVE_PATH` to consistent inventory and snapshot
creation. Auto-detection refuses noncanonical names rather than guessing. The
selected archive member is recorded in the manifest, so verification and
restore retain the exact identity. For example, use
`--device-state-file data=custom/state.corrupt~` when the state file is
`/absolute/path/to/server-data/custom/state.corrupt~`.

The tool rejects an active writer lock, a Server whose effective state path
shares/overlaps the target, unknown Server paths, incomplete `/proc` visibility,
symlinks, special or unsafe files, malformed state JSON, and overwrites. The
schema-v2 archive is owner-only and records content SHA-256, size, mode, UID/GID,
and all readable xattrs for every entry/root. DSM-native ACL and POSIX ACL metadata
are unsupported and are never converted into Unix mode bits. Metadata inventory
lists visible ACL xattr names and reports `dsm_acl_support: unsupported`. Consistent
snapshot creation refuses recognized DSM/POSIX ACL metadata in the source tree.
Incomplete xattr or permission-metadata inspection fails closed. Verification
rejects an archive containing unsupported ACL metadata before restore writes;
restore checks the existing target parent and any existing empty target before
creating or writing the target. This tool does not invoke `synoacltool` or restore
DSM ACL rules. Do not restore a source or target whose ACL metadata is present or
cannot be inspected. A no-DSM-ACL permission model can be qualified separately
with an isolated DSM fixture that matches UID/GID, Unix modes, ordinary xattrs,
and Server access. That qualification does not change
`DSM_NATIVE_ACL_SUPPORT=UNSUPPORTED` or `DSM_ACL_ROUNDTRIP=UNSUPPORTED`. A change
to a release gate requires separate evidence, independent review, and operator
approval.
Schema-v1 archives are not accepted by the schema-v2 verifier; regenerate them
under the new lifecycle gates. Verify any archive before transfer or restore:

```sh
python3 scripts/server_state_snapshot.py verify \
  --archive /absolute/path/server-state.tar.gz --expected-sha256 <64-lowercase-hex>
python3 scripts/server_state_snapshot.py restore \
  --archive /absolute/path/server-state.tar.gz \
  --expected-sha256 <64-lowercase-hex> \
  --target-dir data=/absolute/path/to/an-empty-target
# Only after reviewing the dry-run, keep the same lifecycle freeze and add:
python3 scripts/server_state_snapshot.py restore \
  --archive /absolute/path/server-state.tar.gz \
  --expected-sha256 <64-lowercase-hex> \
  --target-dir data=/absolute/path/to/an-empty-target \
  --apply --lifecycle-frozen
```

Restore remains a dry-run unless `--apply` is set; apply also requires the
operator lifecycle attestation. It never overwrites a non-empty target. Each
destination must be distinct and non-overlapping, with an existing parent that
is not group/world writable. Keep the target stopped and restart/deploy controls
frozen through restore and ownership/ACL checks. Configuration, Device
Registry, credentials, and legacy mappings are not copied by this data-only
archive and must be handled separately. A snapshot cannot preserve reports
accepted after its freeze point; restoring it may lose those later writes.

For a 3.2 production candidate, source trust is stricter than Preview trust:
the source must be the exact merge commit of a same-repository PR to `3.0`, be
reachable from `3.0`, and have a successful complete `push` CI attempt for that
same SHA on `3.0`. Preview PR-head qualification remains separate. The 3.2
Publisher creates a paired qualification Artifact only after the published
Server and Client validation job succeeds. Before deployment, download that
Artifact from its exact Publisher run and verify it; this checks the GitHub
Artifact digest, exact workflow attempts and required jobs, merged source,
current candidate tags, and live GHCR index → amd64 manifest → config chains.
It is a preflight only; it never deploys:

```sh
PUBLISHER_RUN_ID=<run-id>
SOURCE_SHA=<40-lowercase-hex>
RUN_ATTEMPT=<attempt>
ARTIFACT_NAME="hardwarestatus-3.2-qualification-${SOURCE_SHA}-${PUBLISHER_RUN_ID}-${RUN_ATTEMPT}"
ARTIFACT_ID="$(gh api "repos/404404/HardwareStatus/actions/runs/${PUBLISHER_RUN_ID}/artifacts" \
  --jq ".artifacts[] | select(.name == \"${ARTIFACT_NAME}\") | .id")"
gh api "repos/404404/HardwareStatus/actions/artifacts/${ARTIFACT_ID}/zip" \
  > ./qualification-artifact.zip
GH_TOKEN="$(gh auth token)" python3 scripts/verify_candidate_qualification.py \
  --artifact-id "$ARTIFACT_ID" \
  --artifact-zip "$PWD/qualification-artifact.zip"
```

Use the exact ZIP downloaded from the Artifact endpoint; do not substitute a
copied JSON record or re-created archive. Any missing/failed/cancelled attempt, partial publication,
mixed source pair, tampered record, changed tag, unavailable registry digest,
or missing CI job fails closed. GHCR is not treated as an atomic two-image
transaction. The qualification record is neither a formal release nor a
deployment authorization.

## 3.2.1 paired candidate qualification

Dispatch `Publish HardwareStatus 3.2.1 Candidate` from `3.0` with the full
merged source SHA. The source must be the exact merge commit of a same-repository
PR with a successful full push CI. The protected publish environment controls
package writes. The workflow validates both images, their Registry identities,
SBOMs, vulnerability results and an authenticated smoke with the pinned
production 3.2 Physical Client. Retain the successful run and its
`hardwarestatus-3.2.1-qualification-<sha>-<run>-<attempt>` Artifact.

Download the qualification ZIP from that run and verify it with a GitHub
read token supplied through the environment, never on the command line.

```sh
python3 scripts/verify_candidate_qualification.py --version 3.2.1 \
  --artifact-zip qualification.zip --artifact-id "$ARTIFACT_ID"
```

The verifier checks the Artifact digest and run attempts, exact source CI,
merged PR and live Registry chains. Use only the two digest-pinned references
from the verified record. The default verifier version remains 3.2 for
historical records. Do not deploy local Preview tags.

On RS820, preserve the production Nginx, endpoint, device identities and
credentials. First validate a full stopped-writer snapshot and its permission
model using the existing snapshot tooling. Test migration and restoration on an
isolated copy before starting the new Server. Keep the 3.2 Physical Client
running until its natural reports and persistence are verified. Upgrade only
that Client next, and observe at least five distinct collection times. Keep
the original image references, Compose, configuration and complete snapshot
for rollback. Stop the new Server before restoring the full old state and
starting the old Server. Roll back a failed Client independently. Do not change
GK50, EasyTier or the isolated Virtual Preview as part of this rollout.
