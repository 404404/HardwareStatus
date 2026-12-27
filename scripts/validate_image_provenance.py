#!/usr/bin/env python3
"""Validate immutable HardwareStatus image identity without exposing build inputs."""

import argparse
import datetime as dt
import json
import re
import subprocess
import sys

from candidate_tag_contract import CandidateTagError, validate_candidate_tag as validate_candidate_tag_contract


REQUIRED_LABELS = (
    "org.opencontainers.image.title",
    "org.opencontainers.image.description",
    "org.opencontainers.image.version",
    "org.opencontainers.image.revision",
    "org.opencontainers.image.created",
    "org.opencontainers.image.source",
    "org.opencontainers.image.licenses",
)
SHA_PATTERN = re.compile(r"^[0-9a-f]{40}$")
PREVIEW_VERSION = "3.2-preview"
CATALOG_SHA_PATTERN = re.compile(r"^[0-9a-f]{64}$")
PRODUCT_VERSION_PATTERN = re.compile(r"^(?:2|3)\.[0-9]+(?:\.[0-9]+)?$")
COMPONENT_LABEL = "io.hardwarestatus.component"
LEGACY_COMPONENT_LABEL = "io.hermesstatus.component"
LEGACY_IDENTITY_LABEL_PREFIX = "io.hermesstatus."
LEGACY_BUILD_ENV_PREFIXES = ("HERMESSTATUS_CLIENT_", "HERMESSTATUS_UNIFI_CATALOG_")
SECRET_PATTERN = re.compile(
    r"(?i)(authorization\s*:|bearer\s+|api[_-]?key|password|private[_-]?key|token[_-]?secret)"
)
SERVER_RUNTIME_LABELS = {
    "io.hardwarestatus.runtime.alpine": "3.24.4",
    "io.hardwarestatus.runtime.base": "alpine:3.24.4@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf",
    "io.hardwarestatus.build.go.version": "1.27.4",
    "io.hardwarestatus.build.go.base": "golang:1.27.4-alpine3.24@sha256:70bd7ddea8b6cbe5d6943cde279d6b67feb10cc924fb9100d1d8757c1575b280",
    "io.hardwarestatus.build.goamd64": "v1",
}
SERVER_PREVIEW_RUNTIME_LABELS = {
    **SERVER_RUNTIME_LABELS,
    "io.hardwarestatus.build.go.version": "1.27.5",
    "io.hardwarestatus.build.go.base": "golang:1.27.5-alpine3.24@sha256:73ccbb50bd7aee45389a12248d61e76f144a841429551fd6208201b535b09868",
}
CLIENT_RUNTIME_LABELS = {
    "io.hardwarestatus.runtime.alpine": "3.24.4",
    "io.hardwarestatus.runtime.base": "alpine:3.24.4@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf",
    "io.hardwarestatus.runtime.python": "3.14",
    "io.hardwarestatus.runtime.package-source": "alpine-v3.24-main-community",
}


class ValidationError(ValueError):
    pass


def inspect_image(image: str) -> dict:
    result = subprocess.run(
        ["docker", "image", "inspect", image],
        check=True,
        capture_output=True,
        text=True,
    )
    payload = json.loads(result.stdout)
    if not isinstance(payload, list) or len(payload) != 1:
        raise ValidationError("docker inspect must return exactly one image")
    return payload[0]


def validate_created(value: str) -> None:
    if not value.endswith("Z"):
        raise ValidationError("created label must use UTC RFC3339 with a Z suffix")
    try:
        dt.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as exc:
        raise ValidationError("created label is not UTC RFC3339") from exc



def validate_candidate_tag(candidate_tag: str, product_version: str, revision: str) -> None:
    try:
        validate_candidate_tag_contract(candidate_tag, product_version, revision)
    except CandidateTagError as exc:
        raise ValidationError(str(exc)) from exc


def validate_local_preview_identity(candidate_tag: str, product_version: str, revision: str) -> None:
    """Accept only the non-publishable, full-SHA 3.2 PR preview identity."""
    if product_version != PREVIEW_VERSION or not SHA_PATTERN.fullmatch(str(revision)):
        raise ValidationError("local Preview must use version 3.2-preview and a full lowercase source SHA")
    if candidate_tag != PREVIEW_VERSION + "-" + revision:
        raise ValidationError("local Preview tag must bind the exact full source SHA")


def validate_local_preview_references(
    *, server_image: str, client_image: str | None, components: str,
    candidate_tag: str, product_version: str, revision: str,
) -> None:
    validate_local_preview_identity(candidate_tag, product_version, revision)
    if components != "server-client" or client_image is None:
        raise ValidationError("local Preview provenance requires both paired images")
    if (server_image != "hardwarestatus-server:" + candidate_tag
            or client_image != "hardwarestatus-client:" + candidate_tag):
        raise ValidationError("local Preview provenance accepts only the exact local paired image references")


