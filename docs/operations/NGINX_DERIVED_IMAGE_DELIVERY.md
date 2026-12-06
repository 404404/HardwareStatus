# Qualified Nginx Alpine slim derivative

The workflow builds a local-only `linux/amd64` image from the immutable Docker Hub index
`docker.io/library/nginx@sha256:e9eaa7298465eab06d618c51556fdcf3fb5061f9ff40bd28ee898fbd7ee7f900`.
It updates only the five explicitly named APK packages through Alpine `v3.24/main` and
`v3.24/community`, verifies version floors with `apk version -t`, runs synthetic TLS and
proxy tests, downloads and validates a fresh Trivy database, creates SPDX, and requires
zero HIGH/CRITICAL findings. It does not publish to GHCR and has no package-write token.

The deployable Docker-save archive is included only when every gate passes. Docker
Engine image stores can expose different meanings for `docker image inspect .Id`, so
the workflow records that ID separately from the Buildx manifest digest and the
Docker-save config blob digest. It verifies the archive's exact tag and linux/amd64
config, compares its complete runtime config and rootfs diff IDs with the scanned
image, and hashes each exported layer against both its compressed blob name and
uncompressed diff ID. A failed run uploads diagnostics but never a deployable archive.

After a successful run, an authorized operator can fetch the artifact without putting
credentials in shell history:

```sh
gh run download RUN_ID --repo 404404/HardwareStatus \
  --name qualified-nginx-RUN_ID-ATTEMPT --dir ./qualified-nginx
cd ./qualified-nginx
sha256sum -c deployable/SHA256SUMS
docker load --input deployable/nginx-derived-linux-amd64.tar
docker image inspect hardwarestatus-nginx-qualified:RUN_ID-ATTEMPT \
  --format '{{.Id}} {{.Os}}/{{.Architecture}} {{index .Config.Labels "org.opencontainers.image.base.digest"}}'
```

`deployable/image-identity.json` distinguishes the Docker Engine inspect ID, Buildx
manifest digest, and exported config blob digest. Do not assume those values are
identical. The artifact has no registry RepoDigest; none should be inferred from the
Docker-save tar.
