#!/usr/bin/env python3
"""Fail-closed trust and pull-request CI gate for a candidate source SHA."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


TRUSTED_REPOSITORY = "404404/HardwareStatus"
BASE_BRANCH = "3.0"
PRODUCTION_POLICY = "production-mainline"
PREVIEW_POLICY = "preview-pr"
REQUIRED_CI_JOBS = frozenset(
    {
        "catalog",
        "contracts",
        "go",
        "python",
        "client-runtime",
        "frontend",
        "compose",
        "images",
        "security",
    }
)
SHA_PATTERN = re.compile(r"^[0-9a-f]{40}$")


class SourceValidationError(ValueError):
    pass


def validate_sha(source_sha: str) -> None:
    if not isinstance(source_sha, str) or not SHA_PATTERN.fullmatch(source_sha):
        raise SourceValidationError("source SHA must be a full lowercase 40-character Git SHA")


def select_trusted_pull_request(
    pulls: list[dict], source_sha: str, policy: str = PREVIEW_POLICY
) -> dict:
    if policy == PRODUCTION_POLICY:
        matches = []
        for pull in pulls:
            head = pull.get("head") or {}
            base = pull.get("base") or {}
            head_repo = head.get("repo") or {}
            base_repo = base.get("repo") or {}
            if (
                pull.get("state") == "closed"
                and bool(pull.get("merged_at"))
                and pull.get("merge_commit_sha") == source_sha
                and head_repo.get("full_name") == TRUSTED_REPOSITORY
                and base.get("ref") == BASE_BRANCH
                and base_repo.get("full_name") == TRUSTED_REPOSITORY
            ):
                matches.append(pull)
        if len(matches) != 1:
            raise SourceValidationError(
                "production source must be the exact merge commit of one merged same-repository PR to 3.0"
            )
        return matches[0]
    if policy != PREVIEW_POLICY:
        raise SourceValidationError("unknown candidate source policy")
    matches = []
    for pull in pulls:
        head = pull.get("head") or {}
        base = pull.get("base") or {}
        head_repo = head.get("repo") or {}
        merged = bool(pull.get("merged_at")) or bool(pull.get("merged"))
        state = pull.get("state")
        if (
            head.get("sha") == source_sha
            and head_repo.get("full_name") == TRUSTED_REPOSITORY
            and base.get("ref") == BASE_BRANCH
            and ((state == "open" and not pull.get("draft")) or (state == "closed" and merged))
        ):
            matches.append(pull)
    if len(matches) != 1:
        raise SourceValidationError(
            "source must be the current, non-draft head of one same-repository PR to 3.0, or its merged head"
        )
    return matches[0]


def select_latest_ci_run(runs: list[dict], pull_number: int, source_sha: str) -> dict:
    matches = []
    for run in runs:
        run_pull_requests = run.get("pull_requests")
        pull_numbers = {
            item.get("number")
            for item in run_pull_requests
            if isinstance(item, dict)
        } if isinstance(run_pull_requests, list) else set()
        # GitHub may return an explicit empty pull_requests array for a run
        # after its PR is merged. The caller has already resolved the unique,
        # trusted PR from commits/{sha}/pulls; keep matching on exact SHA and
        # pull_request event, while still rejecting non-empty metadata for a
        # different PR and missing/malformed metadata.
        pr_association_matches = pull_number in pull_numbers or (
            isinstance(run_pull_requests, list) and not run_pull_requests
        )
        if (
            run.get("head_sha") == source_sha
            and run.get("event") == "pull_request"
            and pr_association_matches
        ):
            matches.append(run)
    if not matches:
        raise SourceValidationError("no pull_request CI run exists for the exact source SHA and PR")
    latest = max(matches, key=lambda item: (item.get("run_number", 0), item.get("run_attempt", 0)))
    if latest.get("status") != "completed" or latest.get("conclusion") != "success":
        raise SourceValidationError("latest full CI run for the exact source SHA is not successful")
    return latest


def select_latest_production_ci_run(runs: list[dict], source_sha: str) -> dict:
    matches = [
        run for run in runs
        if isinstance(run, dict)
        and run.get("head_sha") == source_sha
        and run.get("event") == "push"
        and run.get("head_branch") == BASE_BRANCH
        and isinstance(run.get("run_attempt"), int)
        and run.get("run_attempt", 0) > 0
    ]
    if not matches:
        raise SourceValidationError(
            "no push CI run exists for the exact source SHA on trusted branch 3.0"
        )
    latest = max(matches, key=lambda item: (item.get("run_number", 0), item.get("run_attempt", 0)))
    if latest.get("status") != "completed" or latest.get("conclusion") != "success":
        raise SourceValidationError("latest trusted-branch CI run for the exact source SHA is not successful")
    return latest


def validate_ci_jobs(jobs: list[dict]) -> None:
    if not isinstance(jobs, list):
        raise SourceValidationError("full CI job inventory is invalid")
    names = [job.get("name") for job in jobs if isinstance(job, dict)]
    if len(names) != len(jobs) or set(names) != REQUIRED_CI_JOBS or len(names) != len(set(names)):
        raise SourceValidationError("full CI job inventory does not exactly match the required nine jobs")
    if any(job.get("conclusion") != "success" for job in jobs):
        raise SourceValidationError("full CI is incomplete or unsuccessful")


def _get_json(path: str, token: str, query: dict[str, str] | None = None):
    url = "https://api.github.com" + path
    if query:
        url += "?" + urlencode(query)
    request = Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + token,
            "User-Agent": "HardwareStatus-candidate-source-verifier",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with urlopen(request, timeout=20) as response:
            return json.load(response)
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
        # Never include request headers, response bodies, or the token in diagnostics.
        raise SourceValidationError("GitHub source/CI verification API is unavailable") from exc


def verify_source(
    source_sha: str, token: str, policy: str = PREVIEW_POLICY
) -> tuple[int, dict]:
    validate_sha(source_sha)
    if not token:
        raise SourceValidationError("GitHub read token is unavailable")

    pulls = _get_json(
        f"/repos/{TRUSTED_REPOSITORY}/commits/{source_sha}/pulls",
        token,
        {"per_page": "100"},
    )
    if not isinstance(pulls, list):
        raise SourceValidationError("GitHub returned an invalid pull request response")
    pull = select_trusted_pull_request(pulls, source_sha, policy)
    pull_number = pull.get("number")
    if not isinstance(pull_number, int):
        raise SourceValidationError("trusted pull request has no valid number")

    workflow_runs = _get_json(
        f"/repos/{TRUSTED_REPOSITORY}/actions/workflows/ci.yml/runs",
        token,
        {"head_sha": source_sha, "per_page": "100"},
    )
    runs = workflow_runs.get("workflow_runs") if isinstance(workflow_runs, dict) else None
    if not isinstance(runs, list):
        raise SourceValidationError("GitHub returned an invalid CI runs response")
    if policy == PRODUCTION_POLICY:
        comparison = _get_json(
            f"/repos/{TRUSTED_REPOSITORY}/compare/{source_sha}...{BASE_BRANCH}", token
        )
        if (
            not isinstance(comparison, dict)
            or comparison.get("behind_by") != 0
            or comparison.get("status") not in {"ahead", "identical"}
        ):
            raise SourceValidationError("production source is not reachable from trusted branch 3.0")
        run = select_latest_production_ci_run(runs, source_sha)
    elif policy == PREVIEW_POLICY:
        run = select_latest_ci_run(runs, pull_number, source_sha)
    else:
        raise SourceValidationError("unknown candidate source policy")
    run_id = run.get("id")
    if not isinstance(run_id, int):
        raise SourceValidationError("successful CI run has no valid ID")

    jobs_response = _get_json(
        f"/repos/{TRUSTED_REPOSITORY}/actions/runs/{run_id}/attempts/{run['run_attempt']}/jobs",
        token,
        {"per_page": "100"},
    )
    jobs = jobs_response.get("jobs") if isinstance(jobs_response, dict) else None
    if not isinstance(jobs, list):
        raise SourceValidationError("GitHub returned an invalid CI jobs response")
    validate_ci_jobs(jobs)
    return pull_number, run


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-sha", required=True)
    parser.add_argument(
        "--policy", choices=(PREVIEW_POLICY, PRODUCTION_POLICY), default=PREVIEW_POLICY,
        help="preview-pr preserves reviewed preview behavior; production-mainline requires a merged 3.0 commit and its exact successful push CI",
    )
    args = parser.parse_args()
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    if repository.lower() != TRUSTED_REPOSITORY.lower():
        print("SOURCE_VALIDATION=FAIL: unexpected repository", file=sys.stderr)
        return 1
    try:
        pull_number, run = verify_source(
            args.source_sha, os.environ.get("GITHUB_TOKEN", ""), args.policy
        )
    except SourceValidationError as exc:
        print("SOURCE_VALIDATION=FAIL: " + str(exc), file=sys.stderr)
        return 1
    print(f"SOURCE_SHA={args.source_sha}")
    print(f"TRUSTED_PULL_REQUEST={pull_number}")
    print(f"FULL_CI_RUN_ID={run['id']}")
    print(f"FULL_CI_RUN_ATTEMPT={run['run_attempt']}")
    print(f"FULL_CI_EVENT={run['event']}")
    print(f"FULL_CI_BRANCH={run.get('head_branch', '')}")
    print(f"SOURCE_POLICY={args.policy}")
    print("SOURCE_VALIDATION=PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
