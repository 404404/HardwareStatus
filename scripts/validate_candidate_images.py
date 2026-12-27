#!/usr/bin/env python3
"""Run shared HardwareStatus candidate image qualification."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from candidate_tag_contract import CandidateTagError, RELEASE_COMPONENTS, validate_candidate_tag
from client_compatibility_contract import (
    CLIENT_3_0_1, CLIENT_3_2, compatibility_evidence_names, release_client_baseline,
)


SOURCE_URL = "https://github.com/404404/HardwareStatus"
RC3_CLIENT_IMAGE = (
    "ghcr.io/404404/hardwarestatus-client@"
    "sha256:dc1bce8b55732156b1ad17b5ce3f7ae7e68a1df19bcd6788650eb826786e54cd"
)
BASELINE_3_0_CLIENT_IMAGE = (
    "ghcr.io/404404/hardwarestatus-client@"
    "sha256:1790ec04ae000cad6093199538956989057ffc1dbd4632d90d4284e8ee6358e2"
)
BASELINE_3_0_CLIENT_REVISION = "4a982011f4217aa26e2aabf0e3c3fabb790f8890"
BASELINE_3_0_CATALOG_REVISION = "1387116c9daa723ef29c7dee6164ee27b696e147"
BASELINE_3_0_CATALOG_SHA256 = "dda1aaef0664afbb29101a3a67ad22b9c19ebc1fc34e9b5a58a94cfcd27fcdc6"
SHA256_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
PREVIEW_VERSION = "3.2-preview"
REPOSITORIES = {
    "server": "ghcr.io/404404/hardwarestatus-server",
    "client": "ghcr.io/404404/hardwarestatus-client",
}
LOCAL_REPOSITORIES = {"server": "hardwarestatus-server", "client": "hardwarestatus-client"}



OPENSSL_APK_MIN_VERSION = "3.5.9-r2"
BUSYBOX_APK_MIN_VERSION = "1.37.0-r32"
BUSYBOX_GATED_RELEASES = frozenset({"3.0.1", "3.1", "3.2", "3.2.1", "3.2.2"})
TRIVY_VERSION = "0.76.2"
OPENSSL_APK_PROBE = r"""set -eu
alpine_release="$(cat /etc/alpine-release)"
[ "$alpine_release" = "3.24.4" ] || exit 30
package_version() {
  package="$1"
  version="$(awk -v wanted="$package" '
    BEGIN { RS=""; FS="\n" }
    {
      name=""
      installed=""
      for (i=1; i<=NF; i++) {
        if (substr($i, 1, 2) == "P:") name=substr($i, 3)
        else if (substr($i, 1, 2) == "V:") installed=substr($i, 3)
      }
      if (name == wanted) {
        matches++
        found=installed
      }
    }
    END {
      if (matches == 1 && found != "") print found
      else exit 1
    }
  ' /lib/apk/db/installed)"
  case "$version" in
    ""|*[!A-Za-z0-9._+~-]*) exit 41 ;;
  esac
  comparison="$(apk version -t "$version" "3.5.9-r2")"
  case "$comparison" in
    "="|">") ;;
    *) echo "OpenSSL APK version is below the security floor" >&2; exit 42 ;;
  esac
  printf '%s\t%s\t%s\n' "$package" "$version" "$comparison"
}
printf 'ALPINE_RELEASE=%s\n' "$alpine_release"
package_version libcrypto3
package_version libssl3
"""
BUSYBOX_APK_PROBE = r"""set -eu
alpine_release="$(cat /etc/alpine-release)"
[ "$alpine_release" = "3.24.4" ] || exit 30
package_version() {
  package="$1"
  minimum="$2"
  version="$(awk -v wanted="$package" '
    BEGIN { RS=""; FS="\n" }
    {
      name=""
      installed=""
      for (i=1; i<=NF; i++) {
        if (substr($i, 1, 2) == "P:") name=substr($i, 3)
        else if (substr($i, 1, 2) == "V:") installed=substr($i, 3)
      }
      if (name == wanted) {
        matches++
        found=installed
      }
    }
    END {
      if (matches == 1 && found != "") print found
      else exit 1
    }
  ' /lib/apk/db/installed)"
  case "$version" in
    ""|*[!A-Za-z0-9._+~-]*) exit 41 ;;
  esac
  comparison="$(apk version -t "$version" "$minimum")"
  case "$comparison" in
    "="|">") ;;
    *) echo "BusyBox security APK version is below the release floor" >&2; exit 42 ;;
  esac
  printf '%s\t%s\t%s\n' "$package" "$version" "$comparison"
}
printf 'ALPINE_RELEASE=%s\n' "$alpine_release"
package_version busybox 1.37.0-r32
package_version busybox-binsh 1.37.0-r32
package_version ssl_client 1.37.0-r32
"""


class QualificationError(ValueError):
    pass


def validate_component_scope(version: str, components: str) -> tuple[str, ...]:
    if version not in RELEASE_COMPONENTS:
        raise QualificationError("candidate version is not authorized by the trusted component map")
    requested = ("server", "client") if components == "server-client" else ("server",) if components == "server" else ()
    if requested != RELEASE_COMPONENTS[version]:
        raise QualificationError("requested image component set conflicts with the trusted release map")
    return requested


def validate_local_preview_contract(args: argparse.Namespace) -> tuple[str, ...]:
    """Fence PR image qualification to a local, paired, full-SHA Preview."""
    if (args.version != PREVIEW_VERSION or args.components != "server-client"
            or args.reference_mode != "local"):
        raise QualificationError("local Preview qualification requires paired local 3.2-preview images")
    if not re.fullmatch(r"[0-9a-f]{40}", args.revision):
        raise QualificationError("local Preview revision must be a full lowercase Git SHA")
    expected_tag = PREVIEW_VERSION + "-" + args.revision
    if args.candidate_tag != expected_tag:
        raise QualificationError("local Preview tag must bind the exact full source SHA")
    if args.server_image != f"hardwarestatus-server:{expected_tag}" or args.client_image != f"hardwarestatus-client:{expected_tag}":
        raise QualificationError("local Preview images must use the fixed local repositories and exact tag")
    if args.rc3_client_image != RC3_CLIENT_IMAGE:
        raise QualificationError("RC3 compatibility image must use the approved immutable digest")
    return ("server", "client")


def parse_openssl_apk_probe(component: str, output: str) -> dict:
    if component not in ("server", "client"):
        raise QualificationError("unknown image component for OpenSSL runtime validation")
    lines = output.splitlines()
    if not lines or lines[0] != "ALPINE_RELEASE=3.24.4":
        raise QualificationError(component + " image is not the pinned Alpine 3.24.4 runtime")
    packages = {}
    for line in lines[1:]:
        fields = line.split("\t")
        if len(fields) != 3:
            raise QualificationError(component + " OpenSSL APK runtime report is malformed")
        package, version, comparison = fields
        if package not in ("libcrypto3", "libssl3") or package in packages:
            raise QualificationError(component + " OpenSSL APK runtime package set is invalid")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+~-]*", version):
            raise QualificationError(component + " OpenSSL APK revision is invalid")
        if comparison not in ("=", ">"):
            raise QualificationError(component + " OpenSSL APK revision is below the security floor")
        packages[package] = {
            "version": version,
            "minimum_version": OPENSSL_APK_MIN_VERSION,
            "apk_version_comparison": comparison,
        }
    if set(packages) != {"libcrypto3", "libssl3"}:
        raise QualificationError(component + " OpenSSL APK runtime report is incomplete")
    return {"component": component, "alpine_release": "3.24.4", "packages": packages}


def inspect_openssl_apk_runtime(image: str, component: str) -> dict:
    if component not in ("server", "client"):
        raise QualificationError("unknown image component for OpenSSL runtime validation")
    try:
        result = subprocess.run(
            ["docker", "run", "--rm", "--network", "none", "--entrypoint", "/bin/sh",
             image, "-ec", OPENSSL_APK_PROBE],
            check=False, capture_output=True, text=True, timeout=30,
        )
    except subprocess.TimeoutExpired as exc:
        raise QualificationError(component + " OpenSSL APK runtime probe timed out") from exc
    if result.returncode:
        raise QualificationError(component + " OpenSSL APK runtime version check failed")
    return parse_openssl_apk_probe(component, result.stdout)


def parse_busybox_apk_probe(component: str, output: str) -> dict:
    if component not in ("server", "client"):
        raise QualificationError("unknown image component for BusyBox runtime validation")
    lines = output.splitlines()
    if not lines or lines[0] != "ALPINE_RELEASE=3.24.4":
        raise QualificationError(component + " image is not the pinned Alpine 3.24.4 runtime")
    packages = {}
    for line in lines[1:]:
        fields = line.split("\t")
        if len(fields) != 3:
            raise QualificationError(component + " BusyBox APK runtime report is malformed")
        package, version, comparison = fields
        if package not in ("busybox", "busybox-binsh", "ssl_client") or package in packages:
            raise QualificationError(component + " BusyBox APK runtime package set is invalid")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+~-]*", version):
            raise QualificationError(component + " BusyBox APK revision is invalid")
        if comparison not in ("=", ">"):
            raise QualificationError(component + " BusyBox APK revision is below the security floor")
        packages[package] = {
            "version": version,
            "minimum_version": BUSYBOX_APK_MIN_VERSION,
            "apk_version_comparison": comparison,
        }
    if set(packages) != {"busybox", "busybox-binsh", "ssl_client"}:
        raise QualificationError(component + " BusyBox APK runtime report is incomplete")
    return {"component": component, "alpine_release": "3.24.4", "packages": packages}


def inspect_busybox_apk_runtime(image: str, component: str) -> dict:
    if component not in ("server", "client"):
        raise QualificationError("unknown image component for BusyBox runtime validation")
    try:
        result = subprocess.run(
            ["docker", "run", "--rm", "--network", "none", "--entrypoint", "/bin/sh",
             image, "-ec", BUSYBOX_APK_PROBE],
            check=False, capture_output=True, text=True, timeout=30,
        )
    except subprocess.TimeoutExpired as exc:
        raise QualificationError(component + " BusyBox APK runtime probe timed out") from exc
    if result.returncode:
        raise QualificationError(component + " BusyBox APK runtime version check failed")
    return parse_busybox_apk_probe(component, result.stdout)


def validate_trivy_database_metadata(output: str) -> dict:
    try:
        metadata = json.loads(output)
    except json.JSONDecodeError as exc:
        raise QualificationError("Trivy version metadata is not valid JSON") from exc
    if not isinstance(metadata, dict) or metadata.get("Version") != TRIVY_VERSION:
        raise QualificationError("image security scan did not use the pinned Trivy version")
    database = metadata.get("VulnerabilityDB")
    if not isinstance(database, dict) or any(
        not database.get(key) for key in ("Version", "UpdatedAt", "DownloadedAt", "NextUpdate")
    ):
        raise QualificationError("Trivy vulnerability database metadata is incomplete")
    return {"version": TRIVY_VERSION, "vulnerability_db": database}


def update_runtime_report(path: Path, *, openssl_apk_runtime=None, busybox_apk_runtime=None, trivy=None) -> None:
    if path.is_symlink() or not path.is_file():
        raise QualificationError("candidate runtime report is missing or unsafe")
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise QualificationError("candidate runtime report is invalid") from exc
    if not isinstance(report, dict):
        raise QualificationError("candidate runtime report has an invalid shape")
    if openssl_apk_runtime is not None:
        report["openssl_apk_runtime"] = openssl_apk_runtime
    if busybox_apk_runtime is not None:
        report["busybox_apk_runtime"] = busybox_apk_runtime
    if trivy is not None:
        report["trivy"] = trivy
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def record_trivy_database(trivy_binary: str) -> dict:
    try:
        result = subprocess.run(
            [trivy_binary, "version", "--format", "json"],
            check=False, capture_output=True, text=True, timeout=30,
        )
    except subprocess.TimeoutExpired as exc:
        raise QualificationError("Trivy database metadata query timed out") from exc
    if result.returncode:
        raise QualificationError("Trivy database metadata query failed")
    return validate_trivy_database_metadata(result.stdout)


def run_image_security_gates(trivy_binary: str, output_dir: Path, images: dict, runtime_report: Path) -> None:
    failures = []
    if not images or set(images) - {"server", "client"}:
        raise QualificationError("image security gate component set is empty or invalid")
    for component, image in images.items():
        commands = (
            (component + "-spdx-sbom",
             [trivy_binary, "image", "--scanners", "vuln", "--format", "spdx-json",
              "--output", str(output_dir / f"{component}.spdx.json"), image]),
            (component + "-high-critical-vulnerability-gate",
             [trivy_binary, "image", "--scanners", "vuln", "--severity", "HIGH,CRITICAL",
              "--exit-code", "1", "--format", "json", "--output",
              str(output_dir / f"{component}-vulnerabilities.json"), image]),
        )
        for step, command in commands:
            try:
                _run(step, command)
            except subprocess.CalledProcessError:
                failures.append(step)
    try:
        database = record_trivy_database(trivy_binary)
        update_runtime_report(runtime_report, trivy=database)
    except QualificationError:
        failures.append("trivy-database-metadata")
    if failures:
        raise QualificationError("image security checks failed: " + ", ".join(failures))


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
    parser.add_argument("--client-image")
    parser.add_argument("--rc3-client-image")
    parser.add_argument("--components", choices=("server-client", "server"), default="server-client")
    parser.add_argument("--candidate-tag", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--created", required=True)
    parser.add_argument("--source", required=True)
    parser.add_argument("--catalog-revision", required=True)
    parser.add_argument("--catalog-schema-version", type=int, required=True)
    parser.add_argument("--catalog-sha256", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--local-preview", action="store_true")
    return parser.parse_args()


def _run(name: str, command: list[str]) -> None:
    print("QUALIFICATION_STEP=" + name, flush=True)
    subprocess.run(command, check=True)


def build_3_1_client_compatibility_smoke(scripts: Path, args: argparse.Namespace, output_dir: Path) -> list[str]:
    """Build the fixed 3.0.1 Client-to-3.1 Server authenticated smoke command."""
    if args.version != "3.1" or args.components != "server":
        raise QualificationError("3.0.1 Client compatibility is authorized only for the 3.1 Server-only line")
    return [
        sys.executable, str(scripts / "client_image_smoke.py"),
        "--server-image", args.server_image,
        "--client-image", CLIENT_3_0_1["image"],
        "--rc3-client-image", RC3_CLIENT_IMAGE,
        "--source-sha", args.revision,
        "--version", args.version,
        "--client-version", CLIENT_3_0_1["version"],
        "--client-source-sha", CLIENT_3_0_1["revision"],
        "--client-baseline-3-0-1",
        "--catalog-revision", args.catalog_revision,
        "--catalog-schema-version", str(args.catalog_schema_version),
        "--catalog-sha256", args.catalog_sha256,
        "--runtime-report", str(output_dir / "hardwarestatus-client-runtime-3.0.1.json"),
    ]


def build_3_2_client_compatibility_smoke(scripts: Path, args: argparse.Namespace, output_dir: Path) -> list[str]:
    baseline = release_client_baseline(args.version)
    if not baseline or args.components != "server-client" or args.reference_mode != "registry-digest":
        raise QualificationError("Client compatibility requires a supported paired Registry candidate")
    return [
        sys.executable, str(scripts / "client_image_smoke.py"),
        "--server-image", args.server_image, "--client-image", baseline["image"],
        "--rc3-client-image", RC3_CLIENT_IMAGE, "--source-sha", args.revision,
        "--version", args.version, "--client-version", baseline["version"],
        "--client-source-sha", baseline["revision"], "--client-baseline-" + baseline["version"].replace(".", "-"),
        "--catalog-revision", baseline["catalog_revision"],
        "--catalog-schema-version", str(baseline["catalog_schema_version"]),
        "--catalog-sha256", baseline["catalog_sha256"],
        "--runtime-report", str(output_dir / compatibility_evidence_names(baseline)[3]),
    ]


def main() -> int:
    args = parse_args()
    scripts = Path(__file__).resolve().parent
    output_dir = Path(args.output_dir)
    try:
        if args.local_preview:
            validate_local_preview_contract(args)
        else:
            validate_component_scope(args.version, args.components)
        if args.source != SOURCE_URL:
            raise QualificationError("candidate source URL is not the canonical HardwareStatus repository")
        if args.components == "server-client":
            if not args.client_image or not args.rc3_client_image:
                raise QualificationError("paired image qualification requires candidate and RC3 Client images")
            if args.rc3_client_image != RC3_CLIENT_IMAGE:
                raise QualificationError("RC3 compatibility image must use the approved immutable digest")
        else:
            if args.client_image is not None or args.rc3_client_image is not None:
                raise QualificationError("server-only candidate must not accept arbitrary Client references")
            args.client_image = BASELINE_3_0_CLIENT_IMAGE
            args.rc3_client_image = RC3_CLIENT_IMAGE
        if not args.local_preview:
            validate_candidate_tag(args.candidate_tag, args.version, args.revision)
        validate_image_reference(args.server_image, "server", args.reference_mode, args.candidate_tag)
        if args.components == "server-client":
            validate_image_reference(args.client_image, "client", args.reference_mode, args.candidate_tag)
        else:
            validate_image_reference(args.client_image, "client", "registry-digest", args.candidate_tag)
            if (args.version != "3.1"
                    or args.catalog_revision != BASELINE_3_0_CATALOG_REVISION
                    or args.catalog_sha256 != BASELINE_3_0_CATALOG_SHA256):
                raise QualificationError("server-only compatibility path requires the fixed validated 3.0 Client and Catalog")
        if not re.fullmatch(r"[0-9a-f]{40}", args.catalog_revision):
            raise QualificationError("Catalog revision must be a full lowercase Git SHA")
        if args.catalog_schema_version != 2:
            raise QualificationError("HardwareStatus 3.x candidate requires Catalog schema version 2")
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
            "--components", args.components,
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
        if args.local_preview:
            provenance.append("--local-preview")
        if args.components == "server-client":
            provenance.extend(["--client-image", args.client_image])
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
        if args.components == "server":
            smoke.extend([
                "--client-baseline-3-0",
                "--client-version", "3.0",
                "--client-source-sha", BASELINE_3_0_CLIENT_REVISION,
            ])
        _run("authenticated-device-v2-and-rc3-smoke", smoke)

        if args.components == "server" and args.version == "3.1":
            _run(
                "authenticated-device-v2-3.0.1-client-compatibility-smoke",
                build_3_1_client_compatibility_smoke(scripts, args, output_dir),
            )

        baseline = release_client_baseline(args.version)
        if baseline and not args.local_preview:
            _run("authenticated-device-v2-" + baseline["version"] + "-client-compatibility-smoke",
                 build_3_2_client_compatibility_smoke(scripts, args, output_dir))
            evidence = {"status": "passed", "server_image": args.server_image,
                        "server_revision": args.revision, "client": baseline}
            (output_dir / compatibility_evidence_names(baseline)[2]).write_text(
                json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8")

        apk_reports = {}
        apk_failures = []
        busybox_reports = {}
        busybox_failures = []
        candidate_images = {"server": args.server_image}
        if args.components == "server-client":
            candidate_images["client"] = args.client_image
        for component, image in candidate_images.items():
            try:
                apk_reports[component] = inspect_openssl_apk_runtime(image, component)
            except QualificationError:
                apk_failures.append(component)
        if apk_failures:
            raise QualificationError("OpenSSL APK runtime validation failed for: " + ", ".join(apk_failures))
        if args.version in BUSYBOX_GATED_RELEASES:
            for component, image in candidate_images.items():
                try:
                    busybox_reports[component] = inspect_busybox_apk_runtime(image, component)
                except QualificationError:
                    busybox_failures.append(component)
            if busybox_failures:
                raise QualificationError("BusyBox security APK runtime validation failed for: " + ", ".join(busybox_failures))
        runtime_report = output_dir / "hardwarestatus-client-runtime.json"
        update_runtime_report(
            runtime_report,
            openssl_apk_runtime=apk_reports,
            busybox_apk_runtime=busybox_reports if busybox_reports else None,
        )

        _run("install-checksum-verified-trivy", ["bash", str(scripts / "install_trivy.sh"), str(output_dir)])
        trivy = str(output_dir / "trivy")
        run_image_security_gates(
            trivy,
            output_dir,
            candidate_images,
            runtime_report,
        )
    except (CandidateTagError, QualificationError, subprocess.CalledProcessError) as exc:
        print("candidate image qualification failed: " + str(exc), file=sys.stderr)
        return 1

    print("CANDIDATE_IMAGE_QUALIFICATION=PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
