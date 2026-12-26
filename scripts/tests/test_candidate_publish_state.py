import copy
import contextlib
import importlib.util
import io
import json
import os
import pathlib
import re
import sys
import subprocess
import unittest
from unittest.mock import patch


ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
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


def normalize_github_trigger_key(value):
    # YAML 1.1 parsers (including Ruby Psych and PyYAML SafeLoader) treat
    # the GitHub Actions key `on` as a boolean. Normalize that parser
    # artifact so contracts inspect the same workflow shape everywhere.
    if isinstance(value, dict) and "on" not in value:
        for key in (True, "true"):
            if key in value:
                value["on"] = value.pop(key)
                break
    return value


def parse_workflow(path):
    """Parse workflow structure with PyYAML or Ruby's standard YAML parser."""
    text = pathlib.Path(path).read_text(encoding="utf-8")
    try:
        import yaml
    except ImportError:
        ruby_parser = (
            "require 'yaml'; require 'json'; "
            "puts JSON.generate(YAML.safe_load(File.read(ARGV.fetch(0)), aliases: true))"
        )
        result = subprocess.run(
            ["ruby", "-e", ruby_parser, str(path)],
            check=True,
            capture_output=True,
            text=True,
        )
        return normalize_github_trigger_key(json.loads(result.stdout))
    return normalize_github_trigger_key(yaml.load(text, Loader=yaml.BaseLoader))


