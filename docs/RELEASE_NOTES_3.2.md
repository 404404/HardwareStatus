# HardwareStatus 3.2 — Release Notes (draft)

**Status: unreleased candidate.** This document summarizes the accumulated product changes since the last formal release baseline (2.7), with the current 3.2 scope distinguished from earlier 3.0, 3.0.1, and 3.1 qualification records. It is not a release announcement. No publication date, formal tag, candidate digest, or Publisher run is assigned here. Final release identity must be added only after the protected Publisher completes.

## Highlights

- Preserve the single-device Physical Client model while adding an explicit Registry-governed Virtual Client mode, one independent Client process and Device v2 identity per logical site.
- Add Global-scope Tokens.ci usage observation as an optional Server background collector; it is independent of device selection and does not read local AI sessions or Tokens CLI credentials.
- Expand collection diagnostics so process lifecycle, component configuration, target/runtime state, collection result, freshness, and hardware health are represented separately.

## UI / UX

- Group overview cards into Physical and Virtual sections with responsive, bounded card layouts and component runtime/collection status.
- Give Virtual sites separate detail context without showing the Client execution host's CPU, memory, disk, RAID, or Docker as site telemetry.
- Keep Tokens as a Global page, preserve the selected device when entering/leaving Global scope, and show cached status, freshness, and unknown values without zero-filling.
- Add compact Today/all-time token counts with exact-value tooltips, 7/30/90-day views, and model/client distribution. Client grouping does not infer a submitting device ID.
- Add browser navigation and responsive-layout behavior covered by synthetic CI browser tests. Screenshots in this PR use synthetic fixtures, not production data.

## Server

- Validate Physical/Virtual type and Virtual collection context against the Server Registry rather than trusting Client claims.
- Bind each Virtual Collector to its independently authorized target and source; reject host telemetry and unauthorized domains from Virtual reports.
- Retain Device v2 identity, per-device authentication, replay protection, JSON persistence, orphan history, and old Physical payload compatibility.
- Keep Tokens.ci in a separate optional Server configuration, background worker, cached API, and account-bound persistent snapshot. Disabled remains the default for new deployments.
- Provide scoped, bounded EasyTier Reporter HTTPS reception with independent credentials, replay/order checks, and atomic last-good persistence.

## Physical Client

- Keep omitted `mode` compatible with Physical behavior and retain existing host, filesystem, SMART/RAID, Docker, Hermes, Lucky, EasyTier, and UniFi collection paths according to explicit configuration and least-privilege mounts.
- Make component status evidence-specific; a recent device report alone does not imply every Collector succeeded.
- Keep secrets file-backed and keep Hardware/Virtual scope boundaries enforced in configuration and runtime.

## Virtual Client

- Add an explicit Virtual runtime that does not initialize or report execution-container host metrics or host-only collectors.
- Support independent per-Collector target/source configuration rather than one implicit shared remote host.
- Implement the current intended Virtual integration set: **UniFi Pull**, **Lucky Remote API**, and **EasyTier Reporter Push**. The three modes are code/schema/automation scope; actual target qualification must be recorded separately per integration.
- Keep remote failures scoped and retryable; an unreachable site or target must not terminate the Client or be replaced with fabricated/local host data.

## Collectors

- Preserve fixed-source, read-only collection and bounded inputs. There is no arbitrary command, path, target URL, network scanning, or remote configuration operation.
- Separate source identity, observed target, execution location, and logical site throughout Registry validation, report context, persistence, diagnostics, and Dashboard projection.

## UniFi

- Reuse the existing API/SSH transports, generic gateway strategy, Catalog identity resolver, RPS and port normalization for Virtual targets.
- Keep TLS verification, API certificate pinning, SSH `known_hosts`, and verified Catalog identity requirements. Unknown or ambiguous hardware identity does not gain model-specific static capabilities.

## EasyTier

- Add a one-shot Reporter path using a fixed read-only CLI/RPC contract and a separate HTTPS receiver credential; it is not a Device v2 Client.
- Keep reports bounded and site/source-scoped, reject replay/out-of-order data, retain last-good state, and distinguish stale from Client offline.
- The reference Reporter uses server-authenticated HTTPS and a bearer token; it does not present a client certificate. Receiver mTLS is not part of the reference Reporter contract.

