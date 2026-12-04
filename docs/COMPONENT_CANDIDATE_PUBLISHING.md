# Component-aware candidate release contract

The component-aware Publisher is dispatch-only from the trusted `3.0` branch.
Its release line and image component set come from trusted Publisher code, not
from candidate-controlled files or a dispatch component override. The source,
Catalog, validation, publish, and published-image-validation jobs use
qualification tools checked out at the exact workflow SHA. Candidate source is
used as the product build context and for its own tests; it does not supply the
source-trust, Catalog acquisition, registry-state, provenance, or image
qualification tools.

## 3.0.1 security maintenance

`3.0.1` is a paired Server/Client rebuild based on the fixed non-Tokens 3.0
baseline `49a7d0246cd8f37fa22a937ae938ce37a815a4f6`. The trusted source policy
requires ancestry from that commit and permits only the explicit changelog,
security-note, and BusyBox floor regression-test paths. Runtime code,
Dockerfiles, CI workflows, and Tokens.ci paths are outside the allowlist. The
existing Dockerfiles already request BusyBox, busybox-binsh, and ssl_client at
or above `1.37.0-r32`; trusted published-image qualification probes the actual
installed package database using Alpine's `apk version` comparison for all
three packages in both candidate images. SPDX and HIGH/CRITICAL Trivy gates
also run separately for Server and Client.

The candidate requires both components. A missing or partial registry pair is
not a successful release. It receives a new immutable `3.0.1-<full-source-sha>`
tag and does not move stable/latest. This is a candidate qualification path,
not a formal release or a production deployment.

## 3.1 Server-only compatibility

`3.1` publishes Server only. Its qualification currently uses the exact fixed
3.0 Client digest and the exact RC3 Client digest; users cannot supply an
arbitrary compatibility image. After a `3.0.1` Client has passed its own
published-image qualification and controlled deployment, a separate reviewed
change to the trusted 3.0 branch must add that exact immutable Client digest,
revision, and Catalog provenance to the compatibility contract and smoke
matrix. Do not add a tag, mutable reference, or unverified digest, and do not
publish a new Client for 3.1.

All candidate runs retain the protected Environment approval, read/write
permission separation, immutable registry state machine, digest-pinned
post-publication validation, SBOM, and vulnerability gates.
