#!/usr/bin/env python3
"""Verify the fixed 3.0.1 Client identity in the active Docker image store."""

from __future__ import annotations

import sys

from client_compatibility_contract import CLIENT_3_0_1
from client_image_smoke import SmokeFailure, verify_fixed_3_0_1_client_identity


def main() -> int:
    try:
        identity = verify_fixed_3_0_1_client_identity(CLIENT_3_0_1["image"])
    except (SmokeFailure, OSError) as exc:
        print("FIXED_3_0_1_CLIENT_IDENTITY=FAIL: " + str(exc), file=sys.stderr)
        return 1
    print("DOCKER_ENGINE=" + identity["engine_version"])
    print("DOCKER_IMAGE_STORE=" + identity["image_store_type"])
    print("DOCKER_STORAGE_DRIVER=" + identity["storage_driver"])
    print("DOCKER_DRIVER_TYPE=" + str(identity["driver_type"] or "classic"))
    print("LOCAL_DEFAULT_IMAGE_ID=" + identity["local_default_image_id"])
    print("LOCAL_PLATFORM_IMAGE_ID=" + identity["local_platform_image_id"])
    print("LOCAL_PLATFORM=" + identity["local_platform"])
    print("LOCAL_PLATFORM_MANIFEST=" + str(identity["local_platform_manifest_digest"] or "not-exposed-by-classic-store"))
    print("LOCAL_CONFIG_BLOB=" + identity["local_config_blob_digest"])
    print("REGISTRY_INDEX=" + identity["registry_index_digest"])
    print("REGISTRY_AMD64_MANIFEST=" + identity["registry_amd64_manifest_digest"])
    print("REGISTRY_CONFIG=" + identity["registry_config_digest"])
    print("FIXED_3_0_1_CLIENT_IDENTITY=PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
