import importlib.util
import pathlib
import sys
import unittest
from unittest.mock import patch


ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/validate_candidate_source.py"
SPEC = importlib.util.spec_from_file_location("candidate_source_validation", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


SHA = "a" * 40
PR = {
    "number": 40,
    "state": "open",
    "draft": False,
    "merged_at": None,
    "head": {
        "sha": SHA,
        "ref": "codex/runtime-compatibility-hotfix",
        "repo": {"full_name": MODULE.TRUSTED_REPOSITORY},
    },
    "base": {"ref": "3.0", "repo": {"full_name": MODULE.TRUSTED_REPOSITORY}},
}


class CandidateSourceValidationTests(unittest.TestCase):
    def test_catalog_and_python314_client_runtime_gates_are_required_for_source_trust(self):
        self.assertIn("client-runtime", MODULE.REQUIRED_CI_JOBS)
        self.assertIn("catalog", MODULE.REQUIRED_CI_JOBS)
        jobs_without_runtime = [
            {"name": name, "conclusion": "success"}
            for name in MODULE.REQUIRED_CI_JOBS
            if name != "client-runtime"
        ]
        with self.assertRaises(MODULE.SourceValidationError):
            MODULE.validate_ci_jobs(jobs_without_runtime)
        workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        self.assertIn('branches: ["3.0"]', workflow)
        self.assertIn("client-runtime:", workflow)
        self.assertIn('python-version: "3.14.10"', workflow)
        self.assertIn('go-version: "1.27.4"', workflow)
        self.assertIn("govulncheck@v1.10.0", workflow)
        self.assertIn('name: Run all Client tests on Python 3.14', workflow)
        self.assertIn('"catalog"', (ROOT / "scripts/validate_candidate_source.py").read_text(encoding="utf-8"))
        images_job = workflow.split("  images:", 1)[1].split("  security:", 1)[0]
        self.assertIn("client-runtime", images_job)

    def test_full_ci_requires_catalog_and_runtime_gates(self):
        self.assertEqual(
            MODULE.REQUIRED_CI_JOBS,
            frozenset({"catalog", "contracts", "go", "python", "client-runtime", "frontend", "compose", "images", "security"}),
        )
        jobs = [{"name": name, "conclusion": "success"} for name in MODULE.REQUIRED_CI_JOBS]
        MODULE.validate_ci_jobs(jobs)
        for missing_name in ("catalog", "client-runtime", "images"):
            with self.subTest(missing=missing_name), self.assertRaises(MODULE.SourceValidationError):
                MODULE.validate_ci_jobs([job for job in jobs if job["name"] != missing_name])

    def test_exact_same_repository_ready_pr_head_is_trusted(self):
        selected = MODULE.select_trusted_pull_request([PR], SHA)
        self.assertEqual(selected["number"], 40)

    def test_production_policy_accepts_only_exact_merged_commit_to_3_0(self):
        merged = {
            **PR,
            "state": "closed",
            "merged_at": "2026-12-07T00:00:00Z",
            "merge_commit_sha": SHA,
            "head": {"sha": "e" * 40, "repo": {"full_name": MODULE.TRUSTED_REPOSITORY}},
        }
        self.assertEqual(
            MODULE.select_trusted_pull_request([merged], SHA, MODULE.PRODUCTION_POLICY)["number"],
            40,
        )
        variants = (
            {**merged, "state": "open"},
            {**merged, "state": "open", "draft": True},
            {**merged, "merged_at": None},
            {**merged, "state": "closed", "merged_at": None},
            {**merged, "merge_commit_sha": "b" * 40},
            {**merged, "base": {"ref": "main"}},
            {**merged, "base": {"ref": "3.0", "repo": {"full_name": "fork/HardwareStatus"}}},
            {**merged, "head": {"sha": SHA, "repo": {"full_name": "fork/HardwareStatus"}}},
        )
        for pull in variants:
            with self.subTest(pull=pull), self.assertRaises(MODULE.SourceValidationError):
                MODULE.select_trusted_pull_request([pull], SHA, MODULE.PRODUCTION_POLICY)

    def test_ambiguous_merged_pull_requests_fail_production_policy(self):
        merged = {
            **PR,
            "state": "closed",
            "merged_at": "2026-12-07T00:00:00Z",
            "merge_commit_sha": SHA,
        }
        with self.assertRaises(MODULE.SourceValidationError):
            MODULE.select_trusted_pull_request(
                [merged, {**merged, "number": 41}], SHA, MODULE.PRODUCTION_POLICY
            )

    def test_previous_default_branch_is_rejected_after_mainline_migration(self):
        old_base = {**PR, "base": {"ref": "2.0"}}
        with self.assertRaises(MODULE.SourceValidationError):
            MODULE.select_trusted_pull_request([old_base], SHA)

    def test_merged_trusted_pr_head_is_trusted(self):
        merged = {**PR, "state": "closed", "draft": False, "merged_at": "2026-11-24T00:00:00Z"}
        self.assertEqual(MODULE.select_trusted_pull_request([merged], SHA)["number"], 40)

    def test_fork_wrong_base_draft_and_non_head_sources_fail_closed(self):
        variants = (
            {**PR, "head": {"sha": SHA, "repo": {"full_name": "fork/HardwareStatus"}}},
            {**PR, "base": {"ref": "main"}},
            {**PR, "draft": True},
            {**PR, "head": {"sha": "b" * 40, "repo": {"full_name": MODULE.TRUSTED_REPOSITORY}}},
        )
        for pull in variants:
            with self.subTest(pull=pull), self.assertRaises(MODULE.SourceValidationError):
                MODULE.select_trusted_pull_request([pull], SHA)

    def test_ambiguous_trusted_prs_fail_closed(self):
        with self.assertRaises(MODULE.SourceValidationError):
            MODULE.select_trusted_pull_request([PR, {**PR, "number": 41}], SHA)

    def test_sha_must_be_full_lowercase(self):
        for invalid in ("a" * 39, "A" * 40, "a" * 40 + "0", "not-a-sha"):
            with self.subTest(invalid=invalid), self.assertRaises(MODULE.SourceValidationError):
                MODULE.validate_sha(invalid)

    def test_exact_full_ci_jobs_are_required(self):
        jobs = [{"name": name, "conclusion": "success"} for name in MODULE.REQUIRED_CI_JOBS]
        MODULE.validate_ci_jobs(jobs)
        with self.assertRaises(MODULE.SourceValidationError):
            MODULE.validate_ci_jobs(jobs[:-1])
        without_client_runtime = [
            job for job in jobs if job["name"] != "client-runtime"
        ]
        with self.assertRaises(MODULE.SourceValidationError):
            MODULE.validate_ci_jobs(without_client_runtime)
        without_catalog = [job for job in jobs if job["name"] != "catalog"]
        with self.assertRaises(MODULE.SourceValidationError):
            MODULE.validate_ci_jobs(without_catalog)
        failed = [dict(job) for job in jobs]
        failed[0]["conclusion"] = "failure"
        with self.assertRaises(MODULE.SourceValidationError):
            MODULE.validate_ci_jobs(failed)
        duplicate = jobs + [dict(jobs[0])]
        with self.assertRaises(MODULE.SourceValidationError):
            MODULE.validate_ci_jobs(duplicate)
        unexpected = jobs + [{"name": "unreviewed-extra", "conclusion": "success"}]
        with self.assertRaises(MODULE.SourceValidationError):
            MODULE.validate_ci_jobs(unexpected)

    def test_latest_run_must_be_successful_for_same_pr_and_sha(self):
        good = {
            "id": 101,
            "run_number": 10,
            "run_attempt": 1,
            "head_sha": SHA,
            "event": "pull_request",
            "pull_requests": [{"number": 40}],
            "status": "completed",
            "conclusion": "success",
        }
        self.assertEqual(MODULE.select_latest_ci_run([good], 40, SHA)["id"], 101)
        newer_pending = {**good, "id": 102, "run_number": 11, "status": "in_progress", "conclusion": None}
        with self.assertRaises(MODULE.SourceValidationError):
            MODULE.select_latest_ci_run([good, newer_pending], 40, SHA)

    def test_production_ci_requires_exact_successful_push_to_3_0(self):
        good = {
            "id": 201, "run_number": 20, "run_attempt": 1, "head_sha": SHA,
            "event": "push", "head_branch": "3.0", "status": "completed",
            "conclusion": "success",
        }
        self.assertEqual(MODULE.select_latest_production_ci_run([good], SHA)["id"], 201)
        for invalid in (
            {**good, "event": "pull_request"},
            {**good, "head_branch": "codex/feature"},
            {**good, "head_sha": "b" * 40},
            {**good, "status": "in_progress", "conclusion": None},
            {**good, "conclusion": "failure"},
            {**good, "run_attempt": 0},
        ):
            with self.subTest(run=invalid), self.assertRaises(MODULE.SourceValidationError):
                MODULE.select_latest_production_ci_run([invalid], SHA)

    def test_latest_failed_or_cancelled_production_attempt_fails_closed(self):
        passed = {
            "id": 202, "run_number": 20, "run_attempt": 1, "head_sha": SHA,
            "event": "push", "head_branch": "3.0", "status": "completed",
            "conclusion": "success",
        }
        rerun_cancelled = {**passed, "id": 202, "run_attempt": 2, "conclusion": "cancelled"}
        with self.assertRaises(MODULE.SourceValidationError):
            MODULE.select_latest_production_ci_run([passed, rerun_cancelled], SHA)

    def test_production_verifier_requires_merged_commit_ancestry_exact_push_ci_and_all_jobs(self):
        merged = {
            **PR,
            "state": "closed", "merged_at": "2026-12-07T00:00:00Z",
            "merge_commit_sha": SHA,
        }
        run = {
            "id": 404, "run_number": 40, "run_attempt": 2, "head_sha": SHA,
            "event": "push", "head_branch": "3.0", "status": "completed", "conclusion": "success",
        }
        jobs = {"jobs": [{"name": name, "conclusion": "success"} for name in MODULE.REQUIRED_CI_JOBS]}
        with patch.object(MODULE, "_get_json", side_effect=[
            [merged], {"workflow_runs": [run]}, {"status": "ahead", "behind_by": 0}, jobs,
        ]) as request:
            number, selected = MODULE.verify_source(SHA, "synthetic-read-token", MODULE.PRODUCTION_POLICY)
        self.assertEqual(number, 40)
        self.assertEqual(selected["run_attempt"], 2)
        self.assertIn("/compare/" + SHA + "...3.0", request.call_args_list[2].args[0])
        self.assertIn("/attempts/2/jobs", request.call_args_list[3].args[0])
        for comparison in ({"status": "diverged", "behind_by": 1}, {"status": "behind", "behind_by": 0}):
            with patch.object(MODULE, "_get_json", side_effect=[
                [merged], {"workflow_runs": [run]}, comparison,
            ]), self.assertRaises(MODULE.SourceValidationError):
                MODULE.verify_source(SHA, "synthetic-read-token", MODULE.PRODUCTION_POLICY)

    def test_github_api_failure_never_downgrades_to_allow(self):
        with patch.object(MODULE, "_get_json", side_effect=MODULE.SourceValidationError("network unavailable")):
            with self.assertRaisesRegex(MODULE.SourceValidationError, "network unavailable"):
                MODULE.verify_source(SHA, "synthetic-read-token", MODULE.PRODUCTION_POLICY)

    def test_merged_pr_ci_with_empty_metadata_is_bound_to_verified_pr_head(self):
        merged_pr_run = {
            "id": 105,
            "run_number": 14,
            "run_attempt": 1,
            "head_sha": SHA,
            "event": "pull_request",
            "pull_requests": [],
            "status": "completed",
            "conclusion": "success",
        }
        self.assertEqual(
            MODULE.select_latest_ci_run([merged_pr_run], 40, SHA)["id"], 105
        )

    def test_missing_or_mismatched_pr_run_metadata_remains_fail_closed(self):
        base_run = {
            "id": 106,
            "run_number": 15,
            "run_attempt": 1,
            "head_sha": SHA,
            "event": "pull_request",
            "status": "completed",
            "conclusion": "success",
        }
        with self.assertRaises(MODULE.SourceValidationError):
            MODULE.select_latest_ci_run([base_run], 40, SHA)
        wrong_pr = {**base_run, "pull_requests": [{"number": 41}]}
        with self.assertRaises(MODULE.SourceValidationError):
            MODULE.select_latest_ci_run([wrong_pr], 40, SHA)

    def test_workflow_dispatch_cannot_substitute_for_pull_request_ci(self):
        run = {
            "id": 103,
            "run_number": 12,
            "run_attempt": 1,
            "head_sha": SHA,
            "event": "workflow_dispatch",
            "head_branch": PR["head"]["ref"],
            "status": "completed",
            "conclusion": "success",
        }
        with self.assertRaises(MODULE.SourceValidationError):
            MODULE.select_latest_ci_run([run], 40, SHA)
    def test_newer_manual_run_does_not_override_successful_pr_ci(self):
        pr_run = {
            "id": 101, "run_number": 10, "run_attempt": 1, "head_sha": SHA,
            "event": "pull_request", "pull_requests": [{"number": 40}],
            "status": "completed", "conclusion": "success",
        }
        manual_run = {
            "id": 104, "run_number": 13, "run_attempt": 1, "head_sha": SHA,
            "event": "workflow_dispatch", "head_branch": PR["head"]["ref"],
            "status": "completed", "conclusion": "success",
        }
        self.assertEqual(
            MODULE.select_latest_ci_run([pr_run, manual_run], 40, SHA)["id"], 101
        )

    def test_runs_for_wrong_pr_number_sha_or_event_do_not_qualify(self):
        run = {
            "head_sha": SHA,
            "event": "pull_request",
            "pull_requests": [{"number": 41}],
            "status": "completed",
            "conclusion": "success",
        }
        with self.assertRaises(MODULE.SourceValidationError):
            MODULE.select_latest_ci_run([run], 40, SHA)
        run["pull_requests"] = [{"number": 40}]
        run["head_sha"] = "b" * 40
        with self.assertRaises(MODULE.SourceValidationError):
            MODULE.select_latest_ci_run([run], 40, SHA)
        run["head_sha"] = SHA
        run["event"] = "push"
        with self.assertRaises(MODULE.SourceValidationError):
            MODULE.select_latest_ci_run([run], 40, SHA)


if __name__ == "__main__":
    unittest.main()
