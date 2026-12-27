#!/usr/bin/env python3
"""Shared candidate-tag rules for HardwareStatus publisher and image checks."""

from __future__ import annotations

import argparse
import re
import sys


VERSION_PATTERN = re.compile(r"^(?P<major>2|3)\.[0-9]+(?:\.[0-9]+)?$")
FULL_SHA_PATTERN = re.compile(r"^[0-9a-f]{40}$")
CANDIDATE_PATTERN = re.compile(
    r"^(?P<version>(?:2|3)\.[0-9]+(?:\.[0-9]+)?)-(?P<revision>(?:[0-9a-f]{12}|[0-9a-f]{40}))$"
)

# This is the trusted release-line to image-component authorization map. A
# dispatch may select only one of these lines; callers cannot request an
# arbitrary component set. Historical 2.8 and 3.0 remain paired releases.
RELEASE_COMPONENTS = {
    "2.8": ("server", "client"),
    "3.0": ("server", "client"),
    "3.0.1": ("server", "client"),
    "3.1": ("server",),
    "3.2": ("server", "client"),
    "3.2.1": ("server", "client"),
    "3.2.2": ("server", "client"),
}


class CandidateTagError(ValueError):
    """Candidate tag violates the version-specific immutable identity contract."""


def build_candidate_tag(version: str, revision: str) -> str:
    if not isinstance(version, str) or not VERSION_PATTERN.fullmatch(version):
        raise CandidateTagError("candidate version must be a formal supported 2.x or 3.x release line")
    if not isinstance(revision, str) or not FULL_SHA_PATTERN.fullmatch(revision):
        raise CandidateTagError("candidate revision must be a full lowercase 40-character Git SHA")
    return f"{version}-{revision}"


def validate_candidate_tag(candidate_tag: str, version: str, revision: str) -> None:
    if not isinstance(version, str) or not VERSION_PATTERN.fullmatch(version):
        raise CandidateTagError("product version must use a supported formal 2.x or 3.x release line")
    if not isinstance(revision, str) or not FULL_SHA_PATTERN.fullmatch(revision):
        raise CandidateTagError("image revision must be a full lowercase 40-character Git SHA")

    match = CANDIDATE_PATTERN.fullmatch(candidate_tag) if isinstance(candidate_tag, str) else None
    if match is None:
        raise CandidateTagError("candidate tag must be a formal release line followed by a lowercase Git SHA")
    tag_version = match.group("version")
    tag_revision = match.group("revision")
    if tag_version != version:
        raise CandidateTagError("candidate tag version does not match the product version")

    # Version 3.x is the immutable full-source-SHA contract. Historical 2.x
    # records retain both their original 12-character tags and later full-SHA tags.
    if tag_version.startswith("3.") and len(tag_revision) != 40:
        raise CandidateTagError("3.x candidate tags must contain the complete 40-character source SHA")
    if len(tag_revision) == 40:
        if tag_revision != revision:
            raise CandidateTagError("candidate tag does not match the full image revision")
    elif not revision.startswith(tag_revision):
        raise CandidateTagError("historical candidate tag does not match the image revision prefix")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", required=True)
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    try:
        print(build_candidate_tag(args.version, args.revision))
    except CandidateTagError as exc:
        print("candidate tag contract failed: " + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