def assert_three_zero_go_validation_contract(publisher, source_ci, source_root):
    jobs = publisher.get("jobs", {})
    validate = jobs.get("validate", {})
    steps = validate.get("steps", [])
    if not steps:
        raise AssertionError("candidate workflow validate job has no steps")

    candidate_checkouts = [
        step for step in steps
        if "actions/checkout@" in step.get("uses", "")
        and step.get("with", {}).get("path") == "source"
    ]
    if len(candidate_checkouts) != 1 or candidate_checkouts[0].get("with", {}).get("ref") != "${{ needs.source.outputs.source_sha }}":
        raise AssertionError("validate must checkout the trusted source SHA at source/")

    downloads = [step for step in steps if step.get("run", "").strip() == "go mod download"]
    if len(downloads) != 1:
        raise AssertionError("validate must have exactly one go mod download step")
    download = downloads[0]
    if download.get("working-directory") != "source/server":
        raise AssertionError("go mod download must run in candidate source/server")
    if not (pathlib.Path(source_root) / "server/go.mod").is_file():
        raise AssertionError("candidate source checkout is missing server/go.mod")
    if not (pathlib.Path(source_root) / "server/go.sum").is_file():
        raise AssertionError("candidate source checkout is missing server/go.sum")

    go_steps = []
    for index, step in enumerate(steps):
        command = step.get("run", "").strip()
        if re.match(r"^go (test|vet|build|install)\b", command):
            go_steps.append((index, step, command))
    required_commands = ("go test ./...", "go test -race ./...", "go vet ./...", "go build ./...")
    for command in required_commands:
        matches = [(i, s) for i, s, run in go_steps if run == command]
        if len(matches) != 1:
            raise AssertionError(f"validate must run exactly one {command}")
        index, step = matches[0]
        if index <= steps.index(download):
            raise AssertionError(f"{command} must run after go mod download")
        if step.get("working-directory") != "source/server":
            raise AssertionError(f"{command} must run in source/server")
    for _, step, _ in go_steps:
        if step.get("working-directory") != "source/server":
            raise AssertionError("all Go validation commands must run in source/server")
        command = step.get("run", "")
        if "go mod tidy" in command or "-mod=mod" in command:
            raise AssertionError("Publisher must not rewrite candidate Go module metadata")

    manifest_guard = next(
        (step for step in steps if step.get("name") == "Verify Go validation did not modify candidate dependency manifests"),
        None,
    )
    if manifest_guard is None or manifest_guard.get("working-directory") != "source/server":
        raise AssertionError("Publisher must verify candidate go.mod and go.sum remain unchanged")
    if not all(fragment in manifest_guard.get("run", "") for fragment in ("git diff --exit-code -- go.mod go.sum", "git status --porcelain -- go.mod go.sum")):
        raise AssertionError("Publisher dependency manifest guard is incomplete")
    if steps.index(manifest_guard) <= max(index for index, _, _ in go_steps):
        raise AssertionError("dependency manifests must be checked after all Go validation")

    publisher_setup = next(
        (step for step in steps if "actions/setup-go@" in step.get("uses", "")),
        None,
    )
    ci_go = source_ci.get("jobs", {}).get("go", {})
    ci_steps = ci_go.get("steps", [])
    ci_setup = next(
        (step for step in ci_steps if "actions/setup-go@" in step.get("uses", "")),
        None,
    )
    if publisher_setup is None or ci_setup is None:
        raise AssertionError("both workflows must configure Go")
    if publisher_setup.get("uses") != ci_setup.get("uses"):
        raise AssertionError("Publisher and candidate PR CI must use the same pinned setup-go action")
    publisher_with = publisher_setup.get("with", {})
    ci_with = ci_setup.get("with", {})
    # This helper checks the historical 3.0 publisher. Its compiler pin
    # remains fixed when a newer candidate uses a different toolchain.
    if os.environ.get("HARDWARESTATUS_CANDIDATE_SOURCE_DIR"):
        if ci_go.get("defaults", {}).get("run", {}).get("working-directory") != "server":
            raise AssertionError("candidate PR CI must run Go commands from server/")
    if publisher_with.get("go-version") != "1.27.4":
        raise AssertionError("Historical 3.0 publisher must retain Go 1.27.4")
    compiler_check = next(
        (step for step in steps if step.get("name") == "Verify the selected compiler and target architecture"),
        None,
    )
    if compiler_check is None or "go1.27.4 linux/amd64" not in compiler_check.get("run", ""):
        raise AssertionError("Historical 3.0 publisher must verify Go 1.27.4 linux/amd64")
    publisher_cache = publisher_with.get("cache-dependency-path")
    ci_cache = ci_with.get("cache-dependency-path")
    if not isinstance(publisher_cache, str) or not publisher_cache.startswith("source/"):
        raise AssertionError("Publisher Go cache key must use candidate source/server/go.sum")
    if publisher_cache[len("source/"):] != ci_cache:
        raise AssertionError("Publisher Go cache dependency must match candidate PR CI go.sum")
    if publisher_cache != "source/server/go.sum":
        raise AssertionError("Publisher Go cache dependency must be source/server/go.sum")
    if ci_cache != "server/go.sum":
        raise AssertionError("candidate PR CI Go cache dependency must be server/go.sum")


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
    if version.startswith("3."):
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
        with self.assertRaises(MODULE.CandidateStateError):
            MODULE.candidate_tag("a" * 12, "3.0")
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
        self.assertEqual(MODULE.candidate_tag(SOURCE_SHA, "3.2"), "3.2-" + SOURCE_SHA)
        with self.assertRaisesRegex(MODULE.CandidateStateError, "unsupported"):
            MODULE.candidate_tag(SOURCE_SHA, "3.3")

    def test_three_zero_one_remains_a_complete_server_client_release(self):
        server = present("server", metadata("server", version="3.0.1"))
        client = present("client", metadata("client", version="3.0.1"))
        plan = MODULE.classify_release(
            {"server": server, "client": client}, source_sha=SOURCE_SHA,
            catalog_revision=CATALOG_REVISION, catalog_schema_version=2,
            catalog_sha256=CATALOG_SHA, version="3.0.1",
        )
        self.assertEqual(plan["candidate_tag"], "3.0.1-" + SOURCE_SHA)
        self.assertEqual(plan["components"], "server,client")
        self.assertEqual(plan["action"], "ALREADY_PUBLISHED")
        self.assertTrue(plan["publish_server"] is False)
        self.assertTrue(plan["publish_client"] is False)

    def test_three_one_authorizes_only_server_and_never_probes_client(self):
        absent = MODULE.Observation("ABSENT")
        plan = MODULE.classify_release(
            {"server": absent}, source_sha=SOURCE_SHA,
            catalog_revision=CATALOG_REVISION, catalog_schema_version=2,
            catalog_sha256=CATALOG_SHA, version="3.1",
        )
        self.assertEqual(plan["candidate_tag"], "3.1-" + SOURCE_SHA)
        self.assertEqual(plan["components"], "server")
        self.assertEqual(plan["action"], "PUBLISH_SERVER")
        self.assertTrue(plan["publish_server"])
        self.assertFalse(plan["publish_client"])
        self.assertEqual(plan["client_digest"], "")
        with self.assertRaisesRegex(MODULE.CandidateStateError, "component set"):
            MODULE.classify_release(
                {"server": absent, "client": MODULE.Observation("UNKNOWN")},
                source_sha=SOURCE_SHA, catalog_revision=CATALOG_REVISION,
                catalog_schema_version=2, catalog_sha256=CATALOG_SHA, version="3.1",
            )

    def test_three_one_verify_emits_only_server_digest(self):
        server = present("server", metadata("server", version="3.1"))
        calls = []

        def probe(component, **kwargs):
            calls.append(component)
            return server

        output = io.StringIO()
        argv = [
            "candidate_publish_state.py", "verify", "--version", "3.1",
            "--source-sha", SOURCE_SHA, "--catalog-revision", CATALOG_REVISION,
            "--catalog-schema-version", "2", "--catalog-sha256", CATALOG_SHA,
            "--created", CREATED,
        ]
        with patch.object(MODULE, "probe_component", side_effect=probe), patch.object(sys, "argv", argv), contextlib.redirect_stdout(output):
            self.assertEqual(MODULE.main(), 0)
        self.assertEqual(calls, ["server"])
        self.assertIn("SERVER_DIGEST=" + DIGEST, output.getvalue())
        self.assertNotIn("CLIENT_DIGEST=", output.getvalue())

    def test_three_zero_one_partial_publication_fails_closed_on_mismatch(self):
        server = present("server", metadata("server", version="3.0.1"))
        client = metadata("client", version="3.0.1")
        client["labels"]["org.opencontainers.image.revision"] = "f" * 40
        with self.assertRaisesRegex(MODULE.CandidateStateError, "provenance mismatch"):
            MODULE.classify_release(
                {"server": server, "client": present("client", client)},
                source_sha=SOURCE_SHA, catalog_revision=CATALOG_REVISION,
                catalog_schema_version=2, catalog_sha256=CATALOG_SHA, version="3.0.1",
            )

    def test_three_zero_one_partial_pair_is_not_a_complete_publication(self):
        server = present("server", metadata("server", version="3.0.1"))
        plan = MODULE.classify_release(
            {"server": server, "client": MODULE.Observation("ABSENT")},
            source_sha=SOURCE_SHA, catalog_revision=CATALOG_REVISION,
            catalog_schema_version=2, catalog_sha256=CATALOG_SHA, version="3.0.1",
        )
        self.assertEqual(plan["action"], "PUBLISH_CLIENT")
        self.assertFalse(plan["publish_server"])
        self.assertTrue(plan["publish_client"])
        self.assertNotEqual(plan["action"], "ALREADY_PUBLISHED")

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
        self.assertEqual(workflow.count('ref: "3.0"'), 3)
        self.assertNotIn('ref: "2.0"', workflow)
        self.assertEqual(workflow.count("refs/heads/3.0"), 5)
        self.assertNotIn("refs/heads/2.0", workflow)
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

    def test_three_zero_validation_downloads_go_modules_before_go_tests(self):
        publisher = parse_workflow(ROOT / ".github/workflows/publish-hardwarestatus-3.0-candidate.yml")
        candidate_source = os.environ.get("HARDWARESTATUS_CANDIDATE_SOURCE_DIR")
        source_root = pathlib.Path(candidate_source) if candidate_source else ROOT
        source_ci = parse_workflow(source_root / ".github/workflows/ci.yml")
        assert_three_zero_go_validation_contract(publisher, source_ci, source_root)

    def test_three_two_publisher_uses_candidate_ci_go_pin(self):
        source_root = pathlib.Path(os.environ.get("HARDWARESTATUS_CANDIDATE_SOURCE_DIR", ROOT))
        ci = parse_workflow(source_root / ".github/workflows/ci.yml")
        publisher = parse_workflow(ROOT / ".github/workflows/publish-hardwarestatus-3.2-candidate.yml")
        def setup(steps):
            return next(step for step in steps if "actions/setup-go@" in step.get("uses", ""))
        ci_setup = setup(ci["jobs"]["go"]["steps"])
        steps = publisher["jobs"]["validate"]["steps"]
        publisher_setup = setup(steps)
        self.assertEqual(publisher_setup["uses"], ci_setup["uses"])
        self.assertEqual(publisher_setup["with"]["go-version"], ci_setup["with"]["go-version"])
        version = ci_setup["with"]["go-version"]
        check = next(step for step in steps if step.get("name") == "Verify the selected compiler and target architecture")
        self.assertIn(f"go{version} linux/amd64", check["run"])
        workflow = (ROOT / ".github/workflows/publish-hardwarestatus-3.2-candidate.yml").read_text()
        self.assertIn(f"GO_TOOLCHAIN_VERSION={version}", workflow)
        self.assertIn(f"io.hardwarestatus.build.go.version={version}", workflow)

    def test_three_two_patched_server_runtime_requires_matching_base(self):
        server = metadata("server", version="3.2")
        server["labels"].update(MODULE.SERVER_32_PATCHED_RUNTIME_LABELS)
        valid, reason = MODULE.validate_image_metadata(server, component="server", source_sha=SOURCE_SHA,
            version="3.2", catalog_revision=CATALOG_REVISION, catalog_schema_version=2, catalog_sha256=CATALOG_SHA)
        self.assertTrue(valid, reason)
        server["labels"]["io.hardwarestatus.build.go.base"] = MODULE.RUNTIME_LABELS["server"]["io.hardwarestatus.build.go.base"]
        valid, reason = MODULE.validate_image_metadata(server, component="server", source_sha=SOURCE_SHA,
            version="3.2", catalog_revision=CATALOG_REVISION, catalog_schema_version=2, catalog_sha256=CATALOG_SHA)
        self.assertFalse(valid)
        self.assertEqual(reason, "runtime_label")

    def test_three_zero_validation_rejects_missing_or_wrong_go_module_directory(self):
        publisher_path = ROOT / ".github/workflows/publish-hardwarestatus-3.0-candidate.yml"
        publisher = parse_workflow(publisher_path)
        candidate_source = os.environ.get("HARDWARESTATUS_CANDIDATE_SOURCE_DIR")
        source_root = pathlib.Path(candidate_source) if candidate_source else ROOT
        source_ci = parse_workflow(source_root / ".github/workflows/ci.yml")
        download_step = next(
            step
            for step in publisher["jobs"]["validate"]["steps"]
            if step.get("run", "").strip() == "go mod download"
        )

        for bad_directory in (None, "server"):
            with self.subTest(working_directory=bad_directory):
                malformed = copy.deepcopy(publisher)
                bad_step = next(
                    step
                    for step in malformed["jobs"]["validate"]["steps"]
                    if step.get("run", "").strip() == "go mod download"
                )
                if bad_directory is None:
                    bad_step.pop("working-directory", None)
                else:
                    bad_step["working-directory"] = bad_directory
                with self.assertRaises(AssertionError):
                    assert_three_zero_go_validation_contract(malformed, source_ci, source_root)

        # Guard the fixture itself so a future workflow edit cannot silently make
        # the negative cases stop targeting the intended step.
        self.assertEqual(download_step.get("working-directory"), "source/server")

    def test_published_digest_validation_isolated_from_package_write_job(self):
        self._assert_published_digest_validation_is_read_only()

    def test_published_digest_validation_runs_in_read_only_job(self):
        self._assert_published_digest_validation_is_read_only()

    def _assert_published_digest_validation_is_read_only(self):
        workflow = (ROOT / ".github/workflows/publish-hardwarestatus-3.0-candidate.yml").read_text(encoding="utf-8")
        publish_section = workflow.split("\n  publish:\n", 1)[1].split("\n  published-image-validation:\n", 1)[0]
        validation_section = workflow.split("\n  published-image-validation:\n", 1)[1]
        self.assertIn("server_digest: ${{ steps.verify.outputs.SERVER_DIGEST }}", publish_section)
        self.assertIn("client_digest: ${{ steps.verify.outputs.CLIENT_DIGEST }}", publish_section)
        self.assertNotIn("source/scripts/validate_candidate_images.py", publish_section)
        self.assertIn("packages: read", validation_section)
        self.assertNotIn("packages: write", validation_section)
        self.assertIn("needs.publish.outputs.server_digest", validation_section)
        self.assertIn("needs.publish.outputs.client_digest", validation_section)
        self.assertIn("python3 source/scripts/validate_candidate_images.py", validation_section)
        self.assertIn("--reference-mode registry-digest", validation_section)


if __name__ == "__main__":
    unittest.main()
