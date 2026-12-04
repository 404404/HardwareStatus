# HardwareStatus 3.0.1 security-maintenance candidate (proposed)

This document records the proposed scope for a paired 3.0.1 maintenance
candidate. It is not a release announcement and does not authorize production
deployment.

## Scope and source boundary

- Build Server and Client from the same reviewed full source SHA.
- Use the already reviewed non-Tokens 3.0 baseline; do not include the
  Tokens.ci 3.1 feature.
- Keep the Alpine 3.24.4, Go 1.27.4, Python 3.14.10, Catalog V2, Device v2,
  and persistence contracts unchanged.
- The candidate must use a new immutable `3.0.1-<full-source-sha>` tag. It must
  not overwrite prior images or move `stable`, `latest`, or formal-release
  tags.

## Security qualification

Both Dockerfiles request `busybox`, `busybox-binsh`, and `ssl_client` at
`1.37.0-r32` or newer. Candidate qualification must inspect the installed APK
database inside each actual image and use Alpine's `apk version` comparison;
reading the Dockerfile or a package-manager cache alone is insufficient.

The Server and Client each require digest-pinned registry validation, OCI
source/revision/Catalog provenance, runtime checks, SPDX SBOM generation, and
the HIGH/CRITICAL Trivy gate. The existing OpenSSL package-version checks,
authenticated Device v2 smoke, prior-Client compatibility, and persistence
checks remain required. A failure in either component blocks the paired
candidate.

## Deployment boundary

Only after the trusted publisher's five stages succeed may a separate
controlled deployment qualification be considered. Preserve the current
production images, configuration, state, credentials, and rollback points.
This document records no candidate digest and makes no claim that a 3.0.1
candidate has been built, published, or deployed.
