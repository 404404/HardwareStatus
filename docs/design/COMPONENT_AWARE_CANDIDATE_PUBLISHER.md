# Historical design: component-aware HardwareStatus candidate publication

> This design note records the original 3.0.1/3.1 Publisher proposal. Its
> “planned” language and compatibility map are historical; the current
> implemented contracts are summarized in
> [Candidate publication and qualification](../COMPONENT_CANDIDATE_PUBLISHING.md)
> and enforced by the linked workflows. It is not a 3.2 release procedure.

This document describes the separately protected publisher for future 3.0.1
security maintenance and 3.1 Server-only candidates. It does not change the
existing 2.8 or 3.0 publisher contracts.

## Trusted release map

| Release line | Published immutable components | Required compatibility evidence |
| --- | --- | --- |
| 2.8 | Server + Client | Historical two-image state machine |
| 3.0 | Server + Client | Existing five-stage 3.0 publisher |
| 3.0.1 | Server + Client | Both images must be present and provenance-matched |
| 3.1 | Server only | Full source CI still builds/tests the Client; published Server is smoke-tested with the pinned 3.0 Client and RC3 Client |

The release-line-to-component map lives in the trusted 3.0 publisher code. The
dispatch interface does not accept a component list. Unlisted versions and
component combinations fail closed. Candidate tags use the complete 40-digit
source SHA (`3.0.1-<sha>` or `3.1-<sha>`).

## Security and recovery boundaries

- The workflow can run only from the trusted `3.0` ref and validates the exact
  reviewed PR head plus its complete pull-request CI before proceeding.
- Source, Catalog and validation jobs have no package-write permission. Only
  `publish` receives `packages: write`; it remains behind the protected
  `hardwarestatus-3.0-candidate-publish` Environment. The final validation job
  is read-only and consumes the exact verified digests from `publish`.
- The registry state machine queries only the components authorized for the
  selected release line. Unknown registry state, mismatched source/Catalog
  provenance, mismatched creation timestamps, or malformed digests stop the
  workflow. For 3.0.1 a single valid image may be reused while the missing
  paired image is completed; a partial pair is never considered a completed
  release. For 3.1 the absence of a new Client candidate is intentional and
  never reported as a Client publication.
- The 3.1 post-publication smoke uses the exact, previously qualified 3.0
  Client digest and the pinned RC3 Client against the candidate Server. The
  source SHA's normal nine-job CI still runs its own Client build, tests and
  authenticated Device v2 image smoke; Server-only publication does not remove
  those checks.
- Stable/latest and formal release tags are outside this workflow. Publication
  creates only the SHA-pinned candidate tag.

## 3.0.1 security-maintenance scope

The planned 3.0.1 line is based on the qualified 3.0 source and only includes
the independently reviewed security fix needed for the BusyBox HIGH finding.
The minimum accepted BusyBox packages are `busybox`, `busybox-binsh`, and
`ssl_client` at `1.37.0-r32` or newer. Tokens.ci code is not part of this
maintenance line. Both Server and Client receive separate digest-pinned
runtime, SBOM and HIGH/CRITICAL vulnerability checks. No 3.0.1 image is
published by this infrastructure change.

## Not authorized here

Merging a feature PR, approving the Environment, producing a candidate,
deploying an image, or moving stable/latest remains a separate human decision.
