# Historical record: HardwareStatus 3.0 integration candidate

> **Historical snapshot:** the candidate statuses and open gates below were
> recorded during the 3.0 pre-release period. They do not describe current
> 3.2 PR status. The 3.0/3.0.1/3.1 production qualification history was later
> completed separately; current candidate and release gates are documented in
> [Deployment](DEPLOYMENT.md) and the [3.2 Release Notes draft](RELEASE_NOTES_3.2.md).

The following paragraphs preserve wording and evidence from the PR #40
pre-release period. At that time PR #40 was still subject to review, complete
CI, protected candidate publication, and field qualification. Those statements
are historical and do not describe the current 3.2 candidate. The 2.8
RC1–RC3 records and images remain historical and unchanged.

## Runtime modernization status

The proposed 3.0 build pins Alpine 3.24.4 for both images, runs the Client on
the stable Alpine Python 3.14 package, and compiles the Server with Go 1.27.4
(`go 1.26.0` is required by the patched x/net dependency). The Server build remains
CGO-free for linux/amd64 with GOAMD64=v1. CI validates actual image runtime
versions, emits package inventory and SPDX SBOM artifacts, and fails on known
HIGH/CRITICAL image vulnerabilities. These checks are candidate-build evidence,
not RS820+/DSM device compatibility evidence. The DSM read-only test remains
required before declaring production qualification; see
[Client runtime compatibility](design/CLIENT_RUNTIME_COMPATIBILITY.md).

## Candidate identity and qualification

A 3.0 candidate tag is exactly `3.0-<full-lowercase-40-character-source-SHA>`.
The OCI revision, Client runtime revision, and Server binary revision must all
equal that complete source SHA. PR merge-tree CI continues to test the merged
tree, while the local image qualification job checks out and builds the exact
PR head; it does not treat the synthetic merge commit as a publishable source.
The PR image job and the protected Publisher's post-publication job use the
same image-qualification entrypoint. The former uses local `push:false` images;
the latter requires exact Registry digest references. Deployment records must
use the verified OCI index digest, never the candidate tag alone.

Historical 2.x provenance remains readable with its original 12-character
candidate tags and with full-SHA tags used by later 2.x candidates. This
compatibility does not authorize short 3.x tags. The fifth 3.0 candidate for
`4a62c50f0bcdabaff7c81b58dc953373a01b98f8` remains preserved as
`PUBLISHED_BUT_NOT_QUALIFIED`; its Registry artifacts and failed validation
record are not rewritten or reused as qualification evidence.

## Catalog and runtime identity

The Client bundle is locked to UniFi_Catalog revision
`1387116c9daa723ef29c7dee6164ee27b696e147`, schema 2, SHA-256
`dda1aaef0664afbb29101a3a67ad22b9c19ebc1fc34e9b5a58a94cfcd27fcdc6` (22
models). The previous 21-model schema-2 bundle remains a regression input.
HardwareStatus does not maintain a second model specification table.

`profile` is an optional bounded hint. Omitted and `auto` both select the same
fixed generic strategy; legacy `udw` and `ucg-max` values remain valid. A safe
model slug such as `udm-se` is accepted as a hint only. It cannot select a
file, module, command, API target, or static capability. Static capabilities
require an observed runtime identifier that resolves through a verified
Catalog alias. Ambiguous gateway selection and mismatched observed identities
fail closed for the API domain; independent generic SSH observations remain
available when API collection fails.

The sanitized UDM SE evidence records Integration API model `UniFi Dream
Machine PRO SE`, legacy sysid `0xea2c` (decimal 59948), SSH model `UniFi Dream
Machine SE`, and Catalog SKU `UDM-SE`. The shared platform string `Annapurna
Labs Alpine V2 UBNT` is not used as a unique model alias. The Catalog describes
11 Ethernet ports, including eight PoE outputs. WAN/LAN roles remain runtime
observations rather than fixed port-position assumptions.

## UDM SE observations and capability boundaries

