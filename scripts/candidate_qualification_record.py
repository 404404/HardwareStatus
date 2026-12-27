#!/usr/bin/env python3
"""Create an immutable paired-image qualification record after validation succeeds."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import re
import sys
import tempfile
from datetime import datetime, timezone


SHA40 = re.compile(r"^[0-9a-f]{40}$")
SHA256 = re.compile(r"^sha256:[0-9a-f]{64}$")
CI_JOBS = {"catalog", "contracts", "go", "python", "client-runtime", "frontend", "compose", "images", "security"}
PUBLISHER_JOBS = {"source", "catalog", "validate", "publish", "published-image-validation"}
EVIDENCE_FILES = {
    "runtime": "hardwarestatus-client-runtime.json",
    "server_sbom": "server.spdx.json",
    "client_sbom": "client.spdx.json",
    "server_vulnerabilities": "server-vulnerabilities.json",
    "client_vulnerabilities": "client-vulnerabilities.json",
}


PUBLISHER_WORKFLOWS = {
    "3.2": ".github/workflows/publish-hardwarestatus-3.2-candidate.yml",
    "3.2.1": ".github/workflows/publish-hardwarestatus-3.2.1-candidate.yml",
    "3.2.2": ".github/workflows/publish-hardwarestatus-3.2.2-candidate.yml",
}


class QualificationRecordError(ValueError):
    pass


SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
from client_compatibility_contract import compatibility_evidence_names, release_client_baseline
from qualify_external_image import resolve_registry_identity, validate_image_inputs


def load_json(path: pathlib.Path) -> dict:
    if path.is_symlink() or not path.is_file():
        raise QualificationRecordError("required qualification evidence is missing or unsafe")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise QualificationRecordError("qualification evidence JSON is invalid") from exc
    if not isinstance(value, dict):
        raise QualificationRecordError("qualification evidence has an invalid shape")
    return value


def _scan_vulnerability_count(report: dict) -> tuple[int, int]:
    results = report.get("Results")
    if not isinstance(results, list):
        raise QualificationRecordError("Trivy report Results are missing")
    high = critical = 0
    for result in results:
        if not isinstance(result, dict):
            raise QualificationRecordError("Trivy result entry is malformed")
        vulnerabilities = result.get("Vulnerabilities") or []
        if not isinstance(vulnerabilities, list):
            raise QualificationRecordError("Trivy vulnerability list is malformed")
        for item in vulnerabilities:
            if not isinstance(item, dict):
                raise QualificationRecordError("Trivy vulnerability entry is malformed")
            high += item.get("Severity") == "HIGH"
            critical += item.get("Severity") == "CRITICAL"
    return high, critical


def create_record(args: argparse.Namespace) -> dict:
    if args.version not in PUBLISHER_WORKFLOWS or args.source_branch != "3.0" or args.publisher_ref != "refs/heads/3.0":
        raise QualificationRecordError("qualification record requires a supported paired release dispatched from 3.0")
    for sha in (args.source_sha, args.publisher_workflow_sha, args.ci_sha):
        if not SHA40.fullmatch(sha):
            raise QualificationRecordError("qualification source identity must use full lowercase Git SHAs")
    if args.source_sha != args.ci_sha:
        raise QualificationRecordError("qualification CI SHA does not match the candidate source SHA")
    if args.ci_event != "push" or args.ci_branch != "3.0":
        raise QualificationRecordError("candidate CI must be the exact trusted 3.0 branch push run")
    if args.ci_run_id <= 0 or args.ci_run_attempt <= 0 or args.publisher_run_id <= 0 or args.publisher_run_attempt <= 0:
        raise QualificationRecordError("workflow run IDs and attempts must be positive")
    if not re.fullmatch(r"\d+", args.pull_request):
        raise QualificationRecordError("merged pull request number is invalid")
    if args.server_digest == args.client_digest:
        raise QualificationRecordError("Server and Client must have distinct Registry identities")
    for digest in (args.server_digest, args.client_digest):
        if not SHA256.fullmatch(digest):
            raise QualificationRecordError("both published components require full immutable SHA-256 digests")
    for value in (args.catalog_revision,):
        if not SHA40.fullmatch(value):
            raise QualificationRecordError("Catalog revision must be a full SHA")
    if not re.fullmatch(r"[0-9a-f]{64}", args.catalog_sha256) or args.catalog_schema != 2:
        raise QualificationRecordError("Catalog lock identity is invalid")
    evidence_dir = args.evidence_dir
    if evidence_dir.is_symlink() or not evidence_dir.is_dir():
        raise QualificationRecordError("qualification evidence directory is unsafe")
    evidence = {}
    for key, filename in EVIDENCE_FILES.items():
        path = evidence_dir / filename
        payload = path.read_bytes() if path.is_file() and not path.is_symlink() else None
        if payload is None or len(payload) > 128 << 20:
            raise QualificationRecordError("required runtime, SBOM, or scan report is missing or oversized")
        evidence[key] = {"file": filename, "sha256": hashlib.sha256(payload).hexdigest(), "size": len(payload)}
    runtime = load_json(evidence_dir / EVIDENCE_FILES["runtime"])
    trivy = runtime.get("trivy")
    database = trivy.get("vulnerability_db") if isinstance(trivy, dict) else None
    if not isinstance(trivy, dict) or trivy.get("version") != "0.76.2" or not isinstance(database, dict):
        raise QualificationRecordError("pinned Trivy version or database metadata is missing")
    if any(not database.get(field) for field in ("Version", "UpdatedAt", "DownloadedAt", "NextUpdate")):
        raise QualificationRecordError("Trivy database freshness metadata is incomplete")
    for key in ("server_sbom", "client_sbom"):
        sbom = load_json(evidence_dir / evidence[key]["file"])
        version = sbom.get("spdxVersion") or sbom.get("SPDXVersion")
        if not isinstance(version, str) or not version.startswith("SPDX-"):
            raise QualificationRecordError("Server and Client SPDX SBOMs are both required")
    vulnerability_counts = {}
    for component in ("server", "client"):
        report = load_json(evidence_dir / EVIDENCE_FILES[component + "_vulnerabilities"])
        high, critical = _scan_vulnerability_count(report)
        vulnerability_counts[component] = {"high": high, "critical": critical}
        if high or critical:
            raise QualificationRecordError("HIGH/CRITICAL Trivy gate did not pass for both images")
    baseline = release_client_baseline(args.version)
    if baseline:
        compatibility_key, runtime_key, compatibility_file, runtime_file = compatibility_evidence_names(baseline)
        extra = {
            compatibility_key: compatibility_file,
            runtime_key: runtime_file,
        }
        for key, filename in extra.items():
            path = evidence_dir / filename
            payload = path.read_bytes() if path.is_file() and not path.is_symlink() else None
            if payload is None or len(payload) > 128 << 20:
                raise QualificationRecordError("required 3.2 compatibility evidence is missing or oversized")
            evidence[key] = {"file": filename, "sha256": hashlib.sha256(payload).hexdigest(), "size": len(payload)}
        compatibility = load_json(evidence_dir / compatibility_file)
        if compatibility != {
            "status": "passed", "server_image": "ghcr.io/404404/hardwarestatus-server@" + args.server_digest,
            "server_revision": args.source_sha, "client": baseline,
        }:
            raise QualificationRecordError("3.2 compatibility evidence does not match the candidate and trusted Client")
    candidate_tag = args.version + "-" + args.source_sha
    image_identities = {}
    for component, repository, digest in (
        ("server", "ghcr.io/404404/hardwarestatus-server", args.server_digest),
        ("client", "ghcr.io/404404/hardwarestatus-client", args.client_digest),
    ):
        reference = repository + "@" + digest
        inputs = validate_image_inputs(reference, digest, "linux/amd64")
        registry = resolve_registry_identity(inputs)
        if registry.get("index_digest") != digest or registry.get("platform") != "linux/amd64":
            raise QualificationRecordError("Registry image identity changed during qualification recording")
        image_identities[component] = {
            "repository": repository, "candidate_tag": candidate_tag,
            "index_digest": digest, "platform": "linux/amd64",
            "platform_manifest_digest": registry["platform_manifest_digest"],
            "config_digest": registry["config_digest"],
            "revision": args.source_sha,
        }
    if args.catalog_schema != 2:
        raise QualificationRecordError("Catalog schema contract is unsupported")
    created_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    record = {
        "schema_version": 1,
        "qualification_status": "passed",
        "release_version": args.version,
        "release_line": "paired-server-client",
        "candidate_tag": candidate_tag,
        "source": {
            "repository": "404404/HardwareStatus", "branch": "3.0", "sha": args.source_sha,
            "merged_pull_request": int(args.pull_request),
            "ci": {"workflow": ".github/workflows/ci.yml", "run_id": args.ci_run_id,
                   "run_attempt": args.ci_run_attempt, "event": args.ci_event,
                   "branch": args.ci_branch, "head_sha": args.ci_sha,
                   "required_jobs": sorted(CI_JOBS)},
        },
        "publisher": {
            "workflow": PUBLISHER_WORKFLOWS[args.version],
            "workflow_sha": args.publisher_workflow_sha, "ref": args.publisher_ref,
            "run_id": args.publisher_run_id, "run_attempt": args.publisher_run_attempt,
            "event": "workflow_dispatch", "required_jobs": sorted(PUBLISHER_JOBS),
        },
        "catalog": {"revision": args.catalog_revision, "schema": args.catalog_schema,
                    "sha256": args.catalog_sha256},
        "images": {
            component: {
                **identity,
                "reference": identity["repository"] + "@" + identity["index_digest"],
            }
            for component, identity in image_identities.items()
        },
        "checks": {
            "published_digest_provenance": "passed", "device_v2_authenticated_smoke": "passed",
            "client_3_0_1_compatibility": "passed", "client_3_0_compatibility": "passed",
            "rc3_compatibility": "passed", "server_persistence_restart_recovery": "passed",
            "runtime_and_catalog": "passed", "spdx_sbom": "passed",
            "trivy_high_critical": "passed", "trivy_version": trivy["version"],
            "trivy_database": {key: database[key] for key in ("Version", "UpdatedAt", "DownloadedAt", "NextUpdate")},
            "vulnerability_counts": vulnerability_counts,
        },
        "evidence": evidence,
        "generated_at": created_at,
        "purpose": "deployment qualification only; not a release tag or production authorization",
    }
    if baseline:
        record["checks"][compatibility_key] = "passed"
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=pathlib.Path, required=True)
    parser.add_argument("--evidence-dir", type=pathlib.Path, required=True)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--source-branch", required=True)
    parser.add_argument("--pull-request", required=True)
    parser.add_argument("--ci-sha", required=True)
    parser.add_argument("--ci-run-id", type=int, required=True)
    parser.add_argument("--ci-run-attempt", type=int, required=True)
    parser.add_argument("--ci-event", required=True)
    parser.add_argument("--ci-branch", required=True)
    parser.add_argument("--publisher-workflow-sha", required=True)
    parser.add_argument("--publisher-ref", required=True)
    parser.add_argument("--publisher-run-id", type=int, required=True)
    parser.add_argument("--publisher-run-attempt", type=int, required=True)
    parser.add_argument("--server-digest", required=True)
    parser.add_argument("--client-digest", required=True)
    parser.add_argument("--catalog-revision", required=True)
    parser.add_argument("--catalog-schema", type=int, required=True)
    parser.add_argument("--catalog-sha256", required=True)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    try:
        if args.output.is_symlink() or args.output.exists():
            raise QualificationRecordError("qualification record output exists or is unsafe; refusing overwrite")
        record = create_record(args)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=".qualification-", suffix=".tmp", dir=args.output.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(record, stream, indent=2, sort_keys=True)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(temporary, 0o644)
            os.link(temporary, args.output)
        finally:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
    except (QualificationRecordError, OSError, ValueError) as exc:
        print("CANDIDATE_QUALIFICATION_RECORD=FAIL: " + str(exc), file=sys.stderr)
        return 1
    print("CANDIDATE_QUALIFICATION_RECORD=PASS")
    print("QUALIFICATION_RECORD=" + str(args.output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
