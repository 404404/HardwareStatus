#!/usr/bin/env python3
"""Build, scan, smoke-test, and optionally export the fixed Nginx derivative."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import tarfile
from pathlib import Path, PurePosixPath

from qualify_external_image import ExternalImageError, _parse_vulnerabilities, resolve_registry_identity, validate_image_inputs, validate_trivy_database


BASE_REPOSITORY = "docker.io/library/nginx"
BASE_INDEX_DIGEST = "sha256:e9eaa7298465eab06d618c51556fdcf3fb5061f9ff40bd28ee898fbd7ee7f900"
PLATFORM = "linux/amd64"
PACKAGE_FLOORS = {
    "busybox": "1.37.0-r32",
    "busybox-binsh": "1.37.0-r32",
    "ssl_client": "1.37.0-r32",
    "libcrypto3": "3.5.10-r0",
    "libssl3": "3.5.10-r0",
}
REVISION_RE = re.compile(r"^[0-9a-f]{40}$")
IMAGE_RE = re.compile(r"^hardwarestatus-nginx-qualified:[0-9]+-[0-9]+$")
SHA256_RE = re.compile(r"^sha256:[0-9a-f]{64}$")


class QualificationFailure(RuntimeError):
    pass


def _write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def _command(name: str, argv: list[str], report_dir: Path, timeout: int = 900) -> subprocess.CompletedProcess:
    try:
        result = subprocess.run(argv, check=False, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as error:
        (report_dir / (name + ".stderr.log")).write_text(str(error) + "\n", encoding="utf-8")
        raise QualificationFailure(name + " could not complete") from error
    (report_dir / (name + ".stdout.log")).write_text(result.stdout or "", encoding="utf-8")
    (report_dir / (name + ".stderr.log")).write_text(result.stderr or "", encoding="utf-8")
    if result.returncode:
        raise QualificationFailure(name + " failed with exit code " + str(result.returncode))
    return result


def _apk_probe(image: str, report_dir: Path) -> dict:
    probe = r'''set -eu
alpine="$(cat /etc/alpine-release)"
case "$alpine" in 3.24|3.24.*) ;; *) echo "unexpected Alpine release" >&2; exit 20 ;; esac
awk '
  BEGIN { RS=""; FS="\n" }
  { name=""; version=""; for (i=1; i<=NF; i++) { if (substr($i,1,2)=="P:") name=substr($i,3); else if (substr($i,1,2)=="V:") version=substr($i,3) } if (name!="" && version!="") printf "%s\t%s\n", name, version }
' /lib/apk/db/installed | sort > /tmp/apk-packages.tsv
printf 'ALPINE_RELEASE=%s\n' "$alpine"
cat /tmp/apk-packages.tsv
'''
    result = _command(
        "runtime-apk-inventory",
        ["docker", "run", "--rm", "--network", "none", "--read-only", "--tmpfs", "/tmp:rw,noexec,nosuid,size=4m",
         "--entrypoint", "/bin/sh", image, "-ec", probe],
        report_dir,
        timeout=90,
    )
    lines = result.stdout.splitlines()
    if not lines or not lines[0].startswith("ALPINE_RELEASE=3.24"):
        raise QualificationFailure("runtime report does not identify Alpine 3.24")
    inventory: dict[str, list[str]] = {}
    for line in lines[1:]:
        name, separator, version = line.partition("\t")
        if not separator or not name or not version:
            raise QualificationFailure("APK inventory output is malformed")
        inventory.setdefault(name, []).append(version)
    selected = {}
    for package, minimum in PACKAGE_FLOORS.items():
        versions = inventory.get(package, [])
        if len(versions) != 1:
            raise QualificationFailure("required APK package is absent or duplicated: " + package)
        comparison = _command(
            "apk-version-compare-" + package,
            ["docker", "run", "--rm", "--network", "none", "--read-only", "--entrypoint", "/sbin/apk", image,
             "version", "-t", versions[0], minimum],
            report_dir,
            timeout=60,
        ).stdout.strip()
        if comparison not in ("=", ">"):
            raise QualificationFailure(package + " is below the security minimum")
        selected[package] = {"version": versions[0], "minimum": minimum, "apk_comparison": comparison}
    (report_dir / "apk-packages.tsv").write_text(
        "\n".join(f"{name}\t{version}" for name in sorted(inventory) for version in inventory[name]) + "\n",
        encoding="utf-8",
    )
    nginx = _command("runtime-nginx-version", ["docker", "run", "--rm", "--network", "none", "--entrypoint", "nginx", image, "-v"], report_dir, timeout=60)
    nginx_version = (nginx.stderr or nginx.stdout).strip()
    if not nginx_version.startswith("nginx version: nginx/"):
        raise QualificationFailure("Nginx runtime version string is missing")
    return {
        "platform": PLATFORM,
        "alpine_release": lines[0].split("=", 1)[1],
        "nginx_version": nginx_version,
        "packages": selected,
        "package_count": sum(map(len, inventory.values())),
    }


def _inspect_image(image: str, report_dir: Path) -> dict:
    result = _command("docker-image-inspect", ["docker", "image", "inspect", image], report_dir, timeout=60)
    try:
        objects = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise QualificationFailure("Docker image inspect is invalid JSON") from error
    if not isinstance(objects, list) or len(objects) != 1:
        raise QualificationFailure("Docker did not return exactly one local image")
    item = objects[0]
    config = item.get("Id")
    if not isinstance(config, str) or not SHA256_RE.fullmatch(config):
        raise QualificationFailure("local image config identity is invalid")
    if item.get("Os") != "linux" or item.get("Architecture") != "amd64":
        raise QualificationFailure("built image platform is not linux/amd64")
    labels = (((item.get("Config") or {}).get("Labels")) or {})
    if labels.get("org.opencontainers.image.base.digest") != BASE_INDEX_DIGEST:
        raise QualificationFailure("built image base digest label differs from the fixed base")
    revision = os.environ.get("QUALIFICATION_REVISION", "")
    if not REVISION_RE.fullmatch(revision) or labels.get("org.opencontainers.image.revision") != revision:
        raise QualificationFailure("built image source revision label is missing or mismatched")
    return {"image": image, "config_digest": config, "platform": PLATFORM, "revision": revision, "base_index_digest": BASE_INDEX_DIGEST}


def _download_trivy_db(trivy: str, cache_dir: Path, report_dir: Path, started: dt.datetime) -> dict:
    for name, flag in (("trivy-download-vulnerability-db", "--download-db-only"), ("trivy-download-java-db", "--download-java-db-only")):
        _command(name, [trivy, "--cache-dir", str(cache_dir), "image", flag], report_dir, timeout=1800)
    result = _command("trivy-version", [trivy, "--cache-dir", str(cache_dir), "version", "--format", "json"], report_dir, timeout=60)
    try:
        metadata = validate_trivy_database(result.stdout, started_at=started, now=dt.datetime.now(dt.timezone.utc))
    except (ExternalImageError, json.JSONDecodeError) as error:
        raise QualificationFailure("fresh Trivy database metadata validation failed") from error
    _write_json(report_dir / "trivy-db-metadata.json", metadata)
    return metadata


def _scan(image: str, trivy: str, cache_dir: Path, report_dir: Path, started: dt.datetime) -> dict:
    database = _download_trivy_db(trivy, cache_dir, report_dir, started)
    common = [trivy, "--cache-dir", str(cache_dir), "image", "--image-src", "docker", "--platform", PLATFORM,
              "--scanners", "vuln", "--ignorefile", "", "--skip-db-update", "--skip-java-db-update", "--skip-check-update"]
    sbom_cmd = common + ["--format", "spdx-json", "--output", str(report_dir / "sbom.spdx.json"), image]
    _command("trivy-spdx-sbom", sbom_cmd, report_dir, timeout=1800)
    try:
        sbom = json.loads((report_dir / "sbom.spdx.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise QualificationFailure("SPDX SBOM is absent or invalid") from error
    if not isinstance(sbom, dict) or not isinstance(sbom.get("packages"), list) or not sbom["packages"]:
        raise QualificationFailure("SPDX SBOM package inventory is empty")
    packages = []
    for package in sbom["packages"]:
        if not isinstance(package, dict):
            raise QualificationFailure("SPDX SBOM has a malformed package record")
        packages.append({"name": package.get("name"), "version": package.get("versionInfo"), "spdx_id": package.get("SPDXID")})
    _write_json(report_dir / "spdx-package-inventory.json", {"package_count": len(packages), "packages": packages})
    vuln_cmd = common + ["--list-all-pkgs", "--severity", "UNKNOWN,LOW,MEDIUM,HIGH,CRITICAL", "--exit-code", "0",
                         "--format", "json", "--output", str(report_dir / "vulnerabilities.json"), image]
    _command("trivy-vulnerability-scan", vuln_cmd, report_dir, timeout=1800)
    try:
        parsed, findings, high_count, critical_count = _parse_vulnerabilities(report_dir / "vulnerabilities.json")
    except ExternalImageError as error:
        raise QualificationFailure("Trivy vulnerability report is missing or invalid") from error
    if parsed.get("ArtifactName") != image:
        raise QualificationFailure("Trivy scanned artifact identity differs from the built image tag")
    _write_json(report_dir / "scan-summary.json", {
        "artifact_name": parsed.get("ArtifactName"), "artifact_type": parsed.get("ArtifactType"),
        "schema_version": parsed.get("SchemaVersion"), "high_count": high_count,
        "critical_count": critical_count, "findings": findings,
    })
    return {"database": database, "sbom_status": "PASS", "sbom_package_count": len(packages),
            "scan_status": "PASS", "high_count": high_count, "critical_count": critical_count}


def _archive_config_digest(path: Path) -> tuple[str, list[str]]:
    try:
        with tarfile.open(path, "r:*") as archive:
            member = archive.getmember("manifest.json")
            stream = archive.extractfile(member)
            if stream is None or not member.isfile():
                raise QualificationFailure("docker-save manifest is invalid")
            manifest = json.load(stream)
            if not isinstance(manifest, list) or len(manifest) != 1 or not isinstance(manifest[0], dict):
                raise QualificationFailure("docker-save archive must contain exactly one image")
            config_path = manifest[0].get("Config")
            safe_path = PurePosixPath(config_path) if isinstance(config_path, str) else None
            if safe_path is None or safe_path.is_absolute() or ".." in safe_path.parts:
                raise QualificationFailure("docker-save config path is unsafe")
            config_member = archive.getmember(config_path)
            config_stream = archive.extractfile(config_member)
            if config_stream is None or not config_member.isfile():
                raise QualificationFailure("docker-save config blob is invalid")
            hasher = hashlib.sha256()
            for chunk in iter(lambda: config_stream.read(1024 * 1024), b""):
                hasher.update(chunk)
            tags = manifest[0].get("RepoTags")
            return "sha256:" + hasher.hexdigest(), tags if isinstance(tags, list) else []
    except (OSError, KeyError, tarfile.TarError, json.JSONDecodeError) as error:
        raise QualificationFailure("docker-save archive could not be verified") from error


def _save_qualified_image(image: str, identity: dict, report_dir: Path) -> dict:
    artifact_dir = report_dir / "deployable"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    archive = artifact_dir / "nginx-derived-linux-amd64.tar"
    _command("docker-image-save", ["docker", "image", "save", "--platform", PLATFORM, "--output", str(archive), image], report_dir, timeout=1200)
    archive.chmod(0o600)
    config_digest, tags = _archive_config_digest(archive)
    if config_digest != identity["config_digest"] or image not in tags:
        raise QualificationFailure("saved archive is not the exact image that passed runtime and scan checks")
    digest = hashlib.sha256()
    with archive.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    info = {"path": "deployable/" + archive.name, "sha256": digest.hexdigest(), "bytes": archive.stat().st_size,
            "docker_save_repo_tag": image, "platform": PLATFORM, "config_digest": config_digest}
    (report_dir / "deployable" / "SHA256SUMS").write_text(
        digest.hexdigest() + "  deployable/" + archive.name + "\n", encoding="utf-8"
    )
    _write_json(artifact_dir / "image-identity.json", {**identity, "archive": info})
    return info


def run(arguments: argparse.Namespace) -> int:
    report_dir = Path(arguments.report_dir)
    report_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    revision = os.environ.get("QUALIFICATION_REVISION", "")
    image = arguments.image
    report = {
        "schema_version": 1, "qualification": "HardwareStatus Nginx derived image",
        "source_revision": revision, "base": {"repository": BASE_REPOSITORY, "index_digest": BASE_INDEX_DIGEST},
        "platform": PLATFORM, "minimum_apk_versions": PACKAGE_FLOORS, "image_tag": image,
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        "phase_status": {"base_identity": "NOT_RUN", "build": "NOT_RUN", "runtime": "NOT_RUN", "proxy_smoke": "NOT_RUN", "trivy": "NOT_RUN", "archive": "NOT_RUN"},
        "errors": [], "security_gate": "ERROR",
    }
    _write_json(report_dir / "qualification.json", report)
    cache_dir = Path(os.environ.get("TRIVY_CACHE_DIR", str(report_dir.parent / "qualified-nginx-trivy-cache")))
    try:
        if not REVISION_RE.fullmatch(revision) or not IMAGE_RE.fullmatch(image):
            raise QualificationFailure("workflow source revision or local image tag is malformed")
        base_inputs = validate_image_inputs(BASE_REPOSITORY, BASE_INDEX_DIGEST, PLATFORM)
        base_identity = resolve_registry_identity(base_inputs)
        _write_json(report_dir / "base-identity.json", base_identity)
        report["phase_status"]["base_identity"] = "PASS"
        report["base"]["resolved_identity"] = base_identity
    except Exception as error:
        report["phase_status"]["base_identity"] = "FAIL"
        report["errors"].append({"phase": "base_identity", "error": str(error)})

    if report["phase_status"]["base_identity"] == "PASS":
        try:
            metadata = report_dir / "build-metadata.json"
            _command("docker-build", [
                "docker", "buildx", "build", "--pull", "--platform", PLATFORM, "--load",
                "--metadata-file", str(metadata), "--file", "packaging/nginx-derived/Dockerfile",
                "--build-arg", "QUALIFICATION_REVISION=" + revision, "--tag", image, ".",
            ], report_dir, timeout=1800)
            report["phase_status"]["build"] = "PASS"
            report["build_metadata_artifact"] = "build-metadata.json"
        except Exception as error:
            report["phase_status"]["build"] = "FAIL"
            report["errors"].append({"phase": "build", "error": str(error)})

    if report["phase_status"]["build"] == "PASS":
        try:
            identity = _inspect_image(image, report_dir)
            report["local_image_identity"] = identity
            _write_json(report_dir / "local-image-identity.json", identity)
            report["runtime"] = _apk_probe(image, report_dir)
            _write_json(report_dir / "runtime.json", report["runtime"])
            report["phase_status"]["runtime"] = "PASS"
        except Exception as error:
            report["phase_status"]["runtime"] = "FAIL"
            report["errors"].append({"phase": "runtime", "error": str(error)})
        try:
            smoke_path = report_dir / "proxy-smoke.json"
            _command("nginx-proxy-smoke", ["python3", "scripts/nginx_derived_proxy_smoke.py", "--image", image, "--output", str(smoke_path)], report_dir, timeout=300)
            smoke = json.loads(smoke_path.read_text(encoding="utf-8"))
            report["proxy_smoke"] = smoke
            if smoke.get("status") != "PASS" or not smoke.get("checks") or not all(smoke["checks"].values()):
                raise QualificationFailure("synthetic TLS/proxy compatibility checks did not all pass")
            report["phase_status"]["proxy_smoke"] = "PASS"
        except Exception as error:
            report["phase_status"]["proxy_smoke"] = "FAIL"
            report["errors"].append({"phase": "proxy_smoke", "error": str(error)})
        try:
            trivy = str(Path(arguments.trivy).resolve())
            if not Path(trivy).is_file():
                raise QualificationFailure("checksum-pinned Trivy executable is unavailable")
            scan_started = dt.datetime.now(dt.timezone.utc)
            report["trivy"] = _scan(image, trivy, cache_dir, report_dir, scan_started)
            report["phase_status"]["trivy"] = "PASS" if report["trivy"]["high_count"] == 0 and report["trivy"]["critical_count"] == 0 else "FAIL"
            if report["phase_status"]["trivy"] == "FAIL":
                report["errors"].append({"phase": "trivy_gate", "error": "HIGH/CRITICAL vulnerability count is nonzero"})
        except Exception as error:
            report["phase_status"]["trivy"] = "FAIL"
            report["errors"].append({"phase": "trivy", "error": str(error)})

    required = ("base_identity", "build", "runtime", "proxy_smoke", "trivy")
    if all(report["phase_status"][name] == "PASS" for name in required):
        try:
            report["archive"] = _save_qualified_image(image, report["local_image_identity"], report_dir)
            report["phase_status"]["archive"] = "PASS"
        except Exception as error:
            report["phase_status"]["archive"] = "FAIL"
            report["errors"].append({"phase": "archive", "error": str(error)})
    else:
        report["phase_status"]["archive"] = "NOT_CREATED"

    report["security_gate"] = "PASS" if all(report["phase_status"][name] == "PASS" for name in required + ("archive",)) else "FAIL"
    report["completed_at"] = dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")
    _write_json(report_dir / "qualification.json", report)
    trivy_info = report.get("trivy") or {}
    db_info = trivy_info.get("database") or {}
    vulnerability_db = db_info.get("vulnerability_db") or {}
    _write_json(report_dir / "qualification-manifest.json", {
        "schema_version": 1, "source_revision": revision, "platform": PLATFORM, "base_index_digest": BASE_INDEX_DIGEST,
        "qualification": report["security_gate"], "local_image_identity": report.get("local_image_identity"),
        "trivy": report.get("trivy"), "archive": report.get("archive"), "phase_status": report["phase_status"],
    })
    lines = [
        "# Derived Nginx image qualification", "", "| Field | Result |", "|---|---|",
        f"| Source revision | `{revision}` |", f"| Base index | `{BASE_INDEX_DIGEST}` |", f"| Platform | `{PLATFORM}` |",
        f"| Local image tag | `{image}` |", f"| Config digest | `{(report.get('local_image_identity') or {}).get('config_digest', 'unavailable')}` |",
        f"| Trivy version | `{db_info.get('trivy_version', 'unavailable')}` |",
        f"| Trivy DB updated | `{vulnerability_db.get('UpdatedAt', 'unavailable')}` |",
        f"| HIGH | `{trivy_info.get('high_count', 'unavailable')}` |",
        f"| CRITICAL | `{trivy_info.get('critical_count', 'unavailable')}` |",
        f"| SPDX SBOM | `{trivy_info.get('sbom_status', 'not generated')}` |",
        f"| Security gate | **{report['security_gate']}** |", "",
    ]
    lines.extend(f"- **{name}:** {status}" for name, status in report["phase_status"].items())
    lines.extend("- Error: " + str(error["phase"]) + " — " + str(error["error"]) for error in report["errors"])
    (report_dir / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("NGINX_SECURITY_GATE=" + report["security_gate"])
    return 0 if report["security_gate"] == "PASS" else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report-dir", required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--trivy", required=True)
    return run(parser.parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