The sanitized observation supports generic `/proc/stat`, `/proc/meminfo`,
`/proc/uptime`, `/proc/loadavg`, and `ubnt-systool cputemp` collection; the
captured CPU temperature was 48.2 C. The Catalog records `Annapurna AL324` as
an operator-attested static UDM-SE model fact, not a resolver alias. Only one
`/proc/stat` sample was captured, so it does not establish CPU utilization;
the collector requires two valid samples before reporting a percentage.

Four bounded fan tachometer channels were observed, including one at 1200 RPM.
Catalog physical fan count remains unknown; four telemetry channels do not
prove four physical fans, and a zero RPM observation is not itself a fault.
The observation showed a 128 GB non-rotational device. Catalog capability
separately describes 16 GB eMMC, an integrated 128 GB SSD, and a 3.5-inch HDD
bay. The observed block device is not treated as proof that the HDD bay is
populated, and HDD presence remains `unknown`. eMMC block-device presence was
not observed. PSU presence, AC fault, and power-source mapping were not
observed and are not inferred as false or assigned a meaning.

The same captured RPS response observed six separate DC outputs. Three exact
peer joins associated 24 W with the UDM SE, 23 W with the Pro HD 24, and 79 W
with the Pro Max 24 PoE, totaling 126 W for that snapshot. These dynamic values
are not fixed acceptance targets. RPS DC outputs remain separate from
Ethernet/PoE records; static rail ratings are not runtime output readings.

The regression also checks 11 UDM SE Ethernet ports, 20 UDW ports, and all 26
Pro Max 24 PoE ports. It retains the existing 101 W sanitized RPS fixture and
99 W synthetic vector. Neither a fixture result nor CI is live production
qualification.

## Storage contract and compatibility

Catalog V2 storage kinds are projected separately as `emmc`, `ssd`, `hdd`,
`nvme`, `sata_ssd`, and `tf`. The new `emmc`, `ssd`, and `hdd` wire members are
optional in the Server contract so older Clients that omit them remain
decodable. `hdd` communicates static bay capability and a separately
qualified presence state; it does not assert a disk exists. The UI shows
unknown presence as unknown and does not derive it from the integrated SSD.

The new Server retains the Device v2 identity, authentication, replay checks,
and existing persistence schema. The compatibility tests exercise the legacy
wire shape and the new fields in the current source; they are not a binary
rollback qualification. A strict RC3 Server predates the `auto` profile hint,
the added storage members, and the logical `target_identity` endpoint. A 3.0
Client reporting UniFi data to that Server is not a supported rollback path.
Do not point a 3.0 Client at RC3 Server and do not let old and new Clients
write the same Device v2 identity.

Upgrade Server first, retaining the existing state directory and taking a
consistent, checksummed pre-upgrade snapshot plus the corresponding `~`
backup. Then stop the old Client, verify zero writers, and start the matching
3.0 Client. Rollback requires stopping the 3.0 Client first, restoring the
matching RC3 Server/Client images and RC3-compatible configuration together
with the pre-upgrade state snapshot and its `~` backup. Do not assume the
upgraded state can be read by RC3, delete state, or clear replay protection.
The old UCG Max SSH host key and TLS pin must never be reused for a replacement
gateway.

| Client | Server | Status |
| --- | --- | --- |
| RC3 Client | 3.0 Server | Intended compatibility; source/contract coverage is not a live-device result. |
| 3.0 Client | 3.0 Server | Required candidate image smoke and field qualification. |
| 3.0 Client | RC3 Server | Unsupported for UniFi reports; strict RC3 contracts predate the new hint, storage members, and `target_identity` endpoint. |

## Release and deployment boundary

Version 3.0 OCI metadata is prepared on the integration branch, but no 3.0
candidate digest is asserted here. The catalog and publisher PRs require the
user's merge/approval actions before a protected candidate can be published.
Production deployment requires verified immutable Server and Client digests,
consistent backups, a single-writer cutover, natural reports, persistence
recovery evidence, and actual UI/field checks. No production change is implied
by this document or by passing local fixtures.
