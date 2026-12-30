#!/usr/bin/env bash
set -euo pipefail
repo_dir="$(git rev-parse --show-toplevel)"
cd "$repo_dir"
if [[ -n "$(git status --porcelain)" ]]; then
  echo 'A clean working tree is required to identify the preview revision.' >&2
  exit 1
fi
if [[ "$(go env GOVERSION)" != go1.27.5 ]]; then
  echo 'Go 1.27.5 is required.' >&2
  exit 1
fi
revision="$(git rev-parse HEAD)"
preview_dir="$(mktemp -d "${TMPDIR:-/tmp}/hardwarestatus33-preview.XXXXXXXX")"
CGO_ENABLED=0 GOOS=linux GOARCH=amd64 GOAMD64=v1 go -C server test -c -trimpath \
  -ldflags "-s -w -X github.com/cppla/serverstatus/server.version=3.3-preview -X github.com/cppla/serverstatus/server.commit=$revision" -o "$preview_dir/preview.test" .
cp -R web "$preview_dir/web"
cp -R preview/topology/preview-data "$preview_dir/preview-data"
cp preview/topology/Dockerfile preview/topology/compose.yml "$preview_dir/"
printf 'PREVIEW_DIR=%s\nPREVIEW_REVISION=%s\n' "$preview_dir" "$revision"
