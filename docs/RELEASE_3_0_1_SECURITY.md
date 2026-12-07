# Historical HardwareStatus 3.0.1 security qualification

This is the completed 3.0.1 field-qualification record, not a 3.2 release announcement. It records candidate source `f1c968be3eda7fb932197acf1e7b86d9f01bfbf9`, trusted Publisher revision `7239c33c18ccc2a1d67bbc437e66e8cab6b9804a`, and Publisher run [47064249422](https://github.com/404404/HardwareStatus/actions/runs/47064249422) (five qualification jobs). The 3.0.1 production dashboard was operator-accepted; this historical result does not qualify the 3.2 candidate.

## Paired image identity

| Component | OCI index digest | linux/amd64 manifest | config |
| --- | --- | --- | --- |
| Server | `sha256:2c56da3e0965885a5ac20e1793bac3ccbf4a0d7b59aa4f8814d9aa887e2baaf0` | see the exact Publisher qualification artifact | `sha256:2a4e0abbfe6ad9d41cede62ec7e0b4b55e595ab8f6be7d946ef8741e2d73383e` |
| Client | `sha256:b56ed25cb1fff2ba99d872fad2f9788fcdf654b17dced24cb7cd985f175c390c` | `sha256:c4befdb1dbf21c7976a79ffa8a092614650b01030fd058bdb531975622609e8f` | `sha256:dd7f91327bb53dce730468002584b8eb3c748e0bc69c714db57b80577605b881` |

Candidate source remains the actual OCI revision. A later PR/archive merge SHA must not be substituted as the revision of these already-built images. The exact Publisher artifact and Registry chain remain the authority for full manifest evidence.

## Security and runtime evidence

- `busybox`, `busybox-binsh`, and `ssl_client` passed the required installed-package floor `1.37.0-r32` or newer using Alpine package-version comparison.
- `libcrypto3` and `libssl3` were recorded as `3.5.10-r0` in both images; CVE-2026-124709 and CVE-2026-140044 were not present in the final scan reports.
- Server and Client each passed published-image provenance, runtime, SPDX SBOM and Trivy HIGH/CRITICAL gates. Publisher run 47064249422 is the source for the per-image scan artifacts and database metadata.
- The release record and source preserve Alpine 3.24.4, Go 1.27.4 Server, Python 3.14.10 Client, Device v2 authentication, persistence, and prior-client compatibility contracts.

## Field qualification

The 3.0.1 Server-first deployment was accepted on GK50/RS820+. The RS820 Client was verified at the Client index/config identity above, with the Docker-scope single-writer check and operator Dashboard acceptance. The user recorded production browser validation as 6/6. These facts are historical 3.0.1 evidence and must not be reused as 3.2 field qualification.

## Scope boundary

This maintenance candidate did not contain Tokens.ci feature code, did not change the UniFi Catalog, and did not authorize moving `stable`/`latest`. Keep this record and its digests immutable; use the exact 3.2 candidate source and its own qualification artifacts for any later release decision.
