# Client Runtime Compatibility

> **Historical release-line record:** this file contains the original 2.8 and
> proposed-3.0 runtime evidence. The 3.0.1 candidate was subsequently
> published and field-qualified; see [the 3.0.1 record](../RELEASE_3_0_1_SECURITY.md).
> These historical checks do not qualify the current 3.2 candidate or establish
> DSM ACL restore compatibility.

## Historical 2.8 runtime contract

The 2.8 Client image remained based on `alpine:3.13`, whose packaged Python
runtime is Python 3.8. The first repository commit that introduced this base
was `d1ad6b0` (2026-02-27, “client alpine images”). Its Dockerfile diff
replaced `python:3.11-slim` plus apt/pip-installed tools with Alpine and
apk-packaged Python, psutil, iproute2, and procps. Neither that commit nor
current documentation records an explicit reason for choosing or pinning
Alpine 3.13; this is not a verified Synology-specific requirement.

This hotfix preserves the existing base because the observed failure is an
application API-compatibility bug, not evidence that the base image is
insufficient. Changing Alpine would also change the Python patch/runtime,
musl-linked packages such as `psutil`, and host-probe tools including
`smartmontools` and OpenSSH. Those changes can affect DSM host-kernel probes,
SMART transport/output, and mounted host-device behavior; they require a
separate compatibility qualification rather than being bundled into this
repair.

## Required checks

The `client-runtime` CI job first reproduces the failed candidate's
`removeprefix` exception from its exact historical source SHA, then runs the
complete Client unit suite and compiles all Python files copied into the image
with Python 3.8. A static compatibility test scopes known post-3.8 APIs and
runtime-evaluated annotations to files copied by `Dockerfile.client`. The suite
also exercises canonical/legacy metadata, Catalog V2 and USP-RPS fixtures, and
Pro Max 24 PoE resolution.

The 2.8 `images` job builds the actual `linux/amd64` Server and Client images,
checks their revision and Catalog labels, records the Client image's Python
version, loads the embedded Catalog from that image, and runs the normal Client
entrypoint against an isolated real Server. A generated test token and test
Device ID are used over verified TLS through a narrowly trusted test proxy. CI
requires an accepted Device v2 report, matching Client revision, a running
Client, and zero restarts. No production device or credential is used.

The 2.8 candidate source gate requires both `client-runtime` and `images` to
succeed for the exact PR head SHA. Candidate publication remains protected by
the `hardwarestatus-2.8-candidate-publish` GitHub Environment approval.

## 3.0 / 3.0.1 runtime baseline (historical)

The 3.0 candidate moved to pinned `alpine:3.24.4` for both images. The Client
used Alpine's stable `v3.24/main` and `v3.24/community`
repositories, Python 3.14, and distribution packages for psutil, PyYAML,
smartmontools, util-linux, OpenSSH, iproute2, procps, and CA certificates.
No `edge`, `testing`, or third-party APK repository is permitted. The base
image digest and package inventory are checked into the image metadata or
emitted as a CI artifact; each candidate's immutable image digest remains the
final record of the resolved package set.

The Server was built with the official Go 1.27.4 Alpine 3.24 builder, pinned by
its multi-platform index digest. `server/go.mod` requires `go 1.26.0` and
declares `toolchain go1.27.4`. Production
builds remain `CGO_ENABLED=0`, `linux/amd64`, and `GOAMD64=v1`; the Docker build
checks the actual compiler and binary build information. `golang.org/x/net` is
pinned to v0.62.0 because the image vulnerability gate identified a
HIGH-severity HTML parser allocation issue in v0.60.0; its minimum compatible
`x/crypto`, `x/sys`, `x/term`, and `x/text` module versions are pinned alongside
it. The Server runtime
uses the same pinned Alpine 3.24.4 base as the Client.
The Go CI job also runs the official, version-pinned `govulncheck` analysis
against reachable code in the Server module; image-layer vulnerability scans
remain a separate check.

The 3.0 `python` and `client-runtime` jobs used Python 3.14.10 explicitly. The
actual linux/amd64 Client image smoke records Alpine, Python, psutil, PyYAML,
smartmontools, OpenSSH, TLS, package versions, and stable repository policy.
It also runs the normal Client entrypoint and submits an authenticated Device
v2 report to an isolated Server. The RC3 compatibility leg deliberately keeps
its historical Python 3.8 check; it is evidence for the old image only, not a
3.0 runtime requirement.

The `images` job emits SPDX SBOMs and fails if Trivy finds an unfixed or fixed
HIGH/CRITICAL vulnerability in either actual image. Trivy is downloaded from
its official release and verified against a pinned checksum-file digest.
After publication, a separate read-only-permissions job pulls the exact
registry digests, repeats provenance and authenticated Device v2 smoke, and
scans those published images. Candidate publication includes BuildKit
provenance and SBOM attestations; production deployment must still use the
independently verified immutable image digests.

### DSM compatibility boundary

No DSM 7.2.1 host/device qualification is implied by CI. Before a production
cutover, first run this isolated, networkless image check on the RS820+ using
the exact digest under review (replace the image reference with the candidate
digest):

```sh
CLIENT_IMAGE='ghcr.io/404404/hardwarestatus-client@sha256:<verified-digest>'
sudo docker run --rm --network none --read-only \
  --security-opt no-new-privileges:true \
  --tmpfs /tmp:size=16m,mode=1777,nosuid,nodev,noexec \
  --entrypoint sh "$CLIENT_IMAGE" -ec '
    cat /etc/alpine-release
    python3 --version
    python3 -c "import psutil, yaml, ssl; print(psutil.__version__, yaml.__version__, ssl.OPENSSL_VERSION)"
    smartctl --version | head -n 1
    ssh -V 2>&1
    lsblk --version | head -n 1
    lscpu --version | head -n 1
    apk info -vv
    cat /etc/apk/repositories
  '
```

Then run the existing read-only collector under the already-qualified mount,
device, network, PID, and security settings but with Device v2 reporting
disabled and no production token mounted. Compare SMART command behavior and
sanitized output with stored qualified fixtures; do not run SMART self-tests,
disk writes, or power-management commands. Keep SSH host-key verification,
TLS pinning, and the existing least-privilege boundary unchanged. This second
phase is an operator-host test; it is not covered by the image smoke.

### Maintenance policy

Recheck Alpine stable patch releases regularly and update the pinned base
digest/package inventory only through a new tested source SHA and candidate.
Apply Go security patches regularly and review Go major releases at least
twice a year. Follow the supported Python line supplied by the chosen Alpine
stable branch. Review GitHub Actions runtime deprecations and pinned action
versions with the separate Node.js 24 workflow migration. Never auto-publish a
new base image without its full test and runtime qualification.
