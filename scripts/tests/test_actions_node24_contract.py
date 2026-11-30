import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github/workflows"

PINNED_ACTIONS = {
    "actions/checkout": "08c6903cd8c0fde910a37f88322edcfb5dd907a8",
    "actions/setup-python": "e797f83bcb11b83ae66e0230d6156d7c80228e7c",
    "actions/setup-go": "7a3fe6cf4cb3a834922a1244abfce67bcef6a0c5",
    "actions/setup-node": "2028fbc5c25fe9cf00d9f06a71cc4710d4507903",
    "actions/upload-artifact": "b7c566a772e6b6bfb58ed0dc250532a479d7789f",
    "actions/download-artifact": "37930b1c2abaa49bbe596cd826c3c89aef350131",
    "docker/setup-buildx-action": "4d04d5d9486b7bd6fa91e7baf45bbb4f8b9deedd",
    "docker/login-action": "b45d80f862d83dbcd57f89517bcf500b2ab88fb2",
    "docker/build-push-action": "d08e5c354a6adb9ed34480a06d141179aa583294",
}


class ActionsNode24ContractTests(unittest.TestCase):
    def test_active_ci_and_30_publisher_use_verified_immutable_action_refs(self):
        for filename in (
            "ci.yml",
            "publish-2.7-candidate-images.yml",
            "publish-hardwarestatus-3.0-candidate.yml",
        ):
            workflow = (WORKFLOWS / filename).read_text(encoding="utf-8")
            uses = re.findall(r"^\s*-\s*uses:\s*([^\s#]+)", workflow, re.MULTILINE)
            self.assertTrue(uses, filename)
            for ref in uses:
                action, separator, revision = ref.partition("@")
                self.assertTrue(separator, (filename, ref))
                self.assertIn(action, PINNED_ACTIONS, (filename, action))
                self.assertEqual(revision, PINNED_ACTIONS[action], (filename, action))

    def test_actions_node24_runtime_does_not_change_frontend_node_version(self):
        ci = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
        publisher = (WORKFLOWS / "publish-hardwarestatus-3.0-candidate.yml").read_text(encoding="utf-8")
        workflow_27 = (WORKFLOWS / "publish-2.7-candidate-images.yml").read_text(encoding="utf-8")
        for workflow in (ci, workflow_27, publisher):
            self.assertIn('node-version: "22"', workflow)
            self.assertIn("package-manager-cache: false", workflow)
        self.assertIn("published-image-validation:", publisher)

    def test_pull_request_ci_cannot_publish_candidate_images(self):
        ci = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
        self.assertNotIn("publish_2_6_candidate:", ci)
        self.assertNotIn("packages: write", ci)

    def test_pull_request_ci_cannot_publish_candidate_images(self):
        ci = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
        self.assertNotIn("publish_2_6_candidate:", ci)
        self.assertNotIn("packages: write", ci)

    def test_candidate_artifact_name_and_path_contract_are_preserved(self):
        workflow = (WORKFLOWS / "publish-hardwarestatus-3.0-candidate.yml").read_text(encoding="utf-8")
        artifact_name = "hardwarestatus-3.0-catalog-${{ needs.source.outputs.source_sha }}"
        self.assertEqual(workflow.count(f"name: {artifact_name}"), 3)
        self.assertEqual(workflow.count("path: source/clients/unifi_catalog"), 3)
        self.assertEqual(workflow.count("if-no-files-found: error"), 1)
        self.assertNotIn("artifact-ids:", workflow)
        self.assertNotIn("include-hidden-files:", workflow)
        self.assertNotIn("overwrite:", workflow)
        self.assertNotIn("retention-days:", workflow)
        workflow_27 = (WORKFLOWS / "publish-2.7-candidate-images.yml").read_text(encoding="utf-8")
        # One upload feeds the validation and two independent image-build jobs.
        self.assertEqual(workflow_27.count("name: hermesstatus-2-7-catalog"), 4)
        self.assertEqual(workflow_27.count("path: clients/unifi_catalog"), 4)


if __name__ == "__main__":
    unittest.main()
