"""Strict V1 profile loading without a third-party JSON-schema package."""
import json
import copy
import re
from pathlib import Path
from unifi_source_registry import KNOWN_SOURCES, CORE_SOURCES

REQUIRED_ROOT_KEYS = {"schema_version", "profile_id", "platform", "generic", "diagnostics", "health_policy"}
OPTIONAL_ROOT_KEYS = set()
GENERIC_KEYS = {"cpu_temperature", "cpu_usage", "memory", "uptime", "load_average"}
PROFILE_HINT_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
GENERIC_PROFILE_ID = "generic"

# Adapters are selected only after a verified runtime Catalog resolution.
# Their values are fixed code policy, not configuration-controlled sources.
ADAPTERS_BY_CANONICAL_SKU = {
    "UDW": {"expected_hwmon_name": None, "hardware_cache": True, "ssd_filesystem": True},
    "UCG-Max": {"expected_hwmon_name": "lm63", "hardware_cache": False, "ssd_filesystem": False},
    # UDM SE uses the same fixed /ssd1 filesystem source as UDW. Its
    # Catalog identity, not the configured profile hint, enables this probe.
    "UDM-SE": {"expected_hwmon_name": None, "hardware_cache": False, "ssd_filesystem": True},
}

class ProfileError(ValueError):
    pass

def _require_source(node, name):
    if not isinstance(node, dict) or set(node) - {"source", "primary", "formula", "health_affecting", "zones", "expected_name"}:
        raise ProfileError(f"invalid source definition: {name}")
    source = node.get("source")
    if source not in KNOWN_SOURCES:
        raise ProfileError(f"unknown source: {source!r}")
    return source

def validate_profile(profile):
    if (not isinstance(profile, dict) or not REQUIRED_ROOT_KEYS <= set(profile)
            or set(profile) - REQUIRED_ROOT_KEYS - OPTIONAL_ROOT_KEYS):
        raise ProfileError("unexpected or missing root profile fields")
    if profile.get("schema_version") != 1:
        raise ProfileError("unsupported schema_version")
    profile_id = profile.get("profile_id")
    if not isinstance(profile_id, str) or not profile_id or not all(c.islower() or c.isdigit() or c == "-" for c in profile_id):
        raise ProfileError("invalid profile_id")
    if profile.get("platform") != "unifi_console":
        raise ProfileError("unknown platform")
    generic = profile["generic"]
    if not isinstance(generic, dict) or set(generic) != GENERIC_KEYS:
        raise ProfileError("invalid generic fields")
    for name, node in generic.items():
        if _require_source(node, name) not in CORE_SOURCES:
            raise ProfileError(f"non-core generic source: {name}")
    diagnostics = profile["diagnostics"]
    if not isinstance(diagnostics, dict):
        raise ProfileError("invalid diagnostics")
    for name, node in diagnostics.items():
        _require_source(node, name)
        if node.get("health_affecting") is not False:
            raise ProfileError("diagnostics must be non-health-affecting in V1")
    policy = profile["health_policy"]
    if not isinstance(policy, dict) or set(policy) != {"optional_diagnostics_affect_health", "zero_rpm_is_failure_when_present"} or any(not isinstance(v, bool) for v in policy.values()):
        raise ProfileError("invalid health policy")
    return profile

def load_profile(directory, profile_hint):
    """Load the fixed generic strategy; input is a display/config hint only."""
    if (not isinstance(profile_hint, str) or not profile_hint or len(profile_hint) > 64
            or not PROFILE_HINT_RE.fullmatch(profile_hint)):
        raise ProfileError("invalid_profile_hint")
    path = Path(directory) / f"{GENERIC_PROFILE_ID}.json"
    if not path.is_file():
        raise ProfileError("generic_strategy_unavailable")
    profile = validate_profile(json.loads(path.read_text(encoding="utf-8")))
    result = copy.deepcopy(profile)
    result["profile_hint"] = profile_hint
    return result


def adapter_for_model(model):
    """Return a detached, fixed adapter only for a Catalog-resolved model."""
    if not isinstance(model, dict):
        return None
    adapter = ADAPTERS_BY_CANONICAL_SKU.get(model.get("canonical_sku"))
    return copy.deepcopy(adapter) if adapter is not None else None
