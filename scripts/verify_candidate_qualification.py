#!/usr/bin/env python3
"""Fail-closed deployment preflight for a paired 3.2 qualification Artifact.

This verifies a downloaded GitHub Actions Artifact against its API digest,
specific workflow run attempts and successful jobs, merged-source ancestry,
and live GHCR index -> linux/amd64 manifest -> config identities. It never
deploys or modifies a container.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import io
import json
import os
import pathlib
import re
import sys
import zipfile
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
from client_compatibility_contract import compatibility_evidence_names, release_client_baseline


REPOSITORY = "404404/HardwareStatus"
SOURCE_BRANCH = "3.0"
PUBLISHER_WORKFLOWS = {
    "3.2": ".github/workflows/publish-hardwarestatus-3.2-candidate.yml",
    "3.2.1": ".github/workflows/publish-hardwarestatus-3.2.1-candidate.yml",
    "3.2.2": ".github/workflows/publish-hardwarestatus-3.2.2-candidate.yml",
}
PUBLISHER_WORKFLOW = PUBLISHER_WORKFLOWS["3.2"]
CI_WORKFLOW = ".github/workflows/ci.yml"
PUBLISHER_JOBS = {"source", "catalog", "validate", "publish", "published-image-validation"}
CI_JOBS = {"catalog", "contracts", "go", "python", "client-runtime", "frontend", "compose", "images", "security"}
SHA40 = re.compile(r"^[0-9a-f]{40}$")
SHA256 = re.compile(r"^sha256:[0-9a-f]{64}$")
REPOS = {
    "server": "ghcr.io/404404/hardwarestatus-server",
    "client": "ghcr.io/404404/hardwarestatus-client",
}
ACCEPT = ", ".join((
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
))
INDEX_MEDIA_TYPES = {
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
}
MANIFEST_MEDIA_TYPES = {
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
}
CONFIG_MEDIA_TYPES = {
    "application/vnd.oci.image.config.v1+json",
    "application/vnd.docker.container.image.v1+json",
}


class VerificationError(ValueError):
    pass


def _api_json(path: str, token: str) -> dict | list:
    request = Request(
        "https://api.github.com" + path,
        headers={"Accept": "application/vnd.github+json", "Authorization": "Bearer " + token,
                 "User-Agent": "HardwareStatus-qualification-verifier",
                 "X-GitHub-Api-Version": "2022-11-28"},
    )
    try:
        with urlopen(request, timeout=20) as response:
            value = json.load(response)
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise VerificationError("GitHub qualification evidence API is unavailable") from exc
    if not isinstance(value, (dict, list)):
        raise VerificationError("GitHub API returned an invalid response")
    return value


def _check_jobs(token: str, run_id: int, attempt: int, required: set[str]) -> None:
    response = _api_json(
        f"/repos/{REPOSITORY}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100", token
    )
    jobs = response.get("jobs") if isinstance(response, dict) else None
    if not isinstance(jobs, list):
        raise VerificationError("workflow run jobs response is incomplete")
    names = [job.get("name") for job in jobs if isinstance(job, dict)]
    if (len(names) != len(jobs) or len(names) != len(set(names)) or set(names) != required
            or any(job.get("conclusion") != "success" for job in jobs)):
        raise VerificationError("recorded workflow attempt does not contain the exact successful required job set")


def _run_attempt(token: str, run_id: int, attempt: int) -> dict:
    response = _api_json(f"/repos/{REPOSITORY}/actions/runs/{run_id}/attempts/{attempt}", token)
    if not isinstance(response, dict):
        raise VerificationError("workflow run attempt response is invalid")
    return response


def _workflow_path(run: dict) -> str:
    value = run.get("path")
    if not isinstance(value, str):
        return ""
    return value.split("@", 1)[0]


def _check_trusted_source(token: str, record: dict) -> None:
    source = record["source"]
    sha = source["sha"]
    if not SHA40.fullmatch(sha) or source.get("branch") != SOURCE_BRANCH:
        raise VerificationError("source identity or trusted branch is invalid")
    pulls = _api_json(f"/repos/{REPOSITORY}/commits/{sha}/pulls?per_page=100", token)
    if not isinstance(pulls, list):
        raise VerificationError("merged source pull request evidence is invalid")
    matches = [pull for pull in pulls if isinstance(pull, dict)
               and pull.get("merge_commit_sha") == sha and pull.get("state") == "closed"
               and pull.get("merged_at") and (pull.get("base") or {}).get("ref") == SOURCE_BRANCH
               and (((pull.get("base") or {}).get("repo") or {}).get("full_name", "").lower() == REPOSITORY.lower())
               and ((pull.get("head") or {}).get("repo") or {}).get("full_name", "").lower() == REPOSITORY.lower()]
    if len(matches) != 1 or matches[0].get("number") != source.get("merged_pull_request"):
        raise VerificationError("source is not the unique exact merge commit of its recorded same-repository PR")
    comparison = _api_json(f"/repos/{REPOSITORY}/compare/{sha}...{SOURCE_BRANCH}", token)
    if not isinstance(comparison, dict) or comparison.get("behind_by") != 0 or comparison.get("status") not in {"ahead", "identical"}:
        raise VerificationError("source is no longer reachable from trusted branch 3.0")
    workflow_sha = record["publisher"].get("workflow_sha")
    workflow_comparison = _api_json(
        f"/repos/{REPOSITORY}/compare/{workflow_sha}...{SOURCE_BRANCH}", token
    )
    if (not isinstance(workflow_comparison, dict) or workflow_comparison.get("behind_by") != 0
            or workflow_comparison.get("status") not in {"ahead", "identical"}):
        raise VerificationError("Publisher workflow revision is not reachable from trusted branch 3.0")


def _check_workflows(token: str, record: dict) -> None:
    publisher = record["publisher"]
    publisher_id, publisher_attempt = publisher["run_id"], publisher["run_attempt"]
    run = _run_attempt(token, publisher_id, publisher_attempt)
    if (run.get("id") != publisher_id or run.get("run_attempt") != publisher_attempt or run.get("status") != "completed"
            or run.get("conclusion") != "success" or run.get("event") != "workflow_dispatch"
            or run.get("head_branch") != SOURCE_BRANCH or run.get("head_sha") != publisher.get("workflow_sha")
            or _workflow_path(run) != PUBLISHER_WORKFLOWS[record["release_version"]]):
        raise VerificationError("Publisher workflow revision or exact successful attempt does not match the record")
    _check_jobs(token, publisher_id, publisher_attempt, PUBLISHER_JOBS)

    ci = record["source"]["ci"]
    ci_id, ci_attempt = ci["run_id"], ci["run_attempt"]
    ci_run = _run_attempt(token, ci_id, ci_attempt)
    if (ci_run.get("id") != ci_id or ci_run.get("run_attempt") != ci_attempt or ci_run.get("status") != "completed"
            or ci_run.get("conclusion") != "success" or ci_run.get("event") != "push"
            or ci_run.get("head_branch") != SOURCE_BRANCH or ci_run.get("head_sha") != record["source"]["sha"]
            or _workflow_path(ci_run) != CI_WORKFLOW):
        raise VerificationError("full CI is not the exact successful trusted-branch source attempt")
    _check_jobs(token, ci_id, ci_attempt, CI_JOBS)


def _download_artifact_metadata(token: str, artifact_id: int) -> dict:
    value = _api_json(f"/repos/{REPOSITORY}/actions/artifacts/{artifact_id}", token)
    if not isinstance(value, dict) or value.get("expired") is not False:
        raise VerificationError("qualification Artifact is unavailable or expired")
    return value


def _safe_zip_record(data: bytes, expected_name: str, hashes: dict) -> dict:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (OSError, zipfile.BadZipFile) as exc:
        raise VerificationError("downloaded qualification Artifact is not a valid ZIP") from exc
    with archive:
        names = archive.namelist()
        if len(names) > 16 or len(set(names)) != len(names):
            raise VerificationError("qualification Artifact has duplicate or unexpected entries")
        total_uncompressed = 0
        for info in archive.infolist():
            path = info.filename
            if (path.startswith("/") or ".." in path.split("/") or info.flag_bits & 0x1
                    or (info.external_attr >> 16) & 0o170000 == 0o120000):
                raise VerificationError("qualification Artifact contains an unsafe member")
            if info.file_size > 128 << 20:
                raise VerificationError("qualification Artifact member exceeds the size limit")
            total_uncompressed += info.file_size
            if total_uncompressed > 256 << 20:
                raise VerificationError("qualification Artifact expands beyond the size limit")
        matches = [name for name in names if name == expected_name or name.endswith("/" + expected_name)]
        if len(matches) != 1:
            raise VerificationError("qualification record is missing or duplicated in the Artifact")
        record = json.loads(archive.read(matches[0]))
        if not isinstance(record, dict):
            raise VerificationError("qualification record has an invalid JSON shape")
        expected_keys = {"runtime", "server_sbom", "client_sbom", "server_vulnerabilities", "client_vulnerabilities"}
        baseline = release_client_baseline(record.get("release_version"))
        if baseline:
            expected_keys.update(compatibility_evidence_names(baseline)[:2])
        if set(hashes) != expected_keys:
            raise VerificationError("qualification evidence inventory is invalid")
        evidence_names = set()
        for key, expected in hashes.items():
            entries = record.get("evidence", {})
            item = entries.get(key) if isinstance(entries, dict) else None
            if not isinstance(item, dict) or not isinstance(item.get("file"), str):
                raise VerificationError("qualification evidence file inventory is malformed")
            candidate = [name for name in names if name == item["file"] or name.endswith("/" + item["file"])]
            if len(candidate) != 1:
                raise VerificationError("qualification evidence file is missing or duplicated in the same Artifact")
            evidence_name = candidate[0]
            if evidence_name in evidence_names:
                raise VerificationError("qualification evidence reuses one Artifact member")
            evidence_names.add(evidence_name)
            payload = archive.read(evidence_name)
            if hashlib.sha256(payload).hexdigest() != item.get("sha256") or len(payload) != item.get("size"):
                raise VerificationError("qualification evidence hash differs from its record")
            if baseline and key == compatibility_evidence_names(baseline)[0]:
                expected = {"status": "passed", "server_revision": record["source"]["sha"],
                            "server_image": record["images"]["server"]["reference"], "client": baseline}
                if json.loads(payload) != expected:
                    raise VerificationError("3.2 compatibility evidence is not bound to the qualified pair")
        actual_files = {name for name in names if not name.endswith("/")}
        if actual_files != {matches[0], *evidence_names}:
            raise VerificationError("qualification Artifact has unrecorded files")
        return record


def _record_artifact_binding(token: str, artifact_id: int, artifact_zip: pathlib.Path, record: dict) -> None:
    metadata = _download_artifact_metadata(token, artifact_id)
    publisher = record["publisher"]
    expected_name = f"hardwarestatus-{record['release_version']}-qualification-{record['source']['sha']}-{publisher['run_id']}-{publisher['run_attempt']}"
    workflow_run = metadata.get("workflow_run")
    digest = metadata.get("digest")
    if (metadata.get("id") != artifact_id or metadata.get("name") != expected_name or not isinstance(workflow_run, dict)
            or workflow_run.get("id") != publisher["run_id"]
            or workflow_run.get("head_sha") != publisher["workflow_sha"]
            or workflow_run.get("head_branch") != SOURCE_BRANCH
            or not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)):
        raise VerificationError("qualification Artifact is not bound to the recorded Publisher run")
    archive_hash = hashlib.sha256(artifact_zip.read_bytes()).hexdigest()
    if digest != "sha256:" + archive_hash or metadata.get("size_in_bytes") != artifact_zip.stat().st_size:
        raise VerificationError("downloaded Artifact bytes differ from GitHub's recorded digest or size")


def _ghcr_json(repository: str, item: str, token: str | None, *, blob: bool = False) -> tuple[bytes, dict]:
    url = f"https://ghcr.io/v2/{repository}/{item}"
    headers = {"Accept": ACCEPT, "User-Agent": "HardwareStatus-qualification-verifier"}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = Request(url, headers=headers)
    try:
        with urlopen(request, timeout=30) as response:
            payload = response.read((16 << 20) + 1)
            if len(payload) > 16 << 20:
                raise VerificationError("Registry manifest or config exceeds the size limit")
            return payload, dict(response.headers.items())
    except HTTPError as exc:
        if exc.code == 401 and not token:
            challenge = exc.headers.get("WWW-Authenticate", "")
            if not challenge.startswith("Bearer "):
                raise VerificationError("GHCR did not provide a safe anonymous token challenge") from exc
            parameters = dict(re.findall(r'([A-Za-z][A-Za-z0-9_-]*)="([^"\\]*)"', challenge[7:]))
            if parameters.get("realm") != "https://ghcr.io/token" or parameters.get("service") != "ghcr.io":
                raise VerificationError("GHCR anonymous token challenge is not from the trusted token service") from exc
            token_url = parameters["realm"] + "?" + urlencode({"service": "ghcr.io", "scope": "repository:" + repository + ":pull"})
            try:
                with urlopen(Request(token_url, headers={"User-Agent": "HardwareStatus-qualification-verifier"}), timeout=20) as token_response:
                    token_payload = json.load(token_response)
                bearer = token_payload.get("token") or token_payload.get("access_token")
                if not isinstance(bearer, str) or not bearer:
                    raise VerificationError("GHCR anonymous read token is unavailable")
            except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as token_exc:
                raise VerificationError("GHCR anonymous read token request failed") from token_exc
            return _ghcr_json(repository, item, bearer, blob=blob)
        raise VerificationError("pinned GHCR image is unavailable") from exc
    except (URLError, TimeoutError) as exc:
        raise VerificationError("GHCR image identity is unavailable") from exc


def resolve_ghcr_image(component: str, digest: str, tag: str, source_sha: str, version: str = "3.2") -> dict:
    repository = REPOS[component].removeprefix("ghcr.io/")
    root_bytes, root_headers = _ghcr_json(repository, "manifests/" + digest, None)
    if "sha256:" + hashlib.sha256(root_bytes).hexdigest() != digest:
        raise VerificationError("Registry index bytes do not match the pinned digest")
    tag_bytes, _ = _ghcr_json(repository, "manifests/" + tag, None)
    if "sha256:" + hashlib.sha256(tag_bytes).hexdigest() != digest:
        raise VerificationError("candidate tag no longer points to the qualified immutable index")
    try:
        index = json.loads(root_bytes)
    except json.JSONDecodeError as exc:
        raise VerificationError("Registry index JSON is invalid") from exc
    root_media = next((value.split(";", 1)[0].strip().lower() for key, value in root_headers.items()
                       if key.lower() == "content-type"), "")
    descriptors = index.get("manifests") if isinstance(index, dict) else None
    if (not isinstance(index, dict) or index.get("schemaVersion") != 2
            or not isinstance(descriptors, list)
            or (root_media and root_media not in INDEX_MEDIA_TYPES)):
        raise VerificationError("candidate image reference is not a multi-platform index")
    matches = []
    for item in descriptors:
        platform = item.get("platform") if isinstance(item, dict) else None
        if (isinstance(platform, dict) and platform.get("os") == "linux"
                and platform.get("architecture") == "amd64"
                and platform.get("variant") in (None, "")):
            matches.append(item)
    if (len(matches) != 1 or not isinstance(matches[0].get("digest"), str)
            or not SHA256.fullmatch(matches[0]["digest"])):
        raise VerificationError("Registry index does not contain exactly one linux/amd64 manifest")
    manifest_digest = matches[0]["digest"]
    manifest_bytes, manifest_headers = _ghcr_json(repository, "manifests/" + manifest_digest, None)
    if "sha256:" + hashlib.sha256(manifest_bytes).hexdigest() != manifest_digest:
        raise VerificationError("platform manifest bytes do not match the index descriptor")
    try:
        manifest = json.loads(manifest_bytes)
    except json.JSONDecodeError as exc:
        raise VerificationError("platform manifest JSON is invalid") from exc
    manifest_media = next((value.split(";", 1)[0].strip().lower() for key, value in manifest_headers.items()
                           if key.lower() == "content-type"), "")
    if (not isinstance(manifest, dict) or manifest.get("schemaVersion") != 2
            or (manifest_media and manifest_media not in MANIFEST_MEDIA_TYPES)):
        raise VerificationError("platform manifest media type or schema is unsupported")
    config = manifest.get("config") if isinstance(manifest, dict) else None
    if not isinstance(config, dict):
        raise VerificationError("platform manifest config descriptor is malformed")
    config_digest = config.get("digest")
    if (not isinstance(config_digest, str) or not SHA256.fullmatch(config_digest)
            or config.get("mediaType") not in CONFIG_MEDIA_TYPES):
        raise VerificationError("platform manifest config digest is missing or malformed")
    config_bytes, _ = _ghcr_json(repository, "blobs/" + config_digest, None, blob=True)
    if "sha256:" + hashlib.sha256(config_bytes).hexdigest() != config_digest:
        raise VerificationError("OCI config blob bytes do not match the platform manifest")
    try:
        config_json = json.loads(config_bytes)
    except json.JSONDecodeError as exc:
        raise VerificationError("OCI config JSON is invalid") from exc
    if not isinstance(config_json, dict) or not isinstance(config_json.get("config"), dict):
        raise VerificationError("OCI config document is malformed")
    image_config = config_json["config"]
    labels = image_config.get("Labels") or {}
    if not isinstance(labels, dict):
        raise VerificationError("OCI config labels are malformed")
    if (config_json.get("os") != "linux" or config_json.get("architecture") != "amd64"
            or labels.get("org.opencontainers.image.version") != version
            or labels.get("org.opencontainers.image.revision") != source_sha
            or labels.get("io.hardwarestatus.component") != component):
        raise VerificationError("OCI config platform, release, source, or component label mismatches")
    return {"index_digest": digest, "platform_manifest_digest": manifest_digest, "config_digest": config_digest}


def validate_record(record: dict) -> None:
    if (type(record.get("schema_version")) is not int or record.get("schema_version") != 1
            or record.get("qualification_status") != "passed"
            or record.get("release_version") not in PUBLISHER_WORKFLOWS or record.get("release_line") != "paired-server-client"):
        raise VerificationError("qualification record is incomplete or not a paired 3.2 pass")
    if record.get("purpose") != "deployment qualification only; not a release tag or production authorization":
        raise VerificationError("qualification record purpose is missing or unsupported")
    generated_at = record.get("generated_at")
    if not isinstance(generated_at, str):
        raise VerificationError("qualification record generation time is missing")
    try:
        parsed_generated_at = dt.datetime.fromisoformat(generated_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise VerificationError("qualification record generation time is invalid") from exc
    if parsed_generated_at.tzinfo is None or parsed_generated_at.utcoffset() != dt.timedelta(0):
        raise VerificationError("qualification record generation time must be UTC")
    source, publisher, images = record.get("source"), record.get("publisher"), record.get("images")
    if not isinstance(source, dict) or not isinstance(publisher, dict) or not isinstance(images, dict):
        raise VerificationError("qualification record identity sections are missing")
    if publisher.get("workflow") != PUBLISHER_WORKFLOWS[record["release_version"]] or publisher.get("ref") != "refs/heads/3.0" or publisher.get("event") != "workflow_dispatch":
        raise VerificationError("qualification record is not from the trusted 3.0 Publisher")
    if source.get("repository") != REPOSITORY or source.get("branch") != SOURCE_BRANCH:
        raise VerificationError("qualification source repository or branch is not trusted")
    if not SHA40.fullmatch(str(source.get("sha", ""))) or not SHA40.fullmatch(str(publisher.get("workflow_sha", ""))):
        raise VerificationError("qualification record contains an invalid full source SHA")
    if record.get("candidate_tag") != record["release_version"] + "-" + source["sha"]:
        raise VerificationError("candidate tag does not bind the exact source SHA")
    if type(source.get("merged_pull_request")) is not int or source["merged_pull_request"] <= 0:
        raise VerificationError("qualification record merged PR number is invalid")
    ci = source.get("ci")
    if (not isinstance(ci, dict) or ci.get("workflow") != CI_WORKFLOW
            or ci.get("event") != "push" or ci.get("branch") != SOURCE_BRANCH
            or ci.get("head_sha") != source["sha"] or ci.get("required_jobs") != sorted(CI_JOBS)
            or any(type(ci.get(key)) is not int or ci[key] <= 0 for key in ("run_id", "run_attempt"))):
        raise VerificationError("qualification record exact source CI identity is malformed")
    if (any(type(publisher.get(key)) is not int or publisher[key] <= 0 for key in ("run_id", "run_attempt"))
            or publisher.get("required_jobs") != sorted(PUBLISHER_JOBS)):
        raise VerificationError("qualification record Publisher run identity is malformed")
    if set(images) != set(REPOS):
        raise VerificationError("qualification record must contain exactly the paired Server and Client images")
    catalog = record.get("catalog")
    if (not isinstance(catalog, dict) or not SHA40.fullmatch(str(catalog.get("revision", "")))
            or type(catalog.get("schema")) is not int or catalog.get("schema") != 2
            or not re.fullmatch(r"[0-9a-f]{64}", str(catalog.get("sha256", "")))):
        raise VerificationError("Catalog revision/schema/checksum contract is invalid")
    for component, repo in REPOS.items():
        image = images.get(component)
        if not isinstance(image, dict) or image.get("repository") != repo or image.get("platform") != "linux/amd64" or image.get("revision") != source["sha"]:
            raise VerificationError("candidate image repository, platform, or revision mismatch")
        if image.get("candidate_tag") != record["candidate_tag"] or not SHA256.fullmatch(str(image.get("index_digest", ""))):
            raise VerificationError("candidate image tag or digest is invalid")
        if not SHA256.fullmatch(str(image.get("platform_manifest_digest", ""))) or not SHA256.fullmatch(str(image.get("config_digest", ""))):
            raise VerificationError("candidate image manifest or config digest is invalid")
        if image.get("reference") != repo + "@" + image["index_digest"]:
            raise VerificationError("candidate image reference is not digest-pinned to its recorded repository")
    if images["server"]["index_digest"] == images["client"]["index_digest"]:
        raise VerificationError("Server and Client cannot share a Registry index digest")
    checks = record.get("checks")
    required_checks = {"published_digest_provenance", "device_v2_authenticated_smoke", "client_3_0_1_compatibility",
                       "client_3_0_compatibility", "rc3_compatibility", "server_persistence_restart_recovery",
                       "runtime_and_catalog", "spdx_sbom", "trivy_high_critical"}
    baseline = release_client_baseline(record["release_version"])
    if baseline:
        required_checks.add(compatibility_evidence_names(baseline)[0])
    if not isinstance(checks, dict) or any(checks.get(key) != "passed" for key in required_checks):
        raise VerificationError("qualification record is missing a required post-publication check")
    if checks.get("trivy_version") != "0.76.2" or not isinstance(checks.get("trivy_database"), dict):
        raise VerificationError("qualification record does not pin Trivy and its database metadata")
    if any(not checks["trivy_database"].get(key) for key in ("Version", "UpdatedAt", "DownloadedAt", "NextUpdate")):
        raise VerificationError("qualification record Trivy database metadata is incomplete")
    counts = checks.get("vulnerability_counts")
    if not isinstance(counts, dict) or any(
        type((counts.get(c) or {}).get(k)) is not int or (counts.get(c) or {}).get(k) != 0
        for c in ("server", "client") for k in ("high", "critical")
    ):
        raise VerificationError("qualification record does not prove zero HIGH/CRITICAL findings")
    evidence = record.get("evidence")
    expected_evidence = {"runtime", "server_sbom", "client_sbom", "server_vulnerabilities", "client_vulnerabilities"}
    if baseline:
        expected_evidence.update(compatibility_evidence_names(baseline)[:2])
    if not isinstance(evidence, dict) or set(evidence) != expected_evidence:
        raise VerificationError("qualification record evidence inventory is incomplete")
    expected_files = {
        "runtime": "hardwarestatus-client-runtime.json", "server_sbom": "server.spdx.json",
        "client_sbom": "client.spdx.json", "server_vulnerabilities": "server-vulnerabilities.json",
        "client_vulnerabilities": "client-vulnerabilities.json",
        "client_3_2_compatibility": "client-3.2-compatibility.json",
        "client_3_2_runtime": "hardwarestatus-client-runtime-3.2.json",
    }
    if baseline:
        compatibility_key, runtime_key, compatibility_file, runtime_file = compatibility_evidence_names(baseline)
        expected_files.update({compatibility_key: compatibility_file, runtime_key: runtime_file})
    for key, item in evidence.items():
        if (not isinstance(item, dict) or item.get("file") != expected_files[key] or not isinstance(item.get("file"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", str(item.get("sha256", "")))
                or not isinstance(item.get("size"), int) or item["size"] < 0):
            raise VerificationError("qualification evidence metadata is malformed")


def verify_record(record: dict, artifact_zip: pathlib.Path, artifact_id: int, token: str, expected_version: str = "3.2") -> dict:
    validate_record(record)
    if record["release_version"] != expected_version:
        raise VerificationError("qualification release does not match the requested version")
    if artifact_id <= 0 or not token:
        raise VerificationError("GitHub artifact ID or read token is unavailable")
    _record_artifact_binding(token, artifact_id, artifact_zip, record)
    _check_trusted_source(token, record)
    _check_workflows(token, record)
    identities = {}
    for component, image in record["images"].items():
        resolved = resolve_ghcr_image(component, image["index_digest"], image["candidate_tag"], record["source"]["sha"], record["release_version"])
        expected = {key: image[key] for key in ("index_digest", "platform_manifest_digest", "config_digest")}
        if resolved != expected:
            raise VerificationError("live Registry image chain differs from the qualification record")
        identities[component] = resolved
    return identities


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-zip", required=True)
    parser.add_argument("--artifact-id", type=int, required=True)
    parser.add_argument("--github-token-env", default="GH_TOKEN")
    parser.add_argument("--version", choices=tuple(PUBLISHER_WORKFLOWS), default="3.2")
    args = parser.parse_args()
    path = os.path.abspath(args.artifact_zip)
    if os.path.islink(path) or not os.path.isfile(path):
        print("DEPLOYMENT_QUALIFICATION=FAIL: Artifact ZIP must be a regular non-symlink file", file=sys.stderr)
        return 1
    token = os.environ.get(args.github_token_env, "")
    try:
        data = open(path, "rb").read((256 << 20) + 1)
        if len(data) > 256 << 20:
            raise VerificationError("qualification Artifact exceeds the maximum size")
        # The record is read once to discover its evidence inventory; all members
        # are then hash-checked and bound to the same Artifact before API checks.
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            records = [name for name in archive.namelist() if name == "candidate-qualification.json" or name.endswith("/candidate-qualification.json")]
            if len(records) != 1:
                raise VerificationError("qualification JSON is missing or duplicated")
            record = json.loads(archive.read(records[0]))
        record = _safe_zip_record(data, "candidate-qualification.json", record.get("evidence") or {})
        identities = verify_record(record, pathlib.Path(path), args.artifact_id, token, args.version)
    except (VerificationError, OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile) as exc:
        print("DEPLOYMENT_QUALIFICATION=FAIL: " + str(exc), file=sys.stderr)
        return 1
    for component, identity in identities.items():
        upper = component.upper()
        print(f"{upper}_INDEX_DIGEST={identity['index_digest']}")
        print(f"{upper}_AMD64_MANIFEST={identity['platform_manifest_digest']}")
        print(f"{upper}_CONFIG_DIGEST={identity['config_digest']}")
    print("DEPLOYMENT_QUALIFICATION=PASS")
    print("NO_DEPLOYMENT_PERFORMED=YES")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
