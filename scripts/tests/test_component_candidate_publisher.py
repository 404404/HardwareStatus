import importlib.util
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts/tests"))
from candidate_tag_contract import RELEASE_COMPONENTS, build_candidate_tag
from component_release_source import (
    PRE_TOKENS_3_0_BASE,
    ReleaseSourceError,
    changed_paths_since,
    validate_changed_paths,
)
from test_candidate_publish_state import normalize_github_trigger_key, parse_workflow
from validate_candidate_images import QualificationError, validate_component_scope


WORKFLOW_PATH = ROOT / ".github/workflows/publish-hardwarestatus-component-candidate.yml"
LEGACY_WORKFLOW_PATH = ROOT / ".github/workflows/publish-hardwarestatus-3.0-candidate.yml"
SHA = "0123456789abcdef0123456789abcdef01234567"


class ComponentCandidateReleaseContractTests(unittest.TestCase):
    def test_yaml_11_trigger_key_is_normalized_across_parser_implementations(self):
        self.assertEqual(
            normalize_github_trigger_key({True: {"workflow_dispatch": {}}}),
            {"on": {"workflow_dispatch": {}}},
        )
        self.assertEqual(
            normalize_github_trigger_key({"true": {"workflow_dispatch": {}}}),
            {"on": {"workflow_dispatch": {}}},
        )

    def test_release_lines_have_fixed_authorized_components(self):
        self.assertEqual(RELEASE_COMPONENTS["3.0.1"], ("server", "client"))
        self.assertEqual(RELEASE_COMPONENTS["3.1"], ("server",))
        self.assertEqual(validate_component_scope("3.0.1", "server-client"), ("server", "client"))
        self.assertEqual(validate_component_scope("3.1", "server"), ("server",))

    def test_callers_cannot_change_release_component_set(self):
        for version, components in (
            ("3.0.1", "server"),
            ("3.1", "server-client"),
            ("3.2", "server"),
            ("3.1", "client"),
        ):
            with self.subTest(version=version, components=components), self.assertRaises(QualificationError):
                validate_component_scope(version, components)

    def test_new_candidate_tags_require_the_exact_full_source_sha(self):
        self.assertEqual(build_candidate_tag("3.0.1", SHA), "3.0.1-" + SHA)
        self.assertEqual(build_candidate_tag("3.1", SHA), "3.1-" + SHA)
        with self.assertRaises(ValueError):
            build_candidate_tag("3.1", SHA[:12])

    def test_dispatch_is_trusted_branch_only_and_has_no_component_override(self):
        workflow = parse_workflow(WORKFLOW_PATH)
        dispatch = workflow["on"]["workflow_dispatch"]["inputs"]
        self.assertEqual(dispatch["release_line"]["type"], "choice")
        self.assertEqual(set(dispatch["release_line"]["options"]), {"3.0.1", "3.1"})
        self.assertNotIn("components", dispatch)
        for job in workflow["jobs"].values():
            self.assertIn("github.ref == 'refs/heads/3.0'", job.get("if", ""))

    def test_registry_write_permission_is_confined_to_approved_publish_job(self):
        workflow = parse_workflow(WORKFLOW_PATH)
        jobs = workflow["jobs"]
        self.assertEqual(jobs["publish"]["permissions"]["packages"], "write")
        self.assertEqual(jobs["published-image-validation"]["permissions"]["packages"], "read")
        for job_name in ("source", "catalog", "validate"):
            self.assertNotEqual(jobs[job_name].get("permissions", {}).get("packages"), "write")
        self.assertEqual(jobs["publish"]["environment"]["name"], "hardwarestatus-3.0-candidate-publish")
        self.assertIn("needs.validate.result == 'success'", jobs["publish"]["if"])

    def test_output_contract_is_digest_pinned_and_component_aware(self):
        workflow = parse_workflow(WORKFLOW_PATH)
        publish = workflow["jobs"]["publish"]
        validate = workflow["jobs"]["published-image-validation"]
        self.assertEqual(publish["outputs"]["server_digest"], "${{ steps.verify.outputs.SERVER_DIGEST }}")
        self.assertEqual(publish["outputs"]["client_digest"], "${{ steps.verify.outputs.CLIENT_DIGEST }}")
        step_names = {step.get("name"): step for step in publish["steps"]}
        verify = step_names["Verify every authorized immutable Registry manifest"]
        self.assertEqual(verify.get("id"), "verify")
        verify_command = verify.get("run", "")
        self.assertIn("candidate_publish_state.py verify", verify_command)
        validation_text = "\n".join(step.get("run", "") for step in validate["steps"])
        workflow_text = WORKFLOW_PATH.read_text(encoding="utf-8")
        self.assertIn("^sha256:[0-9a-f]{64}$", validation_text)
        self.assertIn("@${{ needs.publish.outputs.server_digest }}", workflow_text)
        self.assertIn("validate_candidate_images.py", validation_text)
        self.assertIn("--reference-mode registry-digest", validation_text)
        self.assertIn("needs: [source, catalog, publish]", workflow_text)

    def test_server_only_published_validation_uses_fixed_3_0_client_compatibility(self):
        validator = (ROOT / "scripts/validate_candidate_images.py").read_text(encoding="utf-8")
        smoke = (ROOT / "scripts/client_image_smoke.py").read_text(encoding="utf-8")
        self.assertIn("BASELINE_3_0_CLIENT_IMAGE", validator)
        self.assertIn("BASELINE_3_0_CLIENT_REVISION", validator)
        self.assertIn("BASELINE_3_0_CLIENT", smoke)
        self.assertIn("client-baseline-3-0", smoke)
        self.assertIn("validate_component_scope(args.version, args.components)", validator)

    def test_historical_3_0_publisher_remains_unchanged(self):
        self.assertTrue(LEGACY_WORKFLOW_PATH.is_file())
        legacy = parse_workflow(LEGACY_WORKFLOW_PATH)
        self.assertEqual(legacy["name"], "Publish HardwareStatus 3.0 Candidate")
        self.assertEqual(legacy["on"]["workflow_dispatch"]["inputs"].keys(), {"source_sha"})
        self.assertIn("VERSION=3.0", LEGACY_WORKFLOW_PATH.read_text(encoding="utf-8"))

    def test_3_0_1_source_is_bound_to_pre_tokens_baseline_and_narrow_allowlist(self):
        validate_changed_paths(
            "3.0.1",
            PRE_TOKENS_3_0_BASE,
            [
                "scripts/tests/test_busybox_security_floor.py",
                "CHANGELOG.md",
                "docs/RELEASE_3_0_1_SECURITY.md",
            ],
        )
        with self.assertRaisesRegex(ReleaseSourceError, "baseline"):
            validate_changed_paths("3.0.1", "a" * 40, ["scripts/tests/test_busybox_security_floor.py"])
        for changed in (
            "server/tokens_collector.go",
            "server/app.go",
            "web/js/app.js",
            "clients/client-linux.py",
            "Dockerfile.server",
            ".github/workflows/ci.yml",
        ):
            with self.subTest(changed=changed), self.assertRaisesRegex(ReleaseSourceError, "allowlist"):
                validate_changed_paths(
                    "3.0.1",
                    PRE_TOKENS_3_0_BASE,
                    ["scripts/tests/test_busybox_security_floor.py", changed],
                )
        with self.assertRaisesRegex(ReleaseSourceError, "regression"):
            validate_changed_paths("3.0.1", PRE_TOKENS_3_0_BASE, ["CHANGELOG.md"])

    def test_3_1_policy_allows_tokens_source_without_weakening_3_0_1(self):
        validate_changed_paths("3.1", "", ["server/tokens_collector.go", "web/js/app.js"])
        with self.assertRaises(ReleaseSourceError):
            validate_changed_paths(
                "3.0.1", PRE_TOKENS_3_0_BASE,
                ["scripts/tests/test_busybox_security_floor.py", "server/tokens_collector.go"],
            )

    def test_release_source_path_inspection_requires_ancestry(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = pathlib.Path(directory)

            def git(*args):
                return subprocess.run(
                    ["git", "-C", str(repo), *args],
                    check=True,
                    capture_output=True,
                    text=True,
                ).stdout.strip()

            git("init", "-q")
            git("config", "user.name", "Contract Test")
            git("config", "user.email", "contract@example.invalid")
            (repo / "base.txt").write_text("base\n", encoding="utf-8")
            git("add", "base.txt")
            git("commit", "-m", "base")
            baseline = git("rev-parse", "HEAD")
            (repo / "allowed.txt").write_text("maintenance\n", encoding="utf-8")
            git("add", "allowed.txt")
            git("commit", "-m", "maintenance")
            source = git("rev-parse", "HEAD")
            self.assertEqual(changed_paths_since(repo, baseline, source), ["allowed.txt"])
            git("checkout", "--orphan", "unrelated")
            (repo / "unrelated.txt").write_text("unrelated\n", encoding="utf-8")
            git("add", "unrelated.txt")
            git("commit", "-m", "unrelated")
            unrelated = git("rev-parse", "HEAD")
            with self.assertRaisesRegex(ReleaseSourceError, "not descended"):
                changed_paths_since(repo, baseline, unrelated)

    def test_release_source_path_inspection_rejects_symlinks_and_deleted_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = pathlib.Path(directory)

            def git(*args):
                return subprocess.run(
                    ["git", "-C", str(repo), *args],
                    check=True,
                    capture_output=True,
                    text=True,
                ).stdout.strip()

            git("init", "-q")
            git("config", "user.name", "Contract Test")
            git("config", "user.email", "contract@example.invalid")
            (repo / "allowed.txt").write_text("base\n", encoding="utf-8")
            git("add", "allowed.txt")
            git("commit", "-m", "base")
            baseline = git("rev-parse", "HEAD")
            (repo / "allowed.txt").unlink()
            (repo / "allowed.txt").symlink_to("/etc/passwd")
            git("add", "--all")
            git("commit", "-m", "replace allowed file with symlink")
            symlink_source = git("rev-parse", "HEAD")
            with self.assertRaisesRegex(ReleaseSourceError, "regular files"):
                changed_paths_since(repo, baseline, symlink_source)
            git("rm", "allowed.txt")
            git("commit", "-m", "delete allowed path")
            deleted_source = git("rev-parse", "HEAD")
            with self.assertRaisesRegex(ReleaseSourceError, "exist as regular files"):
                changed_paths_since(repo, baseline, deleted_source)

    def test_component_workflow_uses_workflow_revision_tools_not_candidate_copies(self):
        workflow = parse_workflow(WORKFLOW_PATH)
        jobs = workflow["jobs"]
        for job_name in ("source", "catalog", "validate", "publish", "published-image-validation"):
            with self.subTest(job=job_name):
                checkout_steps = [
                    step for step in jobs[job_name]["steps"]
                    if step.get("uses", "").startswith("actions/checkout@")
                ]
                trusted_root = [
                    step for step in checkout_steps
                    if step.get("with", {}).get("ref") == "${{ github.sha }}"
                    and "path" not in step.get("with", {})
                ]
                self.assertEqual(len(trusted_root), 1)
        source_text = WORKFLOW_PATH.read_text(encoding="utf-8")
        self.assertIn("python3 scripts/component_release_source.py", source_text)
        self.assertIn("python3 scripts/acquire_unifi_catalog.py", source_text)
        self.assertNotIn("python3 source/scripts/acquire_unifi_catalog.py", source_text)
        self.assertIn('lock_path.is_symlink() or not lock_path.is_file()', source_text)
        self.assertIn("python3 scripts/candidate_publish_state.py plan", source_text)
        self.assertIn("python3 scripts/candidate_publish_state.py verify", source_text)
        self.assertIn("python3 scripts/validate_candidate_images.py", source_text)
        self.assertNotIn("python3 source/scripts/validate_candidate_images.py", source_text)

    def test_validate_installs_fixed_jsonschema_before_candidate_script_tests(self):
        workflow = parse_workflow(WORKFLOW_PATH)
        steps = workflow["jobs"]["validate"]["steps"]
        install = next(step for step in steps if step.get("name") == "Install the pinned JSON Schema test dependency")
        tests = next(step for step in steps if step.get("name") == "Run Python Client and repository contracts")
        self.assertIn('"jsonschema==4.25.1"', install["run"])
        self.assertLess(steps.index(install), steps.index(tests))
        self.assertIn("python3 -m unittest discover -s scripts/tests", tests["run"])


if __name__ == "__main__":
    unittest.main()
