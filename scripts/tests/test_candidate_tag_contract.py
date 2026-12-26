import importlib.util
import pathlib
import subprocess
import sys
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts/tests"))
import test_candidate_publish_state as publish_state_tests


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


STATE = load("candidate_publish_state_for_tag_contract", ROOT / "scripts/candidate_publish_state.py")
PROVENANCE = load("validate_image_provenance_for_tag_contract", ROOT / "scripts/validate_image_provenance.py")
IMAGES = load("validate_candidate_images_for_tag_contract", ROOT / "scripts/validate_candidate_images.py")

REVISION = "0123456789abcdef0123456789abcdef01234567"
SAME_PREFIX_DIFFERENT_SHA = REVISION[:12] + "f" * 28
CANDIDATE_TAG = STATE.candidate_tag(REVISION, "3.0")


class CandidateTagContractTests(unittest.TestCase):
    def test_publisher_generated_full_tag_is_accepted_by_actual_provenance_contract(self):
        self.assertEqual(CANDIDATE_TAG, "3.0-" + REVISION)
        PROVENANCE.validate_candidate_tag(CANDIDATE_TAG, "3.0", REVISION)
        generated = subprocess.check_output(
            [sys.executable, str(ROOT / "scripts/candidate_tag_contract.py"),
             "--version", "3.0", "--revision", REVISION],
            text=True,
        ).strip()
        self.assertEqual(generated, CANDIDATE_TAG)

    def test_same_short_prefix_does_not_authorize_a_different_full_revision(self):
        with self.assertRaises(PROVENANCE.ValidationError):
            PROVENANCE.validate_candidate_tag("3.0-" + SAME_PREFIX_DIFFERENT_SHA, "3.0", REVISION)

    def test_three_zero_rejects_short_partial_uppercase_and_malformed_tags(self):
        invalid = (
            "3.0-" + REVISION[:12],
            "3.0-" + REVISION[:13],
            "3.0-" + REVISION[:39],
            "3.0-" + REVISION + "0",
            "3.0-" + "A" * 40,
            "3.1-" + REVISION,
            "2.8-" + REVISION,
        )
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(PROVENANCE.ValidationError):
                PROVENANCE.validate_candidate_tag(value, "3.0", REVISION)

    def test_historical_two_x_short_and_full_sha_tags_remain_readable(self):
        for version in ("2.5", "2.7", "2.8"):
            PROVENANCE.validate_candidate_tag(version + "-" + REVISION[:12], version, REVISION)
            PROVENANCE.validate_candidate_tag(version + "-" + REVISION, version, REVISION)

    def test_runtime_revision_must_equal_the_full_tag_revision(self):
        with self.assertRaises(PROVENANCE.ValidationError):
            PROVENANCE.validate_candidate_tag(CANDIDATE_TAG, "3.0", SAME_PREFIX_DIFFERENT_SHA)


    def test_3_2_candidate_tag_is_full_sha_and_authorizes_a_paired_release(self):
        tag = STATE.candidate_tag(REVISION, "3.2")
        self.assertEqual(tag, "3.2-" + REVISION)
        PROVENANCE.validate_candidate_tag(tag, "3.2", REVISION)
        self.assertEqual(
            subprocess.check_output(
                [sys.executable, str(ROOT / "scripts/candidate_tag_contract.py"),
                 "--version", "3.2", "--revision", REVISION],
                text=True,
            ).strip(),
            tag,
        )