## Lucky

- Add Virtual remote API collection through a fixed HTTPS policy, target identity, independent credentials, and strict TLS verification. Remote API failure remains scoped to Lucky.

## Tokens

- Keep the optional public Tokens.ci collector in Global scope with fixed HTTPS source, bounded response/timeout/history, cached reads, stale/error/partial/disabled semantics, privacy-revocation behavior, and atomic persistence.
- Preserve upstream dates and missing-day semantics; costs are estimates. Public profile data is exposed to existing Dashboard JSON readers when enabled.

## Security

- Preserve immutable-source and paired Server/Client publication qualification, exact OCI revision/digest checks, SBOM generation, and HIGH/CRITICAL vulnerability gates.
- Enforce Virtual collector authorization server-side and keep Device, UniFi, Lucky, and Reporter credentials separate.
- Add target-scoped state writer detection and archive path/ownership/xattr verification. `--lifecycle-frozen` is an operator attestation, not an automatic lock; metadata inventory is non-consistent.
- DSM ACL semantics have not been qualified by this documentation work. Actual isolated DSM ACL restoration testing remains required before production restore qualification.

## Deployment / Recovery

- Require approved immutable Server and Client digests, matching source revision and recorded Catalog identity; upgrade Server first, then switch one Client writer at a time.
- Add schema-v2 JSON state snapshot/verify/restore tooling with fail-closed path overlap/writer checks, metadata inventory distinction, checksums, UID/GID, mode, and readable xattrs.
- Keep configuration, Registry, credentials, TLS material, and Compose separate from the data archive. A rollback to an older snapshot can lose reports accepted after its freeze point; retain the newer state separately.
- Keep Preview, production and synthetic identities/state isolated. Virtual production activation remains a separate qualification and authorization step.

## Compatibility

- Preserve legacy Physical Device v2 inputs when `client_type`/Virtual context is absent; explicit mode selection and Registry policy are required for Virtual.
- The PR CI contract includes an authenticated compatibility smoke using the pinned 3.0.1 Physical Client; this does not certify every production dataset or DSM host. The exact final candidate CI remains the authority for its result.
- Existing 3.0.1 and 3.1 production qualification records remain separate from the 3.2 candidate identity. No new Client release is implied by a Server-only design in older release lines.

## Bug fixes

- Correct component-status inference so one device-level receive timestamp or one successful diagnostic cannot mask another Collector's missing or failed evidence.
- Correct responsive overview and detail-page width behavior and retain readable component status text at narrow and very wide viewports.
- Preserve Tokens discovery uncertainty separately from explicitly disabled state, and avoid displaying stale/unknown metrics as current zero values.

## Known limitations and qualification status

- Qualification evidence recorded at the documentation-freeze starting point: source `6fc610935853db5236a3367dafd2605bf8339e21`, full CI run [47855396777](https://github.com/404404/HardwareStatus/actions/runs/47855396777) (9/9), and script tests 335/335. The user-reported manual UI qualification was 8/8. A separate Physical Preview revision `63744f996a4220a9e6bddb6443639a612093d442` is recorded as Preview provenance, not as the PR source SHA. These baseline results do not qualify the later documentation commit or a published image; exact-HEAD CI and protected image qualification remain required.
- 3.2 has not been formally released; final protected publication and release identifiers are pending.
- The PR's automated CI and synthetic browser evidence do not equal production deployment or field acceptance.
- Real-target Virtual qualification (UniFi Pull, Lucky Remote API, EasyTier Push) must be recorded independently. A Physical rollout does not qualify Virtual collection.
- macOS/Windows configuration enum acceptance does not imply complete collector support. Published-image qualification is for `linux/amd64` unless a specific candidate proves more.
- DSM ACL inheritance/restoration remains an outstanding field qualification. Do not claim it passes based on UID/GID, mode, or xattr tests alone.
- Tokens.ci is public-profile data: enabling it exposes the selected statistics to existing Dashboard JSON readers. The sample/demo numbers are synthetic.