def environment_values(config: dict) -> dict:
    values = {}
    for item in config.get("Env") or []:
        if not isinstance(item, str) or "=" not in item:
            continue
        key, value = item.split("=", 1)
        values[key] = value
    return values


def _requires_hardwarestatus_only(version: str) -> bool:
    if version == PREVIEW_VERSION:
        return True
    try:
        parts = tuple(int(part) for part in version.split("."))
    except (AttributeError, TypeError, ValueError):
        return False
    if len(parts) not in (2, 3):
        return False
    major, minor = parts[:2]
    return major > 2 or (major == 2 and minor >= 8)


def validate_hardwarestatus_only_identity(config: dict) -> None:
    labels = config.get("Labels") or {}
    if any(isinstance(key, str) and key.startswith(LEGACY_IDENTITY_LABEL_PREFIX) for key in labels):
        raise ValidationError("new image contains a legacy HermesStatus OCI identity label")
    values = environment_values(config)
    if any(key.startswith(LEGACY_BUILD_ENV_PREFIXES) for key in values):
        raise ValidationError("new image contains legacy HermesStatus build metadata")


def validate_client_runtime(config: dict, *, version: str, revision: str, created: str) -> None:
    if _requires_hardwarestatus_only(version):
        validate_hardwarestatus_only_identity(config)
    values = environment_values(config)
    expected = {
        "HARDWARESTATUS_CLIENT_VERSION": version,
        "HARDWARESTATUS_CLIENT_REVISION": revision,
        "HARDWARESTATUS_CLIENT_BUILD_TIME": created,
    }
    for key, value in expected.items():
        if values.get(key) != value:
            raise ValidationError("client runtime %s does not match the build input" % key)
    for canonical, legacy in (
        ("HARDWARESTATUS_CLIENT_VERSION", "HERMESSTATUS_CLIENT_VERSION"),
        ("HARDWARESTATUS_CLIENT_REVISION", "HERMESSTATUS_CLIENT_REVISION"),
        ("HARDWARESTATUS_CLIENT_BUILD_TIME", "HERMESSTATUS_CLIENT_BUILD_TIME"),
    ):
        if legacy in values and values[legacy] != values[canonical]:
            raise ValidationError("legacy client runtime alias conflicts with canonical metadata")

def validate_catalog_provenance(config: dict, *, revision: str, schema_version: int, sha256: str) -> None:
    labels = config.get("Labels") or {}
    hardwarestatus_only = _requires_hardwarestatus_only(
        str(labels.get("org.opencontainers.image.version", ""))
    )
    validate_catalog_labels(
        config,
        revision=revision,
        schema_version=schema_version,
        sha256=sha256,
        hardwarestatus_only=hardwarestatus_only,
    )
    if hardwarestatus_only:
        validate_hardwarestatus_only_identity(config)
    values = environment_values(config)
    expected_environment = {
        "HARDWARESTATUS_UNIFI_CATALOG_REVISION": revision,
        "HARDWARESTATUS_UNIFI_CATALOG_SCHEMA_VERSION": str(schema_version),
        "HARDWARESTATUS_UNIFI_CATALOG_SHA256": sha256,
    }
    for key, value in expected_environment.items():
        if values.get(key) != value:
            raise ValidationError("client Catalog runtime %s does not match the build input" % key)
    for canonical, legacy in (
        ("HARDWARESTATUS_UNIFI_CATALOG_REVISION", "HERMESSTATUS_UNIFI_CATALOG_REVISION"),
        ("HARDWARESTATUS_UNIFI_CATALOG_SCHEMA_VERSION", "HERMESSTATUS_UNIFI_CATALOG_SCHEMA_VERSION"),
        ("HARDWARESTATUS_UNIFI_CATALOG_SHA256", "HERMESSTATUS_UNIFI_CATALOG_SHA256"),
    ):
        if legacy in values and values[legacy] != values[canonical]:
            raise ValidationError("legacy Catalog runtime alias conflicts with canonical metadata")


