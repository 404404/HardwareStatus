import json
import pathlib
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts/tests"))

import test_candidate_qualification_record as record_tests
import test_verify_candidate_qualification as verify_tests
import test_candidate_publisher_output_contract as workflow_tests
import client_compatibility_contract as contract
import candidate_tag_contract as tags
import validate_candidate_images as images


class Maintenance322Tests(unittest.TestCase):
    def test_paired_record_requires_exact_previous_client_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            record_tests.write_evidence(directory)
            args = record_tests.valid_args(directory)
            args.version = "3.2.2"
            module = record_tests.MODULE
            with self.assertRaises(module.QualificationRecordError):
                module.create_record(args)
            root = pathlib.Path(directory)
            key, runtime_key, evidence_file, runtime_file = contract.compatibility_evidence_names(
                contract.CLIENT_3_2_1)
            evidence = {"status": "passed", "server_image":
                        "ghcr.io/404404/hardwarestatus-server@" + args.server_digest,
                        "server_revision": args.source_sha, "client": contract.CLIENT_3_2_1}
            (root / evidence_file).write_text(json.dumps(evidence))
            (root / runtime_file).write_text("{}")
            with patch.object(module, "resolve_registry_identity", side_effect=[
                record_tests.REGISTRY_ID, dict(record_tests.REGISTRY_ID, index_digest=args.client_digest)]):
                result = module.create_record(args)
            self.assertEqual(result["checks"][key], "passed")
            self.assertIn(runtime_key, result["evidence"])
            verify_tests.MODULE.validate_record(result)
            del result["checks"][key]
            with self.assertRaises(verify_tests.MODULE.VerificationError):
                verify_tests.MODULE.validate_record(result)
            evidence["client"] = dict(contract.CLIENT_3_2_1, revision="f" * 40)
            (root / evidence_file).write_text(json.dumps(evidence))
            with self.assertRaisesRegex(module.QualificationRecordError, "compatibility evidence"):
                module.create_record(args)

    def test_tag_and_fixed_previous_client_smoke(self):
        sha = "a" * 40
        tags.validate_candidate_tag(tags.build_candidate_tag("3.2.2", sha), "3.2.2", sha)
        self.assertEqual(tags.RELEASE_COMPONENTS["3.2.2"], ("server", "client"))
        args = SimpleNamespace(version="3.2.2", components="server-client",
            reference_mode="registry-digest", server_image="server", revision=sha,
            catalog_revision="c" * 40, catalog_sha256="d" * 64)
        command = images.build_3_2_client_compatibility_smoke(ROOT / "scripts", args, ROOT)
        self.assertIn("--client-baseline-3-2-1", command)
        self.assertIn(contract.CLIENT_3_2_1["image"], command)
        args.reference_mode = "local"
        with self.assertRaises(images.QualificationError):
            images.build_3_2_client_compatibility_smoke(ROOT / "scripts", args, ROOT)

    def test_workflow_pins_pair_and_compatibility_evidence(self):
        path = ROOT / ".github/workflows/publish-hardwarestatus-3.2.2-candidate.yml"
        workflow = workflow_tests.parse_workflow(path)
        workflow_tests.assert_publisher_output_contract(workflow, version="3.2.2")
        steps = workflow["jobs"]["published-image-validation"]["steps"]
        pull = next(s for s in steps if s.get("name") == "Pull exact published digests and pinned RC3 compatibility image")
        self.assertIn(contract.CLIENT_3_2_1["image"], pull["run"])
        upload = next(s for s in steps if "qualification-${{" in s.get("with", {}).get("name", ""))
        self.assertIn("client-3.2.1-compatibility.json", upload["with"]["path"])
        self.assertIn("hardwarestatus-client-runtime-3.2.1.json", upload["with"]["path"])


if __name__ == "__main__":
    unittest.main()
