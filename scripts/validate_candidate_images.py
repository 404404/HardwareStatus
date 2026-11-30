#!/usr/bin/env python3
"""Run the shared 3.0 image qualification against local or published images."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

from candidate_tag_contract import CandidateTagError, validate_candidate_tag


SOURCE_URL = "https://github.com/404404/HardwareStatus"
RC3_CLIENT_IMAGE = (
    "ghcr.io/404404/hardwarestatus-client@"
    "sha256:dc1bce8b55732156b1ad17b5ce3f7ae7e68a1df19bcd6788650eb826786e54cd"
)
SHA256_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
REPOSITORIES = {
    "server": "ghcr.io/404404/hardwarestatus-server",
    "client": "ghcr.io/404404/hardwarestatus-client",
}
LOCAL_REPOSITORIES = {"server": "hardwarestatus-server", "client": "hardwarestatus-client"}


class QualificationError(ValueError):
    pass


def validate_image_reference(image: str, component: str, mode: str, candidate_tag: str) -> None:
    if component not in REPOSITORIES:
        raise QualificationError("unknown image component")
    if mode == "local":
        expected = f"{LOCAL_REPOSITORIES[component]}:{candidate_tag}"
        if image != expected:
            raise QualificationError("local image reference does not match the full-SHA candidate tag")
        return
    if mode == "registry-digest":
        prefix = REPOSITORIES[component] + "@"
        if not image.startswith(prefix) or not SHA256_DIGEST.fullmatch(image[len(prefix):]):
            raise QualificationError("published image must use its expected repository and immutable SHA-256 digest")
        return
    raise QualificationError("unknown image reference mode")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reference-mode", choices=("local", "registry-digest"), required=True)
    parser.add_argument("--server-image", required=True)
    parser.add_argument("--client-image", required=True)
    parser.add_argument("--rc3-client-image", required=True)
    parser.add_argument("--candidate-tag", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--created", required=True)
    parser.add_argument("--source", required=True)
    parser.add_argument("--catalog-revision", required=True)
    parser.add_argument("--catalog-schema-version", type=int, required=True)
    parser.add_argument("--catalog-sha256", required=True)
    parser.add_argument("--output-dir", required=True)
    return parser.parse_args()


def _run(name: str, command: list[str]) -> None:
    print("QUALIFICATION_STEP=" + name, flush=True)
    subprocess.run(command, check=True)


def main() -> int:
    args = parse_args()
    scripts = Path(__file__).resolve().parent
    output_dir = Path(args.output_dir)
    try:
        if args.version != "3.0":
            raise QualificationError("shared candidate image entrypoint is restricted to HardwareStatus 3.0")
        if args.source != SOURCE_URL:
            raise QualificationError("candidate source URL is not the canonical HardwareStatus repository")
        if args.rc3_client_image != RC3_CLIENT_IMAGE:
            raise QualificationError("RC3 compatibility image must use the approved immutable digest")
        validate_candidate_tag(args.candidate_tag, args.version, args.revision)
        validate_image_reference(args.server_image, "server", args.reference_mode, args.candidate_tag)
        validate_image_reference(args.client_image, "client", args.reference_mode, args.candidate_tag)
        if not re.fullmatch(r"[0-9a-f]{40}", args.catalog_revision):
            raise QualificationError("Catalog revision must be a full lowercase Git SHA")
        if args.catalog_schema_version != 2:
            raise QualificationError("HardwareStatus 3.0 requires Catalog schema version 2")
        if not re.fullmatch(r"[0-9a-f]{64}", args.catalog_sha256):
            raise QualificationError("Catalog checksum must be a lowercase SHA-256")
        if output_dir.is_symlink():
            raise QualificationError("qualification output directory must not be a symlink")
        output_dir.mkdir(parents=True, exist_ok=True)
        if not output_dir.is_dir():
            raise QualificationError("qualification output path is not a directory")

        provenance = [
            sys.executable, str(scripts / "validate_image_provenance.py"),
            "--server-image", args.server_image,
            "--client-image", args.client_image,
            "--candidate-tag", args.candidate_tag,
            "--version", args.version,
            "--revision", args.revision,
            "--created", args.created,
            "--source", args.source,
            "--catalog-revision", args.catalog_revision,
            "--catalog-schema-version", str(args.catalog_schema_version),
            "--catalog-sha256", args.catalog_sha256,
            "--require-server-catalog-provenance",
        ]
        _run("provenance", provenance)

        smoke = [
            sys.executable, str(scripts / "client_image_smoke.py"),
            "--server-image", args.server_image,
            "--client-image", args.client_image,
            "--rc3-client-image", args.rc3_client_image,
            "--source-sha", args.revision,
            "--version", args.version,
            "--catalog-revision", args.catalog_revision,
            "--catalog-schema-version", str(args.catalog_schema_version),
            "--catalog-sha256", args.catalog_sha256,
            "--runtime-report", str(output_dir / "hardwarestatus-client-runtime.json"),
        ]
        _run("authenticated-device-v2-and-rc3-smoke", smoke)

        _run("install-checksum-verified-trivy", ["bash", str(scripts / "install_trivy.sh"), str(output_dir)])
        trivy = str(output_dir / "trivy")
        for component, image in (("server", args.server_image), ("client", args.client_image)):
            _run(
                component + "-spdx-sbom",
                [trivy, "image", "--scanners", "vuln", "--format", "spdx-json",
                 "--output", str(output_dir / f"{component}.spdx.json"), image],
            )
            _run(
                component + "-high-critical-vulnerability-gate",
                [trivy, "image", "--scanners", "vuln", "--severity", "HIGH,CRITICAL",
                 "--exit-code", "1", "--format", "json", "--output",
                 str(output_dir / f"{component}-vulnerabilities.json"), image],
            )
    except (CandidateTagError, QualificationError, subprocess.CalledProcessError) as exc:
        print("candidate image qualification failed: " + str(exc), file=sys.stderr)
        return 1

    print("CANDIDATE_IMAGE_QUALIFICATION=PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
