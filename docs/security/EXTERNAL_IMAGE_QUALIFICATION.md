# External Container Image Qualification

The `Qualify external container image` workflow performs read-only qualification of one public, digest-pinned OCI image on a GitHub-hosted `ubuntu-latest` runner. It does not publish images and does not need `packages:write`, package credentials, production credentials, or repository write permissions.

## Dispatch contract

Inputs are:

- `image_ref`: explicit registry and repository, optionally with a tag; an embedded digest is accepted only when it exactly matches `digest`.
- `digest`: lowercase `sha256:` plus 64 hexadecimal characters. This is the identity used for registry inspection, pull, and scan; a tag is never used as a fallback.
- `platform`: currently `linux/amd64` or `linux/arm64`.

The public registry allowlist is maintained in `scripts/qualify_external_image.py`: Docker Hub, GHCR, Quay, public ECR, Kubernetes registry, Microsoft Container Registry, GCR, and the public Google Docker Artifact Registry hostname. References with credentials, URL schemes, shell syntax, ports, or an unlisted registry are rejected. The Registry index (or single-manifest digest), unique target-platform manifest, and config digest are checked. The runner then pulls the immutable digest, verifies its local platform and repository digest, exports only the requested platform, and hashes the exported config blob against the Registry config descriptor. For Docker Hub only, the local engine's documented registry-hostname omission and official `library/<name>` shorthand are accepted as exact repository aliases; all aliases must still carry the verified index or platform-manifest digest. Docker image IDs are not assumed to equal config digests.

The Trivy version is installed by the repository's checksum-verifying `scripts/install_trivy.sh`. The workflow downloads the vulnerability and Java databases into a run-local empty cache, records Trivy and vulnerability database metadata, emits a full vulnerability JSON report and SPDX JSON SBOM, and records package versions. No `.trivyignore`, `ignore-unfixed`, VEX, or exception input is accepted. HIGH and CRITICAL findings fail the gate, but the report artifact is uploaded even when validation or scanning fails.

## Example

Run only after the target Git ref contains `.github/workflows/qualify-external-image.yml`:

```bash
IMAGE_REF='docker.io/library/nginx:1.30.8-alpine3.24'
IMAGE_DIGEST='sha256:replace-with-the-verified-64-lowercase-hex-digest'

gh workflow run qualify-external-image.yml \
  --repo 404404/HardwareStatus \
  --ref 3.0 \
  -f image_ref="$IMAGE_REF" \
  -f digest="$IMAGE_DIGEST" \
  -f platform=linux/amd64
```

Find the run and download its evidence artifact:

```bash
gh run list --repo 404404/HardwareStatus \
  --workflow qualify-external-image.yml --limit 10

gh run view <run-id> --repo 404404/HardwareStatus
gh run download <run-id> --repo 404404/HardwareStatus --dir ./external-image-qualification-<run-id>
```

Each run uploads `qualification.json`, a readable Markdown summary, the complete Trivy vulnerability report, SPDX SBOM, and package inventory. A `PASS` requires a valid fresh Trivy database, verified image identity and platform, parseable full scan and SBOM, and zero HIGH/CRITICAL findings. `FAIL` means the completed scan found one or more gated findings; `ERROR` means a required identity, database, scanner, or report step could not be completed. Neither `FAIL` nor `ERROR` authorizes deployment.
