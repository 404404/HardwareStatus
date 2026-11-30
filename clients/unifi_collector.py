"""UniFi domain adapter for the HardwareStatus host extension lifecycle."""
from __future__ import annotations

import copy
from pathlib import Path

from unifi_normalizer import normalize
from unifi_model_catalog import MODEL_DIRECTORY, load_catalog, project_static_capabilities, resolve_model
from unifi_profile_loader import ProfileError, adapter_for_model, load_profile
from unifi_raw_collector import RawCollector
from unifi_api import UniFiAPICollector, api_disabled

PROFILE_DIRECTORY = Path(__file__).with_name("unifi_profiles")
MODEL_CATALOG = load_catalog(MODEL_DIRECTORY)


def not_configured_unifi():
    return {
        "configured": False, "profile": None,
        "transport": {"status": "disabled", "last_attempt": None, "last_success": None},
        "api": api_disabled(),
        "system": None, "fans": [], "power_supplies": [],
        "storage": {
            "emmc": {"supported": "unknown", "present": "unknown", "observed": False, "capacity_bytes": None},
            "ssd": {"supported": "unknown", "present": "unknown", "observed": False, "capacity_bytes": None},
            "hdd": {"supported": "unknown", "present": "unknown", "observed": False, "capacity_bytes": None},
            "nvme": {"supported": "unknown", "present": "unknown", "observed": False, "capacity_bytes": None},
            "sata_ssd": {"supported": "unknown", "present": "unknown", "observed": False, "capacity_bytes": None},
            "tf": {"supported": "unknown", "present": "unknown", "observed": False, "capacity_bytes": None},
        },
        "diagnostics": {"collection_status": "not_collected", "ignored_observations": []},
        "updated_at": None, "stale": False, "error": None,
    }


def not_collected_unifi(profile_hint):
    result = not_configured_unifi()
    result.update({
        "configured": True, "profile": profile_hint,
        "transport": {"status": "not_collected", "last_attempt": None, "last_success": None},
        "stale": True,
        "error": {"code": "not_collected", "message": "UniFi telemetry has not been collected", "source": "unifi", "retryable": True, "http_status": None},
    })
    return result


def _runtime_model_from_api(api):
    """Resolve static capabilities only from the API's verified runtime model."""
    if not isinstance(api, dict):
        return None
    telemetry = api.get("telemetry")
    identity = telemetry.get("identity") if isinstance(telemetry, dict) else None
    runtime_model = identity.get("model") if isinstance(identity, dict) else None
    return project_static_capabilities(resolve_model(MODEL_CATALOG, runtime_model, kind="api_model"))


def _public(payload):
    result = copy.deepcopy(payload)
    result.pop("_cpu_baseline", None)
    result["configured"] = True
    return result


class UniFiDomainCollector:
    def __init__(self, config, *, raw_collector=None):
        self.config = config
        try:
            self.profile = load_profile(
                PROFILE_DIRECTORY,
                getattr(config, "profile_hint", getattr(config, "profile_id", "auto")),
            )
        except ProfileError as exc:
            raise ValueError("invalid_profile_hint") from exc
        # Configured hints select no file or adapter. Every device gets the
        # fixed generic strategy; optional adapters are selected only after
        # runtime API identity resolves through the pinned Catalog.
        self.model = None
        self.adapter = None
        self.raw_collector = raw_collector or RawCollector(config)
        api_config = getattr(config, "api", None)
        self.api_collector = UniFiAPICollector(api_config, ssh_target_host=config.host) if api_config is not None and getattr(api_config, "enabled", False) else None
        self.previous = None

    def collect(self):
        profile_hint = getattr(self.config, "profile_hint", getattr(self.config, "profile_id", "auto"))
        raw = self.raw_collector.collect()
        if self.api_collector is not None:
            ssh_identity = raw.get("ssh_identity") if raw.get("transport", {}).get("ok") is True else None
            api = self.api_collector.collect(ssh_identity=ssh_identity)
        else:
            api = api_disabled()
        self.model = _runtime_model_from_api(api)
        self.adapter = adapter_for_model(self.model)
        # Diagnostics are a fixed, read-only second pass.  They are kept
        # optional so a cache/sensor failure cannot invalidate core SSH data.
        if raw.get("transport", {}).get("ok") is True:
            try:
                raw["diagnostics"] = self.raw_collector.diagnostics(
                    expected_hwmon_name=self.adapter.get("expected_hwmon_name") if self.adapter else None
                )
            except Exception:
                raw["diagnostics"] = {"collection_status": "unavailable"}
        else:
            raw["diagnostics"] = {"collection_status": "unavailable"}
        if self.adapter and not self.adapter.get("hardware_cache"):
            raw.setdefault("diagnostics", {})["hardware_cache"] = None
            raw["diagnostics"]["hardware_cache_status"] = "unavailable"
        if self.adapter and self.adapter.get("ssd_filesystem") and raw.get("transport", {}).get("ok") is True:
            raw["filesystem"] = self.raw_collector.filesystem()
        raw["api"] = api
        try:
            normalized = normalize(self.profile, raw, self.previous, self.model, profile_hint=profile_hint)
        except ValueError:
            raw = {"collected_at": raw.get("collected_at"), "transport": {"ok": False, "error": "parse_failure"}}
            raw["api"] = api
            normalized = normalize(self.profile, raw, self.previous, self.model, profile_hint=profile_hint)
        public = _public(normalized)
        if not public["stale"]:
            self.previous = copy.deepcopy(public)
            self.previous["_cpu_baseline"] = normalized["_cpu_baseline"]
        return public
