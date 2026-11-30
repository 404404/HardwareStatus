#!/usr/bin/env bash
set -euo pipefail

destination="${1:?usage: install_trivy.sh DESTINATION_DIRECTORY}"
version="0.76.2"
asset="trivy_${version}_Linux-64bit.tar.gz"
checksums="${RUNNER_TEMP:-/tmp}/trivy-checksums.txt"
archive="${RUNNER_TEMP:-/tmp}/${asset}"

mkdir -p "$destination"
curl --fail --silent --show-error --location \
  "https://github.com/aquasecurity/trivy/releases/download/v${version}/trivy_${version}_checksums.txt" \
  --output "$checksums"
printf '%s  %s\n' \
  '802e4ac1418ed967cd3c4b901f4f71ca00b7363ede67778665a22d9f13f58c83' \
  "$checksums" | sha256sum --check --strict

expected="$(awk -v target="$asset" '$2 == target { print $1 }' "$checksums")"
[[ "$expected" =~ ^[0-9a-f]{64}$ ]]
curl --fail --silent --show-error --location \
  "https://github.com/aquasecurity/trivy/releases/download/v${version}/${asset}" \
  --output "$archive"
printf '%s  %s\n' "$expected" "$archive" | sha256sum --check --strict
tar -tzf "$archive" | grep -Fxq trivy
tar -xzf "$archive" -C "$destination" trivy
"$destination/trivy" --version
