#!/usr/bin/env python3
"""Export already-qualified local PR Preview images for isolated use."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path, PurePosixPath


SOURCE_URL = "https://github.com/404404/HardwareStatus"
SHA_PATTERN = re.compile(r"^[0-9a-f]{40}$")
ALLOWED_PREVIEW_VERSIONS = ("3.0", "3.2-preview")
HEX256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
IMAGE_DIGEST_PATTERN = re.compile(r"^sha256:[0-9a-f]{64}$")
RUNTIME_CONFIG_KEYS = (
    "User",
    "Env",
    "Entrypoint",
    "Cmd",
    "WorkingDir",
    "Labels",
    "ExposedPorts",
    "Volumes",
    "StopSignal",
    "Shell",
    "Healthcheck",
)


class ExportError(RuntimeError):
    """Raised when local image identity cannot be proven."""


def validate_inspect(
    payload: object,
    *,
    component: str,
    reference: str,
    source_sha: str,
    catalog_revision: str,
    catalog_schema_version: int,
    catalog_sha256: str,
    product_version: str = "3.0",
) -> dict:
    if not isinstance(payload, list) or len(payload) != 1 or not isinstance(payload[0], dict):
        raise ExportError("Docker inspect did not return exactly one image")
    image = payload[0]
    digest = image.get("Id")
    if not isinstance(digest, str) or not IMAGE_DIGEST_PATTERN.fullmatch(digest):
        raise ExportError("local image config identity is missing or malformed")
    if image.get("Os") != "linux" or image.get("Architecture") != "amd64":
        raise ExportError("local image platform is not linux/amd64")
    repo_tags = image.get("RepoTags")
    if not isinstance(repo_tags, list) or reference not in repo_tags:
        raise ExportError("local image is not tagged with the exact expected candidate reference")
    config = image.get("Config")
    labels = config.get("Labels") if isinstance(config, dict) else None
    if not isinstance(labels, dict):
        raise ExportError("local image labels are missing")
    expected = {
        "org.opencontainers.image.title": f"HardwareStatus {component.title()}",
        "org.opencontainers.image.version": product_version,
        "org.opencontainers.image.revision": source_sha,
        "org.opencontainers.image.source": SOURCE_URL,
        "io.hardwarestatus.component": component,
        "io.hardwarestatus.unifi.catalog.revision": catalog_revision,
        "io.hardwarestatus.unifi.catalog.schema_version": str(catalog_schema_version),
        "io.hardwarestatus.unifi.catalog.sha256": catalog_sha256,
    }
    for key, value in expected.items():
        if labels.get(key) != value:
            raise ExportError(f"local image label does not match expected provenance: {key}")
    rootfs = image.get("RootFS")
    rootfs_diff_ids = rootfs.get("Layers") if isinstance(rootfs, dict) else None
    if (
        not isinstance(rootfs_diff_ids, list)
        or any(
            not isinstance(layer_id, str)
            or not IMAGE_DIGEST_PATTERN.fullmatch(layer_id)
            for layer_id in rootfs_diff_ids
        )
    ):
        raise ExportError("Docker inspect layer identities are missing or malformed")
    created = image.get("Created")
    if not isinstance(created, str) or not created:
        raise ExportError("Docker inspect creation metadata is missing")
    return {
        "reference": reference,
        "platform": "linux/amd64",
        "docker_inspect_id": digest,
        "version": product_version,
        "revision": source_sha,
        "component": component,
        "catalog": {
            "revision": catalog_revision,
            "schema_version": catalog_schema_version,
            "sha256": catalog_sha256,
        },
        "rootfs_diff_ids": rootfs_diff_ids,
        "_runtime_config": config,
        "_created": created,
    }


def normalized_runtime_config(config: object) -> dict:
    if not isinstance(config, dict):
        raise ExportError("image runtime config is missing")
    normalized = {}
    for key in RUNTIME_CONFIG_KEYS:
        value = config.get(key)
        if value is None or value == "" or value is False or value == [] or value == {}:
            continue
        normalized[key] = value
    return normalized


def inspect_image(reference: str, **identity: object) -> dict:
    result = subprocess.run(
        ["docker", "image", "inspect", reference],
        check=True,
        capture_output=True,
        text=True,
    )
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise ExportError("Docker inspect returned invalid JSON") from exc
    return validate_inspect(payload, reference=reference, **identity)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_saved_archive(path: Path, images: dict[str, dict]) -> None:
    expected_by_reference = {
        image["reference"]: image for image in images.values()
    }
    try:
        with tarfile.open(path, mode="r:gz") as archive:
            try:
                manifest_member = archive.getmember("manifest.json")
            except KeyError as exc:
                raise ExportError("Docker save archive has no manifest.json") from exc
            if not manifest_member.isfile() or manifest_member.size > 1024 * 1024:
                raise ExportError("Docker save manifest is not a bounded regular file")
            manifest_stream = archive.extractfile(manifest_member)
            if manifest_stream is None:
                raise ExportError("Docker save manifest cannot be read")
            manifest = json.loads(manifest_stream.read())
            if not isinstance(manifest, list) or len(manifest) != len(images):
                raise ExportError("Docker save archive has an unexpected image count")

            seen_references: set[str] = set()
            for entry in manifest:
                if not isinstance(entry, dict):
                    raise ExportError("Docker save manifest contains an invalid entry")
                tags = entry.get("RepoTags")
                config_path = entry.get("Config")
                if (
                    not isinstance(tags, list)
                    or len(tags) != 1
                    or tags[0] not in expected_by_reference
                    or tags[0] in seen_references
                ):
                    raise ExportError("Docker save archive contains an unexpected image reference")
                seen_references.add(tags[0])
                if not isinstance(config_path, str):
                    raise ExportError("Docker save entry has no config path")
                safe_config_path = PurePosixPath(config_path)
                if safe_config_path.is_absolute() or ".." in safe_config_path.parts:
                    raise ExportError("Docker save config path is unsafe")
                try:
                    config_member = archive.getmember(config_path)
                except KeyError as exc:
                    raise ExportError("Docker save config blob is missing") from exc
                if not config_member.isfile() or config_member.size > 4 * 1024 * 1024:
                    raise ExportError("Docker save config blob is not a bounded regular file")
                config_stream = archive.extractfile(config_member)
                if config_stream is None:
                    raise ExportError("Docker save config blob cannot be read")
                config_bytes = config_stream.read()
                config_digest = "sha256:" + hashlib.sha256(config_bytes).hexdigest()
                try:
                    saved_config = json.loads(config_bytes)
                except json.JSONDecodeError as exc:
                    raise ExportError("Docker save config blob is invalid JSON") from exc
                expected = expected_by_reference[tags[0]]
                if (
                    not isinstance(saved_config, dict)
                    or saved_config.get("architecture") != "amd64"
                    or saved_config.get("os") != "linux"
                    or saved_config.get("created") != expected["_created"]
                    or normalized_runtime_config(saved_config.get("config"))
                    != normalized_runtime_config(expected["_runtime_config"])
                ):
                    raise ExportError("Docker save config does not match inspected image metadata")
                rootfs = saved_config.get("rootfs")
                saved_diff_ids = rootfs.get("diff_ids") if isinstance(rootfs, dict) else None
                if saved_diff_ids != expected["rootfs_diff_ids"]:
                    raise ExportError("Docker save RootFS layers differ from inspected image")
                layer_paths = entry.get("Layers")
                if (
                    not isinstance(layer_paths, list)
                    or len(layer_paths) != len(expected["rootfs_diff_ids"])
                ):
                    raise ExportError("Docker save layer list differs from inspected image")
                for layer_index, (layer_path, expected_diff_id) in enumerate(zip(
                    layer_paths, expected["rootfs_diff_ids"], strict=True
                )):
                    if not isinstance(layer_path, str):
                        raise ExportError("Docker save layer path is invalid")
                    safe_layer_path = PurePosixPath(layer_path)
                    if safe_layer_path.is_absolute() or ".." in safe_layer_path.parts:
                        raise ExportError("Docker save layer path is unsafe")
                    try:
                        layer_member = archive.getmember(layer_path)
                    except KeyError as exc:
                        raise ExportError("Docker save layer is missing") from exc
                    if not layer_member.isfile():
                        raise ExportError("Docker save layer is not a regular file")
                    layer_stream = archive.extractfile(layer_member)
                    if layer_stream is None:
                        raise ExportError("Docker save layer cannot be read")
                    layer_digest = hashlib.sha256()
                    prefix = layer_stream.read(4)
                    layer_stream.seek(0)
                    compressed_layer = prefix.startswith(b"\x1f\x8b")
                    if compressed_layer:
                        with gzip.GzipFile(fileobj=layer_stream, mode="rb") as uncompressed:
                            for chunk in iter(lambda: uncompressed.read(1024 * 1024), b""):
                                layer_digest.update(chunk)
                    else:
                        for chunk in iter(lambda: layer_stream.read(1024 * 1024), b""):
                            layer_digest.update(chunk)
                    actual_diff_id = "sha256:" + layer_digest.hexdigest()
                    if actual_diff_id != expected_diff_id:
                        layer_format = "gzip" if compressed_layer else "uncompressed"
                        raise ExportError(
                            f"Docker save layer {layer_index} ({layer_format}, "
                            f"size={layer_member.size}, prefix={prefix.hex()}) "
                            f"DiffID differs from inspect: expected {expected_diff_id}, "
                            f"archive {actual_diff_id}"
                        )
                expected["docker_save_config_digest"] = config_digest
            if seen_references != set(expected_by_reference):
                raise ExportError("Docker save archive omits a qualified image reference")
    except (EOFError, OSError, tarfile.TarError, json.JSONDecodeError) as exc:
        raise ExportError("Docker save archive is invalid or incomplete") from exc


def export_images(
    *,
    source_sha: str,
    catalog_revision: str,
    catalog_schema_version: int,
    catalog_sha256: str,
    output_dir: Path,
    product_version: str = "3.0",
) -> tuple[Path, Path]:
    if not SHA_PATTERN.fullmatch(source_sha):
        raise ExportError("source SHA must be a full lowercase Git SHA")
    if not SHA_PATTERN.fullmatch(catalog_revision):
        raise ExportError("Catalog revision must be a full lowercase Git SHA")
    if (
        isinstance(catalog_schema_version, bool)
        or not isinstance(catalog_schema_version, int)
        or catalog_schema_version != 2
    ):
        raise ExportError("Preview export requires Catalog schema 2")
    if not HEX256_PATTERN.fullmatch(catalog_sha256):
        raise ExportError("Catalog checksum must be a lowercase SHA-256")
    if product_version not in ALLOWED_PREVIEW_VERSIONS:
        raise ExportError("Preview export version is not an explicitly supported local identity")
    if product_version == "3.2-preview":
        candidate_tag = f"3.2-preview-{source_sha}"
    else:
        candidate_tag = f"3.0-{source_sha}"

    references = {
        component: f"hardwarestatus-{component}:{candidate_tag}"
        for component in ("server", "client")
    }
    identity = {
        "source_sha": source_sha,
        "catalog_revision": catalog_revision,
        "catalog_schema_version": catalog_schema_version,
        "catalog_sha256": catalog_sha256,
        "product_version": product_version,
    }
    images = {
        component: inspect_image(reference, component=component, **identity)
        for component, reference in references.items()
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    archive_label = "preview" if product_version == "3.0" else product_version
    archive_name = f"hardwarestatus-{archive_label}-images-{source_sha}.tar.gz"
    archive_path = output_dir / archive_name
    manifest_path = output_dir / "hardwarestatus-preview-image-manifest.json"
    temporary_archive = output_dir / (archive_name + ".tmp")

    try:
        with tempfile.TemporaryFile() as stderr, temporary_archive.open("wb") as raw:
            process = subprocess.Popen(
                ["docker", "image", "save", references["server"], references["client"]],
                stdout=subprocess.PIPE,
                stderr=stderr,
            )
            if process.stdout is None:
                raise ExportError("Docker save did not provide an image stream")
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as compressed:
                shutil.copyfileobj(process.stdout, compressed, length=1024 * 1024)
            process.stdout.close()
            return_code = process.wait()
            if return_code != 0:
                stderr.seek(0)
                detail = stderr.read(4096).decode("utf-8", errors="replace").strip()
                raise ExportError("Docker image save failed" + (f": {detail}" if detail else ""))
        verify_saved_archive(temporary_archive, images)
        os.replace(temporary_archive, archive_path)
    except Exception:
        temporary_archive.unlink(missing_ok=True)
        raise

    manifest = {
        "schema_version": 1,
        "source_sha": source_sha,
        "product_version": product_version,
        "candidate_tag": candidate_tag,
        "platform": "linux/amd64",
        "catalog": {
            "revision": catalog_revision,
            "schema_version": catalog_schema_version,
            "sha256": catalog_sha256,
        },
        "images": {
            component: {
                key: value
                for key, value in image.items()
                if not key.startswith("_")
            }
            for component, image in images.items()
        },
        "archive": {
            "filename": archive_name,
            "sha256": sha256_file(archive_path),
            "size_bytes": archive_path.stat().st_size,
        },
        "qualification_scope": "Local PR CI images only; not registry-published or production-approved.",
    }
    temporary_manifest = manifest_path.with_suffix(".json.tmp")
    temporary_manifest.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    os.replace(temporary_manifest, manifest_path)
    return archive_path, manifest_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--catalog-revision", required=True)
    parser.add_argument("--catalog-schema-version", required=True, type=int)
    parser.add_argument("--catalog-sha256", required=True)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--product-version", choices=ALLOWED_PREVIEW_VERSIONS, default="3.0")
    args = parser.parse_args(argv)
    try:
        archive, manifest = export_images(
            source_sha=args.source_sha,
            catalog_revision=args.catalog_revision,
            catalog_schema_version=args.catalog_schema_version,
            catalog_sha256=args.catalog_sha256,
            output_dir=args.output_dir,
            product_version=args.product_version,
        )
    except (ExportError, OSError, subprocess.SubprocessError) as exc:
        print(f"Preview image export failed: {exc}", file=sys.stderr)
        return 1
    print(f"PREVIEW_ARCHIVE={archive}")
    print(f"PREVIEW_ARCHIVE_SHA256={sha256_file(archive)}")
    print(f"PREVIEW_MANIFEST={manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