class CandidateReleaseComponentContractTests(unittest.TestCase):
    def test_3_2_1_requires_full_sha_and_paired_images(self):
        tag = STATE.candidate_tag(REVISION, "3.2.1")
        self.assertEqual(tag, "3.2.1-" + REVISION)
        PROVENANCE.validate_candidate_tag(tag, "3.2.1", REVISION)
        self.assertEqual(IMAGES.validate_component_scope("3.2.1", "server-client"), ("server", "client"))
        self.assertIn("3.2.1", IMAGES.BUSYBOX_GATED_RELEASES)
        with self.assertRaises(IMAGES.QualificationError):
            IMAGES.validate_component_scope("3.2.1", "server")
        with self.assertRaises(PROVENANCE.ValidationError):
            PROVENANCE.validate_candidate_tag("3.2.1-" + REVISION[:12], "3.2.1", REVISION)


    def test_3_2_requires_server_and_client_and_keeps_the_security_floor(self):
        self.assertEqual(IMAGES.validate_component_scope("3.2", "server-client"), ("server", "client"))
        with self.assertRaises(IMAGES.QualificationError):
            IMAGES.validate_component_scope("3.2", "server")
        self.assertIn("3.2", IMAGES.BUSYBOX_GATED_RELEASES)


class CandidateImageReferenceContractTests(unittest.TestCase):
    def test_ci_requires_local_images_with_exact_candidate_tag(self):
        IMAGES.validate_image_reference(
            "hardwarestatus-server:" + CANDIDATE_TAG, "server", "local", CANDIDATE_TAG
        )
        IMAGES.validate_image_reference(
            "hardwarestatus-client:" + CANDIDATE_TAG, "client", "local", CANDIDATE_TAG
        )
        for bad in (
            "hardwarestatus-server:3.0-" + REVISION[:12],
            "ghcr.io/404404/hardwarestatus-server:" + CANDIDATE_TAG,
            "other-server:" + CANDIDATE_TAG,
        ):
            with self.subTest(reference=bad), self.assertRaises(IMAGES.QualificationError):
                IMAGES.validate_image_reference(bad, "server", "local", CANDIDATE_TAG)

    def test_published_images_require_exact_repository_and_sha256_digest(self):
        good = "sha256:" + "a" * 64
        IMAGES.validate_image_reference(
            "ghcr.io/404404/hardwarestatus-server@" + good,
            "server", "registry-digest", CANDIDATE_TAG,
        )
        invalid = (
            "",
            "ghcr.io/404404/hardwarestatus-server:3.0-candidate",
            "ghcr.io/404404/hardwarestatus-server@",
            "ghcr.io/404404/other-server@" + good,
            "ghcr.io/404404/hardwarestatus-server@sha256:" + "A" * 64,
            "ghcr.io/404404/hardwarestatus-server@sha256:" + "a" * 63,
        )
        for reference in invalid:
            with self.subTest(reference=reference), self.assertRaises(IMAGES.QualificationError):
                IMAGES.validate_image_reference(reference, "server", "registry-digest", CANDIDATE_TAG)

    def test_both_workflows_use_the_same_complete_validation_entrypoint(self):
        ci = publish_state_tests.parse_workflow(ROOT / ".github/workflows/ci.yml")
        publisher = publish_state_tests.parse_workflow(
            ROOT / ".github/workflows/publish-hardwarestatus-3.0-candidate.yml"
        )
        image_steps = ci["jobs"]["images"]["steps"]
        local = next(step for step in image_steps if step.get("name") == "Run shared local image qualification without registry writes")
        published_steps = publisher["jobs"]["published-image-validation"]["steps"]
        published = next(step for step in published_steps if step.get("name") == "Run shared qualification against published immutable digests")
        self.assertIn("scripts/validate_candidate_images.py", local["run"])
        self.assertIn("--reference-mode local", local["run"])
        self.assertIn("source/scripts/validate_candidate_images.py", published["run"])
        self.assertIn("--reference-mode registry-digest", published["run"])
        validator_source = (ROOT / "scripts/validate_candidate_images.py").read_text(encoding="utf-8")
        self.assertIn("validate_image_provenance.py", validator_source)
        self.assertIn("client_image_smoke.py", validator_source)
        self.assertIn("install_trivy.sh", validator_source)


if __name__ == "__main__":
    unittest.main()
