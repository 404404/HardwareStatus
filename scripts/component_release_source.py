#!/usr/bin/env python3
"""Enforce trusted source scope for component-aware release lines.

This tool is run from the trusted Publisher checkout, never from candidate
source. HardwareStatus 3.0.1 is intentionally limited to a pre-Tokens 3.0
baseline and documentation/regression-test-only changes; candidate source
cannot expand this allowlist.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path


PRE_TOKENS_3_0_BASE = "49a7d0246cd8f37fa22a937ae938ce37a815a4f6"
FULL_SHA = re.compile(r"^[0-9a-f]{40}$")
RELEASE_POLICIES = {
    "3.0.1": {
        "base": PRE_TOKENS_3_0_BASE,
        "allowed_paths": frozenset(
            {
                "CHANGELOG.md",
                "docs/RELEASE_3_0_1_SECURITY.md",
                "docs/zh-CN/RELEASE_3_0_1_SECURITY.md",
                "scripts/tests/test_busybox_security_floor.py",
            }
        ),
        "required_paths": frozenset({"scripts/tests/test_busybox_security_floor.py"}),
    },
    "3.1": {"base": None, "allowed_paths": None, "required_paths": frozenset()},
}


class ReleaseSourceError(ValueError):
    """Candidate source does not satisfy the trusted release-line policy."""


def validate_changed_paths(release_line: str, baseline: str, changed_paths: list[str]) -> None:
    policy = RELEASE_POLICIES.get(release_line)
    if policy is None:
        raise ReleaseSourceError("release line has no trusted source policy")
    if release_line == "3.0.1":
        if baseline != policy["base"]:
            raise ReleaseSourceError("3.0.1 must use the pinned pre-Tokens HardwareStatus 3.0 baseline")
        paths = set(changed_paths)
        if not paths or not policy["required_paths"].issubset(paths):
            raise ReleaseSourceError("3.0.1 source must include its BusyBox security-floor regression")
        unexpected = paths - policy["allowed_paths"]
        if unexpected:
            raise ReleaseSourceError("3.0.1 source changes files outside the security-maintenance allowlist")


def _git(repo: Path, *args: str) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), *args],
            check=True,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ReleaseSourceError("unable to verify candidate source ancestry and file scope") from exc
    return result.stdout


def changed_paths_since(repo: Path, baseline: str, source_sha: str) -> list[str]:
    if not FULL_SHA.fullmatch(baseline) or not FULL_SHA.fullmatch(source_sha):
        raise ReleaseSourceError("release baseline and source must be full lowercase Git SHAs")
    _git(repo, "cat-file", "-e", baseline + "^{commit}")
    _git(repo, "cat-file", "-e", source_sha + "^{commit}")
    try:
        subprocess.run(
            ["git", "-C", str(repo), "merge-base", "--is-ancestor", baseline, source_sha],
            check=True,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ReleaseSourceError("candidate source is not descended from its required baseline") from exc
    output = _git(repo, "diff", "--name-only", "--no-renames", baseline, source_sha)
    paths = [line for line in output.splitlines() if line]
    if paths:
        tree = _git(repo, "ls-tree", "-r", "--full-tree", source_sha, "--", *paths)
        entries = {}
        for line in tree.splitlines():
            metadata, separator, path = line.partition("\t")
            fields = metadata.split()
            if not separator or len(fields) != 3:
                raise ReleaseSourceError("candidate source tree entry is malformed")
            mode, object_type, _object_sha = fields
            if object_type != "blob" or mode not in {"100644", "100755"}:
                raise ReleaseSourceError("candidate changed paths must remain regular files")
            entries[path] = mode
        if set(entries) != set(paths):
            raise ReleaseSourceError("candidate changed paths must exist as regular files in the source tree")
    return paths


def validate_release_source(repo: Path, release_line: str, source_sha: str) -> list[str]:
    if not isinstance(source_sha, str) or not FULL_SHA.fullmatch(source_sha):
        raise ReleaseSourceError("source SHA must be a full lowercase Git SHA")
    policy = RELEASE_POLICIES.get(release_line)
    if policy is None:
        raise ReleaseSourceError("release line has no trusted source policy")
    baseline = policy["base"]
    if baseline is None:
        return []
    try:
        paths = changed_paths_since(repo, baseline, source_sha)
    except ReleaseSourceError as exc:
        raise ReleaseSourceError("3.0.1 source is not descended from the pinned pre-Tokens baseline") from exc
    validate_changed_paths(release_line, baseline, paths)
    return paths


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--release-line", required=True)
    parser.add_argument("--source-sha", required=True)
    args = parser.parse_args()
    try:
        paths = validate_release_source(args.repo.resolve(), args.release_line, args.source_sha)
    except ReleaseSourceError as exc:
        print("RELEASE_SOURCE_VALIDATION=FAIL: " + str(exc), file=sys.stderr)
        return 1
    print("RELEASE_SOURCE_VALIDATION=PASS")
    print("RELEASE_LINE=" + args.release_line)
    print("SOURCE_SHA=" + args.source_sha)
    print("CHANGED_PATH_COUNT=" + str(len(paths)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
