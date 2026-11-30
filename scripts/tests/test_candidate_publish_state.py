import importlib.util
import json
import os
import pathlib
import sys
import unittest
from unittest.mock import patch


ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/candidate_publish_state.py"
SPEC = importlib.util.spec_from_file_location("candidate_publish_state", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


SOURCE_SHA = "a" * 40
CATALOG_REVISION = "b" * 40
CATALOG_SHA = "c" * 64
CREATED = "2026-11-24T00:00:00Z"
DIGEST = "sha256:" + "d" * 64


def metadata(
    component,
    *,
    source_sha=SOURCE_SHA,
    catalog_revision=CATALOG_REVISION,
    catalog_sha=CATALOG_SHA,
    version="2.8",
):
    labels = {
        "org.opencontainers.image.title": f"HardwareStatus {component.title()}",
        "org.opencontainers.image.description": (
            "HardwareStatus Go server and read-only dashboard"
            if component == "server"
            else "HardwareStatus host and optional Hermes Agent collector"
        ),
        "org.opencontainers.image.version": version,
        "org.opencontainers.image.revision": source_sha,
        "org.opencontainers.image.created": CREATED,
        "org.opencontainers.image.source": MODULE.SOURCE_URL,
        "org.opencontainers.image.licenses": "MIT",
        "io.hardwarestatus.component": component,
    }
    prefix = "io.hardwarestatus"
    labels[prefix + ".unifi.catalog.revision"] = catalog_revision
    labels[prefix + ".unifi.catalog.schema_version"] = "2"
    labels[prefix + ".unifi.catalog.sha256"] = catalog_sha
    if version == "3.0":
        labels.update(MODULE.RUNTIME_LABELS[component])
    env = []
    if component == "client":
        env = [
            "HARDWARESTATUS_CLIENT_VERSION=" + version,
            "HARDWARESTATUS_CLIENT_REVISION=" + source_sha,
            "HARDWARESTATUS_CLIENT_BUILD_TIME=" + CREATED,
            "HARDWARESTATUS_UNIFI_CATALOG_REVISION=" + catalog_revision,
            "HARDWARESTATUS_UNIFI_CATALOG_SCHEMA_VERSION=2",
            "HARDWARESTATUS_UNIFI_CATALOG_SHA256=" + catalog_sha,
        ]
    package = MODULE.IMAGE_REPOSITORIES[component]
    raw = [{
        "Os": "linux",
        "Architecture": "amd64",
        "RepoDigests": [package + "@" + DIGEST],
        "Config": {
            "Labels": labels,
            "Env": env,
            "Entrypoint": ["/usr/local/bin/hardwarestatus-server"] if component == "server" else ["/app/entrypoint.sh"],
        },
    }]
    return MODULE.safe_image_metadata(raw, component)


def present(component, value=None, created=CREATED):
    value = value or metadata(component)
    return MODULE.Observation(
        "PRESENT", metadata=value, valid=True, digest=DIGEST, created=created
    )


def classify(server, client, version=MODULE.VERSION):
    return MODULE.classify_pair(
        server,
        client,
        source_sha=SOURCE_SHA,
        catalog_revision=CATALOG_REVISION,
        catalog_schema_version=2,
        catalog_sha256=CATALOG_SHA,
        version=version,
    )


class CandidatePublishStateTests(unittest.TestCase):
    def test_candidate_tag_binds_full_source_sha(self):
        self.assertEqual(MODULE.candidate_tag(SOURCE_SHA), "2.8-" + SOURCE_SHA)
        with self.assertRaises(MODULE.CandidateStateError):
            MODULE.candidate_tag("a" * 12)

    def test_three_zero_uses_separate_immutable_tag_and_provenance(self):
        self.assertEqual(MODULE.candidate_tag(SOURCE_SHA, "3.0"), "3.0-" + SOURCE_SHA)
        plan = classify(MODULE.Observation("ABSENT"), MODULE.Observation("ABSENT"), "3.0")
        self.assertEqual(plan["candidate_tag"], "3.0-" + SOURCE_SHA)
        server = present("server", metadata("server", version="3.0"))
        client = present("client", metadata("client", version="3.0"))
        self.assertEqual(classify(server, client, "3.0")["action"], "ALREADY_PUBLISHED")
        bad_server = metadata("server", version="3.0")
        bad_server["labels"]["io.hardwarestatus.build.go.version"] = "1.25.0"
        with self.assertRaisesRegex(MODULE.CandidateStateError, "runtime_label"):
            classify(present("server", bad_server), MODULE.Observation("ABSENT"), "3.0")
        wrong_runtime = metadata("client", version="3.0")
        wrong_runtime["labels"]["io.hardwarestatus.runtime.python"] = "3.8"
        with self.assertRaisesRegex(MODULE.CandidateStateError, "runtime_label"):
            classify(MODULE.Observation("ABSENT"), present("client", wrong_runtime), "3.0")
        with self.assertRaisesRegex(MODULE.CandidateStateError, "provenance mismatch"):
            classify(present("server"), MODULE.Observation("ABSENT"), "3.0")
        with self.assertRaisesRegex(MODULE.CandidateStateError, "unsupported"):
            MODULE.candidate_tag(SOURCE_SHA, "3.1")

    def test_first_publish_builds_both_images(self):
        plan = classify(MODULE.Observation("ABSENT"), MODULE.Observation("ABSENT"))
        self.assertEqual(plan["action"], "PUBLISH_BOTH")
        self.assertTrue(plan["publish_server"])
        self.assertTrue(plan["publish_client"])
        self.assertEqual(plan["candidate_tag"], "2.8-" + SOURCE_SHA)

    def test_valid_server_only_partial_run_publishes_client_only(self):
        plan = classify(present("server"), MODULE.Observation("ABSENT"))
        self.assertEqual(plan["action"], "PUBLISH_CLIENT")
        self.assertFalse(plan["publish_server"])
        self.assertTrue(plan["publish_client"])
        self.assertEqual(plan["created"], CREATED)

    def test_valid_client_only_partial_run_publishes_server_only(self):
        plan = classify(MODULE.Observation("ABSENT"), present("client"))
        self.assertEqual(plan["action"], "PUBLISH_SERVER")
        self.assertTrue(plan["publish_server"])
        self.assertFalse(plan["publish_client"])
        self.assertEqual(plan["created"], CREATED)

    def test_duplicate_exact_pair_is_idempotent(self):
        plan = classify(present("server"), present("client"))
        self.assertEqual(plan["action"], "ALREADY_PUBLISHED")
        self.assertFalse(plan["publish_server"])
        self.assertFalse(plan["publish_client"])
        self.assertEqual(plan["server_digest"], DIGEST)
        self.assertEqual(plan["client_digest"], DIGEST)

    def test_existing_wrong_source_provenance_is_not_overwritten(self):
        wrong = metadata("server", source_sha="e" * 40)
        with self.assertRaisesRegex(MODULE.CandidateStateError, "provenance mismatch"):
            classify(present("server", wrong), MODULE.Observation("ABSENT"))

    def test_catalog_mismatch_is_not_overwritten_or_completed(self):
        wrong = metadata("client", catalog_sha="f" * 64)
        with self.assertRaisesRegex(MODULE.CandidateStateError, "provenance mismatch"):
            classify(MODULE.Observation("ABSENT"), present("client", wrong))

    def test_creation_timestamp_mismatch_fails_closed(self):
        with self.assertRaisesRegex(MODULE.CandidateStateError, "timestamps"):
            classify(present("server"), present("client", created="2026-11-24T00:00:01Z"))

    def test_unknown_or_unreadable_registry_state_fails_closed(self):
        with self.assertRaisesRegex(MODULE.CandidateStateError, "unknown"):
            classify(MODULE.Observation("UNKNOWN"), MODULE.Observation("ABSENT"))
        with self.assertRaisesRegex(MODULE.CandidateStateError, "unknown"):
            classify(MODULE.Observation("ABSENT"), MODULE.Observation("UNKNOWN"))

    def test_invalid_present_manifest_fails_closed(self):
        with self.assertRaisesRegex(MODULE.CandidateStateError, "invalid provenance"):
            classify(MODULE.Observation("PRESENT", valid=False), MODULE.Observation("ABSENT"))

    def test_existing_legacy_identity_fields_fail_closed(self):
        for component in ("server", "client"):
            with self.subTest(component=component):
                legacy = metadata(component)
                legacy["legacy_identity_present"] = True
                existing = present(component, legacy)
                with self.assertRaisesRegex(MODULE.CandidateStateError, "provenance mismatch: legacy_identity"):
                    if component == "server":
                        classify(existing, MODULE.Observation("ABSENT"))
                    else:
                        classify(MODULE.Observation("ABSENT"), existing)

    def test_registry_404_only_proves_absence_for_known_manifest_codes(self):
        absent = json.dumps({"errors": [{"code": "MANIFEST_UNKNOWN"}]}).encode()
        self.assertEqual(MODULE.interpret_manifest_response(404, {}, absent), ("ABSENT", None))
        unknown_name = json.dumps({"errors": [{"code": "NAME_UNKNOWN"}]}).encode()
        self.assertEqual(MODULE.interpret_manifest_response(404, {}, unknown_name), ("ABSENT", None))
        self.assertEqual(MODULE.interpret_manifest_response(404, {}, b"not-json"), ("UNKNOWN", None))
        self.assertEqual(MODULE.interpret_manifest_response(404, {}, b'{"errors":[{"code":"BLOB_UNKNOWN"}]}'), ("UNKNOWN", None))

    def test_registry_auth_failure_network_failure_and_missing_digest_are_unknown(self):
        for status in (401, 403, 429, 500):
            with self.subTest(status=status):
                self.assertEqual(MODULE.interpret_manifest_response(status, {}, b""), ("UNKNOWN", None))
        self.assertEqual(MODULE.interpret_manifest_response(200, {}, b"{}"), ("UNKNOWN", None))
        self.assertEqual(
            MODULE.interpret_manifest_response(200, {"Docker-Content-Digest": DIGEST}, b"{}"),
            ("PRESENT", DIGEST),
        )

    def test_registry_unreachable_stops_instead_of_assuming_absence(self):
        with patch.dict(os.environ, {"GITHUB_ACTOR": "ci-user", "GITHUB_TOKEN": "test-token"}), patch.object(
            MODULE, "_registry_manifest_state", side_effect=MODULE.CandidateStateError("registry query failed")
        ):
            with self.assertRaisesRegex(MODULE.CandidateStateError, "registry query failed"):
                MODULE.probe_component(
                    "server",
                    source_sha=SOURCE_SHA,
                    catalog_revision=CATALOG_REVISION,
                    catalog_schema_version=2,
                    catalog_sha256=CATALOG_SHA,
                )

    def test_image_metadata_allowlist_does_not_return_unselected_environment(self):
        raw = [{
            "Os": "linux",
            "Architecture": "amd64",
            "RepoDigests": [MODULE.IMAGE_REPOSITORIES["client"] + "@" + DIGEST],
            "Config": {
                "Labels": metadata("client")["labels"],
                "Entrypoint": ["/app/entrypoint.sh"],
                "Env": ["UNRELATED_SECRET=must-not-escape"] + [
                    "HARDWARESTATUS_CLIENT_VERSION=2.8",
                    "HARDWARESTATUS_CLIENT_REVISION=" + SOURCE_SHA,
                    "HARDWARESTATUS_CLIENT_BUILD_TIME=" + CREATED,
                    "HARDWARESTATUS_UNIFI_CATALOG_REVISION=" + CATALOG_REVISION,
                    "HARDWARESTATUS_UNIFI_CATALOG_SCHEMA_VERSION=2",
                    "HARDWARESTATUS_UNIFI_CATALOG_SHA256=" + CATALOG_SHA,
                ],
            },
        }]
        selected = MODULE.safe_image_metadata(raw, "client")
        self.assertNotIn("UNRELATED_SECRET", json.dumps(selected))

    def test_old_identity_is_detected_without_copying_legacy_fields(self):
        raw = [{
            "Os": "linux",
            "Architecture": "amd64",
            "RepoDigests": [MODULE.IMAGE_REPOSITORIES["client"] + "@" + DIGEST],
            "Config": {
                "Labels": {"io.hermesstatus.component": "client"},
                "Entrypoint": ["/app/entrypoint.sh"],
                "Env": ["HERMESSTATUS_CLIENT_VERSION=2.8", "PRIVATE_VALUE=do-not-copy"],
            },
        }]
        selected = MODULE.safe_image_metadata(raw, "client")
        self.assertTrue(selected["legacy_identity_present"])
        self.assertNotIn("HERMESSTATUS_CLIENT_VERSION", json.dumps(selected))
        self.assertNotIn("PRIVATE_VALUE", json.dumps(selected))

    def test_publish_concurrency_is_per_full_sha_and_does_not_cancel_active_run(self):
        workflow = (ROOT / ".github/workflows/publish-hardwarestatus-candidate.yml").read_text(encoding="utf-8")
        self.assertIn("group: hardwarestatus-2.8-candidate-${{ inputs.source_sha }}", workflow)
        self.assertIn("cancel-in-progress: false", workflow)
        self.assertIn("if: ${{ steps.plan.outputs.PUBLISH_SERVER == 'true' }}", workflow)
        self.assertIn("if: ${{ steps.plan.outputs.PUBLISH_CLIENT == 'true' }}", workflow)

    def test_candidate_workflow_quotes_numeric_looking_branch_refs(self):
        workflow = (ROOT / ".github/workflows/publish-hardwarestatus-candidate.yml").read_text(encoding="utf-8")
        self.assertEqual(workflow.count('ref: "2.0"'), 3)
        self.assertNotIn("ref: 2.0", workflow)

    def test_publish_permissions_and_legacy_release_boundaries(self):
        workflow = (ROOT / ".github/workflows/publish-hardwarestatus-candidate.yml").read_text(encoding="utf-8")
        self.assertEqual(workflow.count("packages: write"), 1)
        publish_section = workflow.split("\n  publish:\n", 1)[1]
        self.assertIn("environment:\n      name: hardwarestatus-2.8-candidate-publish", publish_section)
        self.assertNotIn(":latest", workflow)
        self.assertNotIn("io.hermesstatus.", workflow)
        self.assertNotRegex(
            workflow,
            r"hardwarestatus-(?:server|client):(?:2\.5|2\.6|2\.7)(?:-|$)",
        )
        legacy_workflows = {}
        for filename in (
            "publish-2.5-candidate-images.yml",
            "publish-2.6-candidate-images.yml",
            "publish-2.7-candidate-images.yml",
        ):
            legacy_workflows[filename] = (ROOT / ".github/workflows" / filename).read_text(encoding="utf-8")
            legacy = legacy_workflows[filename]
            self.assertEqual(legacy.count("packages: write"), 1, filename)
            legacy_publish = legacy.split("\n  publish:\n", 1)[1]
            self.assertIn("packages: write", legacy_publish, filename)
            self.assertNotIn("packages: write", legacy.split("\njobs:\n", 1)[0], filename)

        workflow_27 = legacy_workflows["publish-2.7-candidate-images.yml"]
        publish_27 = workflow_27.split("\n  publish:\n", 1)[1].split("\n    runs-on:", 1)[0]
        self.assertIn("github.event_name == 'push'", publish_27)
        self.assertIn("github.event_name == 'workflow_dispatch'", publish_27)
        self.assertIn("refs/heads/codex/2.7-", publish_27)
        self.assertNotIn("github.event_name == 'pull_request'", publish_27)
        self.assertNotIn("github.event_name != 'pull_request'", publish_27)

    def test_three_zero_bootstrap_is_dispatch_only_and_keeps_publish_boundary(self):
        workflow = (ROOT / ".github/workflows/publish-hardwarestatus-3.0-candidate.yml").read_text(encoding="utf-8")
        self.assertIn("name: Publish HardwareStatus 3.0 Candidate", workflow)
        self.assertIn("group: hardwarestatus-3.0-candidate-${{ inputs.source_sha }}", workflow)
        self.assertIn('ref: "2.0"', workflow)
        self.assertIn("--version 3.0", workflow)
        self.assertIn("Require locked Catalog revision on its trusted default branch", workflow)
        self.assertIn("merge-base --is-ancestor", workflow)
        self.assertIn("org.opencontainers.image.version=3.0", workflow)
        self.assertIn("VERSION=3.0", workflow)
        self.assertIn('python-version: "3.14.10"', workflow)
        self.assertIn('go-version: "1.27.4"', workflow)
        self.assertIn("sbom: true", workflow)
        self.assertIn("provenance: mode=max", workflow)
        self.assertIn("io.hardwarestatus.runtime.python=3.14", workflow)
        self.assertIn("govulncheck@v1.10.0", workflow)
        self.assertEqual(workflow.count("packages: write"), 1)
        publish_section = workflow.split("\n  publish:\n", 1)[1]
        self.assertIn("environment:\n      name: hardwarestatus-3.0-candidate-publish", publish_section)
        self.assertNotIn(":latest", workflow)
        self.assertNotIn("io.hermesstatus.", workflow)
        self.assertNotIn("push:", workflow.split("\non:", 1)[1].split("\nconcurrency:", 1)[0])

    def test_published_digest_validation_isolated_from_package_write_job(self):
        workflow = (ROOT / ".github/workflows/publish-hardwarestatus-3.0-candidate.yml").read_text(encoding="utf-8")
        publish_section = workflow.split("\n  publish:\n", 1)[1].split("\n  published-image-validation:\n", 1)[0]
        validation_section = workflow.split("\n  published-image-validation:\n", 1)[1]
        self.assertIn("server_digest: ${{ steps.verify.outputs.SERVER_DIGEST }}", publish_section)
        self.assertIn("client_digest: ${{ steps.verify.outputs.CLIENT_DIGEST }}", publish_section)
        self.assertNotIn("source/scripts/client_image_smoke.py", publish_section)
        self.assertNotIn("source/scripts/install_trivy.sh", publish_section)
        self.assertIn("packages: read", validation_section)
        self.assertNotIn("packages: write", validation_section)
        self.assertIn("needs.publish.outputs.server_digest", validation_section)
        self.assertIn("needs.publish.outputs.client_digest", validation_section)
        self.assertIn("python3 source/scripts/validate_image_provenance.py", validation_section)
        self.assertIn("python3 source/scripts/client_image_smoke.py", validation_section)
        self.assertIn("--exit-code 1", validation_section)


if __name__ == "__main__":
    unittest.main()
