import copy
import contextlib
import io
import os
import pathlib
import re
import subprocess
import sys
import unittest
from unittest.mock import patch


ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/tests"))
import test_candidate_publish_state as publish_state_tests  # noqa: E402

parse_workflow = publish_state_tests.parse_workflow


PUBLISHER_PATH = ROOT / ".github/workflows/publish-hardwarestatus-3.0-candidate.yml"
PUBLISHER_3_2_PATH = ROOT / ".github/workflows/publish-hardwarestatus-3.2-candidate.yml"
CI_PATH = ROOT / ".github/workflows/ci.yml"
SERVER_DIGEST = "sha256:" + "a" * 64
CLIENT_DIGEST = "sha256:" + "b" * 64

STEP_OUTPUT_KEYS = {
    ("source", "trust"): {"SOURCE_SHA", "TRUSTED_PULL_REQUEST", "FULL_CI_RUN_ID", "FULL_CI_RUN_ATTEMPT", "FULL_CI_EVENT", "FULL_CI_BRANCH"},
    ("catalog", "lock"): {"revision", "schema_version", "sha256"},
    ("publish", "plan"): {"CANDIDATE_TAG", "CREATED", "PUBLISH_SERVER", "PUBLISH_CLIENT"},
    ("publish", "verify"): {"SERVER_DIGEST", "CLIENT_DIGEST"},
}

EXPECTED_NEEDS = {
    "source": set(),
    "catalog": {"source"},
    "validate": {"source", "catalog"},
    "publish": {"source", "catalog", "validate"},
    "published-image-validation": {"source", "catalog", "publish"},
}

STEP_OUTPUT_REFERENCE = re.compile(r"\bsteps\.([A-Za-z0-9_-]+)\.outputs\.([A-Za-z0-9_-]+)")
NEEDS_REFERENCE = re.compile(
    r"\bneeds\.([A-Za-z0-9_-]+)\.(?:outputs\.([A-Za-z0-9_-]+)|result)"
)


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, child in value.items():
            yield from _strings(key)
            yield from _strings(child)
    elif isinstance(value, list):
        for child in value:
            yield from _strings(child)


def _needs(job):
    needs = job.get("needs", [])
    if isinstance(needs, str):
        return {needs}
    return set(needs or [])