def validate_catalog_labels(
    config: dict,
    *,
    revision: str,
    schema_version: int,
    sha256: str,
    hardwarestatus_only: bool = False,
) -> None:
    labels = config.get("Labels") or {}
    if hardwarestatus_only and any(
        isinstance(key, str) and key.startswith(LEGACY_IDENTITY_LABEL_PREFIX) for key in labels
    ):
        raise ValidationError("new image contains a legacy HermesStatus Catalog label")
    expected_labels = {
        "io.hardwarestatus.unifi.catalog.revision": revision,
        "io.hardwarestatus.unifi.catalog.schema_version": str(schema_version),
        "io.hardwarestatus.unifi.catalog.sha256": sha256,
    }
    for key, value in expected_labels.items():
        if labels.get(key) != value:
            raise ValidationError("client Catalog label %s does not match the build input" % key)
    for suffix, expected in (("revision", revision), ("schema_version", str(schema_version)), ("sha256", sha256)):
        legacy_key = "io.hermesstatus.unifi.catalog." + suffix
        if legacy_key in labels and labels[legacy_key] != expected:
            raise ValidationError("legacy Catalog label conflicts with canonical metadata")
    if not SHA_PATTERN.fullmatch(revision) or not CATALOG_SHA_PATTERN.fullmatch(sha256):
        raise ValidationError("client Catalog provenance has an invalid digest")
    if isinstance(schema_version, bool) or not isinstance(schema_version, int) or schema_version not in {1, 2}:
        raise ValidationError("unsupported client Catalog schema version")




def validate_component(config: dict, expected_component: str) -> None:
    labels = config.get("Labels") or {}
    if labels.get(COMPONENT_LABEL) != expected_component:
        raise ValidationError("image component label does not match the image role")
    if LEGACY_COMPONENT_LABEL in labels and labels[LEGACY_COMPONENT_LABEL] != expected_component:
        raise ValidationError("legacy image component label conflicts with canonical metadata")


def validate_runtime_labels(config: dict, *, component: str, version: str) -> None:
    if not version.startswith("3."):
        return
    expected = SERVER_RUNTIME_LABELS if component == "server" else CLIENT_RUNTIME_LABELS
    if component == "server" and version == PREVIEW_VERSION:
        expected = SERVER_PREVIEW_RUNTIME_LABELS
    labels = config.get("Labels") or {}
    # Published 3.2 images retain the original pin. New 3.2 candidates use
    # the patched compiler, and must declare its matching immutable base.
    if component == "server" and (version in {"3.2.1", "3.2.2"} or (version == "3.2" and labels.get("io.hardwarestatus.build.go.version") == "1.27.5")):
        expected = SERVER_PREVIEW_RUNTIME_LABELS
    mismatches = [key for key, value in expected.items() if labels.get(key) != value]
    if mismatches:
        raise ValidationError(
            "3.0 runtime provenance labels are missing or inconsistent: " + ", ".join(mismatches)
        )


def parse_server_version(output: str) -> dict:
    match = re.fullmatch(r"hardwarestatus-server (?P<version>[^\s]+) commit=(?P<revision>[^\s]+) built=(?P<created>[^\s]+)\s*", output)
    if match is None:
        raise ValidationError("server --version output is invalid")
    return match.groupdict()


def validate_server_runtime_values(values: dict, *, version: str, revision: str, created: str) -> None:
    if values != {"version": version, "revision": revision, "created": created}:
        raise ValidationError("server runtime build values do not match the build input")


def validate_server_runtime(image: str, *, version: str, revision: str, created: str) -> None:
    result = subprocess.run(
        ["docker", "run", "--rm", "--entrypoint", "/usr/local/bin/hardwarestatus-server", image, "--version"],
        check=True,
        capture_output=True,
        text=True,
    )
    validate_server_runtime_values(
        parse_server_version(result.stdout), version=version, revision=revision, created=created
    )
    compatibility_result = subprocess.run(
        ["docker", "run", "--rm", "--entrypoint", "/usr/local/bin/serverstatus", image, "--version"],
        check=True,
        capture_output=True,
        text=True,
    )
    validate_server_runtime_values(
        parse_server_version(compatibility_result.stdout), version=version, revision=revision, created=created
    )


def validate_inspect(
    inspect: dict,
    *,
    expected_title: str,
    expected_entrypoint: list,
    version: str,
    revision: str,
    created: str,
    source: str,
) -> dict:
    config = inspect.get("Config") or {}
    labels = config.get("Labels") or {}
    if _requires_hardwarestatus_only(version):
        validate_hardwarestatus_only_identity(config)
    missing = [key for key in REQUIRED_LABELS if not labels.get(key)]
    if missing:
        raise ValidationError("missing required OCI labels: " + ", ".join(missing))

    if labels["org.opencontainers.image.title"] != expected_title:
        raise ValidationError("unexpected image title")
    if labels["org.opencontainers.image.version"] != version:
        raise ValidationError("image version does not match the build input")
    if labels["org.opencontainers.image.revision"] != revision:
        raise ValidationError("image revision does not match the build input")
    if labels["org.opencontainers.image.created"] != created:
        raise ValidationError("image creation time does not match the build input")
    if labels["org.opencontainers.image.source"] != source:
        raise ValidationError("image source does not match the build input")
    if labels["org.opencontainers.image.licenses"] != "MIT":
        raise ValidationError("unexpected image license label")
    if not SHA_PATTERN.fullmatch(revision):
        raise ValidationError("image revision must be a full lowercase Git SHA")
    validate_created(created)
    validate_runtime_labels(
        config,
        component="server" if expected_title.endswith("Server") else "client",
        version=version,
    )

    if config.get("Entrypoint") != expected_entrypoint:
        raise ValidationError("image entrypoint changed")
    for key, value in labels.items():
        rendered = "%s=%s" % (key, value)
        if SECRET_PATTERN.search(rendered):
            raise ValidationError("secret-like content detected in image labels")

    component = "server" if expected_title.endswith("Server") else "client"
    runtime_labels = SERVER_RUNTIME_LABELS if component == "server" else CLIENT_RUNTIME_LABELS
    return {
        "image_id": inspect.get("Id"),
        "version": version,
        "revision": revision,
        "created": created,
        "source": source,
        "entrypoint": expected_entrypoint,
        "runtime_labels": {
            key: labels.get(key) for key in runtime_labels
        } if version.startswith("3.") else {},
    }


