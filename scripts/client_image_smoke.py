#!/usr/bin/env python3
"""Exercise the built Client image against an isolated real Server image."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import ipaddress
import json
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
import tarfile
import time
from pathlib import PurePosixPath

from client_compatibility_contract import CLIENT_3_0_1, CLIENT_3_2, CLIENT_3_2_1


class SmokeFailure(RuntimeError):
    pass


ROOT = Path(__file__).resolve().parents[1]
BASELINE_3_0_CLIENT = (
    "ghcr.io/404404/hardwarestatus-client@"
    "sha256:1790ec04ae000cad6093199538956989057ffc1dbd4632d90d4284e8ee6358e2"
)
BASELINE_3_0_CLIENT_REVISION = "4a982011f4217aa26e2aabf0e3c3fabb790f8890"
BASELINE_3_0_CATALOG_REVISION = "1387116c9daa723ef29c7dee6164ee27b696e147"
BASELINE_3_0_CATALOG_SHA256 = "dda1aaef0664afbb29101a3a67ad22b9c19ebc1fc34e9b5a58a94cfcd27fcdc6"


def _run(
    command, *, timeout=90, check=True, input_text=None,
    operation="test infrastructure",
):
    try:
        result = subprocess.run(
            command,
            input=input_text,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise SmokeFailure(operation + " timed out") from None
    if check and result.returncode != 0:
        # Do not echo argv, environment, or stderr: Docker diagnostics can
        # include container configuration, and the test handles credentials.
        raise SmokeFailure(
            operation + " failed (exit code "
            + str(result.returncode)
            + ")"
        )
    return result


def _docker_json(*arguments, operation="Docker inspection"):
    result = _run(["docker", *arguments], operation=operation)
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise SmokeFailure("Docker returned invalid inspection data") from exc


def _write_json(path, value):
    path.write_text(json.dumps(value, separators=(",", ":")) + "\n", encoding="utf-8")
    path.chmod(0o600)


def _inspect_image(image):
    result = _docker_json("image", "inspect", image)
    if not isinstance(result, list) or len(result) != 1:
        raise SmokeFailure("expected exactly one local image")
    return result[0]


def _inspect_platform_image(image, platform, store_type="containerd"):
    # Classic stores have only one local platform per image. Its OS and
    # architecture are checked below; older Engines lack --platform.
    if store_type == "classic":
        result = _docker_json("image", "inspect", image)
    else:
        result = _docker_json("image", "inspect", "--platform", platform, image)
    if not isinstance(result, list) or len(result) != 1:
        raise SmokeFailure("expected exactly one local image for the requested platform")
    return result[0]


def _check_image(image, component, arguments, inspected_image=None):
    item = inspected_image if inspected_image is not None else _inspect_image(image)
    labels = (item.get("Config") or {}).get("Labels") or {}
    expected_labels = {
        "org.opencontainers.image.version": (
            arguments.client_version if component == "client" else arguments.version
        ),
        "org.opencontainers.image.revision": (
            arguments.client_source_sha if component == "client" else arguments.source_sha
        ),
        "io.hardwarestatus.component": component,
        "io.hardwarestatus.unifi.catalog.revision": arguments.catalog_revision,
        "io.hardwarestatus.unifi.catalog.schema_version": str(arguments.catalog_schema_version),
        "io.hardwarestatus.unifi.catalog.sha256": arguments.catalog_sha256,
    }
    for key, value in expected_labels.items():
        if labels.get(key) != value:
            raise SmokeFailure("built image provenance does not match the requested candidate")
    if item.get("Os") != "linux" or item.get("Architecture") != "amd64":
        raise SmokeFailure("runtime smoke requires a linux/amd64 image")
    entrypoint = (item.get("Config") or {}).get("Entrypoint") or []
    expected_entrypoint = (
        ["/app/entrypoint.sh"] if component == "client"
        else ["/usr/local/bin/hardwarestatus-server"]
    )
    if entrypoint != expected_entrypoint:
        raise SmokeFailure("built image entrypoint does not match the expected runtime")
    return item


def _check_rc3_client_image(image):
    """Verify the immutable RC3 Client used for the mixed-version contract smoke."""
    item = _inspect_image(image)
    labels = (item.get("Config") or {}).get("Labels") or {}
    expected = {
        "org.opencontainers.image.version": "2.8",
        "org.opencontainers.image.revision": "2060edf3963002236a6cc333b8f856ffffbae37c",
        "io.hardwarestatus.component": "client",
        "io.hardwarestatus.unifi.catalog.revision": "3e090d8a18f11a76085914bd8fa44f1c4a9b039b",
        "io.hardwarestatus.unifi.catalog.schema_version": "2",
        "io.hardwarestatus.unifi.catalog.sha256": "ba59930b18e88df78bef35cc51ee2ba897169fb8cdcae20465aa69878c6664fa",
    }
    if any(labels.get(key) != value for key, value in expected.items()):
        raise SmokeFailure("RC3 Client image provenance does not match the pinned compatibility fixture")
    if item.get("Os") != "linux" or item.get("Architecture") != "amd64":
        raise SmokeFailure("RC3 compatibility smoke requires a linux/amd64 Client image")
    if ((item.get("Config") or {}).get("Entrypoint") or []) != ["/app/entrypoint.sh"]:
        raise SmokeFailure("RC3 Client image entrypoint does not match the deployed runtime")
    return item


def _verify_fixed_3_0_1_registry_identity(image, expected=CLIENT_3_0_1):
    """Verify the pinned index -> amd64 manifest -> config digest chain."""
    if image != expected["image"]:
        raise SmokeFailure("3.0.1 compatibility smoke must use the trusted immutable Client index")
    result = _run(
        ["docker", "manifest", "inspect", "--verbose", image],
        timeout=60,
        operation="verify fixed 3.0.1 Client OCI manifest/config identity",
    )
    try:
        descriptors = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise SmokeFailure("3.0.1 Client manifest response was invalid JSON") from exc
    if not isinstance(descriptors, list):
        raise SmokeFailure("3.0.1 Client manifest response was not a descriptor list")
    amd64 = [
        entry for entry in descriptors
        if isinstance(entry, dict)
        and isinstance((entry.get("Descriptor") or {}).get("platform"), dict)
        and (entry["Descriptor"]["platform"].get("architecture") == "amd64")
        and (entry["Descriptor"]["platform"].get("os") == "linux")
    ]
    if len(amd64) != 1:
        raise SmokeFailure("3.0.1 Client index must contain exactly one linux/amd64 image descriptor")
    entry = amd64[0]
    descriptor = entry.get("Descriptor") or {}
    platform = descriptor.get("platform") or {}
    manifest_media_type = descriptor.get("mediaType")
    if manifest_media_type not in {
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    }:
        raise SmokeFailure("3.0.1 Client platform manifest media type is unsupported")
    if platform.get("variant") not in (None, ""):
        raise SmokeFailure("3.0.1 Client linux/amd64 descriptor has an unexpected variant")
    manifest_fields = [
        entry.get("OCIManifest"),
        entry.get("SchemaV2Manifest"),
    ]
    manifest_fields = [value for value in manifest_fields if isinstance(value, dict)]
    if len(manifest_fields) != 1:
        raise SmokeFailure("3.0.1 Client platform manifest metadata is missing or ambiguous")
    manifest = manifest_fields[0]
    config = manifest.get("config") or {}
    if config.get("mediaType") not in {
        "application/vnd.oci.image.config.v1+json",
        "application/vnd.docker.container.image.v1+json",
    }:
        raise SmokeFailure("3.0.1 Client config media type is unsupported")
    if (descriptor.get("digest") != expected["amd64_manifest_digest"]
            or config.get("digest") != expected["config_id"]):
        raise SmokeFailure("3.0.1 Client platform manifest/config identity differs from the trusted contract")
    return {
        "index_digest": expected["index_digest"],
        "amd64_manifest_digest": descriptor["digest"],
        "config_id": config["digest"],
        "platform": "linux/amd64",
    }


def _docker_image_store():
    version = _run(
        ["docker", "version", "--format", "{{.Server.Version}}"],
        operation="read Docker Engine version",
    ).stdout.strip()
    if not version:
        raise SmokeFailure("Docker Engine version metadata is missing")
    driver = _run(
        ["docker", "info", "--format", "{{.Driver}}"],
        operation="read Docker image storage driver",
    ).stdout.strip()
    status = _docker_json("info", "--format", "{{json .DriverStatus}}", operation="read Docker image-store metadata")
    driver_type = None
    if isinstance(status, list):
        for item in status:
            if isinstance(item, list) and len(item) == 2 and item[0] == "driver-type":
                driver_type = item[1]
    if driver_type == "io.containerd.snapshotter.v1":
        store_type = "containerd"
    elif driver_type is None and driver in {
        "aufs", "btrfs", "devicemapper", "overlay", "overlay2", "zfs", "vfs",
    }:
        store_type = "classic"
    else:
        raise SmokeFailure("Docker image store type is unknown or unsupported")
    return {"engine_version": version, "driver": driver, "driver_type": driver_type, "store_type": store_type}


def _saved_image_config_digest(image, store_type="containerd"):
    """Hash the config JSON in the exact platform image exported by Docker."""
    with tempfile.TemporaryDirectory(prefix="hardwarestatus-fixed-client-") as directory:
        archive_path = Path(directory) / "client-image.tar"
        command = ["docker", "image", "save"]
        if store_type != "classic":
            command.extend(["--platform", "linux/amd64"])
        command.extend(["--output", str(archive_path), image])
        _run(
            command,
            timeout=300,
            operation="export the locally loaded fixed Client platform image",
        )
        try:
            with tarfile.open(archive_path, mode="r:*") as archive:
                manifest_member = archive.getmember("manifest.json")
                manifest_file = archive.extractfile(manifest_member)
                if manifest_file is None:
                    raise SmokeFailure("saved Client image has no readable manifest")
                manifest = json.load(manifest_file)
                if not isinstance(manifest, list) or len(manifest) != 1:
                    raise SmokeFailure("saved Client image did not contain exactly one platform image")
                config_path = manifest[0].get("Config") if isinstance(manifest[0], dict) else None
                safe_path = PurePosixPath(config_path) if isinstance(config_path, str) else None
                if (safe_path is None or safe_path.is_absolute()
                        or ".." in safe_path.parts or not safe_path.parts):
                    raise SmokeFailure("saved Client image config path is missing or unsafe")
                config_member = archive.getmember(config_path)
                if not config_member.isfile():
                    raise SmokeFailure("saved Client image config blob is not a regular file")
                config_file = archive.extractfile(config_member)
                if config_file is None:
                    raise SmokeFailure("saved Client image config blob is unreadable")
                digest = hashlib.sha256()
                for chunk in iter(lambda: config_file.read(1024 * 1024), b""):
                    digest.update(chunk)
                return "sha256:" + digest.hexdigest()
        except (OSError, KeyError, json.JSONDecodeError, tarfile.TarError) as exc:
            raise SmokeFailure("saved Client image archive metadata is invalid") from exc


def _validate_fixed_3_0_1_local_identity(
    image, default_inspection, platform_inspection, store, registry_identity, saved_config_digest, expected=CLIENT_3_0_1,
):
    """Bind a local platform image to fixed index, manifest, and config identities."""
    if image != expected["image"]:
        raise SmokeFailure("3.0.1 local identity check requires the trusted immutable Client index")
    if (not isinstance(default_inspection, dict)
            or not isinstance(platform_inspection, dict)
            or not isinstance(store, dict)):
        raise SmokeFailure("local 3.0.1 Client identity metadata is missing")
    if registry_identity != {
        "index_digest": expected["index_digest"],
        "amd64_manifest_digest": expected["amd64_manifest_digest"],
        "config_id": expected["config_id"],
        "platform": "linux/amd64",
    }:
        raise SmokeFailure("3.0.1 Client Registry identity does not match the trusted chain")
    image_ids = []
    trusted_local_ids = {
        expected["index_digest"], expected["amd64_manifest_digest"], expected["config_id"],
    }
    for inspected_image in (default_inspection, platform_inspection):
        if inspected_image.get("Os") != "linux" or inspected_image.get("Architecture") != "amd64":
            raise SmokeFailure("locally inspected 3.0.1 Client platform is not linux/amd64")
        repo_digests = inspected_image.get("RepoDigests")
        if not isinstance(repo_digests, list) or expected["image"] not in repo_digests:
            raise SmokeFailure("locally inspected 3.0.1 Client is not bound to the trusted Registry index")
        image_id = inspected_image.get("Id")
        if image_id not in trusted_local_ids:
            raise SmokeFailure("local 3.0.1 Client Docker ID is outside the trusted identity chain")
        image_ids.append(image_id)
    default_descriptor = default_inspection.get("Descriptor")
    platform_descriptor = platform_inspection.get("Descriptor")
    if store["store_type"] == "classic":
        if any(image_id != expected["config_id"] for image_id in image_ids):
            raise SmokeFailure("classic Docker image store did not expose the trusted config ID")
        if default_descriptor is not None or platform_descriptor is not None:
            raise SmokeFailure("classic Docker image store returned unexpected descriptor metadata")
    elif store["store_type"] == "containerd":
        if not isinstance(default_descriptor, dict) or not isinstance(platform_descriptor, dict):
            raise SmokeFailure("containerd Docker image store omitted platform descriptor metadata")
        default_digest = default_descriptor.get("digest")
        if default_inspection.get("Id") != default_digest:
            raise SmokeFailure("containerd Docker default image ID conflicts with its descriptor")
        if default_digest == expected["index_digest"]:
            if default_descriptor.get("mediaType") not in {
                "application/vnd.oci.image.index.v1+json",
                "application/vnd.docker.distribution.manifest.list.v2+json",
            }:
                raise SmokeFailure("containerd Docker image index descriptor media type is unsupported")
        elif default_digest == expected["amd64_manifest_digest"]:
            default_platform = default_descriptor.get("platform")
            if (default_descriptor.get("mediaType") not in {
                    "application/vnd.oci.image.manifest.v1+json",
                    "application/vnd.docker.distribution.manifest.v2+json",
                }
                    or not isinstance(default_platform, dict)
                    or default_platform.get("os") != "linux"
                    or default_platform.get("architecture") != "amd64"
                    or default_platform.get("variant") not in (None, "")):
                raise SmokeFailure("containerd Docker default descriptor differs from the trusted platform image")
        else:
            raise SmokeFailure("containerd Docker default descriptor is outside the trusted identity chain")
        platform = platform_descriptor.get("platform")
        if (platform_descriptor.get("digest") != expected["amd64_manifest_digest"]
                or platform_inspection.get("Id") != platform_descriptor.get("digest")
                or platform_descriptor.get("mediaType") not in {
                    "application/vnd.oci.image.manifest.v1+json",
                    "application/vnd.docker.distribution.manifest.v2+json",
                }
                or not isinstance(platform, dict)
                or platform.get("os") != "linux"
                or platform.get("architecture") != "amd64"
                or platform.get("variant") not in (None, "")):
            raise SmokeFailure("containerd Docker image store platform descriptor differs from the trusted manifest")
    else:
        raise SmokeFailure("Docker image store type is unknown or unsupported")
    if saved_config_digest != expected["config_id"]:
        raise SmokeFailure("locally exported 3.0.1 Client config blob differs from the trusted contract")


def verify_fixed_3_0_1_client_identity(image, expected=CLIENT_3_0_1):
    """Verify the exact fixed Client in the active Docker store and Registry."""
    store = _docker_image_store()
    registry_identity = _verify_fixed_3_0_1_registry_identity(image, expected)
    default_inspection = _inspect_image(image)
    platform_inspection = _inspect_platform_image(image, "linux/amd64", store["store_type"])
    saved_config_digest = _saved_image_config_digest(image, store["store_type"])
    _validate_fixed_3_0_1_local_identity(
        image, default_inspection, platform_inspection, store, registry_identity, saved_config_digest, expected,
    )
    return {
        "engine_version": store["engine_version"],
        "storage_driver": store["driver"],
        "driver_type": store["driver_type"],
        "image_store_type": store["store_type"],
        "inspected_image": platform_inspection,
        "local_default_image_id": default_inspection["Id"],
        "local_platform_image_id": platform_inspection["Id"],
        "local_repo_digests": platform_inspection["RepoDigests"],
        "local_platform": "linux/amd64",
        "local_platform_manifest_digest": (platform_inspection.get("Descriptor") or {}).get("digest"),
        "local_config_blob_digest": saved_config_digest,
        "registry_index_digest": registry_identity["index_digest"],
        "registry_amd64_manifest_digest": registry_identity["amd64_manifest_digest"],
        "registry_config_digest": registry_identity["config_id"],
    }


def _create_smoke_network(name):
    # Explicit subnets support static addresses on older Docker Engines.
    probe = name + "-allocation"
    _run(["docker", "network", "create", "--internal", probe], operation="allocate isolated smoke subnet")
    try:
        data = _docker_json("network", "inspect", probe)[0]
        configs = (data.get("IPAM") or {}).get("Config") or []
        subnets = [ipaddress.ip_network(item["Subnet"], strict=False) for item in configs if item.get("Subnet")]
        ipv4 = [subnet for subnet in subnets if subnet.version == 4]
        if len(ipv4) != 1 or ipv4[0].num_addresses < 8:
            raise SmokeFailure("Docker did not allocate one usable isolated IPv4 subnet")
        subnet = str(ipv4[0])
        gateways = [item.get("Gateway") for item in configs if item.get("Subnet") == subnet]
        if len(gateways) != 1 or not gateways[0] or ipaddress.ip_address(gateways[0]) not in ipv4[0]:
            raise SmokeFailure("Docker did not allocate a valid isolated gateway")
        gateway = gateways[0]
    finally:
        _run(["docker", "network", "rm", probe], operation="release isolated smoke subnet allocation")
    # A concurrent allocation is rejected by Docker. Never reuse another network.
    _run(["docker", "network", "create", "--internal", "--subnet", subnet, "--gateway", gateway, name],
         operation="create isolated smoke network with explicit subnet")


def _network_addresses(network):
    network_data = _docker_json("network", "inspect", network)[0]
    configs = ((network_data.get("IPAM") or {}).get("Config") or [])
    if not configs or not configs[0].get("Subnet"):
        raise SmokeFailure("isolated Docker network has no IPv4 subnet")
    ipv4_config = next(
        (entry for entry in configs if ipaddress.ip_network(entry["Subnet"], strict=False).version == 4),
        None,
    )
    if ipv4_config is None:
        raise SmokeFailure("isolated Docker network has no IPv4 subnet")
    subnet = ipaddress.ip_network(ipv4_config["Subnet"], strict=False)
    gateway_text = ipv4_config.get("Gateway")
    if not gateway_text:
        raise SmokeFailure("isolated Docker subnet has no declared gateway")
    gateway = ipaddress.ip_address(gateway_text)
    hosts = []
    for address in subnet.hosts():
        if address != gateway:
            hosts.append(address)
        if len(hosts) == 2:
            break
    if len(hosts) < 2:
        raise SmokeFailure("isolated Docker subnet is too small")
    return str(hosts[0]), str(hosts[1])


def _create_test_documents(directory, device_id):
    token = secrets.token_urlsafe(32)
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        raise SmokeFailure("generated test token did not match Device v2 format")
    token_path = directory / "device-token"
    token_path.write_text(token + "\n", encoding="ascii")
    token_path.chmod(0o400)

    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    not_before = (now - dt.timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    not_after = (now + dt.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    digest = hashlib.sha256(token.encode("ascii")).hexdigest()
    _write_json(directory / "registry.json", {
        "version": 1,
        "defaults": {
            "default_device_id": device_id,
            "stale_seconds": 300,
            "offline_seconds": 900,
        },
        "devices": [{
            "id": device_id,
            "display_name": "CI isolated runtime smoke",
            "expected_fqdn": None,
            "enabled": True,
            "order": 1,
            "tags": ["ci", "synthetic"],
            "group": "ci-smoke",
            "ingestion": {
                "mode": "device_v2",
                "active_protocol": "device_v2",
                "cutover_not_after": None,
            },
        }],
    })
    _write_json(directory / "credentials.json", {
        "version": 1,
        "device_id": device_id,
        "algorithm": "sha256",
        "credentials": [{
            "id": "current",
            "digest": digest,
            "not_before": not_before,
            "not_after": not_after,
        }],
    })
    credentials = directory / "credentials"
    credentials.mkdir(mode=0o700)
    (credentials / (device_id + ".json")).write_bytes(
        (directory / "credentials.json").read_bytes()
    )
    (credentials / (device_id + ".json")).chmod(0o600)
    _write_json(directory / "legacy-mapping.json", {"version": 1, "mappings": []})
    return token_path


def _create_tls_material(directory):
    certificate_directory = directory / "proxy-certs"
    certificate_directory.mkdir(mode=0o700)
    certificate = certificate_directory / "server.crt"
    private_key = certificate_directory / "server.key"
    _run([
        "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
        "-days", "1", "-keyout", str(private_key), "-out", str(certificate),
        "-subj", "/CN=hardwarestatus-smoke-proxy",
        "-addext", "subjectAltName=DNS:hardwarestatus-smoke-proxy",
        "-addext", "basicConstraints=critical,CA:TRUE",
        "-addext", "keyUsage=critical,digitalSignature,keyEncipherment,keyCertSign",
        "-addext", "extendedKeyUsage=serverAuth",
    ], operation="create isolated smoke TLS certificate")
    certificate.chmod(0o644)
    private_key.chmod(0o600)
    proxy_config = directory / "default.conf"
    proxy_config.write_text(
        "server {\n"
        "  listen 8443 ssl;\n"
        "  server_name hardwarestatus-smoke-proxy;\n"
        "  ssl_certificate /etc/nginx/certs/server.crt;\n"
        "  ssl_certificate_key /etc/nginx/certs/server.key;\n"
        "  location / {\n"
        "    proxy_pass http://hardwarestatus-smoke-server:80;\n"
        "    proxy_set_header Host $host;\n"
        "    proxy_set_header X-Forwarded-Proto https;\n"
        "    proxy_set_header X-Forwarded-For $remote_addr;\n"
        "  }\n"
        "}\n",
        encoding="ascii",
    )
    proxy_config.chmod(0o644)
    return certificate, proxy_config, certificate_directory


def _container_state(name, *, operation="container status check"):
    item = _docker_json("inspect", name, operation=operation)[0]
    state = item.get("State") or {}
    return {
        "running": state.get("Running") is True,
        "restart_count": item.get("RestartCount"),
        "exit_code": state.get("ExitCode"),
        "health": ((state.get("Health") or {}).get("Status")),
    }


def _safe_client_exit_summary(name, state):
    """Expose only bounded, allowlisted diagnostics from a failed test Client."""
    summary = "exit_code=" + str(state.get("exit_code"))
    logs = _run(["docker", "logs", "--tail", "30", name], check=False, timeout=15)
    allowed = (
        re.compile(r"^Client configuration error: (invalid_device_v2_configuration)$"),
        re.compile(r"^device_v2 transport: ([a-z0-9_]{1,64})$"),
    )
    for line in (logs.stdout + "\n" + logs.stderr).splitlines():
        for pattern in allowed:
            match = pattern.fullmatch(line.strip())
            if match:
                summary += " diagnostic=" + match.group(1)
                return summary
    return summary


def _wait_for_server_health(name, timeout_seconds=60):
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        state = _container_state(name)
        if not state["running"]:
            raise SmokeFailure("isolated candidate Server exited before becoming healthy")
        if state["health"] == "healthy":
            return
        time.sleep(2)
    raise SmokeFailure("isolated candidate Server health timed out")


def _server_stats(server_name, *, operation="isolated Server stats probe"):
    result = _run([
        "docker", "exec", server_name,
        "wget", "-q", "-O-", "http://127.0.0.1/json/stats.json",
    ], timeout=15, operation=operation)
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise SmokeFailure("isolated Server stats response was invalid JSON") from exc


def _copy_server_persistence_file(server_name, container_path, destination):
    _run(
        ["docker", "cp", server_name + ":" + container_path, str(destination)],
        timeout=30,
        operation="inspect isolated Server persistence artifact",
    )
    try:
        return json.loads(destination.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SmokeFailure("isolated Server persistence artifact was invalid") from exc


def _persistence_file_evidence(path):
    try:
        data = path.read_bytes()
        modified_ns = path.stat().st_mtime_ns
    except OSError as exc:
        raise SmokeFailure("isolated Server persistence evidence was unavailable") from exc
    return {
        "sha256": hashlib.sha256(data).hexdigest(),
        "mtime_ns": modified_ns,
    }


def _verify_persisted_smoke_report(server_name, directory, device_id):
    state_path = directory / "state-v2.json"
    state = _copy_server_persistence_file(server_name, "/app/data/state-v2.json", state_path)
    if not isinstance(state, dict) or state.get("version") != 2:
        raise SmokeFailure("isolated Server did not persist Device v2 state version 2")
    devices = state.get("devices")
    persisted = next((
        item for item in devices if isinstance(item, dict)
        and item.get("device_id") == device_id
    ), None) if isinstance(devices, list) else None
    if (
        not isinstance(persisted, dict)
        or persisted.get("protocol_mode") != "device_v2"
        or not isinstance(persisted.get("last_accepted_generation"), int)
        or persisted["last_accepted_generation"] < 1
        or not isinstance(persisted.get("last_seen"), str)
    ):
        raise SmokeFailure("isolated Server persistence lost the accepted Device v2 identity")

    stats_path = directory / "persisted-stats.json"
    stats = _copy_server_persistence_file(server_name, "/app/data/stats.json", stats_path)
    rows = stats.get("servers") if isinstance(stats, dict) else None
    row = next((
        item for item in rows if isinstance(item, dict)
        and item.get("device_id") == device_id
    ), None) if isinstance(rows, list) else None
    if not isinstance(row, dict) or row.get("protocol_mode") != "device_v2":
        raise SmokeFailure("isolated Server stats projection omitted the accepted device")
    return persisted["last_accepted_generation"], {
        "state": _persistence_file_evidence(state_path),
        "stats": _persistence_file_evidence(stats_path),
    }


def _wait_for_accepted_report(server_name, client_name, device_id, arguments):
    deadline = time.monotonic() + 150
    while time.monotonic() < deadline:
        state = _container_state(client_name, operation="candidate Client status check")
        if not state["running"] or state["restart_count"] != 0:
            raise SmokeFailure(
                "actual Client entrypoint exited or restarted ("
                + _safe_client_exit_summary(client_name, state)
                + ")"
            )
        snapshot = _server_stats(server_name)
        devices = snapshot.get("servers")
        if isinstance(devices, list):
            for device in devices:
                if not isinstance(device, dict) or device.get("device_id") != device_id:
                    continue
                build = device.get("client_build")
                if not isinstance(build, dict):
                    continue
                if (
                    device.get("protocol_mode") != "device_v2"
                    or device.get("stale") is not False
                    or build.get("version") != arguments.client_version
                    or build.get("revision") != arguments.client_source_sha
                    or build.get("protocol") != "device_v2"
                    or not device.get("collected_at")
                    or not device.get("received_at")
                ):
                    raise SmokeFailure("accepted report did not retain expected Device v2 provenance")
                return device
        time.sleep(2)
    raise SmokeFailure("actual Client report was not accepted before timeout")


def _wait_for_unifi_fixture_report(server_name, device_id, previous_received_at, arguments, scenario):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        snapshot = _server_stats(server_name)
        devices = snapshot.get("servers")
        if isinstance(devices, list):
            for device in devices:
                if not isinstance(device, dict) or device.get("device_id") != device_id:
                    continue
                if device.get("received_at") == previous_received_at:
                    break
                build = device.get("client_build")
                unifi = device.get("unifi")
                if (
                    device.get("protocol_mode") != "device_v2"
                    or device.get("stale") is not False
                    or not isinstance(build, dict)
                    or build.get("revision") != arguments.client_source_sha
                    or not isinstance(unifi, dict)
                ):
                    raise SmokeFailure("Server output did not retain the fixture Device v2 report")
                _verify_unifi_fixture_projection(unifi, scenario)
                return device
        time.sleep(1)
    raise SmokeFailure("isolated Server did not expose the accepted UniFi fixture report")


def _verify_unifi_fixture_projection(unifi, scenario):
    transport = unifi.get("transport") if isinstance(unifi.get("transport"), dict) else {}
    api = unifi.get("api") if isinstance(unifi.get("api"), dict) else {}
    endpoints = api.get("endpoints") if isinstance(api.get("endpoints"), list) else []
    target_identity = next(
        (item for item in endpoints if isinstance(item, dict) and item.get("name") == "target_identity"),
        None,
    )
    telemetry = api.get("telemetry") if isinstance(api.get("telemetry"), dict) else {}
    rps = unifi.get("rps") if isinstance(unifi.get("rps"), dict) else {}
    rps_devices = rps.get("devices") if isinstance(rps.get("devices"), list) else []
    ports = telemetry.get("ports") if isinstance(telemetry.get("ports"), list) else []
    rps_port_counts = [
        len(device.get("ports", [])) if isinstance(device, dict)
        and isinstance(device.get("ports"), list) else -1
        for device in rps_devices
    ]
    def safe_status(value):
        return value if isinstance(value, str) and value in {
            "available", "unavailable", "disabled", "not_collected",
            "not_observed", "partial",
        } else "other"

    # The supplied UDM SE snapshot is historical (older than UniFi's 180s
    # freshness window); its fresh Device v2 report must retain the data while
    # keeping the UniFi domain stale. The generated RC3 fixture is current.
    expected_stale = scenario == "udm-se"
    expected_api_status = "partial" if scenario == "udm-se" else "available"
    if (transport.get("status") != "available"
            or unifi.get("stale") is not expected_stale or api.get("status") != expected_api_status
            or len(rps_devices) != 1 or rps_port_counts != [6]):
        raise SmokeFailure(
            "Server UniFi fixture completeness mismatch: transport="
            + safe_status(transport.get("status"))
            + ", stale=" + ("true" if unifi.get("stale") is True else "false" if unifi.get("stale") is False else "other")
            + ", api=" + safe_status(api.get("status"))
            + ", rps_devices=" + str(len(rps_devices))
            + ", rps_port_counts=" + str(rps_port_counts[:8])
        )
    rps_device = rps_devices[0]
    if any(port.get("device_id") == rps_device.get("device_id") for port in ports if isinstance(port, dict)):
        raise SmokeFailure("RPS DC outputs leaked into Ethernet port records")
    if scenario == "ucg-max":
        promax = [port for port in ports if isinstance(port, dict) and port.get("device_id") == "fixture-promax24"]
        udw_ports = [port for port in ports if isinstance(port, dict) and port.get("model_id") == "UDW"]
        if (unifi.get("profile") != "ucg-max"
                or rps_device.get("total_output_power_w") != 101
                or len(promax) != 26
                or {port.get("model_id") for port in promax} != {"USW-Pro-Max-24-PoE"}
                or len(udw_ports) != 20
                or telemetry.get("port_summary", {}).get("poe_total_power_w") != 3.25):
            raise SmokeFailure("Server changed the RC3 RPS, UDW, or Pro Max 24 PoE projection")
        return
    if (unifi.get("profile") != "auto"
            or api.get("status") != "partial"
            or telemetry.get("identity") is not None
            or not isinstance(target_identity, dict)
            or target_identity.get("status") != "error"
            or target_identity.get("error", {}).get("code") != "api_target_identity_unresolved"
            or rps_device.get("total_output_power_w") != 126
            or rps.get("stale") is not True
            or "power_source" in rps_device):
        raise SmokeFailure("Server changed UDM SE unresolved-identity, source freshness, or same-snapshot RPS semantics")
    by_sku = {}
    keys = set()
    for port in ports:
        if not isinstance(port, dict):
            continue
        key = (port.get("device_id"), port.get("port_idx"))
        if key in keys:
            raise SmokeFailure("Server output contains a duplicate device/port key")
        keys.add(key)
        sku = port.get("model_id")
        if sku:
            by_sku[sku] = by_sku.get(sku, 0) + 1
    if any(by_sku.get(sku) != count for sku, count in (
        ("UDM-SE", 11), ("USW-Pro-HD-24", 28),
        ("USW-Pro-Max-24-PoE", 26),
    )):
        raise SmokeFailure("Server changed UDM SE or mixed-site physical port projection")
    mapped = {port.get("index"): port for port in rps_device["ports"]}
    for index, watts, model in (
        (3, 24, "UniFi Dream Machine PRO SE"),
        (5, 23, "USW Pro HD 24"),
        (6, 79, "USW Pro Max 24 PoE"),
    ):
        port = mapped.get(index, {})
        if port.get("measured_power_w") != watts or port.get("protected_device_model") != model:
            raise SmokeFailure("Server changed a same-snapshot RPS peer/power association")
    if (unifi.get("system", {}).get("cpu_temperature_c") != 48.2
            or unifi.get("system", {}).get("cpu_usage_percent") is not None
            or len(unifi.get("fans", [])) != 4
            or any(fan.get("supported") != "unknown" for fan in unifi.get("fans", []))
            or unifi.get("storage", {}).get("hdd", {}).get("present") != "unknown"):
        raise SmokeFailure("Server changed UDM SE generic observation/unknown capability semantics")


def _run_unifi_fixture_in_client_image(
    image, network_name, client_name, device_id, previous_received_at,
    secret_volume_name, client_env, fixture_directory, server_name, arguments,
    *, scenario, already_stopped=False,
):
    state = _container_state(client_name)
    if already_stopped:
        if state["running"]:
            raise SmokeFailure("previous fixture Client unexpectedly remains a running writer")
    else:
        if not state["running"] or state["restart_count"] != 0:
            raise SmokeFailure("normal Client must be stable before the fixture report phase")
        _run(
            ["docker", "stop", client_name], timeout=30,
            operation="stop Client before single-writer UniFi fixture",
        )
    if _container_state(client_name)["running"]:
        raise SmokeFailure("normal Client did not stop before the single fixture writer started")
    # Device v2 stores second-resolution collection timestamps. Ensure each
    # fixture report is newer than the report it replaces.
    time.sleep(2)
    root = Path(__file__).resolve().parents[1]
    helper = root / "scripts" / "client_image_unifi_fixture.py"
    fixture_name = "hardwarestatus-smoke-unifi-fixture-" + secrets.token_hex(5)
    mount_target = "/ci/unifi-fixtures"
    command = [
        "docker", "run", "--rm", "--name", fixture_name,
        "--network", network_name, "--read-only",
        "--security-opt", "no-new-privileges:true",
        "--tmpfs", "/tmp:size=32m,mode=1777,nosuid,nodev,noexec",
        "--mount", "type=volume,src=" + secret_volume_name + ",dst=/run/secrets,readonly",
        "--mount", "type=bind,src=" + str(helper) + ",dst=/ci/client_image_unifi_fixture.py,readonly",
        "--mount", "type=bind,src=" + str(fixture_directory) + ",dst=" + mount_target + ",readonly",
    ]
    for key, value in client_env.items():
        command.extend(["--env", key + "=" + value])
    command.extend([
        "--env", "PYTHONDONTWRITEBYTECODE=1",
        "--entrypoint", "python3", image,
        "/ci/client_image_unifi_fixture.py",
        "--fixture-directory", mount_target, "--scenario", scenario, "--send-report",
    ])
    operation = (
        "actual Client UDM SE fixture normalization/report"
        if scenario == "udm-se"
        else "actual Client UCG Max fixture normalization/report"
    )
    result = _run(command, timeout=90, operation=operation)
    scenario_prefix = "UDM_SE" if scenario == "udm-se" else "UNIFI"
    if (scenario_prefix + "_FIXTURE_REPORT=ACCEPTED") not in result.stdout:
        if scenario != "udm-se" or "UNIFI_FIXTURE_REPORT=ACCEPTED" not in result.stdout:
            raise SmokeFailure("actual Client image did not submit the sanitized UniFi fixture")
    if scenario == "ucg-max" and (
        "UNIFI_FIXTURE_NORMALIZATION=PASS" not in result.stdout
        or "UNIFI_RPS_OUTPUT_W=101.0" not in result.stdout
        or "UNIFI_PROMAX24_PORTS=26" not in result.stdout
    ):
        raise SmokeFailure("actual Client image RC3 fixture totals did not match bounded projections")
    if scenario == "udm-se" and (
        "UDM_SE_FIXTURE_NORMALIZATION=PASS" not in result.stdout
        or "UDM_SE_RPS_OUTPUT_W=126" not in result.stdout
        or "UDM_SE_ETHERNET_PORTS=11" not in result.stdout
        or "UDM_SE_PROMAX24_ETHERNET_PORTS=26" not in result.stdout
        or "UDM_SE_API_STATUS=partial" not in result.stdout
        or "UDM_SE_TARGET_IDENTITY=unresolved_as_expected" not in result.stdout
    ):
        raise SmokeFailure("actual Client image UDM SE fixture identity or site projection did not match the bounded contract")
    device = _wait_for_unifi_fixture_report(
        server_name, device_id, previous_received_at, arguments, scenario
    )
    _verify_unifi_frontend_render(device["unifi"], root, scenario)
    print("ACTUAL_IMAGE_UNIFI_FIXTURE=PASS")
    print("SERVER_CONTRACT_FIXTURE_REPORT=ACCEPTED")
    if scenario == "udm-se":
        print("SERVER_UDM_SE_RPS_OUTPUT_W=126")
        print("SERVER_UDM_SE_ETHERNET_PORTS=11")
        print("SERVER_UDM_SE_HDD_PRESENCE=unknown")
    else:
        print("SERVER_UNIFI_RPS_OUTPUT_W=101")
        print("SERVER_PROMAX24_ETHERNET_PORTS=26")
    print("FRONTEND_FIXTURE_RENDER=PASS")
    return device


def _verify_unifi_frontend_render(unifi, repository_root, scenario):
    if scenario == "udm-se":
        source = (
            "const app=require(" + json.dumps(str(repository_root / "web" / "js" / "app.js")) + ");\n"
            "let input=''; process.stdin.setEncoding('utf8');\n"
            "process.stdin.on('data',chunk=>input+=chunk);\n"
            "const check=(name,ok)=>{if(!ok){console.log('FRONTEND_ASSERTION_FAILED='+name);process.exitCode=1;}};\n"
            "process.stdin.on('end',()=>{const u=JSON.parse(input);"
            "const r=app.unifiRPSMarkup(u); const p=app.unifiPortTelemetryMarkup(u);"
            "const s=app.unifiStorageMarkup(u);"
            "check('rps-total-power',r.includes('126 W'));"
            "check('rps-output-6-numeric',r.includes('<td class=\"strong-cell\">6</td>'));"
            "check('udm-se-port-11',p.includes('Port 11'));"
            "check('promax24-port-26',p.includes('Port 26'));"
            "check('hdd-capability',s.includes('HDD'));"
            "check('unknown-hdd-presence',s.includes('未知'));"
            "check('rps-not-in-ethernet',!p.includes('USP RPS'));"
            "if(!process.exitCode) console.log('FRONTEND_RENDER=PASS');});\n"
        )
        result = _run(
            ["node", "-e", source], timeout=30,
            check=False,
            input_text=json.dumps(unifi, separators=(",", ":")),
            operation="render isolated UDM SE/RPS frontend fixture",
        )
        if result.returncode:
            failures = re.findall(
                r"^FRONTEND_ASSERTION_FAILED=([a-z0-9-]{1,64})$",
                result.stdout, re.MULTILINE,
            )
            if failures:
                raise SmokeFailure(
                    "UDM SE frontend fixture failed assertions: "
                    + ",".join(failures)
                )
            raise SmokeFailure("UDM SE frontend fixture runner failed without a classified assertion")
        if "FRONTEND_RENDER=PASS" not in result.stdout:
            raise SmokeFailure("frontend did not render the UDM SE/RPS/storage fixture")
        return
    source = (
        "const app=require(" + json.dumps(str(repository_root / "web" / "js" / "app.js")) + ");\n"
        "let input=''; process.stdin.setEncoding('utf8');\n"
        "process.stdin.on('data',chunk=>input+=chunk);\n"
        "const check=(name,ok)=>{if(!ok){console.log('FRONTEND_ASSERTION_FAILED='+name);process.exitCode=1;}};\n"
        "process.stdin.on('end',()=>{const u=JSON.parse(input);"
        "const r=app.unifiRPSMarkup(u); const p=app.unifiPortTelemetryMarkup(u);"
        "check('rps-total-power',r.includes('101 W'));"
        "check('rps-output-6-numeric',r.includes('<td class=\"strong-cell\">6</td>'));"
        "check('promax24-device-name',p.includes('Fixture Pro Max 24'));"
        "check('promax24-port-26',p.includes('Port 26'));"
        "check('rps-not-in-ethernet',!p.includes('rps-device-01'));"
        "if(!process.exitCode) console.log('FRONTEND_RENDER=PASS');});\n"
    )
    result = _run(
        ["node", "-e", source], timeout=30,
        check=False,
        input_text=json.dumps(unifi, separators=(",", ":")),
        operation="render isolated RPS/Pro Max frontend fixture",
    )
    if result.returncode:
        failures = re.findall(
            r"^FRONTEND_ASSERTION_FAILED=([a-z0-9-]{1,64})$",
            result.stdout, re.MULTILINE,
        )
        if failures:
            raise SmokeFailure(
                "RPS/Pro Max frontend fixture failed assertions: "
                + ",".join(failures)
            )
        raise SmokeFailure("RPS/Pro Max frontend fixture runner failed without a classified assertion")
    if "FRONTEND_RENDER=PASS" not in result.stdout:
        raise SmokeFailure("frontend did not render the Server-projected RPS and Pro Max fixture")


def _verify_catalog_in_client_image(image):
    code = (
        "from unifi_model_catalog import load_catalog, resolve_model; "
        "c=load_catalog(); "
        "p=resolve_model(c, 'USW Pro Max 24 PoE', kind='api_model'); "
        "r=resolve_model(c, 'USP RPS', kind='api_model'); "
        "assert p and p['canonical_sku']=='USW-Pro-Max-24-PoE'; "
        "assert r and r.get('schema_version')==2; "
        "print('catalog-v2-load=pass')"
    )
    _run([
        "docker", "run", "--rm", "--network", "none",
        "--entrypoint", "python3", image, "-c", code,
    ], timeout=120, operation="verify embedded Catalog in Client image")


def _inspect_client_runtime(image):
    code = r'''import importlib.metadata, json, pathlib, platform, psutil, re, ssl, subprocess, sys, yaml

def command(args):
    result = subprocess.run(args, capture_output=True, text=True, check=False)
    if result.returncode:
        if args[:2] == ["apk", "policy"] and len(args) == 3 and args[2] in packages.values():
            check_name = "apk-policy:" + args[2]
        elif args == ["apk", "info", "-vv"]:
            check_name = "apk-info"
        elif args == ["smartctl", "--version"]:
            check_name = "smartctl-version"
        elif args == ["ssh", "-V"]:
            check_name = "openssh-version"
        else:
            check_name = "runtime-command"
        print(json.dumps({"probe_error": check_name}))
        sys.exit(0)
    return (result.stdout + result.stderr).strip()

packages = {
    "ca-certificates": "ca-certificates",
    "python3": "python3",
    "py3-psutil": "py3-psutil",
    "py3-yaml": "py3-yaml",
    "iproute2": "iproute2",
    # Alpine's `procps` compatibility package is provided by procps-ng.
    "procps": "procps-ng",
    "smartmontools": "smartmontools",
    "util-linux": "util-linux",
    "openssh-client-default": "openssh-client-default",
}
manifest = command(["apk", "info", "-vv"]).splitlines()
installed = {}
for package, apk_name in packages.items():
    # APK names may have subpackages sharing the requested prefix (for example
    # iproute2-ss and python3-pyc). Match the versioned package record, whose
    # version separator is followed by a digit, rather than counting those
    # independently installed subpackages as duplicate base packages.
    package_prefix = re.compile(r"^" + re.escape(apk_name) + r"-[0-9]")
    matches = [
        line.strip() for line in manifest
        if package_prefix.match(line.strip())
    ]
    if len(matches) != 1:
        print(json.dumps({"probe_error": "apk-package-record:" + package}))
        sys.exit(0)
    installed[package] = matches[0]
apk_repositories = pathlib.Path("/etc/apk/repositories").read_text().splitlines()
smartctl = command(["smartctl", "--version"]).splitlines()[0]
ssh = command(["ssh", "-V"])
report = {
    "alpine_release": pathlib.Path("/etc/alpine-release").read_text().strip(),
    "architecture": platform.machine(),
    "python": platform.python_version(),
    "psutil": psutil.__version__,
    "pyyaml": yaml.__version__,
    "openssl": ssl.OPENSSL_VERSION,
    "tls_default_ca_file": ssl.get_default_verify_paths().cafile,
    "tls_default_ca_exists": pathlib.Path(ssl.get_default_verify_paths().cafile or "").is_file(),
    "smartctl": smartctl,
    "openssh": ssh,
    "apk_repositories": apk_repositories,
    "packages": installed,
}
print(json.dumps(report, sort_keys=True))
'''
    result = _run([
        "docker", "run", "--rm", "--network", "none",
        "--entrypoint", "python3", image, "-c", code,
    ], timeout=120, operation="Client image runtime inventory")
    try:
        report = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise SmokeFailure("Client image runtime inventory was not valid JSON") from exc
    if report.get("probe_error"):
        raise SmokeFailure(
            "Client runtime inventory check failed: "
            + str(report["probe_error"])
        )
    if report.get("alpine_release") != "3.24.4":
        raise SmokeFailure("Client image Alpine release does not match the pinned 3.24.4 runtime")
    if not re.fullmatch(r"3\.14\.[0-9]+", str(report.get("python", ""))):
        raise SmokeFailure("Client image does not run the pinned Python 3.14 line")
    if report.get("architecture") != "x86_64":
        raise SmokeFailure("Client image runtime architecture is not linux/amd64")
    if not report.get("tls_default_ca_exists"):
        raise SmokeFailure("Client image has no default TLS trust bundle")
    if not all(report.get("packages", {}).values()):
        raise SmokeFailure("Client image runtime package manifest is incomplete")
    repository_channels = []
    for repository in report.get("apk_repositories", []):
        match = re.search(r"/v3\.24/(main|community)/?$", repository)
        if not match:
            raise SmokeFailure("Client image contains a non-stable APK repository")
        repository_channels.append(match.group(1))
    if set(repository_channels) != {"main", "community"}:
        raise SmokeFailure("Client image does not configure both Alpine 3.24 stable repositories")
    return report


def _write_runtime_report(report, destination):
    if not destination:
        return
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _populate_client_secret_volume(image, client_secrets, volume_name):
    _run([
        "docker", "run", "--rm", "--network", "none",
        "--mount", "type=bind,src=" + str(client_secrets) + ",dst=/source,readonly",
        "--mount", "type=volume,src=" + volume_name + ",dst=/run/secrets",
        "--entrypoint", "sh", image, "-c",
        "cp /source/device-token /run/secrets/device-token && "
        "cp /source/device-token /run/secrets/hardwarestatus-device-token && "
        "cp /source/test-ca.crt /run/secrets/test-ca.crt && "
        "chmod 0400 /run/secrets/device-token && "
        "chmod 0400 /run/secrets/hardwarestatus-device-token && "
        "chmod 0600 /run/secrets/test-ca.crt",
    ], timeout=30, operation="initialize isolated Client secret volume")


def _wait_for_rc3_accepted_report(server_name, client_name, device_id, previous_received_at):
    deadline = time.monotonic() + 150
    while time.monotonic() < deadline:
        state = _container_state(
            client_name, operation="RC3 compatibility Client status check"
        )
        if not state["running"] or state["restart_count"] != 0:
            raise SmokeFailure(
                "RC3 Client entrypoint exited or restarted ("
                + _safe_client_exit_summary(client_name, state)
                + ")"
            )
        snapshot = _server_stats(
            server_name, operation="RC3 compatibility Server stats probe"
        )
        devices = snapshot.get("servers")
        if isinstance(devices, list):
            for device in devices:
                if not isinstance(device, dict) or device.get("device_id") != device_id:
                    continue
                if not _is_new_report(device, previous_received_at):
                    break
                build = device.get("client_build")
                unifi = device.get("unifi")
                mismatch = _rc3_report_contract_mismatch(device)
                if mismatch:
                    raise SmokeFailure(
                        "3.0 Server did not preserve the RC3 Client report contract: "
                        + mismatch
                    )
                return device
        time.sleep(2)
    raise SmokeFailure("3.0 Server did not accept an actual RC3 Client report")


def _is_new_report(device, previous_received_at):
    received_at = device.get("received_at") if isinstance(device, dict) else None
    return isinstance(received_at, str) and bool(received_at) and received_at != previous_received_at


def _rc3_report_contract_mismatch(device):
    build = device.get("client_build") if isinstance(device, dict) else None
    unifi = device.get("unifi") if isinstance(device, dict) else None
    profile = unifi.get("profile") if isinstance(unifi, dict) else None
    profile = profile if isinstance(profile, str) and profile in {
        "udw", "ucg-max", "auto", "unknown",
    } else "other"
    checks = {
        "mode": isinstance(device, dict) and device.get("protocol_mode") == "device_v2",
        "fresh_device": isinstance(device, dict) and device.get("stale") is False,
        "build_present": isinstance(build, dict),
        "version": isinstance(build, dict) and build.get("version") == "2.8",
        "revision": isinstance(build, dict) and build.get("revision") == "2060edf3963002236a6cc333b8f856ffffbae37c",
        "unifi_present": isinstance(unifi, dict),
        "profile": profile == "udw",
    }
    if all(checks.values()):
        return None
    return ", ".join(
        key + "=" + ("yes" if value else "no")
        for key, value in checks.items()
    ) + ", profile_value=" + profile


def _run_rc3_client_compatibility_smoke(
    image, network_name, client_name, device_id, secret_volume_name,
    proxy_ca_path, server_name, previous_received_at,
):
    state = _container_state(client_name)
    if state["running"]:
        raise SmokeFailure("3.0 Client must be stopped before the RC3 single-writer compatibility smoke")
    python_version = _run([
        "docker", "run", "--rm", "--network", "none",
        "--entrypoint", "python3", image, "--version",
    ], timeout=30, operation="RC3 Client runtime version check").stdout.strip()
    if not re.match(r"^Python 3\.8\.", python_version):
        raise SmokeFailure("pinned RC3 Client no longer uses the qualified Python 3.8 runtime")
    smartctl_version = _run([
        "docker", "run", "--rm", "--network", "none",
        "--entrypoint", "smartctl", image, "--version",
    ], timeout=30, operation="RC3 smartmontools version check").stdout.splitlines()[0].strip()

    legacy_id = "hardwarestatus-smoke-rc3-client-" + secrets.token_hex(5)
    # Device v2 stats are projected by Device ID; wait beyond second-resolution
    # timestamps so the old 3.0 report cannot satisfy the RC3 compatibility gate.
    time.sleep(2)
    config_path = proxy_ca_path.parent / "rc3-client-config.json"
    _write_json(config_path, {
        "schema_version": 1,
        "server": {
            "url": "https://hardwarestatus-smoke-proxy:8443",
            "verify_tls": True,
            "connect_timeout_seconds": 5,
            "read_timeout_seconds": 10,
            "ca_file": "/run/secrets/test-ca.crt",
        },
        "device": {
            "id": device_id,
            "display_name": "CI RC3 to 3.0 compatibility",
            "platform": "linux",
        },
        "collection": {"interval_seconds": 30},
        "collectors": {
            "hardware": {"enabled": True},
            "filesystem": {"enabled": False},
            "smart": {"enabled": False},
            "docker": {"enabled": False},
            "hermes": {"enabled": False},
            "lucky": {"enabled": False},
            "easytier": {"enabled": False},
            "unifi": {
                "enabled": True,
                "profile": "udw",
                "host": "192.0.2.250",
                "port": 22,
                "interval_seconds": 30,
                "ssh": {
                    "enabled": True,
                    "username": "root",
                    "password": "ci-only-not-a-credential",
                    "known_hosts": ["192.0.2.250 ssh-ed25519 AAAA"],
                    "port": 22,
                },
                "api": {"enabled": False},
            },
        },
    })
    created = []
    try:
        _run([
            "docker", "run", "--rm", "--network", "none",
            "--mount", "type=bind,src=" + str(config_path) + ",dst=/source/rc3-client-config.json,readonly",
            "--mount", "type=volume,src=" + secret_volume_name + ",dst=/run/secrets",
            "--entrypoint", "sh", image, "-c",
            "cp /source/rc3-client-config.json /run/secrets/rc3-client-config.json && "
            "chmod 0600 /run/secrets/rc3-client-config.json",
        ], timeout=30, operation="copy isolated RC3 configuration")
        created.append(legacy_id)
        _run([
            "docker", "run", "--detach", "--name", legacy_id,
            "--network", network_name,
            "--read-only",
            "--security-opt", "no-new-privileges:true",
            "--tmpfs", "/tmp:size=32m,mode=1777,nosuid,nodev,noexec",
            "--tmpfs", "/run/hardwarestatus:size=2m,mode=0700,nosuid,nodev,noexec",
            "--tmpfs", "/var/lib/hardwarestatus-client:size=16m,mode=0700,nosuid,nodev,noexec",
            "--mount", "type=volume,src=" + secret_volume_name + ",dst=/run/secrets,readonly",
            "--env", "HARDWARESTATUS_CONFIG_FILE=/run/secrets/rc3-client-config.json",
            "--env", "HERMES_EXPORT_ENABLED=false",
            image,
        ], timeout=30, operation="start isolated RC3 compatibility Client")
        device = _wait_for_rc3_accepted_report(
            server_name, legacy_id, device_id, previous_received_at
        )
        print("RC3_CLIENT_PYTHON=" + python_version)
        print("RC3_CLIENT_SMARTCTL=" + smartctl_version)
        print("RC3_CLIENT_TO_3_0_SERVER=PASS")
        print("RC3_CLIENT_REPORT_RECEIVED_AT=" + str(device.get("received_at")))
    finally:
        for name in reversed(created):
            _run(["docker", "rm", "--force", name], check=False, timeout=30)


def _preflight_client_runtime(image, secret_volume_name, client_env):
    code = "\n".join((
        "try:",
        "    from device_client_config import ClientMode, load_client_selection, load_custom_ca, load_device_token",
        "    from multi_device_contracts import ClientContractError",
        "    import runpy",
        "    selection = load_client_selection([])",
        "    assert selection.mode is ClientMode.DEVICE_V2",
        "    load_device_token(selection.device_v2.token_file)",
        "    load_custom_ca(selection.device_v2.ca_file)",
        "    client = runpy.run_path('/app/client-psutil.py', run_name='smoke_preflight')",
        "    client['_device_v2_extension_collector'](selection.device_v2, [])",
        "except Exception as exc:",
        "    from multi_device_contracts import ClientContractError",
        "    if isinstance(exc, ClientContractError):",
        "        print('CLIENT_PREFLIGHT_ERROR=' + str(exc))",
        "    else:",
        "        print('CLIENT_PREFLIGHT_ERROR=' + type(exc).__name__)",
        "    raise SystemExit(2)",
        "print('CLIENT_PREFLIGHT=PASS')",
    ))
    command = [
        "docker", "run", "--rm", "--network", "none", "--read-only",
        "--mount", "type=volume,src=" + secret_volume_name + ",dst=/run/secrets,readonly",
    ]
    for key, value in client_env.items():
        command.extend(["--env", key + "=" + value])
    command.extend(["--entrypoint", "python3", image, "-c", code])
    result = _run(
        command, check=False, timeout=30,
        operation="preflight isolated Client configuration",
    )
    if result.returncode != 0:
        diagnostic = next(
            (line.strip() for line in result.stdout.splitlines()
             if line.startswith("CLIENT_PREFLIGHT_ERROR=")),
            "CLIENT_PREFLIGHT_ERROR=unclassified",
        )
        raise SmokeFailure("actual Client configuration preflight failed: " + diagnostic)
    if "CLIENT_PREFLIGHT=PASS" not in result.stdout:
        raise SmokeFailure("actual Client configuration preflight returned no pass marker")


def run_smoke(arguments):
    server_image = _check_image(arguments.server_image, "server", arguments)
    if sum(bool(x) for x in (arguments.client_baseline_3_0, arguments.client_baseline_3_0_1, arguments.client_baseline_3_2, arguments.client_baseline_3_2_1)) > 1:
        raise SmokeFailure("only one fixed Client baseline may be selected")
    if arguments.client_baseline_3_0:
        if (arguments.client_image != BASELINE_3_0_CLIENT
                or arguments.client_version != "3.0"
                or arguments.client_source_sha != BASELINE_3_0_CLIENT_REVISION
                or arguments.catalog_revision != BASELINE_3_0_CATALOG_REVISION
                or arguments.catalog_sha256 != BASELINE_3_0_CATALOG_SHA256):
            raise SmokeFailure("server-only compatibility smoke must use the pinned production 3.0 Client and Catalog")
    fixed = (CLIENT_3_0_1 if arguments.client_baseline_3_0_1 else
             CLIENT_3_2 if arguments.client_baseline_3_2 else
             CLIENT_3_2_1 if arguments.client_baseline_3_2_1 else None)
    if fixed and (arguments.client_image != fixed["image"]
            or arguments.client_version != fixed["version"]
            or arguments.client_source_sha != fixed["revision"]
            or arguments.catalog_revision != fixed["catalog_revision"]
            or arguments.catalog_schema_version != fixed["catalog_schema_version"]
            or arguments.catalog_sha256 != fixed["catalog_sha256"]):
        raise SmokeFailure("compatibility smoke must use the trusted production Client and Catalog")
    if fixed:
        identity = verify_fixed_3_0_1_client_identity(arguments.client_image, fixed)
        client_image = _check_image(
            arguments.client_image, "client", arguments,
            inspected_image=identity["inspected_image"],
        )
        print("CLIENT_DOCKER_ENGINE=" + identity["engine_version"])
        print("CLIENT_DOCKER_IMAGE_STORE=" + identity["image_store_type"])
        print("CLIENT_DOCKER_STORAGE_DRIVER=" + identity["storage_driver"])
        print("CLIENT_DOCKER_DRIVER_TYPE=" + str(identity["driver_type"] or "classic"))
        print("CLIENT_LOCAL_DEFAULT_DOCKER_ID=" + identity["local_default_image_id"])
        print("CLIENT_LOCAL_PLATFORM_DOCKER_ID=" + identity["local_platform_image_id"])
        print("CLIENT_LOCAL_PLATFORM=" + identity["local_platform"])
        print("CLIENT_LOCAL_PLATFORM_MANIFEST=" + str(identity["local_platform_manifest_digest"] or "not-exposed-by-classic-store"))
        print("CLIENT_LOCAL_CONFIG_BLOB=" + identity["local_config_blob_digest"])
        print("CLIENT_REGISTRY_INDEX=" + identity["registry_index_digest"])
        print("CLIENT_REGISTRY_AMD64_MANIFEST=" + identity["registry_amd64_manifest_digest"])
        print("CLIENT_REGISTRY_CONFIG=" + identity["registry_config_digest"])
        print("CLIENT_IMAGE_IDENTITY=PASS")
    else:
        client_image = _check_image(arguments.client_image, "client", arguments)
    rc3_client_image = _check_rc3_client_image(arguments.rc3_client_image)
    if server_image.get("Id") == client_image.get("Id"):
        raise SmokeFailure("Server and Client images unexpectedly share one image identity")
    if rc3_client_image.get("Id") == client_image.get("Id"):
        raise SmokeFailure("RC3 and 3.0 Client image identities unexpectedly match")

    runtime_report = _inspect_client_runtime(arguments.client_image)
    _write_runtime_report(runtime_report, arguments.runtime_report)
    print("CLIENT_IMAGE_ALPINE=" + runtime_report["alpine_release"])
    print("CLIENT_IMAGE_PYTHON=" + runtime_report["python"])
    print("CLIENT_IMAGE_ARCH=" + runtime_report["architecture"])
    print("CLIENT_IMAGE_PSUTIL=" + runtime_report["psutil"])
    print("CLIENT_IMAGE_PYYAML=" + runtime_report["pyyaml"])
    print("CLIENT_IMAGE_SMARTCTL=" + runtime_report["smartctl"])
    print("CLIENT_IMAGE_OPENSSH=" + runtime_report["openssh"])
    print("CLIENT_IMAGE_TLS=" + runtime_report["openssl"])
    for package, version in sorted(runtime_report["packages"].items()):
        print("CLIENT_IMAGE_APK=" + package + ":" + version)
    print("CLIENT_IMAGE_APK_REPOSITORIES=" + ",".join(runtime_report["apk_repositories"]))
    _verify_catalog_in_client_image(arguments.client_image)

    suffix = secrets.token_hex(5)
    network_name = "hardwarestatus-smoke-net-" + suffix
    server_name = "hardwarestatus-smoke-server-" + suffix
    proxy_name = "hardwarestatus-smoke-proxy-" + suffix
    client_name = "hardwarestatus-smoke-client-" + suffix
    secret_volume_name = "hardwarestatus-smoke-secrets-" + suffix
    state_volume_name = "hardwarestatus-smoke-state-" + suffix
    device_id = "ci-smoke-" + suffix
    created = []
    network_created = False
    volumes_created = []
    with tempfile.TemporaryDirectory(prefix="hardwarestatus-client-smoke-") as raw_directory:
        directory = Path(raw_directory)
        token_path = _create_test_documents(directory, device_id)
        certificate, proxy_config, certificate_directory = _create_tls_material(directory)
        client_secrets = directory / "client-secrets"
        client_secrets.mkdir(mode=0o700)
        client_token = client_secrets / "device-token"
        client_token.write_bytes(token_path.read_bytes())
        client_token.chmod(0o400)
        client_ca = client_secrets / "test-ca.crt"
        client_ca.write_bytes(certificate.read_bytes())
        client_ca.chmod(0o600)
        try:
            for volume_name, purpose in (
                (secret_volume_name, "secret"),
                (state_volume_name, "persistent Server state"),
            ):
                _run(
                    ["docker", "volume", "create", volume_name],
                    operation="create isolated smoke " + purpose + " volume",
                )
                volumes_created.append(volume_name)
            _populate_client_secret_volume(
                arguments.client_image, client_secrets, secret_volume_name
            )
            _create_smoke_network(network_name)
            network_created = True
            server_ip, proxy_ip = _network_addresses(network_name)

            created.append(server_name)
            _run([
                "docker", "run", "--detach", "--name", server_name,
                "--read-only",
                "--security-opt", "no-new-privileges:true",
                "--tmpfs", "/tmp:size=16m,mode=1777,nosuid,nodev,noexec",
                "--mount", "type=volume,src=" + state_volume_name + ",dst=/app/data",
                "--network", network_name, "--ip", server_ip,
                "--network-alias", "hardwarestatus-smoke-server",
                "--mount", "type=bind,src=" + str(directory / "registry.json") + ",dst=/ci/registry.json,readonly",
                "--mount", "type=bind,src=" + str(directory / "legacy-mapping.json") + ",dst=/ci/legacy-mapping.json,readonly",
                "--mount", "type=bind,src=" + str(directory / "credentials") + ",dst=/ci/credentials,readonly",
                arguments.server_image,
                "--device-endpoint",
                "--device-registry=/ci/registry.json",
                "--device-credentials=/ci/credentials",
                "--legacy-device-mapping=/ci/legacy-mapping.json",
                "--device-trusted-proxy",
                "--device-trusted-proxy-cidrs=" + proxy_ip + "/32",
                "--config=/app/config/config.json",
                "--stats=/app/data/stats.json",
                "--state=/app/data/state-v2.json",
                "--web-dir=/app/web",
                "--http=:80",
                "--agent=127.0.0.1:35601",
            ], operation="start isolated candidate Server")
            _wait_for_server_health(server_name)

            created.append(proxy_name)
            _run([
                "docker", "run", "--detach", "--name", proxy_name,
                "--network", network_name, "--ip", proxy_ip,
                "--network-alias", "hardwarestatus-smoke-proxy",
                "--mount", "type=bind,src=" + str(proxy_config) + ",dst=/etc/nginx/conf.d/default.conf,readonly",
                "--mount", "type=bind,src=" + str(certificate_directory) + ",dst=/etc/nginx/certs,readonly",
                "nginx:1.27-alpine",
            ], operation="start isolated TLS proxy")
            client_env = {
                "HARDWARESTATUS_SERVER_URL": "https://hardwarestatus-smoke-proxy:8443",
                "HARDWARESTATUS_DEVICE_ID": device_id,
                "HARDWARESTATUS_DEVICE_NAME": "CI isolated runtime smoke",
                "HARDWARESTATUS_DEVICE_TOKEN_FILE": "/run/secrets/device-token",
                "HARDWARESTATUS_TLS_CA_FILE": "/run/secrets/test-ca.crt",
                "HARDWARESTATUS_COLLECTION_INTERVAL_SECONDS": "10",
                "HARDWARESTATUS_CONNECT_TIMEOUT_SECONDS": "5",
                "HARDWARESTATUS_READ_TIMEOUT_SECONDS": "10",
                "HARDWARESTATUS_CLIENT_VERSION": arguments.client_version,
                "HARDWARESTATUS_CLIENT_REVISION": arguments.client_source_sha,
                "HARDWARESTATUS_CLIENT_PROTOCOL": "device_v2",
                "HERMES_EXPORT_ENABLED": "false",
            }
            _preflight_client_runtime(
                arguments.client_image, secret_volume_name, client_env
            )
            run_client = [
                "docker", "run", "--detach", "--name", client_name,
                "--network", network_name,
                "--read-only",
                "--security-opt", "no-new-privileges:true",
                "--tmpfs", "/tmp:size=32m,mode=1777,nosuid,nodev,noexec",
                "--tmpfs", "/var/lib/hardwarestatus-client:size=16m,mode=0700",
                "--mount", "type=volume,src=" + secret_volume_name + ",dst=/run/secrets,readonly",
            ]
            for key, value in client_env.items():
                run_client.extend(["--env", key + "=" + value])
            run_client.append(arguments.client_image)
            created.append(client_name)
            _run(run_client, operation="start isolated candidate Client")

            device = _wait_for_accepted_report(
                server_name, client_name, device_id, arguments
            )
            time.sleep(3)
            state = _container_state(client_name)
            if not state["running"] or state["restart_count"] != 0:
                raise SmokeFailure(
                    "Client did not remain healthy after its first report ("
                    + _safe_client_exit_summary(client_name, state)
                    + ")"
                )
            fixture_device = _run_unifi_fixture_in_client_image(
                arguments.client_image, network_name, client_name, device_id,
                device.get("received_at"), secret_volume_name, client_env,
                ROOT / "clients" / "unifi_fixtures", server_name, arguments,
                scenario="ucg-max",
            )
            fixture_device = _run_unifi_fixture_in_client_image(
                arguments.client_image, network_name, client_name, device_id,
                fixture_device.get("received_at"), secret_volume_name, client_env,
                ROOT / "reports" / "udm-se-discovery" / "sanitized", server_name, arguments,
                scenario="udm-se", already_stopped=True,
            )
            _run_rc3_client_compatibility_smoke(
                arguments.rc3_client_image, network_name, client_name, device_id,
                secret_volume_name, certificate, server_name,
                fixture_device.get("received_at"),
            )
            generation_before_restart, evidence_before_restart = _verify_persisted_smoke_report(
                server_name, directory, device_id,
            )
            _run(
                ["docker", "restart", server_name],
                timeout=30,
                operation="restart isolated Server with retained state volume",
            )
            _wait_for_server_health(server_name)
            recovered = _server_stats(
                server_name, operation="verify Server stats after persistent recovery",
            )
            recovered_rows = recovered.get("servers") if isinstance(recovered, dict) else None
            recovered_row = next((
                item for item in recovered_rows if isinstance(item, dict)
                and item.get("device_id") == device_id
            ), None) if isinstance(recovered_rows, list) else None
            generation_after_restart, evidence_after_restart = _verify_persisted_smoke_report(
                server_name, directory, device_id,
            )
            if (
                not isinstance(recovered_row, dict)
                or recovered_row.get("protocol_mode") != "device_v2"
                or generation_after_restart < generation_before_restart
            ):
                raise SmokeFailure("Server restart did not recover the accepted Device v2 state")
            print("CLIENT_IMAGE_SMOKE=PASS")
            print("DEVICE_V2_REPORT=ACCEPTED")
            print("DEVICE_ID=" + device_id)
            print("COLLECTED_AT=" + str(device["collected_at"]))
            print("RECEIVED_AT=" + str(device["received_at"]))
            print("ENTRYPOINT_CLIENT_RESTART_COUNT=0")
            print("ACTUAL_IMAGE_UDM_SE_FIXTURE=PASS")
            print("SERVER_UDM_SE_RPS_OUTPUT_W=126")
            print("SERVER_READ_ONLY_ROOT_PERSISTENCE=PASS")
            print("SERVER_WRITABLE_STATE_VOLUME=PASS")
            print("SERVER_DEVICE_V2_RESTART_RECOVERY=PASS")
            print("SERVER_PERSISTED_GENERATION=" + str(generation_after_restart))
            for key in ("state", "stats"):
                before = evidence_before_restart[key]
                after = evidence_after_restart[key]
                print("SERVER_PERSISTENCE_" + key.upper() + "_SHA256_BEFORE=" + before["sha256"])
                print("SERVER_PERSISTENCE_" + key.upper() + "_SHA256_AFTER=" + after["sha256"])
                print("SERVER_PERSISTENCE_" + key.upper() + "_MTIME_NS_BEFORE=" + str(before["mtime_ns"]))
                print("SERVER_PERSISTENCE_" + key.upper() + "_MTIME_NS_AFTER=" + str(after["mtime_ns"]))
        finally:
            for name in reversed(created):
                _run(["docker", "rm", "--force", name], check=False, timeout=30)
            if network_created:
                _run(["docker", "network", "rm", network_name], check=False, timeout=30)
            for volume_name in reversed(volumes_created):
                _run(["docker", "volume", "rm", volume_name], check=False, timeout=30)


def parse_args(argv):
    parser = argparse.ArgumentParser()
    parser.add_argument("--server-image", required=True)
    parser.add_argument("--client-image", required=True)
    parser.add_argument("--rc3-client-image", required=True)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--client-version")
    parser.add_argument("--client-source-sha")
    baseline_group = parser.add_mutually_exclusive_group()
    baseline_group.add_argument("--client-baseline-3-0", action="store_true")
    baseline_group.add_argument("--client-baseline-3-0-1", action="store_true")
    baseline_group.add_argument("--client-baseline-3-2", action="store_true")
    baseline_group.add_argument("--client-baseline-3-2-1", action="store_true")
    parser.add_argument("--catalog-revision", required=True)
    parser.add_argument("--catalog-schema-version", required=True, type=int)
    parser.add_argument("--catalog-sha256", required=True)
    parser.add_argument("--runtime-report")
    arguments = parser.parse_args(argv)
    if not re.fullmatch(r"[0-9a-f]{40}", arguments.source_sha):
        parser.error("--source-sha must be a full lowercase Git SHA")
    if not re.fullmatch(r"[0-9a-f]{40}", arguments.catalog_revision):
        parser.error("--catalog-revision must be a full lowercase Git SHA")
    if not re.fullmatch(r"[0-9a-f]{64}", arguments.catalog_sha256):
        parser.error("--catalog-sha256 must be a full lowercase SHA-256")
    arguments.client_version = arguments.client_version or arguments.version
    arguments.client_source_sha = arguments.client_source_sha or arguments.source_sha
    if not re.fullmatch(r"[0-9a-f]{40}", arguments.client_source_sha):
        parser.error("--client-source-sha must be a full lowercase Git SHA")
    return arguments


def main(argv=None):
    try:
        run_smoke(parse_args(sys.argv[1:] if argv is None else argv))
    except (SmokeFailure, OSError, subprocess.TimeoutExpired) as exc:
        print("CLIENT_IMAGE_SMOKE=FAIL: " + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
