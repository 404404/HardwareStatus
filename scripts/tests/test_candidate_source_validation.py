import importlib.util
import pathlib
import sys
import unittest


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
    "base": {"ref": "3.0"},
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