def assert_no_git_directory(image: str) -> None:
    command = 'test -z "$(find / -type d -name .git -print -quit 2>/dev/null)"'
    subprocess.run(
        ["docker", "run", "--rm", "--entrypoint", "/bin/sh", image, "-c", command],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--server-image", required=True)
    parser.add_argument("--client-image")
    parser.add_argument("--components", choices=("server-client", "server"), default="server-client")
    parser.add_argument("--candidate-tag", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--created", required=True)
    parser.add_argument("--source", required=True)
    parser.add_argument("--catalog-revision")
    parser.add_argument("--catalog-schema-version", type=int)
    parser.add_argument("--catalog-sha256")
    parser.add_argument("--require-server-catalog-provenance", action="store_true")
    parser.add_argument(
        "--local-preview", action="store_true",
        help="validate only the fixed local 3.2-preview full-SHA identity; never a Publisher input",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        if args.components == "server-client" and not args.client_image:
            raise ValidationError("paired image validation requires a Client image")
        if args.components == "server" and args.client_image is not None:
            raise ValidationError("Server-only validation must not accept a candidate Client image")
        if args.local_preview:
            validate_local_preview_references(
                server_image=args.server_image,
                client_image=args.client_image,
                components=args.components,
                candidate_tag=args.candidate_tag,
                product_version=args.version,
                revision=args.revision,
            )
        else:
            validate_candidate_tag(args.candidate_tag, args.version, args.revision)
        server_inspect = inspect_image(args.server_image)
        client_inspect = inspect_image(args.client_image) if args.components == "server-client" else None
        server = validate_inspect(
            server_inspect,
            expected_title="HardwareStatus Server",
            expected_entrypoint=["/usr/local/bin/hardwarestatus-server"],
            version=args.version,
            revision=args.revision,
            created=args.created,
            source=args.source,
        )
        validate_component(server_inspect.get("Config") or {}, "server")
        client = None
        if client_inspect is not None:
            client = validate_inspect(
                client_inspect,
                expected_title="HardwareStatus Client",
                expected_entrypoint=["/app/entrypoint.sh"],
                version=args.version,
                revision=args.revision,
                created=args.created,
                source=args.source,
            )
            validate_component(client_inspect.get("Config") or {}, "client")
            validate_client_runtime(
                client_inspect.get("Config") or {},
                version=args.version,
                revision=args.revision,
                created=args.created,
            )
        catalog_arguments = (
            args.catalog_revision,
            args.catalog_schema_version,
            args.catalog_sha256,
        )
        if any(value is not None for value in catalog_arguments):
            if not all(value is not None for value in catalog_arguments):
                raise ValidationError("Catalog provenance arguments must be supplied together")
            validate_catalog_labels(
                server_inspect.get("Config") or {},
                revision=args.catalog_revision,
                schema_version=args.catalog_schema_version,
                sha256=args.catalog_sha256,
            )
            if client_inspect is not None:
                validate_catalog_provenance(
                    client_inspect.get("Config") or {},
                    revision=args.catalog_revision,
                    schema_version=args.catalog_schema_version,
                    sha256=args.catalog_sha256,
                )
        elif args.require_server_catalog_provenance:
            raise ValidationError("server Catalog provenance requires the complete Catalog input tuple")
        validate_server_runtime(
            args.server_image,
            version=args.version,
            revision=args.revision,
            created=args.created,
        )
        assert_no_git_directory(args.server_image)
        if args.client_image:
            assert_no_git_directory(args.client_image)
    except (ValidationError, subprocess.CalledProcessError, json.JSONDecodeError) as exc:
        print("image provenance validation failed: %s" % exc, file=sys.stderr)
        return 1

    report = {"server": server}
    if client is not None:
        report["client"] = client
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
