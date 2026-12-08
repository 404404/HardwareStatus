import importlib.util
import json
import pathlib
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch


ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/candidate_qualification_record.py"
SPEC = importlib.util.spec_from_file_location("candidate_qualification_record", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


SOURCE = "a" * 40
WORKFLOW = "b" * 40
CATALOG = "c" * 40
REGISTRY_ID = {
    "index_digest": "sha256:" + "1" * 64,
    "platform": "linux/amd64",
    "platform_manifest_digest": "sha256:" + "2" * 64,
    "config_digest": "sha256:" + "3" * 64,
}


def valid_args(directory):
    return SimpleNamespace(
        version="3.2", source_branch="3.0", publisher_ref="refs/heads/3.0",
        source_sha=SOURCE, publisher_workflow_sha=WORKFLOW, ci_sha=SOURCE,
        ci_event="push", ci_branch="3.0", ci_run_id=101, ci_run_attempt=1,
        publisher_run_id=202, publisher_run_attempt=1, pull_request="61",
        server_digest=REGISTRY_ID["index_digest"], client_digest=REGISTRY_ID["index_digest"],
        catalog_revision=CATALOG, catalog_schema=2, catalog_sha256="d" * 64,
        evidence_dir=pathlib.Path(directory),
    )


def write_evidence(directory, *, high=False, database=True):
    values = {
        "hardwarestatus-client-runtime.json": {
            "trivy": {"version": "0.76.2", "vulnerability_db": {
                "Version": "1", "UpdatedAt": "2026-12-07T00:00:00Z",
                "DownloadedAt": "2026-12-07T00:01:00Z", "NextUpdate": "2026-12-08T00:00:00Z",
            } if database else {"Version": "1"}},
        },
        "server.spdx.json": {"spdxVersion": "SPDX-2.3", "packages": []},
        "client.spdx.json": {"spdxVersion": "SPDX-2.3", "packages": []},
        "server-vulnerabilities.json": {"Results": [{"Vulnerabilities": ([{"Severity": "HIGH"}] if high else [])}]},
        "client-vulnerabilities.json": {"Results": []},
    }
    for name, value in values.items():
        (pathlib.Path(directory) / name).write_text(json.dumps(value), encoding="utf-8")


class CandidateQualificationRecordTests(unittest.TestCase):
    def test_passed_pair_record_binds_source_ci_publisher_and_registry_chain(self):
        with tempfile.TemporaryDirectory() as temporary:
            write_evidence(temporary)
            args = valid_args(temporary)
            with patch.object(MODULE, "resolve_registry_identity", return_value=REGISTRY_ID):
                record = MODULE.create_record(args)
            self.assertEqual(record["qualification_status"], "passed")
            self.assertEqual(record["source"]["sha"], SOURCE)
            self.assertEqual(record["source"]["ci"]["run_attempt"], 1)
            self.assertEqual(record["publisher"]["run_id"], 202)
            self.assertEqual(record["candidate_tag"], "3.2-" + SOURCE)
            self.assertEqual(record["images"]["server"]["config_digest"], REGISTRY_ID["config_digest"])
            self.assertEqual(record["images"]["client"]["platform_manifest_digest"], REGISTRY_ID["platform_manifest_digest"])
            self.assertEqual(record["checks"]["vulnerability_counts"]["server"]["high"], 0)

    def test_source_ci_and_dispatch_attempt_mismatches_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            write_evidence(temporary)
            for updates in (
                {"ci_sha": "e" * 40}, {"ci_event": "pull_request"},
                {"ci_branch": "feature"}, {"publisher_ref": "refs/heads/main"},
                {"publisher_run_attempt": 0}, {"pull_request": "61x"},
            ):
                args = valid_args(temporary)
                for name, value in updates.items():
                    setattr(args, name, value)
                with self.subTest(updates=updates), self.assertRaises(MODULE.QualificationRecordError):
                    MODULE.create_record(args)

    def test_missing_or_stale_security_evidence_and_high_findings_fail_closed(self):
        for case in ("missing", "stale-db", "high"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as temporary:
                write_evidence(temporary, high=case == "high", database=case != "stale-db")
                if case == "missing":
                    (pathlib.Path(temporary) / "client.spdx.json").unlink()
                args = valid_args(temporary)
                with patch.object(MODULE, "resolve_registry_identity", return_value=REGISTRY_ID):
                    with self.assertRaises(MODULE.QualificationRecordError):
                        MODULE.create_record(args)

    def test_tag_identity_and_registry_platform_chain_must_match(self):
        with tempfile.TemporaryDirectory() as temporary:
            write_evidence(temporary)
            args = valid_args(temporary)
            wrong = dict(REGISTRY_ID, index_digest="sha256:" + "9" * 64)
            with patch.object(MODULE, "resolve_registry_identity", return_value=wrong):
                with self.assertRaisesRegex(MODULE.QualificationRecordError, "Registry image identity"):
                    MODULE.create_record(args)


if __name__ == "__main__":
    unittest.main()
