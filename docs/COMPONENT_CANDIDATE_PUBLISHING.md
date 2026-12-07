# Candidate publication and qualification

This page summarizes the release-line contracts implemented in this source.
The exact workflows and trusted scripts are authoritative. This page does
not prove GitHub Environment settings, approve a deployment, or publish a
release.

## Release-line map

| Line | Images published | Contract |
| --- | --- | --- |
| 2.8 | Server + Client | Historical paired publisher; retained for its original immutable candidates. |
| 3.0 | Server + Client | Historical paired publisher and trusted baseline. |
| 3.0.1 | Server + Client | Component-aware, allowlisted security-maintenance source; both images are required. |
| 3.1 | Server only | Component-aware Server-only line; fixed 3.0.1, 3.0, and RC3 Client compatibility checks. |
| 3.2 | Server + Client | Dedicated paired publisher; both images are required for a complete candidate. |

The component map is enforced by trusted workflow code, not by a candidate
source file or caller-supplied component list. Candidate tags use the full
lowercase 40-character source SHA. Existing candidate images are immutable;
publication does not move `stable` or `latest`.

## 3.2 paired candidate

The current 3.2 path is
[`publish-hardwarestatus-3.2-candidate.yml`](../.github/workflows/publish-hardwarestatus-3.2-candidate.yml),
dispatched from trusted branch `3.0` for a merged source SHA. Its source gate
checks the exact source and successful full PR CI. Catalog handling validates
the locked schema-v2 revision, checksum, and reachability from the Catalog
default branch.

The five qualification jobs are `source`, `catalog`, `validate`, `publish`,
and `published-image-validation`. The exact-source PR CI includes a pinned
3.0.1 Physical Client authenticated smoke. Candidate image qualification
builds/tests both components for `linux/amd64`, checks the fixed 3.0 and RC3
Client compatibility paths, and records runtime, persistence, SBOM, and
HIGH/CRITICAL scan evidence. Publication references the
`hardwarestatus-3.0-candidate-publish` GitHub Environment; the actual reviewer
and deployment-branch rules must be read from repository settings before a
dispatch because a workflow's `environment:` declaration does not prove those
settings. Only the publish job receives package-write permission. The final
job pulls the exact Server and Client digests and repeats provenance, runtime,
Device v2, persistence, SBOM, and vulnerability qualification against the
published images.

The 3.2 path is paired: a missing image, unknown registry state,
source/Catalog/provenance mismatch, invalid digest, or failed security gate
blocks completion. No 3.2 candidate has been published by this documentation
change. The exact candidate workflow run and qualification Artifact—not this
summary—must supply final image index, platform manifest, config, and scan
identities.

## Historical component-aware lines

The separate
[`publish-hardwarestatus-component-candidate.yml`](../.github/workflows/publish-hardwarestatus-component-candidate.yml)
handles the historical 3.0.1 paired maintenance and 3.1 Server-only lines.
Its 3.0.1 source contract is pinned to a pre-Tokens baseline and an explicit
file allowlist. Its 3.1 Server-only validation uses fixed Client identities;
the 3.0.1 Client identity is pinned in
[`client_compatibility_contract.py`](../scripts/client_compatibility_contract.py),
along with the prior 3.0 and RC3 contracts. Arbitrary Client references are
not accepted. Full source CI still exercises Client code even when a release
line publishes only Server.

The older 3.0 and component-aware workflow descriptions are not interchangeable
with the 3.2 workflow. Do not rerun an old workflow to qualify a newer
workflow revision, and do not treat a PR merge SHA as the source revision of an
already-published image.

## Deployment boundary

Candidate qualification is separate from production deployment. Use only the
exact immutable digests in the successful qualification record, preserve the
matching source revision and Catalog identity, and follow the
[deployment/recovery guide](DEPLOYMENT.md). Human Environment approval,
production change authorization, formal release tagging, and stable-channel
moves are separate decisions.
