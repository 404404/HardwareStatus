import hashlib
import importlib.util
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch


ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
SCRIPT = ROOT / "scripts/verify_candidate_qualification.py"
SPEC = importlib.util.spec_from_file_location("verify_candidate_qualification", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


SOURCE = "a" * 40
WORKFLOW_SHA = "b" * 40
SERVER = "ghcr.io/404404/hardwarestatus-server"
CLIENT = "ghcr.io/404404/hardwarestatus-client"
INDEX = "sha256:" + "1" * 64
MANIFEST = "sha256:" + "2" * 64
CONFIG = "sha256:" + "3" * 64


def qualification_record():
    evidence_payloads = {
        "hardwarestatus-client-runtime.json": b'{"runtime":true}',
        "server.spdx.json": b'{"spdxVersion":"SPDX-2.3"}',
        "client.spdx.json": b'{"spdxVersion":"SPDX-2.3"}',
        "server-vulnerabilities.json": b'{"Results":[]}',
        "client-vulnerabilities.json": b'{"Results":[]}',
    }
    evidence = {}
    names = {
        "runtime": "hardwarestatus-client-runtime.json", "server_sbom": "server.spdx.json",
        "client_sbom": "client.spdx.json", "server_vulnerabilities": "server-vulnerabilities.json",
        "client_vulnerabilities": "client-vulnerabilities.json",
    }
    for key, filename in names.items():
        payload = evidence_payloads[filename]
        evidence[key] = {"file": filename, "sha256": hashlib.sha256(payload).hexdigest(), "size": len(payload)}
    images = {}
    for component, repository in (("server", SERVER), ("client", CLIENT)):
        images[component] = {
            "repository": repository, "candidate_tag": "3.2-" + SOURCE,
            "index_digest": INDEX if component == "server" else "sha256:" + "4" * 64,
            "platform": "linux/amd64", "platform_manifest_digest": MANIFEST,
            "config_digest": CONFIG, "revision": SOURCE,
            "reference": repository + "@" + (INDEX if component == "server" else "sha256:" + "4" * 64),
        }
    return {
        "schema_version": 1, "qualification_status": "passed", "release_version": "3.2",
        "release_line": "paired-server-client", "candidate_tag": "3.2-" + SOURCE,
        "generated_at": "2026-12-07T00:00:00Z",
        "purpose": "deployment qualification only; not a release tag or production authorization",
        "source": {"repository": "404404/HardwareStatus", "branch": "3.0", "sha": SOURCE,
                   "merged_pull_request": 61,
                   "ci": {"workflow": ".github/workflows/ci.yml", "run_id": 300, "run_attempt": 1,
                          "event": "push", "branch": "3.0", "head_sha": SOURCE,
                          "required_jobs": sorted(MODULE.CI_JOBS)}},
        "publisher": {"workflow": MODULE.PUBLISHER_WORKFLOW, "workflow_sha": WORKFLOW_SHA,
                      "ref": "refs/heads/3.0", "run_id": 200, "run_attempt": 2,
                      "event": "workflow_dispatch", "required_jobs": sorted(MODULE.PUBLISHER_JOBS)},
        "catalog": {"revision": "c" * 40, "schema": 2, "sha256": "d" * 64},
        "images": images,
        "checks": {"published_digest_provenance": "passed", "device_v2_authenticated_smoke": "passed",
                   "client_3_0_1_compatibility": "passed", "client_3_0_compatibility": "passed",
                   "rc3_compatibility": "passed", "server_persistence_restart_recovery": "passed",
                   "runtime_and_catalog": "passed", "spdx_sbom": "passed", "trivy_high_critical": "passed",
                   "trivy_version": "0.76.2",
                   "trivy_database": {"Version": "1", "UpdatedAt": "2026-12-07T00:00:00Z",
                                      "DownloadedAt": "2026-12-07T00:01:00Z", "NextUpdate": "2026-12-08T00:00:00Z"},
                   "vulnerability_counts": {"server": {"high": 0, "critical": 0}, "client": {"high": 0, "critical": 0}}},
        "evidence": evidence,
    }, evidence_payloads


def make_artifact(record, payloads):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("candidate-qualification.json", json.dumps(record))
        for name, payload in payloads.items():
            archive.writestr(name, payload)
    return buffer.getvalue()


def run_attempt(run_id, attempt, *, workflow, head_sha, event, branch):
    path = workflow + "@refs/heads/3.0"
    return {"id": run_id, "run_attempt": attempt, "status": "completed", "conclusion": "success",
            "event": event, "head_branch": branch, "head_sha": head_sha, "path": path}


class VerifyCandidateQualificationTests(unittest.TestCase):
    def test_real_cli_valid_paired_records_fail_cleanly_without_token(self):
        for version in ("3.2", "3.2.1"):
            with self.subTest(version=version), tempfile.TemporaryDirectory() as directory:
                record, payloads = qualification_record()
                if version == "3.2.1":
                    from client_compatibility_contract import CLIENT_3_2
                    record["release_version"] = version
                    record["candidate_tag"] = version + "-" + SOURCE
                    record["publisher"]["workflow"] = MODULE.PUBLISHER_WORKFLOWS[version]
                    for image in record["images"].values():
                        image["candidate_tag"] = record["candidate_tag"]
                    record["checks"]["client_3_2_compatibility"] = "passed"
                    for key, filename, payload in (
                        ("client_3_2_compatibility", "client-3.2-compatibility.json", json.dumps({
                            "status": "passed", "server_revision": SOURCE,
                            "server_image": SERVER + "@" + INDEX, "client": CLIENT_3_2,
                        }).encode()),
                        ("client_3_2_runtime", "hardwarestatus-client-runtime-3.2.json", b"{}"),
                    ):
                        payloads[filename] = payload
                        record["evidence"][key] = {
                            "file": filename, "sha256": hashlib.sha256(payload).hexdigest(),
                            "size": len(payload),
                        }
                archive = pathlib.Path(directory) / "qualification.zip"
                archive.write_bytes(make_artifact(record, payloads))
                environment = os.environ.copy()
                environment.pop("HARDWARESTATUS_TEST_MISSING_TOKEN", None)
                result = subprocess.run(
                    [sys.executable, str(SCRIPT), "--version", version, "--artifact-zip", str(archive),
                     "--artifact-id", "1", "--github-token-env", "HARDWARESTATUS_TEST_MISSING_TOKEN"],
                    cwd=ROOT, env=environment, capture_output=True, text=True, timeout=15, check=False,
                )
                self.assertEqual(result.returncode, 1)
                self.assertIn("DEPLOYMENT_QUALIFICATION=FAIL: GitHub artifact ID or read token is unavailable", result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_record_rejects_missing_client_mixed_sources_tags_and_failed_gates(self):
        record, _ = qualification_record()
        MODULE.validate_record(record)
        cases = []
        missing_client = json.loads(json.dumps(record)); del missing_client["images"]["client"]
        cases.append(missing_client)
        mixed_source = json.loads(json.dumps(record)); mixed_source["images"]["client"]["revision"] = "e" * 40
        cases.append(mixed_source)
        wrong_tag = json.loads(json.dumps(record)); wrong_tag["images"]["server"]["candidate_tag"] = "latest"
        cases.append(wrong_tag)
        failed_validation = json.loads(json.dumps(record)); failed_validation["checks"]["trivy_high_critical"] = "failed"
        cases.append(failed_validation)
        vulnerability = json.loads(json.dumps(record)); vulnerability["checks"]["vulnerability_counts"]["client"]["critical"] = 1
        cases.append(vulnerability)
        for invalid in cases:
            with self.subTest(invalid=invalid), self.assertRaises(MODULE.VerificationError):
                MODULE.validate_record(invalid)

    def test_3_2_1_requires_its_own_workflow_and_bound_compatibility(self):
        record, payloads = qualification_record()
        record["release_version"] = "3.2.1"
        record["candidate_tag"] = "3.2.1-" + SOURCE
        record["publisher"]["workflow"] = MODULE.PUBLISHER_WORKFLOWS["3.2.1"]
        for image in record["images"].values():
            image["candidate_tag"] = record["candidate_tag"]
        record["checks"]["client_3_2_compatibility"] = "passed"
        from client_compatibility_contract import CLIENT_3_2
        evidence = {
            "client_3_2_compatibility": ("client-3.2-compatibility.json", json.dumps({
                "status": "passed", "server_revision": SOURCE, "server_image": SERVER + "@" + INDEX,
                "client": CLIENT_3_2}).encode()),
            "client_3_2_runtime": ("hardwarestatus-client-runtime-3.2.json", b"{}"),
        }
        for key, (filename, data) in evidence.items():
            payloads[filename] = data
            record["evidence"][key] = {"file": filename, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
        MODULE.validate_record(record)
        archive = make_artifact(record, payloads)
        MODULE._safe_zip_record(archive, "candidate-qualification.json", record["evidence"])
        with self.assertRaisesRegex(MODULE.VerificationError, "requested version"):
            MODULE.verify_record(record, pathlib.Path("unused"), 1, "synthetic", "3.2")
        bad = json.loads(json.dumps(record))
        bad["publisher"]["workflow"] = MODULE.PUBLISHER_WORKFLOW
        with self.assertRaises(MODULE.VerificationError):
            MODULE.validate_record(bad)
        bad = json.loads(json.dumps(record))
        del bad["checks"]["client_3_2_compatibility"]
        with self.assertRaises(MODULE.VerificationError):
            MODULE.validate_record(bad)
        bad = json.loads(json.dumps(record))
        bad["images"]["client"]["index_digest"] = INDEX
        bad["images"]["client"]["reference"] = CLIENT + "@" + INDEX
        with self.assertRaises(MODULE.VerificationError):
            MODULE.validate_record(bad)

    def test_registry_resolves_exact_index_manifest_config_and_candidate_tag(self):
        record, _ = qualification_record()
        config = json.dumps({"os": "linux", "architecture": "amd64", "config": {"Labels": {
            "org.opencontainers.image.version": "3.2", "org.opencontainers.image.revision": SOURCE,
            "io.hardwarestatus.component": "server"}}, "mediaType": "application/vnd.oci.image.config.v1+json"}).encode()
        config_digest = "sha256:" + hashlib.sha256(config).hexdigest()
        manifest = json.dumps({"schemaVersion": 2, "config": {"digest": config_digest,
            "mediaType": "application/vnd.oci.image.config.v1+json"}, "layers": []}).encode()
        manifest_digest = "sha256:" + hashlib.sha256(manifest).hexdigest()
        index = json.dumps({"schemaVersion": 2, "manifests": [{"digest": manifest_digest,
            "platform": {"os": "linux", "architecture": "amd64"}}]}).encode()
        index_digest = "sha256:" + hashlib.sha256(index).hexdigest()
        responses = [index, index, manifest, config]
        with patch.object(MODULE, "_ghcr_json", side_effect=[(item, {}) for item in responses]):
            result = MODULE.resolve_ghcr_image("server", index_digest, record["candidate_tag"], SOURCE)
        self.assertEqual(result, {"index_digest": index_digest, "platform_manifest_digest": manifest_digest,
                                  "config_digest": config_digest})

    def test_registry_tag_overwrite_wrong_platform_and_wrong_config_are_rejected(self):
        for scenario in ("tag", "platform", "config-label"):
            with self.subTest(scenario=scenario):
                config = json.dumps({"os": "linux", "architecture": "amd64", "config": {"Labels": {
                    "org.opencontainers.image.version": "3.2",
                    "org.opencontainers.image.revision": "e" * 40 if scenario == "config-label" else SOURCE,
                    "io.hardwarestatus.component": "server"}}, "mediaType": "application/vnd.oci.image.config.v1+json"}).encode()
                config_digest = "sha256:" + hashlib.sha256(config).hexdigest()
                manifest = json.dumps({"schemaVersion": 2, "config": {"digest": config_digest,
                    "mediaType": "application/vnd.oci.image.config.v1+json"}, "layers": []}).encode()
                manifest_digest = "sha256:" + hashlib.sha256(manifest).hexdigest()
                platform = {"os": "linux", "architecture": "arm64" if scenario == "platform" else "amd64"}
                index = json.dumps({"schemaVersion": 2, "manifests": [{"digest": manifest_digest, "platform": platform}]}).encode()
                index_digest = "sha256:" + hashlib.sha256(index).hexdigest()
                tag_bytes = b"{}" if scenario == "tag" else index
                responses = [index, tag_bytes, manifest, config]
                with patch.object(MODULE, "_ghcr_json", side_effect=[(item, {}) for item in responses]):
                    with self.assertRaises(MODULE.VerificationError):
                        MODULE.resolve_ghcr_image("server", index_digest, "3.2-" + SOURCE, SOURCE)

    def test_exact_workflow_attempts_artifact_hash_and_all_jobs_are_required(self):
        record, evidence = qualification_record()
        archive = make_artifact(record, evidence)
        with tempfile.NamedTemporaryFile() as stream:
            stream.write(archive); stream.flush()
            artifact_digest = "sha256:" + hashlib.sha256(archive).hexdigest()
            artifact_metadata = {
                "id": 1234, "expired": False,
                "name": f"hardwarestatus-3.2-qualification-{SOURCE}-200-2",
                "digest": artifact_digest, "size_in_bytes": len(archive),
                "workflow_run": {"id": 200, "head_sha": WORKFLOW_SHA, "head_branch": "3.0"},
            }
            api_values = [
                artifact_metadata,
                [{"number": 61, "state": "closed", "merged_at": "2026-12-07T00:00:00Z",
                  "merge_commit_sha": SOURCE, "base": {"ref": "3.0", "repo": {"full_name": "404404/HardwareStatus"}},
                  "head": {"repo": {"full_name": "404404/HardwareStatus"}}}],
                {"status": "ahead", "behind_by": 0},
                {"status": "ahead", "behind_by": 0},
                run_attempt(200, 2, workflow=MODULE.PUBLISHER_WORKFLOW, head_sha=WORKFLOW_SHA,
                            event="workflow_dispatch", branch="3.0"),
                {"jobs": [{"name": job, "conclusion": "success"} for job in MODULE.PUBLISHER_JOBS]},
                run_attempt(300, 1, workflow=MODULE.CI_WORKFLOW, head_sha=SOURCE, event="push", branch="3.0"),
                {"jobs": [{"name": job, "conclusion": "success"} for job in MODULE.CI_JOBS]},
            ]
            def registry(component, digest, *_):
                return {"index_digest": digest, "platform_manifest_digest": MANIFEST, "config_digest": CONFIG}
            with patch.object(MODULE, "_api_json", side_effect=api_values), patch.object(
                MODULE, "resolve_ghcr_image", side_effect=registry
            ):
                identities = MODULE.verify_record(record, pathlib.Path(stream.name), 1234, "synthetic-read-token")
            self.assertEqual(set(identities), {"server", "client"})

    def test_artifact_corruption_wrong_attempt_and_missing_required_job_fail_closed(self):
        record, evidence = qualification_record()
        archive = make_artifact(record, evidence)
        with tempfile.NamedTemporaryFile() as stream:
            stream.write(archive); stream.flush()
            bad_metadata = {"id": 1234, "expired": False, "name": "wrong", "digest": "sha256:" + "0" * 64,
                            "size_in_bytes": len(archive), "workflow_run": {"id": 200, "head_sha": WORKFLOW_SHA, "head_branch": "3.0"}}
            with patch.object(MODULE, "_api_json", return_value=bad_metadata):
                with self.assertRaises(MODULE.VerificationError):
                    MODULE._record_artifact_binding("x", 1234, pathlib.Path(stream.name), record)
            with patch.object(MODULE, "_api_json", side_effect=[{
                "id": 200, "run_attempt": 3, "status": "completed", "conclusion": "success",
                "event": "workflow_dispatch", "head_branch": "3.0", "head_sha": WORKFLOW_SHA,
                "path": MODULE.PUBLISHER_WORKFLOW,
            }] + [{"name": name, "conclusion": "success"} for name in MODULE.PUBLISHER_JOBS]):
                with self.assertRaises(MODULE.VerificationError):
                    MODULE._check_workflows("x", record)
            with patch.object(MODULE, "_api_json", return_value={"jobs": []}):
                with self.assertRaises(MODULE.VerificationError):
                    MODULE._check_jobs("x", 200, 2, MODULE.PUBLISHER_JOBS)

    def test_job_inventory_rejects_unexpected_or_duplicate_jobs(self):
        jobs = [{"name": name, "conclusion": "success"} for name in MODULE.PUBLISHER_JOBS]
        with patch.object(MODULE, "_api_json", return_value={"jobs": jobs + [{"name": "extra", "conclusion": "success"}]}):
            with self.assertRaises(MODULE.VerificationError):
                MODULE._check_jobs("x", 200, 2, MODULE.PUBLISHER_JOBS)
        with patch.object(MODULE, "_api_json", return_value={"jobs": jobs + [dict(jobs[0])]}):
            with self.assertRaises(MODULE.VerificationError):
                MODULE._check_jobs("x", 200, 2, MODULE.PUBLISHER_JOBS)

    def test_ghcr_anonymous_challenge_allows_scope_parameter_but_only_trusted_realm(self):
        from urllib.error import HTTPError
        challenge = HTTPError("https://ghcr.io/v2/x", 401, "unauthorized", {
            "WWW-Authenticate": 'Bearer realm="https://ghcr.io/token",service="ghcr.io",scope="repository:404404/hardwarestatus-server:pull"'
        }, None)
        response = b'{"token":"synthetic"}'
        class TokenResponse:
            def __enter__(self): return self
            def __exit__(self, *_): return False
            def read(self, *args): return response
        with patch.object(MODULE, "urlopen", side_effect=[challenge, TokenResponse()]) as request:
            with patch.object(MODULE, "_ghcr_json", return_value=(b"{}", {})) as recursive:
                MODULE._ghcr_json("404404/hardwarestatus-server", "manifests/x", None)
                recursive.assert_called_once()
        bad = HTTPError("https://ghcr.io/v2/x", 401, "unauthorized", {
            "WWW-Authenticate": 'Bearer realm="https://attacker.invalid/token",service="ghcr.io",scope="repository:404404/hardwarestatus-server:pull"'
        }, None)
        with patch.object(MODULE, "urlopen", side_effect=bad):
            with self.assertRaises(MODULE.VerificationError):
                MODULE._ghcr_json("404404/hardwarestatus-server", "manifests/x", None)


if __name__ == "__main__":
    unittest.main()