def assert_publisher_output_contract(workflow, root=ROOT, version="3.0"):
    jobs = workflow.get("jobs", {})
    if not set(EXPECTED_NEEDS).issubset(jobs):
        raise AssertionError("3.0 publisher is missing a required publication job")

    for job_id, expected_dependencies in EXPECTED_NEEDS.items():
        job = jobs[job_id]
        if _needs(job) != expected_dependencies:
            raise AssertionError(f"{job_id} job dependencies changed unexpectedly")
        steps = job.get("steps", [])
        step_ids = [step["id"] for step in steps if step.get("id")]
        if len(step_ids) != len(set(step_ids)):
            raise AssertionError(f"{job_id} contains duplicate step IDs")

        for value in _strings(job):
            for step_id, output_key in STEP_OUTPUT_REFERENCE.findall(value):
                producers = [step for step in steps if step.get("id") == step_id]
                if len(producers) != 1:
                    raise AssertionError(f"{job_id} references missing or ambiguous step output {step_id}.{output_key}")
                if output_key not in STEP_OUTPUT_KEYS.get((job_id, step_id), set()):
                    raise AssertionError(f"{job_id} references undeclared producer output {step_id}.{output_key}")

            for dependency, output_key in NEEDS_REFERENCE.findall(value):
                if dependency not in expected_dependencies:
                    raise AssertionError(f"{job_id} references undeclared dependency {dependency}")
                if output_key:
                    declared = jobs.get(dependency, {}).get("outputs", {})
                    if output_key not in declared:
                        raise AssertionError(f"{job_id} references missing job output {dependency}.{output_key}")

    source_steps = jobs["source"]["steps"]
    trust = next((step for step in source_steps if step.get("id") == "trust"), None)
    if trust is None or "scripts/validate_candidate_source.py" not in trust.get("run", ""):
        raise AssertionError("source trust outputs are not produced by the trusted validation script")
    trust_script = (root / "scripts/validate_candidate_source.py").read_text(encoding="utf-8")
    for key in STEP_OUTPUT_KEYS[("source", "trust")]:
        if not re.search(rf'print\(f?["\']{key}=', trust_script):
            raise AssertionError(f"source trust script does not emit {key}")
    if '>> "$GITHUB_OUTPUT"' not in trust.get("run", ""):
        raise AssertionError("source trust outputs are not exported to GITHUB_OUTPUT")

    lock = next((step for step in jobs["catalog"]["steps"] if step.get("id") == "lock"), None)
    if lock is None:
        raise AssertionError("Catalog lock output producer is missing")
    for key in STEP_OUTPUT_KEYS[("catalog", "lock")]:
        if f'print("{key}=' not in lock.get("run", ""):
            raise AssertionError(f"Catalog lock step does not emit {key}")
    if '>> "$GITHUB_OUTPUT"' not in lock.get("run", ""):
        raise AssertionError("Catalog lock outputs are not exported to GITHUB_OUTPUT")

    publish_steps = jobs["publish"]["steps"]
    plan = next((step for step in publish_steps if step.get("id") == "plan"), None)
    verify = next((step for step in publish_steps if step.get("id") == "verify"), None)
    if plan is None or "candidate_publish_state.py plan" not in plan.get("run", ""):
        raise AssertionError("publish plan outputs are not produced by the state machine")
    if verify is None or "candidate_publish_state.py verify" not in verify.get("run", ""):
        raise AssertionError("verify step is not running candidate_publish_state.py verify")
    for producer in (plan, verify):
        if '>> "$GITHUB_OUTPUT"' not in producer.get("run", ""):
            raise AssertionError(f"{producer.get('id')} outputs are not exported to GITHUB_OUTPUT")

    state_machine = (root / "scripts/candidate_publish_state.py").read_text(encoding="utf-8")
    if 'print(f"{key.upper()}={rendered}")' not in state_machine:
        raise AssertionError("candidate state machine no longer exports plan values to GITHUB_OUTPUT")
    for key in STEP_OUTPUT_KEYS[("publish", "verify")]:
        if f'print(f"{key}=' not in state_machine:
            raise AssertionError(f"candidate state machine verify mode does not emit {key}")

    outputs = jobs["publish"].get("outputs", {})
    if outputs.get("server_digest") != "${{ steps.verify.outputs.SERVER_DIGEST }}":
        raise AssertionError("publish server_digest must be wired to verify.SERVER_DIGEST")
    if outputs.get("client_digest") != "${{ steps.verify.outputs.CLIENT_DIGEST }}":
        raise AssertionError("publish client_digest must be wired to verify.CLIENT_DIGEST")

    validation = jobs["published-image-validation"]
    validation_script = next(
        (step for step in validation.get("steps", [])
         if step.get("name") == "Run shared qualification against published immutable digests"),
        None,
    )
    if validation_script is None or "source/scripts/validate_candidate_images.py" not in validation_script.get("run", ""):
        raise AssertionError("published images must use the shared candidate qualification entrypoint")
    if "--reference-mode registry-digest" not in validation_script["run"]:
        raise AssertionError("published-image qualification must enforce Registry digest references")
    candidate_source_dir = os.environ.get("HARDWARESTATUS_CANDIDATE_SOURCE_DIR")
    candidate_root = pathlib.Path(candidate_source_dir) if candidate_source_dir else root
    shared_validator = candidate_root / "scripts/validate_candidate_images.py"
    if candidate_source_dir and not shared_validator.is_file():
        raise AssertionError("candidate source does not contain the shared image qualification entrypoint")
    if shared_validator.is_file():
        validator_text = shared_validator.read_text(encoding="utf-8")
        for command_contract in (
            "validate_image_provenance.py",
            "client_image_smoke.py",
            "install_trivy.sh",
            "spdx-json",
            "HIGH,CRITICAL",
        ):
            if command_contract not in validator_text:
                raise AssertionError("shared image validator is missing a required check: " + command_contract)
    trusted_tag_contract = root / "scripts/candidate_tag_contract.py"
    candidate_tag_contract = candidate_root / "scripts/candidate_tag_contract.py"
    if candidate_source_dir and (
        not candidate_tag_contract.is_file()
        or candidate_tag_contract.read_bytes() != trusted_tag_contract.read_bytes()
    ):
        raise AssertionError("candidate source and trusted Publisher must use the identical candidate-tag contract")

    artifacts = []
    for job_id, job in jobs.items():
        for step in job.get("steps", []):
            uses = step.get("uses", "")
            if uses.startswith("actions/upload-artifact@") or uses.startswith("actions/download-artifact@"):
                artifacts.append((job_id, uses.split("@", 1)[0], step.get("with", {}).get("name")))
    expected_artifact = "hardwarestatus-" + version + "-catalog-${{ needs.source.outputs.source_sha }}"
    if artifacts.count(("catalog", "actions/upload-artifact", expected_artifact)) != 1:
        raise AssertionError("Catalog artifact must be uploaded once with the trusted source SHA")
    for consumer in ("validate", "publish"):
        if artifacts.count((consumer, "actions/download-artifact", expected_artifact)) != 1:
            raise AssertionError(f"{consumer} must download the exact Catalog artifact")
        if "catalog" not in _needs(jobs[consumer]):
            raise AssertionError(f"{consumer} must depend on the Catalog artifact producer")


