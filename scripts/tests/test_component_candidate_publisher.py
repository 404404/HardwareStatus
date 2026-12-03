import importlib.util
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts/tests"))
from candidate_tag_contract import RELEASE_COMPONENTS, build_candidate_tag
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


if __name__ == "__main__":
    unittest.main()
