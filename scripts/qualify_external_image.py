#!/usr/bin/env python3
"""Qualify one immutable image from an allowlisted public OCI registry."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

from validate_candidate_images import QualificationError, validate_trivy_database_metadata


ALLOWED_REGISTRIES = frozenset(
    {
        "docker.io",
        "ghcr.io",
        "quay.io",
        "public.ecr.aws",
        "registry.k8s.io",
        "mcr.microsoft.com",
        "gcr.io",
        "us-docker.pkg.dev",
    }
)
SUPPORTED_PLATFORMS = {
    "linux/amd64": ("linux", "amd64", None),
    "linux/arm64": ("linux", "arm64", {None, "v8"}),
}
SHA256_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
TAG_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$")
PATH_PART_RE = re.compile(r"^[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*$")
IMAGE_SCHEMA_VERSION = 1
SUPPORTED_INDEX_MEDIA_TYPES = {
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
}
SUPPORTED_MANIFEST_MEDIA_TYPES = {
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
}
SUPPORTED_CONFIG_MEDIA_TYPES = {
    "application/vnd.oci.image.config.v1+json",
    "application/vnd.docker.container.image.v1+json",
}
MAX_COMPRESSED_IMAGE_BYTES = 8 * 1024 * 1024 * 1024
MAX_IMAGE_LAYERS = 500


class ExternalImageError(ValueError):
    """A safe, non-sensitive qualification error."""


def _write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.chmod(0o600)
    temporary.replace(path)


def _write_text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(value, encoding="utf-8")
    temporary.chmod(0o600)
    temporary.replace(path)


def _timestamp(value: object, field: str) -> dt.datetime:
    if not isinstance(value, str) or not value:
        raise ExternalImageError("Trivy database metadata is missing " + field)
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ExternalImageError("Trivy database metadata has an invalid " + field) from exc
    if parsed.tzinfo is None:
        raise ExternalImageError("Trivy database metadata timestamp lacks a timezone")
    return parsed.astimezone(dt.timezone.utc)


def validate_trivy_database(output: str, *, started_at: dt.datetime, now: dt.datetime) -> dict:
    try:
        metadata = validate_trivy_database_metadata(output)
    except QualificationError as exc:
        raise ExternalImageError("Trivy version/database metadata is incomplete") from exc
    db = metadata["vulnerability_db"]
    updated = _timestamp(db.get("UpdatedAt"), "UpdatedAt")
    downloaded = _timestamp(db.get("DownloadedAt"), "DownloadedAt")
    next_update = _timestamp(db.get("NextUpdate"), "NextUpdate")
    start_utc = started_at.astimezone(dt.timezone.utc)
    now_utc = now.astimezone(dt.timezone.utc)
    if downloaded < start_utc - dt.timedelta(minutes=5) or downloaded > now_utc + dt.timedelta(minutes=5):
        raise ExternalImageError("Trivy database was not downloaded for this run")
    if updated > now_utc + dt.timedelta(minutes=5) or next_update <= now_utc:
        raise ExternalImageError("Trivy vulnerability database is stale or has invalid timestamps")
    return {
        "trivy_version": metadata["version"],
        "vulnerability_db": db,
        "downloaded_at_utc": downloaded.isoformat().replace("+00:00", "Z"),
        "next_update_utc": next_update.isoformat().replace("+00:00", "Z"),
    }


def validate_image_inputs(image_ref: str, digest: str, platform: str) -> dict:
    if not isinstance(image_ref, str) or not image_ref or len(image_ref) > 512:
        raise ExternalImageError("image reference is empty or too long")
    if any(character.isspace() for character in image_ref) or any(
        marker in image_ref for marker in ("://", "?", "#", "\\", "\x00")
    ):
        raise ExternalImageError("image reference contains unsupported characters")
    if not isinstance(digest, str) or not SHA256_RE.fullmatch(digest):
        raise ExternalImageError("digest must be a lowercase sha256 digest")
    if platform not in SUPPORTED_PLATFORMS:
        raise ExternalImageError("target platform is not supported")

    if image_ref.count("@") > 1:
        raise ExternalImageError("image reference contains multiple digest separators")
    reference_name, separator, embedded_digest = image_ref.partition("@")
    if separator and embedded_digest != digest:
        raise ExternalImageError("embedded image digest differs from the digest input")

    if "/" not in reference_name:
        raise ExternalImageError("image reference must include an explicit registry and repository")
    registry, path_and_tag = reference_name.split("/", 1)
    if registry not in ALLOWED_REGISTRIES:
        raise ExternalImageError("registry is not in the public registry allowlist")
    if not path_and_tag or path_and_tag.startswith("/"):
        raise ExternalImageError("repository path is invalid")

    final_part = path_and_tag.rsplit("/", 1)[-1]
    tag = None
    if ":" in final_part:
        path_and_tag, tag = path_and_tag.rsplit(":", 1)
        if not TAG_RE.fullmatch(tag):
            raise ExternalImageError("image tag is invalid")
    path_parts = path_and_tag.split("/")
    if not path_parts or any(not PATH_PART_RE.fullmatch(part) for part in path_parts):
        raise ExternalImageError("repository path is invalid")
    repository = registry + "/" + path_and_tag
    return {
        "image_ref": image_ref,
        "repository": repository,
        "tag": tag,
        "digest": digest,
        "platform": platform,
        "immutable_reference": repository + "@" + digest,
    }


def _run(argv: list[str], *, operation: str, timeout: int = 180, env: dict | None = None) -> subprocess.CompletedProcess:
    print("qualification operation started: " + operation, flush=True)
    try:
        result = subprocess.run(
            argv,
            check=False,
            capture_output=True,
            timeout=timeout,
            env=env,
            stdin=subprocess.DEVNULL,
        )
    except FileNotFoundError as exc:
        raise ExternalImageError(operation + " could not start") from exc
    except subprocess.TimeoutExpired as exc:
        raise ExternalImageError(operation + " timed out") from exc
    if result.returncode != 0:
        raise ExternalImageError(operation + " failed (exit code " + str(result.returncode) + ")")
    print("qualification operation completed: " + operation, flush=True)
    return result


def _raw_manifest(repository: str, digest: str) -> tuple[bytes, dict]:
    result = _run(
        ["docker", "buildx", "imagetools", "inspect", "--raw", repository + "@" + digest],
        operation="read immutable Registry manifest",
        timeout=180,
    )
    body = result.stdout
    candidates = [body]
    if body.endswith(b"\n"):
        candidates.append(body[:-1])
    exact = [candidate for candidate in candidates if "sha256:" + hashlib.sha256(candidate).hexdigest() == digest]
    if len(exact) != 1:
        raise ExternalImageError("Registry response bytes do not match the requested digest")
    body = exact[0]
    try:
        parsed = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ExternalImageError("Registry manifest is not valid JSON") from exc
    if not isinstance(parsed, dict):
        raise ExternalImageError("Registry manifest has an unsupported shape")
    return body, parsed


def resolve_registry_identity(inputs: dict) -> dict:
    root_body, root = _raw_manifest(inputs["repository"], inputs["digest"])
    root_media = root.get("mediaType")
    target_os, target_arch, allowed_variants = SUPPORTED_PLATFORMS[inputs["platform"]]

    if root_media in SUPPORTED_INDEX_MEDIA_TYPES or isinstance(root.get("manifests"), list):
        descriptors = root.get("manifests")
        if not isinstance(descriptors, list):
            raise ExternalImageError("Registry image index has no manifest descriptors")
        matches = []
        for descriptor in descriptors:
            if not isinstance(descriptor, dict):
                continue
            descriptor_platform = descriptor.get("platform")
            if not isinstance(descriptor_platform, dict):
                continue
            if descriptor_platform.get("os") == target_os and descriptor_platform.get("architecture") == target_arch:
                variant = descriptor_platform.get("variant")
                if allowed_variants is None:
                    variant_ok = variant in (None, "")
                else:
                    variant_ok = variant in allowed_variants
                if variant_ok:
                    matches.append(descriptor)
        if len(matches) != 1:
            raise ExternalImageError("Registry index does not contain exactly one matching platform manifest")
        descriptor = matches[0]
        manifest_digest = descriptor.get("digest")
        if not isinstance(manifest_digest, str) or not SHA256_RE.fullmatch(manifest_digest):
            raise ExternalImageError("platform manifest descriptor has an invalid digest")
        if descriptor.get("mediaType") not in SUPPORTED_MANIFEST_MEDIA_TYPES:
            raise ExternalImageError("platform manifest media type is unsupported")
        platform_body, platform_manifest = _raw_manifest(inputs["repository"], manifest_digest)
    elif root_media in SUPPORTED_MANIFEST_MEDIA_TYPES:
        manifest_digest = inputs["digest"]
        descriptor = {"digest": manifest_digest, "mediaType": root_media}
        platform_body, platform_manifest = root_body, root
    else:
        raise ExternalImageError("Registry manifest media type is unsupported")

    config = platform_manifest.get("config")
    if not isinstance(config, dict) or config.get("mediaType") not in SUPPORTED_CONFIG_MEDIA_TYPES:
        raise ExternalImageError("platform manifest config descriptor is missing or unsupported")
    config_digest = config.get("digest")
    if not isinstance(config_digest, str) or not SHA256_RE.fullmatch(config_digest):
        raise ExternalImageError("platform manifest config digest is invalid")
    layers = platform_manifest.get("layers")
    if not isinstance(layers, list) or len(layers) > MAX_IMAGE_LAYERS:
        raise ExternalImageError("platform manifest layer inventory is missing or exceeds the safety limit")
    compressed_bytes = 0
    for layer in layers:
        if not isinstance(layer, dict) or not isinstance(layer.get("size"), int) or layer["size"] < 0:
            raise ExternalImageError("platform manifest layer size metadata is invalid")
        compressed_bytes += layer["size"]
    if compressed_bytes > MAX_COMPRESSED_IMAGE_BYTES:
        raise ExternalImageError("platform image exceeds the GitHub Runner download limit")

    descriptor_platform = descriptor.get("platform")
    if isinstance(descriptor_platform, dict):
        reported_platform = {
            "os": descriptor_platform.get("os"),
            "architecture": descriptor_platform.get("architecture"),
            "variant": descriptor_platform.get("variant"),
        }
    else:
        reported_platform = {"os": target_os, "architecture": target_arch, "variant": None}

    return {
        "index_digest": inputs["digest"],
        "index_media_type": root_media,
        "index_bytes_sha256": "sha256:" + hashlib.sha256(root_body).hexdigest(),
        "platform": inputs["platform"],
        "platform_descriptor": reported_platform,
        "platform_manifest_digest": manifest_digest,
        "platform_manifest_media_type": platform_manifest.get("mediaType", descriptor.get("mediaType")),
        "platform_manifest_bytes_sha256": "sha256:" + hashlib.sha256(platform_body).hexdigest(),
        "config_digest": config_digest,
    }


def _inspect_local_image(reference: str, platform: str, identity: dict, diagnostics: dict | None = None) -> dict:
    result = _run(
        ["docker", "image", "inspect", "--platform", platform, reference],
        operation="inspect pulled platform image",
        timeout=120,
    )
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise ExternalImageError("Docker image inspection returned invalid JSON") from exc
    if not isinstance(payload, list) or len(payload) != 1 or not isinstance(payload[0], dict):
        raise ExternalImageError("Docker did not return exactly one platform image")
    image = payload[0]
    if diagnostics is not None:
        diagnostics.update({
            "docker_image_id": image.get("Id"),
            "platform": platform,
            "repo_digests": image.get("RepoDigests"),
            "os": image.get("Os"),
            "architecture": image.get("Architecture"),
            "descriptor": image.get("Descriptor"),
        })
    expected_os, expected_arch, _ = SUPPORTED_PLATFORMS[platform]
    if image.get("Os") != expected_os or image.get("Architecture") != expected_arch:
        raise ExternalImageError("pulled image platform differs from the requested platform")
    expected_ids = {
        identity["index_digest"], identity["platform_manifest_digest"], identity["config_digest"],
    }
    image_id = image.get("Id")
    if not isinstance(image_id, str) or image_id not in expected_ids:
        raise ExternalImageError("local Docker image ID is outside the verified OCI identity chain")
    repo_digests = image.get("RepoDigests")
    expected_repository = reference.rsplit("@", 1)[0]
    expected_repository_names = {expected_repository}
    # Docker Engine may remove the registry hostname from Docker Hub RepoDigests.
    # Official images may also be represented by their unqualified single-name
    # form (for example, nginx@sha256:...), so accept only those exact aliases
    # derivable from the already validated docker.io repository.
    docker_hub_prefix = "docker.io/"
    if expected_repository.startswith(docker_hub_prefix):
        docker_hub_path = expected_repository[len(docker_hub_prefix):]
        expected_repository_names.add(docker_hub_path)
        official_library_prefix = "library/"
        if docker_hub_path.startswith(official_library_prefix):
            official_name = docker_hub_path[len(official_library_prefix):]
            if official_name and "/" not in official_name:
                expected_repository_names.add(official_name)
    trusted_repo_digests = {
        repository_name + "@" + trusted_digest
        for repository_name in expected_repository_names
        for trusted_digest in (identity["index_digest"], identity["platform_manifest_digest"])
    }
    if not isinstance(repo_digests, list) or not repo_digests:
        raise ExternalImageError("local image has no Registry digest binding")
    if not any(value in trusted_repo_digests for value in repo_digests):
        raise ExternalImageError("local image Registry digest is outside the verified index/platform-manifest chain")
    return image


def _saved_config_digest(reference: str, platform: str) -> str:
    with tempfile.TemporaryDirectory(prefix="external-image-export-") as temporary:
        archive_path = Path(temporary) / "image.tar"
        _run(
            ["docker", "image", "save", "--platform", platform, "--output", str(archive_path), reference],
            operation="export pulled image for local config verification",
            timeout=600,
        )
        try:
            with tarfile.open(archive_path, mode="r:*") as archive:
                manifest_member = archive.getmember("manifest.json")
                if not manifest_member.isfile():
                    raise ExternalImageError("saved image manifest is not a regular file")
                manifest_file = archive.extractfile(manifest_member)
                if manifest_file is None:
                    raise ExternalImageError("saved image manifest is unreadable")
                saved_manifest = json.load(manifest_file)
                if not isinstance(saved_manifest, list) or len(saved_manifest) != 1:
                    raise ExternalImageError("saved image does not contain exactly one platform image")
                record = saved_manifest[0]
                config_path = record.get("Config") if isinstance(record, dict) else None
                safe_path = PurePosixPath(config_path) if isinstance(config_path, str) else None
                if safe_path is None or safe_path.is_absolute() or ".." in safe_path.parts or not safe_path.parts:
                    raise ExternalImageError("saved image config path is missing or unsafe")
                config_member = archive.getmember(config_path)
                if not config_member.isfile():
                    raise ExternalImageError("saved image config is not a regular file")
                config_file = archive.extractfile(config_member)
                if config_file is None:
                    raise ExternalImageError("saved image config is unreadable")
                hasher = hashlib.sha256()
                for chunk in iter(lambda: config_file.read(1024 * 1024), b""):
                    hasher.update(chunk)
                return "sha256:" + hasher.hexdigest()
        except (OSError, KeyError, json.JSONDecodeError, tarfile.TarError) as exc:
            raise ExternalImageError("saved image archive metadata is invalid") from exc


def _package_inventory(vulnerability_report: dict) -> list[dict]:
    packages: dict[tuple[str, str, str], dict] = {}
    results = vulnerability_report.get("Results")
    if results is None:
        results = []
    if not isinstance(results, list):
        raise ExternalImageError("Trivy vulnerability report Results field is invalid")
    for result in results:
        if not isinstance(result, dict):
            raise ExternalImageError("Trivy vulnerability report contains an invalid result")
        for package in result.get("Packages") or []:
            if not isinstance(package, dict):
                raise ExternalImageError("Trivy package inventory contains an invalid entry")
            name = package.get("Name")
            version = package.get("Version")
            if not isinstance(name, str) or not isinstance(version, str):
                continue
            purl = package.get("Identifier", {}).get("PURL") if isinstance(package.get("Identifier"), dict) else None
            key = (name, version, purl if isinstance(purl, str) else "")
            packages[key] = {"name": name, "version": version, "purl": key[2] or None}
    return [packages[key] for key in sorted(packages)]


def _parse_vulnerabilities(path: Path) -> tuple[dict, list[dict], int, int]:
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ExternalImageError("Trivy vulnerability report is missing or invalid") from exc
    if not isinstance(report, dict) or not isinstance(report.get("SchemaVersion"), int):
        raise ExternalImageError("Trivy vulnerability report has an unsupported schema")
    if not isinstance(report.get("ArtifactName"), str) or not report.get("ArtifactName"):
        raise ExternalImageError("Trivy vulnerability report does not identify the scanned image")
    results = report.get("Results")
    if results is None:
        results = []
    if not isinstance(results, list):
        raise ExternalImageError("Trivy vulnerability report Results field is invalid")
    findings = []
    high_count = 0
    critical_count = 0
    for result in results:
        if not isinstance(result, dict):
            raise ExternalImageError("Trivy vulnerability report contains an invalid result")
        vulnerabilities = result.get("Vulnerabilities") or []
        if not isinstance(vulnerabilities, list):
            raise ExternalImageError("Trivy vulnerability list has an invalid shape")
        for vulnerability in vulnerabilities:
            if not isinstance(vulnerability, dict):
                raise ExternalImageError("Trivy vulnerability record is invalid")
            severity = vulnerability.get("Severity")
            if severity == "HIGH":
                high_count += 1
            elif severity == "CRITICAL":
                critical_count += 1
            findings.append(
                {
                    "vulnerability_id": vulnerability.get("VulnerabilityID"),
                    "severity": severity,
                    "package": vulnerability.get("PkgName"),
                    "installed_version": vulnerability.get("InstalledVersion"),
                    "fixed_version": vulnerability.get("FixedVersion"),
                    "target": result.get("Target"),
                    "class": result.get("Class"),
                    "type": result.get("Type"),
                }
            )
    return report, findings, high_count, critical_count


def _record_failure(report: dict, operation: str, message: str) -> None:
    report.setdefault("errors", []).append({"operation": operation, "error": message})
    report["security_gate"] = "ERROR"
    _write_text(Path(report["output_dir"]) / "qualification-error.txt", operation + ": " + message + "\n")


def prepare_run(output_dir: Path, docker_config: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    output_dir.chmod(0o700)
    docker_config.mkdir(parents=True, exist_ok=True, mode=0o700)
    docker_config.chmod(0o700)
    config_path = docker_config / "config.json"
    config_path.write_text("{}\n", encoding="utf-8")
    config_path.chmod(0o600)


def _input_from_environment() -> dict:
    return validate_image_inputs(
        os.environ.get("EXTERNAL_IMAGE_REF"),
        os.environ.get("EXTERNAL_IMAGE_DIGEST"),
        os.environ.get("EXTERNAL_IMAGE_PLATFORM"),
    )


def _base_report(output_dir: Path) -> dict:
    return {
        "schema_version": IMAGE_SCHEMA_VERSION,
        "started_at": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        "output_dir": str(output_dir.resolve()),
        "security_gate": "ERROR",
        "registry_identity_status": "NOT_VERIFIED",
        "trivy_scan_status": "NOT_RUN",
        "sbom_status": "NOT_RUN",
        "high_count": None,
        "critical_count": None,
    }


def command_prepare(arguments: argparse.Namespace) -> int:
    prepare_run(Path(arguments.output_dir), Path(arguments.docker_config))
    return 0


def command_validate(arguments: argparse.Namespace) -> int:
    output_dir = Path(arguments.output_dir)
    report = _base_report(output_dir)
    try:
        inputs = _input_from_environment()
    except ExternalImageError as exc:
        _record_failure(report, "input-validation", str(exc))
        _write_json(output_dir / "qualification.json", report)
        _write_text(output_dir / "summary.md", "# External image qualification\n\nInput validation failed. See qualification.json.\n")
        return 1
    report["image"] = inputs
    _write_json(output_dir / "qualification.json", report)
    _write_text(output_dir / "summary.md", "# External image qualification\n\nValidated inputs. Scan pending.\n")
    return 0


def _trivy_environment(cache_dir: Path) -> dict:
    environment = os.environ.copy()
    environment["TRIVY_CACHE_DIR"] = str(cache_dir)
    return environment


def _run_trivy(trivy: str, cache_dir: Path, arguments: list[str], *, operation: str, timeout: int = 900) -> subprocess.CompletedProcess:
    return _run(
        [trivy, "--cache-dir", str(cache_dir), *arguments],
        operation=operation,
        timeout=timeout,
        env=_trivy_environment(cache_dir),
    )


def _run_registry_and_local_pull(inputs: dict, docker_config: Path, report: dict) -> tuple[dict, dict]:
    environment = os.environ.copy()
    environment["DOCKER_CONFIG"] = str(docker_config)
    identity = resolve_registry_identity(inputs)
    pinned_reference = inputs["immutable_reference"]
    _run(
        ["docker", "pull", "--platform", inputs["platform"], pinned_reference],
        operation="pull immutable Registry image for selected platform",
        timeout=900,
        env=environment,
    )
    docker_version_result = _run(
        ["docker", "version", "--format", "{{.Server.Version}}"],
        operation="record Docker Engine version",
        timeout=60,
    )
    driver_result = _run(
        ["docker", "info", "--format", "{{.Driver}}"],
        operation="record Docker storage driver",
        timeout=60,
    )
    driver_status_result = _run(
        ["docker", "info", "--format", "{{json .DriverStatus}}"],
        operation="record Docker image-store metadata",
        timeout=60,
    )
    try:
        docker_version = docker_version_result.stdout.decode("utf-8").strip()
        driver = driver_result.stdout.decode("utf-8").strip()
        driver_status = json.loads(driver_status_result.stdout.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ExternalImageError("Docker image-store metadata is invalid JSON") from exc
    report["docker_environment"] = {
        "engine_version": docker_version,
        "storage_driver": driver,
        "driver_status": driver_status,
    }
    local_diagnostics = {}
    report["local_image_inspection"] = local_diagnostics
    image = _inspect_local_image(pinned_reference, inputs["platform"], identity, local_diagnostics)
    saved_config = _saved_config_digest(pinned_reference, inputs["platform"])
    if saved_config != identity["config_digest"]:
        raise ExternalImageError("locally exported OCI config blob differs from the verified Registry config")
    report["registry_identity_status"] = "PASS"
    return identity, {
        "docker_image_id": image.get("Id"),
        "platform": inputs["platform"],
        "repo_digests": image.get("RepoDigests"),
        "config_blob_digest": saved_config,
        "os": image.get("Os"),
        "architecture": image.get("Architecture"),
    }


def _run_sbom(trivy: str, cache_dir: Path, image: str, output_dir: Path) -> None:
    _run_trivy(
        trivy,
        cache_dir,
        [
            "image", "--image-src", "docker", "--platform", os.environ["EXTERNAL_IMAGE_PLATFORM"],
            "--scanners", "vuln", "--ignorefile", "", "--skip-db-update", "--skip-java-db-update",
            "--skip-check-update", "--format", "spdx-json", "--output", str(output_dir / "sbom.spdx.json"),
            image,
        ],
        operation="generate SPDX SBOM",
    )
    try:
        sbom = json.loads((output_dir / "sbom.spdx.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ExternalImageError("SPDX SBOM is missing or invalid") from exc
    packages = sbom.get("packages") if isinstance(sbom, dict) else None
    if not isinstance(packages, list) or not packages:
        raise ExternalImageError("SPDX SBOM package inventory is empty or invalid")
    inventory = []
    for package in packages:
        if not isinstance(package, dict):
            raise ExternalImageError("SPDX SBOM contains an invalid package record")
        inventory.append(
            {
                "name": package.get("name"),
                "version": package.get("versionInfo"),
                "spdx_id": package.get("SPDXID"),
            }
        )
    _write_json(output_dir / "package-inventory.json", {"source": "SPDX SBOM", "package_count": len(inventory), "packages": inventory})


def command_scan(arguments: argparse.Namespace) -> int:
    output_dir = Path(arguments.output_dir)
    cache_dir = Path(arguments.cache_dir)
    docker_config = Path(arguments.docker_config)
    report_path = output_dir / "qualification.json"
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
        inputs = _input_from_environment()
    except (OSError, json.JSONDecodeError, ExternalImageError) as exc:
        report = _base_report(output_dir)
        _record_failure(report, "scan-initialization", str(exc) if isinstance(exc, ExternalImageError) else "qualification inputs/report unavailable")
        _write_json(report_path, report)
        return 1

    started_at = dt.datetime.fromisoformat(report["started_at"].replace("Z", "+00:00"))
    report["image"] = inputs
    try:
        identity, local = _run_registry_and_local_pull(inputs, docker_config, report)
        report["registry"] = identity
        report["local_image"] = local
    except ExternalImageError as exc:
        _record_failure(report, "registry-and-local-image-identity", str(exc))
        _write_json(report_path, report)
        _write_text(output_dir / "summary.md", _summary(report))
        return 1

    trivy = str(Path(arguments.trivy).resolve())
    cache_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    cache_dir.chmod(0o700)
    database_errors = []
    for flag, operation in (
        ("--download-db-only", "download Trivy vulnerability database"),
        ("--download-java-db-only", "download Trivy Java database"),
    ):
        try:
            _run_trivy(trivy, cache_dir, ["image", flag], operation=operation, timeout=1800)
        except ExternalImageError as exc:
            database_errors.append(str(exc))
    try:
        version_result = _run_trivy(trivy, cache_dir, ["version", "--format", "json"], operation="read Trivy/database version", timeout=60)
        database = validate_trivy_database(
            version_result.stdout.decode("utf-8"),
            started_at=started_at,
            now=dt.datetime.now(dt.timezone.utc),
        )
        report["trivy"] = database
    except (ExternalImageError, UnicodeDecodeError) as exc:
        database_errors.append(str(exc))
    if database_errors:
        for error in database_errors:
            _record_failure(report, "trivy-database", error)

    pinned_reference = inputs["immutable_reference"]
    sbom_error = None
    try:
        _run_sbom(trivy, cache_dir, pinned_reference, output_dir)
        report["sbom_status"] = "PASS"
        report["sbom_artifact"] = "sbom.spdx.json"
        report["package_inventory_artifact"] = "package-inventory.json"
    except (ExternalImageError, OSError) as exc:
        sbom_error = str(exc)
        _record_failure(report, "sbom", sbom_error)

    if not database_errors:
        try:
            scan_result = _run_trivy(
                trivy,
                cache_dir,
                [
                    "image", "--image-src", "docker", "--platform", inputs["platform"],
                    "--scanners", "vuln", "--ignorefile", "", "--skip-db-update", "--skip-java-db-update",
                    "--skip-check-update", "--list-all-pkgs", "--severity", "UNKNOWN,LOW,MEDIUM,HIGH,CRITICAL",
                    "--exit-code", "0", "--format", "json", "--output", str(output_dir / "vulnerabilities.json"),
                    pinned_reference,
                ],
                operation="scan immutable image vulnerabilities",
                timeout=1800,
            )
            # Trivy writes the full JSON report to the requested path. Stdout is not used as a substitute.
            del scan_result
            parsed, findings, high_count, critical_count = _parse_vulnerabilities(output_dir / "vulnerabilities.json")
            if parsed.get("ArtifactName") not in (pinned_reference, inputs["image_ref"]):
                raise ExternalImageError("Trivy report identifies a different scanned image")
            inventory = _package_inventory(parsed)
            _write_json(output_dir / "scan-summary.json", {
                "artifact_name": parsed.get("ArtifactName"),
                "artifact_type": parsed.get("ArtifactType"),
                "schema_version": parsed.get("SchemaVersion"),
                "high_count": high_count,
                "critical_count": critical_count,
                "package_count": len(inventory),
                "findings": findings,
            })
            _write_json(output_dir / "trivy-package-inventory.json", {"source": "Trivy image report", "package_count": len(inventory), "packages": inventory})
            report["trivy_scan_status"] = "PASS"
            report["vulnerability_report_artifact"] = "vulnerabilities.json"
            report["scan_summary_artifact"] = "scan-summary.json"
            report["high_count"] = high_count
            report["critical_count"] = critical_count
        except (ExternalImageError, OSError) as exc:
            _record_failure(report, "vulnerability-scan", str(exc))
    else:
        report["trivy_scan_status"] = "ERROR"
        _write_text(output_dir / "vulnerability-scan-not-run.txt", "No scan was run because the complete, fresh Trivy database gate failed.\n")

    if report.get("registry_identity_status") == "PASS" and report.get("trivy_scan_status") == "PASS" and report.get("sbom_status") == "PASS" and not report.get("errors"):
        report["security_gate"] = "PASS" if report["high_count"] == 0 and report["critical_count"] == 0 else "FAIL"
    else:
        report["security_gate"] = "ERROR"
    report["completed_at"] = dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")
    _write_json(report_path, report)
    _write_text(output_dir / "summary.md", _summary(report))
    return 0 if report["trivy_scan_status"] == "PASS" and report["sbom_status"] == "PASS" else 1


def _summary(report: dict) -> str:
    image = report.get("image") if isinstance(report.get("image"), dict) else {}
    lines = [
        "# External image qualification",
        "",
        "| Field | Result |",
        "|---|---|",
        f"| Image | `{image.get('image_ref', 'not validated')}` |",
        f"| Index digest | `{(report.get('registry') or {}).get('index_digest', 'unavailable')}` |",
        f"| Platform | `{image.get('platform', 'unavailable')}` |",
        f"| Platform manifest | `{(report.get('registry') or {}).get('platform_manifest_digest', 'unavailable')}` |",
        f"| Config digest | `{(report.get('registry') or {}).get('config_digest', 'unavailable')}` |",
        f"| Trivy version | `{(report.get('trivy') or {}).get('trivy_version', 'unavailable')}` |",
        f"| Trivy DB updated | `{((report.get('trivy') or {}).get('vulnerability_db') or {}).get('UpdatedAt', 'unavailable')}` |",
        f"| HIGH | `{report.get('high_count', 'unavailable')}` |",
        f"| CRITICAL | `{report.get('critical_count', 'unavailable')}` |",
        f"| SBOM | `{report.get('sbom_status', 'not run')}` |",
        f"| Security gate | **{report.get('security_gate', 'ERROR')}** |",
        "",
        "Full JSON, SPDX SBOM, inventory and error details are attached as the workflow artifact.",
        "",
    ]
    for error in report.get("errors") or []:
        lines.append("- **" + str(error.get("operation", "error")) + ":** " + str(error.get("error", "unspecified")))
    return "\n".join(lines)


def command_enforce(arguments: argparse.Namespace) -> int:
    try:
        report = json.loads(Path(arguments.report).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        print("EXTERNAL_IMAGE_SECURITY_GATE=ERROR: qualification report is unavailable", file=sys.stderr)
        return 1
    gate = report.get("security_gate") if isinstance(report, dict) else None
    high_count = report.get("high_count") if isinstance(report, dict) else None
    critical_count = report.get("critical_count") if isinstance(report, dict) else None
    if gate != "PASS" or high_count != 0 or critical_count != 0:
        print("EXTERNAL_IMAGE_SECURITY_GATE=" + (gate if isinstance(gate, str) else "ERROR"))
        return 1
    print("EXTERNAL_IMAGE_SECURITY_GATE=PASS")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare")
    prepare.add_argument("--output-dir", required=True)
    prepare.add_argument("--docker-config", required=True)
    prepare.set_defaults(function=command_prepare)
    validate = commands.add_parser("validate")
    validate.add_argument("--output-dir", required=True)
    validate.set_defaults(function=command_validate)
    scan = commands.add_parser("scan")
    scan.add_argument("--output-dir", required=True)
    scan.add_argument("--cache-dir", required=True)
    scan.add_argument("--docker-config", required=True)
    scan.add_argument("--trivy", required=True)
    scan.set_defaults(function=command_scan)
    enforce = commands.add_parser("enforce")
    enforce.add_argument("--report", required=True)
    enforce.set_defaults(function=command_enforce)
    return parser


def main() -> int:
    arguments = build_parser().parse_args()
    try:
        return arguments.function(arguments)
    except ExternalImageError as exc:
        print("external image qualification failed: " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