class CandidatePublisherOutputContractTests(unittest.TestCase):
    def setUp(self):
        self.workflow = parse_workflow(PUBLISHER_PATH)

    def test_3_2_publisher_is_manual_paired_digest_only_and_approval_gated(self):
        workflow = parse_workflow(PUBLISHER_3_2_PATH)
        assert_publisher_output_contract(workflow, version="3.2")
        self.assertEqual(set(workflow["on"]), {"workflow_dispatch"})
        source_sha = workflow["on"]["workflow_dispatch"]["inputs"]["source_sha"]
        self.assertTrue(source_sha["required"])
        self.assertEqual(source_sha["type"], "string")
        self.assertEqual(workflow["permissions"], {"contents": "read"})
        self.assertEqual(workflow["jobs"]["source"]["if"], "${{ github.ref == 'refs/heads/3.0' }}")
        trust = next(step for step in workflow["jobs"]["source"]["steps"] if step.get("id") == "trust")
        self.assertIn("--policy production-mainline", trust["run"])
        self.assertIn("exact successful branch CI", trust["name"])
        publish = workflow["jobs"]["publish"]
        self.assertEqual(publish["environment"]["name"], "hardwarestatus-3.0-candidate-publish")
        self.assertEqual(publish["permissions"], {"contents": "read", "packages": "write"})
        for job_id, job in workflow["jobs"].items():
            if job_id != "publish":
                self.assertNotEqual(job.get("permissions", {}).get("packages"), "write")
        publish_text = "\n".join(step.get("run", "") for step in publish["steps"])
        validation_text = "\n".join(step.get("run", "") for step in workflow["jobs"]["published-image-validation"]["steps"])
        self.assertIn("--version 3.2", publish_text)
        build_steps = [
            step for step in publish["steps"]
            if step.get("uses", "").startswith("docker/build-push-action@")
        ]
        self.assertEqual(len(build_steps), 2)
        for step in build_steps:
            self.assertIn("VERSION=3.2", step.get("with", {}).get("build-args", ""))
            self.assertIn("org.opencontainers.image.version=3.2", step.get("with", {}).get("labels", ""))
        self.assertIn("--reference-mode registry-digest", validation_text)
        validation = workflow["jobs"]["published-image-validation"]
        validation_steps = validation["steps"]
        shared = next(step for step in validation_steps if step.get("name") == "Run shared qualification against published immutable digests")
        record_index = next(index for index, step in enumerate(validation_steps) if step.get("name") == "Create paired candidate qualification record")
        qualification_upload = next(step for step in validation_steps if step.get("uses", "").startswith("actions/upload-artifact@") and "qualification-${{" in step.get("with", {}).get("name", ""))
        self.assertGreater(record_index, validation_steps.index(shared))
        self.assertEqual(qualification_upload.get("if"), "success()")
        self.assertIn("${{ github.run_id }}", qualification_upload["with"]["name"])
        self.assertIn("${{ github.run_attempt }}", qualification_upload["with"]["name"])
        self.assertIn("server-vulnerabilities.json", qualification_upload["with"]["path"])
        self.assertIn("client.spdx.json", qualification_upload["with"]["path"])
        self.assertIn("candidate_qualification_record.py", next(step for step in validation_steps if step.get("name") == "Create paired candidate qualification record")["run"])
        raw = PUBLISHER_3_2_PATH.read_text(encoding="utf-8")
        self.assertNotIn("refs/heads/3.2", raw)

    def test_3_2_1_publisher_is_paired_and_tests_production_3_2_client(self):
        path = ROOT / ".github/workflows/publish-hardwarestatus-3.2.1-candidate.yml"
        workflow = parse_workflow(path)
        assert_publisher_output_contract(workflow, version="3.2.1")
        steps = workflow["jobs"]["published-image-validation"]["steps"]
        pull = next(s for s in steps if s.get("name") == "Pull exact published digests and pinned RC3 compatibility image")
        self.assertIn("sha256:c1dc030c7c4418412c51841737690ac5d873cbcc54f6bc377dd636f0ed0d72de", pull["run"])
        upload = next(s for s in steps if "qualification-${{" in s.get("with", {}).get("name", ""))
        self.assertIn("client-3.2-compatibility.json", upload["with"]["path"])
        self.assertIn("hardwarestatus-client-runtime-3.2.json", upload["with"]["path"])
        self.assertEqual(workflow["jobs"]["publish"]["environment"]["name"], "hardwarestatus-3.0-candidate-publish")

    def test_3_2_validate_installs_ci_pinned_jsonschema_before_script_tests(self):
        workflow = parse_workflow(PUBLISHER_3_2_PATH)
        ci = parse_workflow(CI_PATH)
        validate_steps = workflow["jobs"]["validate"]["steps"]
        ci_python_steps = ci["jobs"]["python"]["steps"]

        python_setup = next(step for step in validate_steps if step.get("uses", "").startswith("actions/setup-python@"))
        ci_python_setup = next(step for step in ci_python_steps if step.get("uses", "").startswith("actions/setup-python@"))
        self.assertEqual(python_setup.get("with", {}).get("python-version"), ci_python_setup.get("with", {}).get("python-version"))

        dependency_step = next(
            step for step in ci_python_steps
            if step.get("name") == "Install schema test dependency"
        )
        publisher_dependency = next(
            (step for step in validate_steps if step.get("name") == "Install schema test dependency"),
            None,
        )
        self.assertIsNotNone(publisher_dependency, "Publisher validate must install the script-test dependency")
        self.assertEqual(publisher_dependency.get("run"), dependency_step.get("run"))
        script_tests = next(
            index for index, step in enumerate(validate_steps)
            if step.get("run", "").strip() == "python3 -m unittest discover -s source/scripts/tests -p 'test_*.py'"
        )
        self.assertLess(validate_steps.index(publisher_dependency), script_tests)


    def test_all_five_jobs_have_consistent_steps_outputs_needs_and_artifacts(self):
        assert_publisher_output_contract(self.workflow)

    def test_published_image_validation_uses_shared_digest_only_entrypoint(self):
        validation = self.workflow["jobs"]["published-image-validation"]
        step = next(
            item for item in validation["steps"]
            if item.get("name") == "Run shared qualification against published immutable digests"
        )
        self.assertIn("--reference-mode registry-digest", step["run"])
        self.assertIn("source/scripts/validate_candidate_images.py", step["run"])

        broken = copy.deepcopy(self.workflow)
        step = next(
            item for item in broken["jobs"]["published-image-validation"]["steps"]
            if item.get("name") == "Run shared qualification against published immutable digests"
        )
        step["run"] = "python3 source/scripts/validate_image_provenance.py"
        with self.assertRaisesRegex(AssertionError, "shared candidate qualification entrypoint"):
            assert_publisher_output_contract(broken)

    def test_missing_verify_id_is_rejected(self):
        broken = copy.deepcopy(self.workflow)
        verify = next(
            step for step in broken["jobs"]["publish"]["steps"]
            if step.get("name") == "Verify both immutable manifests and report digests"
        )
        verify.pop("id", None)
        with self.assertRaisesRegex(AssertionError, "missing or ambiguous step output verify"):
            assert_publisher_output_contract(broken)

    def test_wrong_step_or_job_output_reference_is_rejected(self):
        broken_step = copy.deepcopy(self.workflow)
        broken_step["jobs"]["publish"]["outputs"]["server_digest"] = "${{ steps.plan.outputs.SERVER_DIGEST }}"
        with self.assertRaisesRegex(AssertionError, "undeclared producer output plan.SERVER_DIGEST"):
            assert_publisher_output_contract(broken_step)

        broken_job = copy.deepcopy(self.workflow)
        validation = broken_job["jobs"]["published-image-validation"]
        pull = next(step for step in validation["steps"] if step.get("name") == "Pull exact published digests and pinned RC3 compatibility image")
        pull["env"]["SERVER_IMAGE"] = "ghcr.io/404404/hardwarestatus-server@${{ needs.publish.outputs.invalid_server_digest }}"
        with self.assertRaisesRegex(AssertionError, "missing job output publish.invalid_server_digest"):
            assert_publisher_output_contract(broken_job)

    def test_verification_step_exports_both_digests(self):
        verify = next(
            step for step in self.workflow["jobs"]["publish"]["steps"]
            if step.get("id") == "verify"
        )
        self.assertIn("candidate_publish_state.py verify", verify["run"])
        self.assertIn('>> "$GITHUB_OUTPUT"', verify["run"])
        state_machine = (ROOT / "scripts/candidate_publish_state.py").read_text(encoding="utf-8")
        self.assertIn('print(f"SERVER_DIGEST={server.digest}")', state_machine)
        self.assertIn('print(f"CLIENT_DIGEST={client.digest}")', state_machine)

    def test_production_source_gate_is_distinct_from_preview_pr_head_policy(self):
        workflow = parse_workflow(PUBLISHER_3_2_PATH)
        trust = next(step for step in workflow["jobs"]["source"]["steps"] if step.get("id") == "trust")
        self.assertIn("production-mainline", trust["run"])
        validator = (ROOT / "scripts/validate_candidate_source.py").read_text(encoding="utf-8")
        self.assertIn("source must be the exact merge commit", validator)
        self.assertIn("no push CI run exists for the exact source SHA", validator)
        self.assertIn("preview-pr", validator)

    def test_state_machine_verify_mode_emits_both_registry_digests(self):
        state_machine = publish_state_tests.MODULE
        server = publish_state_tests.present(
            "server", publish_state_tests.metadata("server", version="3.0")
        )
        client = publish_state_tests.present(
            "client", publish_state_tests.metadata("client", version="3.0")
        )
        argv = [
            "candidate_publish_state.py", "verify", "--version", "3.0",
            "--source-sha", publish_state_tests.SOURCE_SHA,
            "--catalog-revision", publish_state_tests.CATALOG_REVISION,
            "--catalog-schema-version", "2",
            "--catalog-sha256", publish_state_tests.CATALOG_SHA,
            "--created", publish_state_tests.CREATED,
        ]
        output = io.StringIO()
        with patch.object(state_machine, "probe_component", side_effect=(server, client)), \
                patch.object(sys, "argv", argv), contextlib.redirect_stdout(output):
            exit_code = state_machine.main()

        self.assertEqual(exit_code, 0)
        self.assertIn("SERVER_DIGEST=" + publish_state_tests.DIGEST, output.getvalue().splitlines())
        self.assertIn("CLIENT_DIGEST=" + publish_state_tests.DIGEST, output.getvalue().splitlines())
        self.assertIn("PUBLICATION_STATE=VERIFIED", output.getvalue().splitlines())

    def test_digest_guard_executes_before_first_pull_and_fails_closed(self):
        validation = self.workflow["jobs"]["published-image-validation"]
        steps = validation["steps"]
        guard = next(step for step in steps if step.get("name") == "Validate published image digest references")
        pull = next(step for step in steps if step.get("name") == "Pull exact published digests and pinned RC3 compatibility image")
        self.assertLess(steps.index(guard), steps.index(pull))
        self.assertEqual(
            guard["env"]["SERVER_IMAGE"],
            "ghcr.io/404404/hardwarestatus-server@${{ needs.publish.outputs.server_digest }}",
        )
        self.assertEqual(
            guard["env"]["CLIENT_IMAGE"],
            "ghcr.io/404404/hardwarestatus-client@${{ needs.publish.outputs.client_digest }}",
        )

        def run_guard(server_image, client_image):
            env = {"PATH": os.environ.get("PATH", ""), "SERVER_IMAGE": server_image, "CLIENT_IMAGE": client_image}
            return subprocess.run(
                ["bash", "--noprofile", "--norc", "-euo", "pipefail", "-c", guard["run"]],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )

        valid = run_guard(
            "ghcr.io/404404/hardwarestatus-server@" + SERVER_DIGEST,
            "ghcr.io/404404/hardwarestatus-client@" + CLIENT_DIGEST,
        )
        self.assertEqual(valid.returncode, 0, valid.stderr)

        invalid_server_refs = (
            "",
            "ghcr.io/404404/hardwarestatus-server@",
            "ghcr.io/404404/hardwarestatus-server:3.0-candidate",
            "ghcr.io/404404/other-server@" + SERVER_DIGEST,
            "ghcr.io/404404/hardwarestatus-server@sha256:" + "A" * 64,
            "ghcr.io/404404/hardwarestatus-server@sha256:" + "a" * 63,
        )
        for reference in invalid_server_refs:
            with self.subTest(component="server", reference=reference):
                result = run_guard(reference, "ghcr.io/404404/hardwarestatus-client@" + CLIENT_DIGEST)
                self.assertNotEqual(result.returncode, 0)

        invalid_client_refs = (
            "",
            "ghcr.io/404404/hardwarestatus-client@",
            "ghcr.io/404404/hardwarestatus-client:3.0-candidate",
            "ghcr.io/404404/other-client@" + CLIENT_DIGEST,
            "ghcr.io/404404/hardwarestatus-client@sha256:" + "A" * 64,
            "ghcr.io/404404/hardwarestatus-client@sha256:" + "b" * 63,
        )
        for reference in invalid_client_refs:
            with self.subTest(component="client", reference=reference):
                result = run_guard("ghcr.io/404404/hardwarestatus-server@" + SERVER_DIGEST, reference)
                self.assertNotEqual(result.returncode, 0)

    def test_actionlint_is_pinned_and_lints_workflow_files_in_ci(self):
        ci = parse_workflow(CI_PATH)
        steps = ci["jobs"]["contracts"]["steps"]
        lint = next(step for step in steps if step.get("name") == "Run pinned actionlint v1.7.12")
        self.assertIn("actionlint_version=1.7.12", lint["run"])
        self.assertIn("8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8", lint["run"])
        self.assertIn('actionlint" -shellcheck=', lint["run"])
        self.assertIn(".github/workflows/*.yml", lint["run"])


if __name__ == "__main__":
    unittest.main()
