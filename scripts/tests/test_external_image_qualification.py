from __future__ import annotations

import hashlib
import importlib.util
import json
import pathlib
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch


ROOT = pathlib.Path(__file__).parents[2]
SCRIPT = ROOT / "scripts" / "qualify_external_image.py"
sys.path.insert(0, str(SCRIPT.parent))
SPEC = importlib.util.spec_from_file_location("qualify_external_image", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


INDEX_MEDIA = "application/vnd.oci.image.index.v1+json"
MANIFEST_MEDIA = "application/vnd.oci.image.manifest.v1+json"
CONFIG_MEDIA = "application/vnd.oci.image.config.v1+json"
REFERENCE = "docker.io/library/nginx:1.30.8-alpine3.24"
IMAGE_DIGEST = "sha256:" + "a" * 64


def digest_bytes(value: bytes) -> str:
    return "sha256:" + hashlib.sha256(value).hexdigest()


def raw_json(value: dict) -> bytes:
    return json.dumps(value, separators=(",", ":")).encode("utf-8")


def valid_manifest(config_digest: str = "sha256:" + "c" * 64) -> dict:
    return {
        "schemaVersion": 2,
        "mediaType": MANIFEST_MEDIA,
        "config": {"mediaType": CONFIG_MEDIA, "digest": config_digest, "size": 100},
        "layers": [],
    }


class ExternalImageQualificationTests(unittest.TestCase):
    def test_valid_public_image_input_is_canonicalized_to_digest_reference(self):
        result = MODULE.validate_image_inputs(REFERENCE, IMAGE_DIGEST, "linux/amd64")
        self.assertEqual(result["repository"], "docker.io/library/nginx")
        self.assertEqual(result["immutable_reference"], "docker.io/library/nginx@" + IMAGE_DIGEST)
        self.assertEqual(result["platform"], "linux/amd64")

    def test_matching_embedded_digest_is_allowed_but_mismatch_is_rejected(self):
        result = MODULE.validate_image_inputs(REFERENCE + "@" + IMAGE_DIGEST, IMAGE_DIGEST, "linux/amd64")
        self.assertEqual(result["digest"], IMAGE_DIGEST)
        with self.assertRaises(MODULE.ExternalImageError):
            MODULE.validate_image_inputs(REFERENCE + "@sha256:" + "b" * 64, IMAGE_DIGEST, "linux/amd64")

    def test_rejects_untrusted_registry_paths_and_shell_payloads(self):
        for image_ref in (
            "https://docker.io/library/nginx:tag",
            "attacker.example/evil/image:tag",
            "docker.io/library/nginx:tag;touch /tmp/pwned",
            "docker.io/library/../nginx:tag",
            "docker.io/library/NGINX:tag",
            "docker.io/library/nginx:tag@sha256:" + "a" * 64 + "@sha256:" + "a" * 64,
        ):
            with self.subTest(image_ref=image_ref), self.assertRaises(MODULE.ExternalImageError):
                MODULE.validate_image_inputs(image_ref, IMAGE_DIGEST, "linux/amd64")

    def test_digest_and_platform_are_strictly_validated(self):
        for digest in ("", "sha256:" + "A" * 64, "sha1:" + "a" * 40, "sha256:" + "a" * 63):
            with self.subTest(digest=digest), self.assertRaises(MODULE.ExternalImageError):
                MODULE.validate_image_inputs(REFERENCE, digest, "linux/amd64")
        with self.assertRaises(MODULE.ExternalImageError):
            MODULE.validate_image_inputs(REFERENCE, IMAGE_DIGEST, "linux/amd64;echo bad")

    def test_registry_identity_resolves_index_manifest_and_config_chain(self):
        manifest = valid_manifest()
        manifest_bytes = raw_json(manifest)
        manifest_digest = digest_bytes(manifest_bytes)
        index = {
            "schemaVersion": 2,
            "mediaType": INDEX_MEDIA,
            "manifests": [
                {"mediaType": MANIFEST_MEDIA, "digest": manifest_digest, "size": len(manifest_bytes),
                 "platform": {"os": "linux", "architecture": "amd64"}},
                {"mediaType": MANIFEST_MEDIA, "digest": "sha256:" + "d" * 64, "size": 1,
                 "platform": {"os": "linux", "architecture": "arm64", "variant": "v8"}},
            ],
        }
        index_bytes = raw_json(index)
        inputs = MODULE.validate_image_inputs(REFERENCE, digest_bytes(index_bytes), "linux/amd64")

        def fetch(_repository, digest):
            if digest == inputs["digest"]:
                return index_bytes, index
            if digest == manifest_digest:
                return manifest_bytes, manifest
            raise AssertionError("unexpected registry digest")

        with patch.object(MODULE, "_raw_manifest", side_effect=fetch):
            identity = MODULE.resolve_registry_identity(inputs)
        self.assertEqual(identity["index_digest"], digest_bytes(index_bytes))
        self.assertEqual(identity["platform_manifest_digest"], manifest_digest)
        self.assertEqual(identity["config_digest"], "sha256:" + "c" * 64)

    def test_registry_identity_rejects_duplicate_or_missing_platform_descriptors(self):
        manifest = valid_manifest()
        manifest_bytes = raw_json(manifest)
        manifest_digest = digest_bytes(manifest_bytes)
        descriptor = {"mediaType": MANIFEST_MEDIA, "digest": manifest_digest, "size": len(manifest_bytes),
                      "platform": {"os": "linux", "architecture": "amd64"}}
        for descriptors in ([descriptor, descriptor], []):
            index = {"schemaVersion": 2, "mediaType": INDEX_MEDIA, "manifests": descriptors}
            index_bytes = raw_json(index)
            inputs = MODULE.validate_image_inputs(REFERENCE, digest_bytes(index_bytes), "linux/amd64")
            with patch.object(MODULE, "_raw_manifest", return_value=(index_bytes, index)):
                with self.assertRaises(MODULE.ExternalImageError):
                    MODULE.resolve_registry_identity(inputs)

    def test_registry_identity_rejects_unsupported_media_and_config_digest(self):
        inputs = MODULE.validate_image_inputs(REFERENCE, IMAGE_DIGEST, "linux/amd64")
        bad_manifest = {"schemaVersion": 2, "mediaType": "application/unknown", "config": {}}
        body = raw_json(bad_manifest)
        with patch.object(MODULE, "_raw_manifest", return_value=(body, bad_manifest)):
            with self.assertRaises(MODULE.ExternalImageError):
                MODULE.resolve_registry_identity(inputs)

        bad_manifest = valid_manifest("sha256:" + "Z" * 64)
        bad_manifest["mediaType"] = MANIFEST_MEDIA
        body = raw_json(bad_manifest)
        inputs = MODULE.validate_image_inputs(REFERENCE, digest_bytes(body), "linux/amd64")
        with patch.object(MODULE, "_raw_manifest", return_value=(body, bad_manifest)):
            with self.assertRaises(MODULE.ExternalImageError):
                MODULE.resolve_registry_identity(inputs)

    def test_local_image_accepts_only_trusted_index_or_platform_repo_digest_and_docker_hub_aliases(self):
        manifest_digest = "sha256:" + "b" * 64
        config_digest = "sha256:" + "c" * 64
        identity = {
            "index_digest": IMAGE_DIGEST,
            "platform_manifest_digest": manifest_digest,
            "config_digest": config_digest,
        }
        reference = "docker.io/library/nginx@" + IMAGE_DIGEST
        for repository_name in ("docker.io/library/nginx", "library/nginx", "nginx"):
            for trusted_digest in (IMAGE_DIGEST, manifest_digest):
                image = {
                    "Id": config_digest,
                    "Os": "linux",
                    "Architecture": "amd64",
                    "RepoDigests": [repository_name + "@" + trusted_digest],
                }
                with self.subTest(repo_digest=image["RepoDigests"][0]), patch.object(
                    MODULE, "_run", return_value=SimpleNamespace(stdout=json.dumps([image]))
                ):
                    self.assertEqual(
                        MODULE._inspect_local_image(reference, "linux/amd64", identity), image
                    )

    def test_local_image_rejects_missing_wrong_repo_and_untrusted_repo_digest(self):
        identity = {
            "index_digest": IMAGE_DIGEST,
            "platform_manifest_digest": "sha256:" + "b" * 64,
            "config_digest": "sha256:" + "c" * 64,
        }
        reference = "docker.io/library/nginx@" + IMAGE_DIGEST
        base = {
            "Id": identity["config_digest"],
            "Os": "linux",
            "Architecture": "amd64",
        }
        cases = (
            {**base, "RepoDigests": []},
            {**base, "RepoDigests": ["docker.io/library/other@" + IMAGE_DIGEST]},
            {**base, "RepoDigests": ["evil/nginx@" + IMAGE_DIGEST]},
            {**base, "RepoDigests": ["docker.io/evil/nginx@" + IMAGE_DIGEST]},
            {**base, "RepoDigests": ["docker.io/library/nginx@sha256:" + "d" * 64]},
        )
        for image in cases:
            with self.subTest(repo_digests=image["RepoDigests"]), patch.object(
                MODULE, "_run", return_value=SimpleNamespace(stdout=json.dumps([image]))
            ), self.assertRaises(MODULE.ExternalImageError):
                MODULE._inspect_local_image(reference, "linux/amd64", identity)

    def test_local_image_still_rejects_wrong_platform_and_image_id(self):
        identity = {
            "index_digest": IMAGE_DIGEST,
            "platform_manifest_digest": "sha256:" + "b" * 64,
            "config_digest": "sha256:" + "c" * 64,
        }
        reference = "docker.io/library/nginx@" + IMAGE_DIGEST
        base = {
            "Id": identity["config_digest"],
            "Os": "linux",
            "Architecture": "amd64",
            "RepoDigests": [reference],
        }
        for changes in ({"Architecture": "arm64"}, {"Id": "sha256:" + "e" * 64}):
            with self.subTest(changes=changes), patch.object(
                MODULE, "_run", return_value=SimpleNamespace(stdout=json.dumps([{**base, **changes}]))
            ), self.assertRaises(MODULE.ExternalImageError):
                MODULE._inspect_local_image(reference, "linux/amd64", identity)

    def test_docker_environment_diagnostics_are_json_serializable(self):
        manifest_digest = "sha256:" + "b" * 64
        config_digest = "sha256:" + "c" * 64
        inputs = {
            "repository": "docker.io/library/nginx",
            "immutable_reference": "docker.io/library/nginx@" + IMAGE_DIGEST,
            "digest": IMAGE_DIGEST,
            "platform": "linux/amd64",
        }
        identity = {
            "index_digest": IMAGE_DIGEST,
            "platform_manifest_digest": manifest_digest,
            "config_digest": config_digest,
        }
        local_image = {
            "Id": config_digest,
            "Os": "linux",
            "Architecture": "amd64",
            "RepoDigests": ["docker.io/library/nginx@" + manifest_digest],
            "Descriptor": {"digest": manifest_digest},
        }
        mocked_results = [
            SimpleNamespace(stdout=b""),
            SimpleNamespace(stdout=b"29.4.2\n"),
            SimpleNamespace(stdout=b"overlayfs\n"),
            SimpleNamespace(stdout=b'[["driver-type","io.containerd.snapshotter.v1"]]'),
            SimpleNamespace(stdout=json.dumps([local_image]).encode("utf-8")),
        ]
        report = {}
        with patch.object(MODULE, "resolve_registry_identity", return_value=identity), \
                patch.object(MODULE, "_run", side_effect=mocked_results), \
                patch.object(MODULE, "_saved_config_digest", return_value=config_digest):
            MODULE._run_registry_and_local_pull(inputs, pathlib.Path("/tmp/docker-config"), report)
        json.dumps(report)
        self.assertEqual(report["docker_environment"]["engine_version"], "29.4.2")
        self.assertEqual(report["docker_environment"]["storage_driver"], "overlayfs")
        self.assertEqual(report["local_image_inspection"]["repo_digests"], local_image["RepoDigests"])

    def test_failed_repo_digest_guard_retains_public_local_identity_diagnostics(self):
        manifest_digest = "sha256:" + "b" * 64
        config_digest = "sha256:" + "c" * 64
        inputs = {
            "repository": "docker.io/library/nginx",
            "immutable_reference": "docker.io/library/nginx@" + IMAGE_DIGEST,
            "digest": IMAGE_DIGEST,
            "platform": "linux/amd64",
        }
        identity = {
            "index_digest": IMAGE_DIGEST,
            "platform_manifest_digest": manifest_digest,
            "config_digest": config_digest,
        }
        local_image = {
            "Id": config_digest,
            "Os": "linux",
            "Architecture": "amd64",
            "RepoDigests": ["docker.io/library/nginx@sha256:" + "d" * 64],
        }
        mocked_results = [
            SimpleNamespace(stdout=b""),
            SimpleNamespace(stdout=b"29.4.2\n"),
            SimpleNamespace(stdout=b"overlayfs\n"),
            SimpleNamespace(stdout=b'[["driver-type","io.containerd.snapshotter.v1"]]'),
            SimpleNamespace(stdout=json.dumps([local_image]).encode("utf-8")),
        ]
        report = {}
        with patch.object(MODULE, "resolve_registry_identity", return_value=identity), \
                patch.object(MODULE, "_run", side_effect=mocked_results), \
                self.assertRaises(MODULE.ExternalImageError):
            MODULE._run_registry_and_local_pull(inputs, pathlib.Path("/tmp/docker-config"), report)
        json.dumps(report)
        self.assertEqual(report["local_image_inspection"]["repo_digests"], local_image["RepoDigests"])
        self.assertEqual(report["docker_environment"]["engine_version"], "29.4.2")

    def test_vulnerability_summary_counts_high_and_critical_without_suppression(self):
        report = {
            "SchemaVersion": 2,
            "ArtifactName": "docker.io/library/nginx@" + IMAGE_DIGEST,
            "ArtifactType": "container_image",
            "Results": [
                {"Target": "nginx", "Class": "os-pkgs", "Type": "alpine",
                 "Packages": [{"Name": "openssl", "Version": "3.0.1"}],
                 "Vulnerabilities": [
                     {"VulnerabilityID": "CVE-HIGH", "Severity": "HIGH", "PkgName": "openssl",
                      "InstalledVersion": "3.0.1", "FixedVersion": "3.0.2"},
                     {"VulnerabilityID": "CVE-CRITICAL", "Severity": "CRITICAL", "PkgName": "busybox",
                      "InstalledVersion": "1.0", "FixedVersion": "1.1"},
                 ]},
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "scan.json"
            path.write_text(json.dumps(report), encoding="utf-8")
            parsed, findings, high_count, critical_count = MODULE._parse_vulnerabilities(path)
        self.assertEqual(high_count, 1)
        self.assertEqual(critical_count, 1)
        self.assertEqual(len(findings), 2)
        self.assertEqual(MODULE._package_inventory(parsed)[0]["name"], "openssl")

    def test_empty_valid_scan_is_distinguished_from_invalid_or_unparseable_scan(self):
        valid = {"SchemaVersion": 2, "ArtifactName": "nginx@" + IMAGE_DIGEST, "Results": []}
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "scan.json"
            path.write_text(json.dumps(valid), encoding="utf-8")
            self.assertEqual(MODULE._parse_vulnerabilities(path)[2:], (0, 0))
            path.write_text("not-json", encoding="utf-8")
            with self.assertRaises(MODULE.ExternalImageError):
                MODULE._parse_vulnerabilities(path)

    def test_trivy_database_requires_pinned_version_complete_metadata_and_freshness(self):
        now = datetime.now(timezone.utc)
        payload = {
            "Version": "0.76.2",
            "VulnerabilityDB": {
                "Version": 2,
                "UpdatedAt": (now - timedelta(minutes=5)).isoformat().replace("+00:00", "Z"),
                "DownloadedAt": (now - timedelta(minutes=1)).isoformat().replace("+00:00", "Z"),
                "NextUpdate": (now + timedelta(hours=5)).isoformat().replace("+00:00", "Z"),
            },
        }
        result = MODULE.validate_trivy_database(json.dumps(payload), started_at=now - timedelta(minutes=2), now=now)
        self.assertEqual(result["trivy_version"], "0.76.2")
        payload["VulnerabilityDB"]["DownloadedAt"] = (now - timedelta(hours=1)).isoformat().replace("+00:00", "Z")
        with self.assertRaises(MODULE.ExternalImageError):
            MODULE.validate_trivy_database(json.dumps(payload), started_at=now - timedelta(minutes=2), now=now)
        payload["VulnerabilityDB"]["DownloadedAt"] = (now - timedelta(minutes=1)).isoformat().replace("+00:00", "Z")
        payload["VulnerabilityDB"]["NextUpdate"] = (now - timedelta(seconds=1)).isoformat().replace("+00:00", "Z")
        with self.assertRaises(MODULE.ExternalImageError):
            MODULE.validate_trivy_database(json.dumps(payload), started_at=now - timedelta(minutes=2), now=now)

    def test_workflow_is_read_only_digest_pinned_and_uploads_artifacts_after_failures(self):
        workflow = (ROOT / ".github/workflows/qualify-external-image.yml").read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("runs-on: ubuntu-latest", workflow)
        self.assertIn("contents: read", workflow)
        self.assertNotIn("packages: write", workflow)
        self.assertIn("persist-credentials: false", workflow)
        self.assertIn("if: always()", workflow)
        self.assertIn("actions/upload-artifact@b7c566a772e6b6bfb58ed0dc250532a479d7789f", workflow)
        self.assertIn("EXTERNAL_IMAGE_REF: ${{ inputs.image_ref }}", workflow)
        self.assertNotIn("${{ inputs.image_ref }}", workflow.split("run:", 1)[-1])
        self.assertIn('"--ignorefile", ""', SCRIPT.read_text(encoding="utf-8"))
        self.assertNotIn("--ignore-unfixed", SCRIPT.read_text(encoding="utf-8"))
        self.assertIn("docker", SCRIPT.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
