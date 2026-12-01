"""Bounded, read-only UniFi Network API collector.

The API surface is deliberately fixed: configuration can select only a
file-backed key and a controller root; request paths and methods are not
caller supplied. SSH remains the source of generic host telemetry. API
responses are reduced to bounded, typed summaries before entering Device v2.
"""
from __future__ import annotations

import copy
import hashlib
import ipaddress
import json
import math
import os
import re
import ssl
import stat
import time
from datetime import datetime, timezone
from http.client import HTTPSConnection
from urllib.parse import quote, urlsplit

from unifi_model_catalog import MODEL_DIRECTORY, load_catalog, project_static_capabilities, resolve_model

API_ENDPOINTS = (
    ("info", "/proxy/network/integration/v1/info"),
    ("sites", "/proxy/network/integration/v1/sites"),
)
WAN_ENDPOINTS = (
    ("wan_official", "official"),
    ("wan_enriched", "supplemental_v2"),
    ("wan_isp_status", "supplemental_v2"),
    ("wan_load_balance", "supplemental_v2"),
    ("wan_load_balance_config", "supplemental_v2"),
    ("wan_slas", "supplemental_v2"),
    ("legacy_stat_health", "legacy"),
    ("legacy_stat_sysinfo", "legacy"),
)
REQUIRED_ENDPOINTS = frozenset({"info", "sites", "devices", "device_detail", "device_stats"})
SITE_RESOURCE_LIMIT = 32
API_ID_LIMIT = 128
MAX_RESPONSE_BYTES = 1 << 20
MAX_KEY_BYTES = 4096
MAX_API_ITEMS = 64
MAX_API_TEXT = 128
MAX_API_TEMPERATURES = 16
MAX_API_WANS = 16
MAX_API_UPLINKS = 32
MAX_UNIFI_PORTS_PER_DEVICE = 64
MAX_UNIFI_SITE_PORT_OBSERVATIONS = 256
MAX_API_LAG_MEMBERS = 64
MAX_API_LAGS = 16
MAX_API_TOPOLOGY_LINKS = 32
MAX_API_ANOMALIES = 16
API_COLLECTION_MAX_SECONDS = 30.0
MODEL_CATALOG = load_catalog(MODEL_DIRECTORY)


class APIError(RuntimeError):
    def __init__(self, code: str, *, status: int | None = None):
        super().__init__(code)
        self.code = code
        self.status = status


def _now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _safe_error(code: str):
    messages = {
        "api_configuration": "UniFi API configuration is invalid",
        "api_key_file_error": "UniFi API credential file is unavailable",
        "api_auth_failure": "UniFi API authentication failed",
        "api_tls_failure": "UniFi API TLS validation failed",
        "api_transport_failure": "UniFi API transport is unavailable",
        "api_timeout": "UniFi API request timed out",
        "api_http_error": "UniFi API returned an HTTP error",
        "api_parse_failure": "UniFi API response was not valid JSON",
        "api_normalization_failure": "UniFi API data could not be normalized",
        "api_endpoint_unsupported": "UniFi API endpoint is unsupported",
        "api_partial_failure": "UniFi API returned a partial observation",
        "api_site_ambiguity": "UniFi API site selection is ambiguous",
        "api_site_not_found": "UniFi API site selection found no match",
        "api_target_resolution": "UniFi API target device could not be resolved",
        "api_target_ambiguity": "UniFi API gateway identity is ambiguous",
        "api_target_identity_mismatch": "UniFi API gateway does not match the configured SSH target",
        "api_target_identity_unresolved": "UniFi API gateway could not be matched to the SSH-authenticated device",
        "api_site_reference_missing": "UniFi site internal reference is unavailable",
    }
    return {
        "code": code,
        "message": messages.get(code, "UniFi API is unavailable"),
        "source": "unifi-api",
        "retryable": code not in {"api_configuration", "api_key_file_error"},
        "http_status": None,
    }


def api_disabled():
    return {
        "enabled": False,
        "status": "disabled",
        "last_attempt": None,
        "last_success": None,
        "endpoints": [],
        "summary": None,
        "telemetry": None,
        "error": None,
    }


def _read_key(path: str) -> str:
    try:
        info = os.stat(path, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode) or info.st_mode & 0o077:
            raise APIError("api_key_file_error")
        if info.st_size <= 0 or info.st_size > MAX_KEY_BYTES:
            raise APIError("api_key_file_error")
        with open(path, "rb") as handle:
            value = handle.read(MAX_KEY_BYTES + 1)
    except APIError:
        raise
    except (OSError, ValueError) as exc:
        raise APIError("api_key_file_error") from exc
    if len(value) > MAX_KEY_BYTES:
        raise APIError("api_key_file_error")
    try:
        key = value.decode("ascii").strip()
    except UnicodeDecodeError as exc:
        raise APIError("api_key_file_error") from exc
    if not key or any(ch in key for ch in "\r\n"):
        raise APIError("api_key_file_error")
    return key


def _context(ca_file: str | None, tls_sha256: str | None = None):
    try:
        if ca_file:
            context = ssl.create_default_context(cafile=ca_file)
            # An explicit certificate pin is the deterministic identity check
            # for local controllers whose certificate SAN does not contain the
            # configured IP.  Keep CA validation when a CA is supplied, but
            # let the pin—not an automatic fallback—decide peer identity.
            if tls_sha256:
                context.check_hostname = False
            return context
        if tls_sha256:
            # Pin-only mode is explicit in configuration.  The peer certificate
            # is still required below and must match the exact SHA-256 pin.
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
            return context
        return ssl.create_default_context()
    except (OSError, ssl.SSLError) as exc:
        raise APIError("api_tls_failure") from exc


def _text(value):
    if isinstance(value, str) and value.strip():
        return value.strip()[:MAX_API_TEXT]
    return None


def _device_name(device):
    """Return the first valid observed device name from the shared API fields."""
    if not isinstance(device, dict):
        return None
    for key in ("name", "display_name", "displayName", "hostname", "label"):
        value = _text(device.get(key))
        if value is not None:
            return value
    return None


def _number(value, *, integer=False, minimum=0):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number) or number < minimum:
        return None
    if integer and number.is_integer():
        return int(number)
    return number


def _decimal(value, *, minimum=0):
    parsed = _number(value, minimum=minimum)
    if parsed is not None:
        return parsed
    if isinstance(value, str):
        try:
            number = float(value.strip())
        except ValueError:
            return None
        if math.isfinite(number) and number >= minimum:
            return number
    return None


def _counter(mapping, *keys):
    value = _first(mapping, *keys)
    parsed = _number(value, integer=True)
    if parsed is not None:
        return parsed
    if isinstance(value, str):
        try:
            number = float(value.strip())
        except ValueError:
            return None
        if math.isfinite(number) and number >= 0 and number.is_integer():
            return int(number)
    return None


def _boolean(value):
    return value if isinstance(value, bool) else None


def _first(mapping, *keys):
    if not isinstance(mapping, dict):
        return None
    for key in keys:
        value = mapping.get(key)
        if value is not None:
            return value
    return None


def _items(payload):
    """Return a bounded list from common direct/data/items API shapes."""
    value = payload
    if isinstance(value, dict):
        for key in ("data", "items", "results"):
            candidate = value.get(key)
            if isinstance(candidate, list):
                value = candidate
                break
            if isinstance(candidate, dict) and key == "data":
                value = candidate
                break
    if isinstance(value, dict):
        for key in ("items", "results"):
            candidate = value.get(key)
            if isinstance(candidate, list):
                value = candidate
                break
    if not isinstance(value, list):
        return []
    return [item for item in value[:MAX_API_ITEMS] if isinstance(item, dict)]


def _identifier(value):
    """Accept only bounded response identifiers for path construction."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value or len(value) > API_ID_LIMIT:
        return None
    if any(ord(char) < 0x20 or char in "/?#" for char in value):
        return None
    return value


def _site_records(payload):
    result = []
    for item in _items(payload)[:SITE_RESOURCE_LIMIT]:
        site_id = _identifier(item.get("id"))
        if not site_id:
            continue
        record = {"id": site_id}
        for output, keys in (
            ("internal_reference", ("internalReference", "internal_reference")),
            ("name", ("name", "displayName", "display_name")),
        ):
            value = _text(_first(item, *keys))
            if value:
                record[output] = value
        result.append(record)
    return result


def _resolve_site(payload, selector=None):
    sites = _site_records(payload)
    if selector is not None:
        selector = _identifier(selector)
        if selector is None:
            raise APIError("api_site_not_found")
        matches = [
            site for site in sites
            if selector.casefold() in {
                site["id"].casefold(),
                str(site.get("internal_reference", "")).casefold(),
                str(site.get("name", "")).casefold(),
            }
        ]
        if len(matches) != 1:
            raise APIError("api_site_ambiguity" if len(matches) > 1 else "api_site_not_found")
        return matches[0]
    if len(sites) == 1:
        return sites[0]
    if not sites:
        raise APIError("api_site_not_found")
    raise APIError("api_site_ambiguity")


def _normalized_token(value):
    return "".join(char for char in str(value or "").casefold() if char.isalnum())


def _target_device(devices, profile_id=None, *, target_host=None, ssh_identity=None):
    """Select a unique live gateway from observed role/Catalog identity.

    ``profile_id`` remains an ignored compatibility argument. Configured hints
    and device names are never evidence for target identity.
    """
    candidates = []
    explicit_gateway_roles = {"gateway", "console", "router", "security gateway"}
    for item in devices[:MAX_API_ITEMS]:
        if not isinstance(item, dict) or not _identifier(item.get("id")):
            continue
        role = str(_first(item, "role", "device_type", "deviceType", "type", "category") or "").strip().casefold()
        model_name = _text(_first(item, "model", "model_name", "modelName", "device_model"))
        catalog_model = resolve_model(MODEL_CATALOG, model_name, kind="api_model")
        is_gateway = role in explicit_gateway_roles or (
            catalog_model is not None and catalog_model.get("device_type") == "gateway"
        )
        state = _status_online(_first(item, "online", "is_online", "isOnline", "connected", "alive", "status", "state"))
        if is_gateway and state is not False:
            candidates.append((item, state))

    ssh_identity = ssh_identity if isinstance(ssh_identity, dict) else {}
    configured_address = _runtime_address(target_host)
    local_addresses = {
        address for value in ssh_identity.get("local_addresses", [])
        if (address := _runtime_address(value)) is not None
    }
    local_macs = {
        mac for value in ssh_identity.get("interface_macs", [])
        if (mac := _normalized_mac(value)) is not None
    }

    def candidate_address(item):
        return _runtime_address(_first(item, "management_ip", "managementIp", "ip_address", "ipAddress", "ip"))

    def candidate_mac(item):
        return _normalized_mac(_first(item, "mac", "mac_address", "macAddress", "hardware_address", "hardwareAddress"))

    # Collect independent positive identity proofs. A configured host may be
    # an SSH-side interface address while UniFi reports a different management
    # address; matching the API address to the authenticated SSH interface or
    # matching the controller MAC to an SSH interface still proves identity.
    proof_sets = []
    if configured_address is not None:
        proof_sets.append({id(item) for item, _ in candidates if candidate_address(item) == configured_address})
    if local_addresses:
        proof_sets.append({id(item) for item, _ in candidates if candidate_address(item) in local_addresses})
    if local_macs:
        proof_sets.append({id(item) for item, _ in candidates if candidate_mac(item) in local_macs})
    positive = [proof for proof in proof_sets if proof]
    if positive:
        matched_ids = set.intersection(*positive)
        if not matched_ids:
            raise APIError("api_target_identity_mismatch")
        matched = [item for item, _ in candidates if id(item) in matched_ids]
        if len(matched) == 1:
            return matched[0]
        raise APIError("api_target_ambiguity")

    # The configured SSH destination is not itself proof that the sole API
    # gateway is the same device. Without a positive cross-source match, keep
    # the API identity unresolved while retaining site-level observations.
    if target_host is not None:
        if len(candidates) > 1:
            raise APIError("api_target_ambiguity")
        raise APIError("api_target_identity_unresolved")
    online = [item for item, state in candidates if state is True]
    unknown_state = [item for item, state in candidates if state is None]
    if len(candidates) > 1 and online and unknown_state:
        raise APIError("api_target_ambiguity")
    if len(online) == 1:
        return online[0]
    if len(online) > 1:
        raise APIError("api_target_ambiguity")
    if len(unknown_state) == 1:
        return unknown_state[0]
    if len(unknown_state) > 1:
        raise APIError("api_target_ambiguity")
    raise APIError("api_target_resolution")


def _runtime_address(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return ipaddress.ip_address(value.strip())
    except ValueError:
        return None


def _normalized_mac(value):
    if not isinstance(value, str):
        return None
    normalized = re.sub(r"[:-]", "", value.strip())
    if len(normalized) != 12 or not re.fullmatch(r"[0-9a-fA-F]{12}", normalized):
        return None
    return normalized.lower()


def _target_detail_conflicts(target, detail):
    """Reject a detail response that identifies a different inventory device/model."""
    if not isinstance(target, dict) or not isinstance(detail, dict):
        return False
    inventory_id = _identifier(_first(target, "id", "device_id", "deviceId"))
    detail_id = _identifier(_first(detail, "id", "device_id", "deviceId"))
    if inventory_id and detail_id and inventory_id != detail_id:
        return True
    inventory_mac = _normalized_mac(_first(target, "mac", "mac_address", "macAddress", "hardware_address", "hardwareAddress"))
    detail_mac = _normalized_mac(_first(detail, "mac", "mac_address", "macAddress", "hardware_address", "hardwareAddress"))
    if inventory_mac and detail_mac and inventory_mac != detail_mac:
        return True
    inventory_serial = _normalized_token(_first(target, "serial", "serial_number", "serialNumber"))
    detail_serial = _normalized_token(_first(detail, "serial", "serial_number", "serialNumber"))
    if inventory_serial and detail_serial and inventory_serial != detail_serial:
        return True
    inventory_model = _text(_first(target, "model", "model_name", "modelName", "device_model"))
    detail_model = _text(_first(detail, "model", "model_name", "modelName", "device_model"))
    inventory_catalog = resolve_model(MODEL_CATALOG, inventory_model, kind="api_model")
    detail_catalog = resolve_model(MODEL_CATALOG, detail_model, kind="api_model")
    return bool(
        inventory_catalog and detail_catalog
        and inventory_catalog.get("canonical_sku") != detail_catalog.get("canonical_sku")
    )


def _site_path(site_id, resource, device_id=None, suffix=None):
    parts = ["/proxy/network/integration/v1/sites", quote(site_id, safe=""), resource]
    if device_id is not None:
        parts.append(quote(device_id, safe=""))
    if suffix:
        parts.append(suffix)
    return "/".join(parts)


def _v2_site_path(internal_reference, resource):
    """Build a v2 path only from the controller internalReference."""
    return "/proxy/network/v2/api/site/{}/{}".format(quote(internal_reference, safe=""), resource)


def _legacy_site_path(internal_reference, resource):
    return "/proxy/network/api/s/{}/{}".format(quote(internal_reference, safe=""), resource)


def _nested_records(mapping, *keys):
    if not isinstance(mapping, dict):
        return []
    for key in keys:
        value = mapping.get(key)
        records = _items(value)
        if records:
            return records
        if isinstance(value, dict):
            return [value]
    return []


def _summary(name: str, payload):
    if not isinstance(payload, (dict, list)):
        raise APIError("api_parse_failure")
    if name != "info":
        return None
    source = payload if isinstance(payload, dict) else {}
    result = {}
    for out, keys in (
        ("model", ("model", "model_name", "modelName", "device_model")),
        ("firmware", ("firmware", "firmware_version", "firmwareVersion", "os_version", "version")),
        ("application_version", ("application_version", "applicationVersion", "app_version", "appVersion")),
    ):
        value = _text(_first(source, *keys))
        if value:
            result[out] = value
    return result or None


def _identity(info, devices, target=None):
    source = info if isinstance(info, dict) else {}
    gateway = target if isinstance(target, dict) else {}
    result = {}
    target_id = _identifier(_first(gateway, "id", "device_id", "deviceId", "_id", "external_id"))
    exact_inventory = [
        item for item in (devices or [])[:MAX_API_ITEMS]
        if isinstance(item, dict)
        and target_id is not None
        and _identifier(_first(item, "id", "device_id", "deviceId", "_id", "external_id")) == target_id
    ]
    # A device label is an observed name only when it belongs to the
    # already-qualified target ID. Never borrow the controller-wide info name
    # or select another inventory row by model, address, or display text.
    observed_name = None
    if len(exact_inventory) == 1:
        observed_name = _device_name(exact_inventory[0])
    if observed_name is None and target_id is not None:
        observed_name = _device_name(gateway)
    if observed_name:
        result["display_name"] = observed_name
    aliases = {
        # Model identity is exclusively the selected gateway's runtime value.
        "model": (gateway, ("model", "model_name", "modelName", "device_model")),
        "firmware": (gateway, ("firmware", "firmware_version", "firmwareVersion", "os_version")),
        "status": (gateway, ("status", "state", "device_status")),
    }
    for output, (owner, keys) in aliases.items():
        value = _text(_first(owner, *keys))
        # Controller-wide info may describe the controller itself, not the
        # already-qualified gateway. It must never establish Catalog identity.
        if value is None and output != "model":
            value = _text(_first(source, *keys))
        if value:
            result[output] = value
    uptime = _number(_first(source, "uptime_seconds", "uptimeSeconds", "uptime"))
    if uptime is None:
        uptime = _number(_first(gateway, "uptime_seconds", "uptimeSeconds", "uptime"))
    if uptime is not None:
        result["uptime_seconds"] = uptime
    return result or None


def _controller(info, target=None):
    source = info if isinstance(info, dict) else {}
    detail = target if isinstance(target, dict) else {}
    result = {}
    for output, keys in (
        ("application_version", ("application_version", "applicationVersion", "app_version", "appVersion")),
        ("build", ("build", "build_number", "buildNumber")),
        ("state", ("controller_state", "controllerState", "state", "status")),
    ):
        value = _text(_first(source, *keys)) or _text(_first(detail, *keys))
        if value:
            result[output] = value
    update = _boolean(_first(source, "update_available", "updateAvailable"))
    if update is not None:
        result["update_available"] = update
    return result or None


def _status_online(value):
    if isinstance(value, bool):
        return value
    text = str(value or "").strip().lower()
    if text in {"online", "connected", "adopted", "up", "active"}:
        return True
    if text in {"offline", "disconnected", "down", "inactive", "error"}:
        return False
    return None


RPS_PORT_STATES = {
    "disconnected": "disconnected",
    "connecting": "connecting",
    "connected_standby": "connected_standby",
    "connected (standby)": "connected_standby",
    "connected standby": "connected_standby",
    "delivering_power": "delivering_power",
    "delivering power": "delivering_power",
    "power delivering": "delivering_power",
    "insufficient_power_availability": "insufficient_power",
    "insufficient power availability": "insufficient_power",
    "power_overload": "power_overload",
    "power overload": "power_overload",
    "psu_power_overload": "psu_power_overload",
    "psu power overload": "psu_power_overload",
    "disabled": "disabled",
}


def _rps_state(value):
    if not isinstance(value, str):
        return "unknown"
    token = " ".join(value.strip().casefold().replace("_", " ").split())
    return RPS_PORT_STATES.get(token, "unknown")


def _rps_peer_key(value):
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip().casefold()


def _rps_port_projection(port, devices, observed_at):
    index = _counter(port, "port_idx", "portIndex", "index")
    if index is None or index < 1 or index > 6:
        return None
    peer = port.get("peer") if isinstance(port.get("peer"), dict) else {}
    peer_key = _rps_peer_key(_first(peer, "mac", "macAddress"))
    peer_matches = [
        item for item in devices
        if peer_key is not None and peer_key == _rps_peer_key(_first(item, "macAddress", "mac", "hardwareAddress"))
    ]
    protected = peer_matches[0] if len(peer_matches) == 1 else None
    peer_status = "matched" if protected is not None else "ambiguous" if len(peer_matches) > 1 else "not_observed"
    result = {
        "index": index,
        "connection_state": _rps_state(_first(port, "port_state", "portState", "state")),
        "power_active": _boolean(_first(port, "power_active", "powerActive")),
        "power_delivering": _boolean(_first(port, "power_delivering", "powerDelivering")),
        "protected_device_id": _identifier(_first(protected, "id", "device_id", "deviceId")) if protected else None,
        "protected_device_model": _text(_first(protected, "model", "model_name", "modelName", "device_model")) if protected else None,
        "relationship_status": peer_status,
        "observed_at": observed_at,
    }
    for output, source_fields in (
        ("output_12v", ("power_12v_voltage", "power_12v_current", "power_12v_power")),
        ("output_54v", ("power_54v_voltage", "power_54v_current", "power_54v_power")),
    ):
        result[output] = {
            "voltage_v": _decimal(_first(port, source_fields[0]), minimum=0),
            "current_a": _decimal(_first(port, source_fields[1]), minimum=0),
            "power_w": _decimal(_first(port, source_fields[2]), minimum=0),
        }
    rail_power = [result[rail]["power_w"] for rail in ("output_12v", "output_54v")]
    result["measured_power_w"] = sum(rail_power) if all(value is not None for value in rail_power) else None
    result["power_quality"] = "measured_output_sum" if result["measured_power_w"] is not None else "unavailable"
    return result


def _rps_total_power(ports):
    if len(ports) == 6 and {item["index"] for item in ports} == set(range(1, 7)):
        values = [item.get("measured_power_w") for item in ports]
        if all(value is not None for value in values):
            return sum(values), "same_sample_port_sum"
    return None, "unavailable"


def _rps_projection(legacy_payload, devices, collected_at):
    """Sanitize RPS observations from the already-authorized stat/device source."""
    device_records = [item for item in (devices or [])[:MAX_API_ITEMS] if isinstance(item, dict)]
    api_rps = []
    for item in device_records:
        model_name = _text(_first(item, "model", "model_name", "modelName", "device_model"))
        resolved = resolve_model(MODEL_CATALOG, model_name, kind="api_model")
        if resolved is not None and resolved.get("device_type") == "rps":
            api_rps.append(item)
    api_rps = api_rps[:8]
    if legacy_payload is None:
        collection_status = "unavailable" if api_rps else "not_observed"
        legacy_records = []
    else:
        collection_status = "not_observed"
        legacy_records = _items(legacy_payload)
    legacy_rps = []
    for item in legacy_records[:MAX_API_ITEMS]:
        model_name = _text(_first(item, "model", "model_name", "modelName", "device_model"))
        resolved = resolve_model(MODEL_CATALOG, model_name, kind="legacy_model")
        if resolved is not None and resolved.get("device_type") == "rps":
            legacy_rps.append(item)
    projected = []
    for api_device in api_rps:
        api_id = _identifier(_first(api_device, "id", "device_id", "deviceId", "_id"))
        api_peer_identity = _rps_peer_key(_first(api_device, "macAddress", "mac", "hardwareAddress"))
        matches = [
            item for item in legacy_rps
            if api_peer_identity is not None and api_peer_identity == _rps_peer_key(_first(item, "mac", "macAddress", "hardwareAddress"))
        ]
        legacy = matches[0] if len(matches) == 1 else None
        identity_status = "matched" if legacy is not None else "ambiguous" if len(matches) > 1 else "unmatched"
        legacy_model = _text(_first(legacy, "model", "model_name", "modelName")) if legacy else None
        observed_at = _timestamp_value(_first(legacy, "last_seen", "lastSeen")) if legacy else None
        legacy_rps_data = legacy.get("rps") if isinstance(legacy, dict) and isinstance(legacy.get("rps"), dict) else {}
        raw_ports = legacy_rps_data.get("rps_port_table")
        ports = []
        seen_port_indexes = set()
        if identity_status == "matched" and isinstance(raw_ports, list):
            for item in raw_ports[:6]:
                if isinstance(item, dict):
                    record = _rps_port_projection(item, device_records, observed_at)
                    if record is not None and record["index"] not in seen_port_indexes:
                        ports.append(record)
                        seen_port_indexes.add(record["index"])
        total_output_power_w, total_output_power_quality = _rps_total_power(ports)
        model_id = resolved_model["canonical_sku"] if (resolved_model := resolve_model(
            MODEL_CATALOG, _text(_first(api_device, "model", "model_name", "modelName")), kind="api_model"
        )) is not None else None
        static_capabilities = project_static_capabilities(resolved_model) if resolved_model is not None else None
        projected.append({
            "device_id": api_id,
            "model": _text(_first(api_device, "model", "model_name", "modelName")),
            "model_id": model_id,
            "model_profile_status": "known" if model_id is not None else "unknown",
            "capabilities": static_capabilities,
            "legacy_model": legacy_model,
            "status": "online" if _status_online(_first(api_device, "state", "status", "online")) is True else "offline" if _status_online(_first(api_device, "state", "status", "online")) is False else "unknown",
            "firmware": _text(_first(api_device, "firmwareVersion", "firmware_version", "firmware")),
            "identity_status": identity_status,
            "telemetry_observed": legacy is not None and isinstance(raw_ports, list),
            "observed_at": observed_at,
            "stale": legacy is None or observed_at is None or _is_rps_stale(observed_at, collected_at),
            "ports": sorted(ports, key=lambda item: item["index"]),
            "total_output_power_w": total_output_power_w,
            "total_output_power_quality": total_output_power_quality,
        })
    if api_rps and legacy_payload is not None:
        complete = [
            item.get("identity_status") == "matched" and item.get("telemetry_observed") and len(item.get("ports", [])) == 6
            for item in projected
        ]
        collection_status = "available" if complete and all(complete) else "partial"
    source_error = None
    if api_rps and legacy_payload is None:
        source_error = {
            "code": "api_partial_failure",
            "message": "UniFi RPS telemetry source is unavailable",
            "source": "unifi-api",
            "retryable": True,
            "http_status": None,
        }
    return {
        "schema_version": 1,
        "source": "legacy_stat_device",
        "supported": True,
        "collection_status": collection_status,
        "observed": bool(api_rps),
        "collected_at": collected_at,
        "stale": any(item["stale"] for item in projected),
        "error": source_error,
        "devices": projected,
    }


def _is_rps_stale(observed_at, collected_at, max_age_seconds=300):
    observed = _timestamp_value(observed_at)
    collected = _timestamp_value(collected_at)
    if observed is None or collected is None:
        return True
    try:
        observed_dt = datetime.fromisoformat(observed.replace("Z", "+00:00"))
        collected_dt = datetime.fromisoformat(collected.replace("Z", "+00:00"))
    except ValueError:
        return True
    age = (collected_dt - observed_dt).total_seconds()
    return age < -60 or age > max_age_seconds


def _device_summary(devices, *, target=None, target_detail=None, ports=None):
    """Project bounded per-device identity, Catalog capability, and PoE state.

    Static budgets are resolved from the verified Catalog model selected by the
    device's exact runtime identity. Runtime current is first taken from an
    explicit device-level observation and otherwise summed only across ports
    carrying that same device_id.
    """
    if not devices and not isinstance(target, dict):
        return None
    source_devices = list((devices or [])[:MAX_API_ITEMS])
    known_ids = {
        _identifier(_first(item, "id", "device_id", "deviceId", "_id", "external_id"))
        for item in source_devices if isinstance(item, dict)
    }
    target_id = _identifier(_first(target, "id", "device_id", "deviceId", "_id", "external_id")) if isinstance(target, dict) else None
    if isinstance(target, dict) and target_id and target_id not in known_ids and len(source_devices) < MAX_API_ITEMS:
        source_devices.append(target)

    online = offline = 0
    by_type = {"gateway": 0, "ap": 0, "switch": 0, "other": 0}
    for item in source_devices:
        state = _status_online(_first(item, "online", "is_online", "status", "state"))
        if state is True:
            online += 1
        elif state is False:
            offline += 1
        kind = str(_first(item, "type", "device_type", "deviceType", "category") or "").lower()
        if "gateway" in kind or "console" in kind or "udm" in kind or "ucg" in kind:
            bucket = "gateway"
        elif "access" in kind or kind in {"ap", "access_point"}:
            bucket = "ap"
        elif "switch" in kind:
            bucket = "switch"
        else:
            bucket = "other"
        by_type[bucket] += 1

    port_totals = {}
    for port in ports or []:
        if not isinstance(port, dict):
            continue
        device_id = _identifier(port.get("device_id"))
        poe = port.get("poe")
        power = _decimal(poe.get("power_w"), minimum=0) if isinstance(poe, dict) and poe.get("supported") is not False else None
        if device_id and power is not None:
            port_totals[device_id] = port_totals.get(device_id, 0.0) + power

    items = []
    seen = set()
    for item in source_devices:
        descriptor = _device_descriptor(item, include_capabilities=True)
        device_id = descriptor.get("device_id")
        if not device_id or device_id in seen:
            continue
        seen.add(device_id)
        current = None
        current_source = "unavailable"
        if device_id == target_id and isinstance(target_detail, dict):
            current, _ = _device_poe_totals(target_detail)
            if current is not None:
                current_source = "device_reported"
        if current is None:
            current, _ = _device_poe_totals(item)
            if current is not None:
                current_source = "device_reported"
        if current is None and device_id in port_totals:
            current = port_totals[device_id]
            current_source = "port_sum"
        descriptor["poe"] = {"current_source": current_source}
        if current is not None:
            descriptor["poe"]["current_power_w"] = round(current, 2)
        items.append(descriptor)
        if len(items) >= MAX_API_ITEMS:
            break

    result = {"total": len(source_devices), "online": online, "offline": offline, "by_type": by_type}
    if items:
        result["items"] = items
    return result


def _client_summary(clients):
    if not clients:
        return None
    wired = wireless = 0
    wired_observed = wireless_observed = False
    for item in clients[:MAX_API_ITEMS]:
        kind = str(_first(item, "connection_type", "connectionType", "type", "medium") or "").lower()
        is_wired = _boolean(_first(item, "wired", "is_wired", "isWired"))
        if is_wired is None:
            if "wireless" in kind or "wifi" in kind or "wlan" in kind:
                is_wired = False
            elif "wired" in kind or "ethernet" in kind or "lan" in kind:
                is_wired = True
        if is_wired is True:
            wired += 1
            wired_observed = True
        elif is_wired is False:
            wireless += 1
            wireless_observed = True
    result = {"total": len(clients), "wired": wired if wired_observed else None, "wireless": wireless if wireless_observed else None, "observed": True}
    return result


def _network_summary(networks):
    if not networks:
        return None
    vlan = 0
    for item in networks[:MAX_API_ITEMS]:
        kind = str(_first(item, "type", "network_type", "purpose") or "").lower()
        if "vlan" in kind or _boolean(_first(item, "vlan_only", "vlanOnly")) is True or _first(item, "vlan_id", "vlanId") is not None:
            vlan += 1
    return {"total": len(networks), "vlan": vlan}


def _temperature_records(devices):
    result = []
    for device in devices:
        for sensor in _nested_records(device, "temperatures", "temperature_sensors", "sensors"):
            value = _number(_first(sensor, "celsius", "temperature_c", "temperatureC", "temp_c", "value"), minimum=-100)
            if value is None or value > 250:
                continue
            sensor_id = _text(_first(sensor, "id", "name", "sensor_id"))
            label = _text(_first(sensor, "label", "name", "type")) or sensor_id
            if not sensor_id or not label:
                continue
            result.append({"id": sensor_id, "label": label, "celsius": value, "source": "unifi-api"})
            if len(result) >= MAX_API_TEMPERATURES:
                return result
    return result


def _timestamp_value(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0:
        try:
            return datetime.fromtimestamp(value, timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    text = _text(value)
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.isoformat()


def _speedtest_record(item):
    """Reduce one qualified historical speed-test result to typed fields."""
    if not isinstance(item, dict):
        return None
    source = item
    for key in ("speedtest", "speed_test", "latest_speedtest", "latestSpeedtest", "result"):
        child = item.get(key)
        if isinstance(child, dict):
            source = child
            break
    timestamp = _timestamp_value(_first(source, "timestamp", "tested_at", "testedAt", "created_at", "createdAt", "time"))
    if not timestamp:
        return None
    result = {"timestamp": timestamp}
    for output, keys, minimum in (
        ("latency_ms", ("latency_ms", "latencyMs", "latency", "round_trip_ms", "roundTripMs"), 0),
        ("download_mbps", ("download_mbps", "downloadMbps", "download", "down_mbps"), 0),
        ("upload_mbps", ("upload_mbps", "uploadMbps", "upload", "up_mbps"), 0),
    ):
        value = _decimal(_first(source, *keys), minimum=minimum)
        if value is not None:
            result[output] = value
    if not any(key in result for key in ("latency_ms", "download_mbps", "upload_mbps")):
        return None
    result["observed"] = True
    return result


def _latest_speedtest(item):
    if not isinstance(item, dict):
        return None
    candidates = []
    for key in ("speedtest_historical", "speedtest_history", "speedtestHistory", "speedtests", "history", "historical"):
        value = item.get(key)
        if isinstance(value, list):
            candidates.extend(value[:MAX_API_ITEMS])
        elif isinstance(value, dict):
            candidates.append(value)
    direct = _speedtest_record(item)
    if direct:
        candidates.append(direct)
    records = [record for record in (_speedtest_record(value) for value in candidates) if record]
    if not records:
        return None
    with_timestamp = [record for record in records if record.get("timestamp")]
    if with_timestamp:
        return max(with_timestamp, key=lambda record: record["timestamp"])
    return records[-1]


def _wan_record(item):
    if not isinstance(item, dict):
        return None
    # Flatten only reviewed one-level status/link objects; no raw payload is
    # ever copied into the Device v2 projection.
    source = dict(item)
    for nested_name in ("configuration", "link", "status", "health", "metrics", "statistics", "performance", "uplink"):
        nested = item.get(nested_name)
        if isinstance(nested, dict):
            for key, value in nested.items():
                source.setdefault(key, value)
    details = item.get("details")
    if isinstance(details, dict):
        for key, value in details.items():
            source.setdefault(key, value)
        provider = details.get("service_provider")
        if isinstance(provider, dict):
            if provider.get("name") is not None:
                source.setdefault("isp", provider["name"])
            if provider.get("asn") is not None:
                source.setdefault("asn", provider["asn"])
            for key, value in provider.items():
                if key not in {"name", "asn"}:
                    source.setdefault(key, value)

    # v2 ISP status carries the WAN identity beside the historical samples,
    # not on the response object itself. Use only the latest reviewed sample
    # to associate that response with its network group/interface.
    historical = item.get("speedtest_historical")
    if isinstance(historical, list):
        reviewed = [
            (index, candidate, _speedtest_record(candidate))
            for index, candidate in enumerate(historical[:MAX_API_ITEMS])
            if isinstance(candidate, dict)
        ]
        if reviewed:
            with_timestamp = [entry for entry in reviewed if entry[2] and entry[2].get("timestamp")]
            _, latest_raw, _ = max(
                with_timestamp or reviewed,
                key=lambda entry: (entry[2].get("timestamp", "") if entry[2] else "", entry[0]),
            )
            for output, keys in (
                ("network_group", ("wan_networkgroup", "network_group", "networkGroup")),
                ("interface", ("interface_name", "interfaceName", "interface")),
            ):
                value = _first(latest_raw, *keys)
                if value is not None:
                    source.setdefault(output, value)
    result = {}
    for output, keys in (
        ("id", ("id", "_id", "wan_id", "wanId", "interface_id", "interfaceId")),
        ("name", ("name", "display_name", "displayName", "label")),
        ("interface", ("interface", "interface_name", "interfaceName", "ifname", "interface_id", "interfaceId")),
        ("network_group", ("network_group", "networkGroup", "networkgroup", "wan_networkgroup", "wanNetworkgroup")),
        ("isp", ("isp", "isp_name", "ispName", "provider", "provider_name", "providerName", "carrier", "vendor", "isp_organization")),
        ("asn", ("asn", "isp_asn", "ispAsn", "autonomous_system", "autonomousSystem")),
        ("link_state", ("link_state", "linkState", "link_status", "linkStatus", "state", "status", "connection_state", "connectionState", "alive")),
        ("gateway", ("gateway", "gateway_name", "gatewayName", "gateway_address", "gatewayAddress")),
        ("sla_status", ("sla_status", "slaStatus", "health_status", "healthStatus")),
        ("failover_state", ("failover_state", "failoverState")),
        ("load_balancing_state", ("load_balancing_state", "loadBalancingState")),
    ):
        value = _first(source, *keys)
        if output == "link_state" and isinstance(value, bool):
            value = "up" if value else "down"
        if output == "asn" and isinstance(value, (int, float)) and not isinstance(value, bool):
            value = str(int(value)) if float(value).is_integer() else str(value)
        value = _text(value)
        if value:
            result[output] = value
    role = _text(_first(source, "role", "wan_role", "wanRole", "failover_role", "failoverRole"))
    if not role:
        state_role = _text(_first(source, "state"))
        if state_role and state_role.casefold() in {
            "active", "primary", "main", "master", "preferred",
            "backup", "standby", "secondary", "failover",
        }:
            role = state_role
    if role:
        role_token = role.casefold()
        result["role"] = "active" if role_token in {"active", "primary", "main", "master", "preferred"} else "backup" if role_token in {"backup", "standby", "secondary", "failover"} else "unknown"
    else:
        active = _boolean(_first(source, "active", "is_active", "isActive"))
        standby = _boolean(_first(source, "standby", "is_standby", "isStandby"))
        if active is True:
            result["role"] = "active"
        elif standby is True:
            result["role"] = "backup"
    for output, keys in (
        ("online", ("online", "is_online", "isOnline", "connected", "alive")),
        ("active", ("active", "is_active", "isActive")),
        ("standby", ("standby", "is_standby", "isStandby")),
    ):
        value = _boolean(_first(source, *keys))
        if value is not None:
            result[output] = value
    for output, keys, maximum in (
        ("latency_ms", ("latency_ms", "latencyMs", "latency", "round_trip_ms", "roundTripMs"), None),
        ("packet_loss_percent", ("packet_loss_percent", "packetLossPercent", "loss_percent", "lossPercent"), 100),
        ("jitter_ms", ("jitter_ms", "jitterMs", "jitter"), None),
    ):
        value = _number(_first(source, *keys), minimum=0)
        if value is not None and (maximum is None or value <= maximum):
            result[output] = value
    # Link speed is retained only when an explicit numeric field is present;
    # no conversion from an unqualified bandwidth string is attempted.
    speed = _number(_first(source, "link_speed_mbps", "linkSpeedMbps"), minimum=0)
    if speed is not None:
        result["link_speed_mbps"] = speed
    speedtest = _latest_speedtest(item)
    if speedtest:
        result["speedtest"] = speedtest
    if not result:
        return None
    return result


def _known_wan_records(payload, depth=0):
    if depth > 3:
        return []
    if isinstance(payload, list):
        result = []
        nested_keys = {"wans", "wan", "wan_interfaces", "wanInterfaces", "wan_status", "wanStatus", "interfaces", "items", "results", "data", "records"}
        for value in payload[:MAX_API_ITEMS]:
            if not isinstance(value, dict):
                continue
            children = []
            for key in nested_keys.intersection(value):
                child = value.get(key)
                if isinstance(child, (dict, list)):
                    children.extend(_known_wan_records(child, 1))
            result.extend(children or [value])
        return result[:MAX_API_WANS]
    if not isinstance(payload, dict):
        return []
    result = []
    known = ("wans", "wan", "wan_interfaces", "wanInterfaces", "wan_status", "wanStatus", "interfaces", "items", "results", "data", "records", "history", "speedtest_history", "speedtestHistory")
    for key in known:
        value = payload.get(key)
        if isinstance(value, list):
            result.extend(_known_wan_records(value, depth + 1))
        elif isinstance(value, dict):
            result.extend(_known_wan_records(value, depth + 1))
    if not result:
        # Some controller responses are keyed by WAN/network-group name.
        # Accept only child objects carrying reviewed WAN markers.
        markers = {"id", "name", "network_group", "networkGroup", "interface", "state", "status", "role", "isp", "asn", "speedtest"}
        for value in list(payload.values())[:MAX_API_ITEMS]:
            if isinstance(value, dict) and markers.intersection(value):
                result.append(value)
    return result[:MAX_API_WANS]


def _statistics_wans(payload):
    """Extract only explicitly WAN-named records from reviewed statistics."""
    records = _known_wan_records(payload)
    if records:
        explicit_container = isinstance(payload, dict) and any(
            key in payload for key in ("wans", "wan", "wan_interfaces", "wanInterfaces", "wan_status", "wanStatus")
        )
        markers = {
            "wan_id", "wanId", "network_group", "networkGroup", "wan_networkgroup", "wanNetworkgroup",
            "isp", "isp_name", "isp_organization", "asn", "speedtest", "speedtest_history",
            "speedtestHistory", "speedtest_historical",
        }
        return [item for item in records if explicit_container or markers.intersection(item)][:MAX_API_WANS]
    return []


def _wan_items(payload):
    if isinstance(payload, dict) and any(key in payload for key in ("configuration", "details", "speedtest_historical")):
        direct = _wan_record(payload)
        if direct:
            return [payload]
    records = _known_wan_records(payload)
    if records:
        return records
    if isinstance(payload, dict):
        direct = _wan_record(payload)
        if direct:
            return [payload]
    return [item for item in _items(payload)[:MAX_API_WANS] if isinstance(item, dict)]


def _is_gateway_wan_record(item, record=None):
    """Accept only records with an explicit gateway-WAN identity marker.

    Controller responses can place gateway WANs and device/uplink records in
    the same bounded collection. A model name or generic link state is not a
    WAN identity, so those records must not leak into the WAN table.
    """
    if not isinstance(item, dict):
        return False
    flattened = record if isinstance(record, dict) else _wan_record(item) or {}
    has_speedtest = any(key in item for key in ("speedtest", "speed_test", "latest_speedtest", "latestSpeedtest", "speedtest_history", "speedtestHistory", "speedtest_historical"))
    identity_keys = ("id", "_id", "wan_id", "wanId", "interface", "interface_name", "interfaceName", "network_group", "networkGroup", "networkgroup", "wan_networkgroup", "wanNetworkgroup", "name")
    has_explicit_identity = any(_text(source.get(key)) for source in (item, flattened) for key in identity_keys if isinstance(source, dict))
    if has_speedtest and not has_explicit_identity:
        return False
    values = []
    for source in (item, flattened):
        for key in ("id", "wan_id", "wanId", "name", "interface", "interface_name", "interfaceName",
                    "network_group", "networkGroup", "networkgroup", "wan_networkgroup", "wanNetworkgroup"):
            value = _text(source.get(key)) if isinstance(source, dict) else None
            if value:
                values.append(value.casefold().replace("_", "").replace("-", "").replace(" ", ""))
    for value in values:
        if value == "wan" or value.startswith("wan") or value.startswith("pppoe") or value.startswith("internet"):
            return True
    # A supplemental record may carry an ISP identity while using a friendly
    # name such as "Primary"; it is still a gateway WAN when that identity is
    # paired with an explicit ISP/ASN or reviewed speed-test observation.
    if any(key in item for key in ("isp", "isp_name", "ispName", "isp_organization", "asn", "isp_asn", "ispAsn",
                                   "speedtest", "speedtest_history", "speedtestHistory", "speedtest_historical")):
        return any(value in {"primary", "backup", "main", "secondary", "active", "standby"} for value in values)
    return False


def _merge_wans(*payloads):
    merged = {}
    for payload in payloads:
        candidates = payload if isinstance(payload, list) else [payload]
        for candidate in candidates:
            for item in _wan_items(candidate):
                record = _wan_record(item)
                if not record or not _is_gateway_wan_record(item, record):
                    continue
                aliases = {str(record.get(field)).casefold() for field in ("id", "network_group", "interface", "name") if record.get(field)}
                key = next((existing for existing, current in merged.items() if aliases.intersection({str(current.get(field)).casefold() for field in ("id", "network_group", "interface", "name") if current.get(field)})), None)
                if key is None:
                    key = record.get("id") or record.get("network_group") or record.get("interface") or record.get("name")
                if not key:
                    continue
                current = merged.setdefault(key, {})
                # Identity is supplied by Integration /wans; supplemental
                # sources may only fill gaps, while live state can refresh.
                for field, value in record.items():
                    if field in {"id", "name", "interface", "network_group"}:
                        current.setdefault(field, value)
                    else:
                        current[field] = value
    for current in merged.values():
        current.setdefault("role", "unknown")
    return list(merged.values())[:MAX_API_WANS] or None


def _network_groups(payload):
    result = []
    for item in _known_wan_records(payload):
        record = _wan_record(item) or {}
        value = _identifier(_first(record, "network_group", "networkGroup", "networkgroup", "wan_networkgroup", "wanNetworkgroup", "id", "name"))
        if value and value not in result:
            result.append(value)
        if len(result) >= MAX_API_WANS:
            break
    return result

def _device_descriptor(device, *, include_capabilities=False):
    if not isinstance(device, dict):
        return {}
    result = {}
    device_id = _identifier(_first(device, "id", "device_id", "deviceId", "_id", "external_id"))
    if device_id:
        result["device_id"] = device_id
    name = _device_name(device)
    model = _text(_first(device, "model", "model_name", "modelName", "device_model"))
    if name:
        result["name"] = name
    if model:
        result["model"] = model
    model_record = resolve_model(MODEL_CATALOG, model)
    if model_record is not None:
        result["model_id"] = model_record["canonical_sku"]
        result["model_profile_status"] = "known"
        if include_capabilities:
            power = model_record.get("power")
            if isinstance(power, dict):
                result["capabilities"] = {"poe": {"absolute_max_poe_budget_w": power.get("absolute_max_poe_budget_w")}}
    else:
        result["model_profile_status"] = "unknown"
    device_type = _text(_first(device, "type", "device_type", "deviceType", "category", "role"))
    if device_type:
        result["device_type"] = device_type
    management_ip = _text(_first(device, "management_ip", "managementIp", "ip_address", "ipAddress", "ip", "ipAddressV4", "host"))
    if management_ip:
        result["management_ip"] = management_ip
    online = _status_online(_first(device, "online", "is_online", "isOnline", "status", "state"))
    if online is not None:
        result["online"] = online
    return result


def _annotate_wan_payload(payload, network_group):
    """Attach the request's explicit WAN identity to supplemental status records."""
    if not network_group:
        return payload
    if isinstance(payload, list):
        return [dict(item, network_group=network_group) if isinstance(item, dict) and not item.get("network_group") and not item.get("networkGroup") else item for item in payload[:MAX_API_ITEMS]]
    if not isinstance(payload, dict):
        return payload
    result = dict(payload)
    for key in ("data", "items", "results"):
        records = result.get(key)
        if isinstance(records, list):
            result[key] = [dict(item, network_group=network_group) if isinstance(item, dict) and not item.get("network_group") and not item.get("networkGroup") else item for item in records[:MAX_API_ITEMS]]
            return result
    if not any(result.get(key) for key in ("network_group", "networkGroup", "wan_networkgroup", "wanNetworkgroup")):
        result["network_group"] = network_group
    return result


def _wans_and_uplinks(devices, target_detail=None, extra_wans=None):
    wans, uplinks = [], []
    for device in devices[:MAX_API_ITEMS]:
        descriptor = _device_descriptor(device)
        records = _nested_records(device, "wans", "wan", "wan_interfaces", "uplinks", "interfaces")
        expanded = [device] + list(records)
        for record in records:
            expanded.extend(_nested_records(record, "uplinks", "interfaces"))
        for item in expanded:
            name = str(_first(item, "name", "interface", "interface_name", "type") or "").lower()
            is_wan = any(token in name for token in ("wan", "internet", "pppoe")) or any(key in item for key in ("isp", "packet_loss_percent", "rx_bps", "tx_bps"))
            if is_wan and len(wans) < MAX_API_WANS:
                record = _wan_record(item)
                if record:
                    wans.append(record)
            elif len(uplinks) < MAX_API_UPLINKS:
                uplink = dict(descriptor)
                for output, keys in (("name", ("interface", "interface_name", "interfaceName")), ("link_state", ("link_state", "linkState", "state", "status")), ("duplex", ("duplex",)), ("wan_id", ("wan_id", "wanId"))):
                    value = _text(_first(item, *keys))
                    if output == "name":
                        value = _device_name(item) or value
                    if value and output not in uplink:
                        uplink[output] = value
                speed = _number(_first(item, "speed_mbps", "speedMbps", "link_speed_mbps", "linkSpeedMbps"))
                if speed is not None:
                    uplink["speed_mbps"] = speed
                if uplink:
                    uplinks.append(uplink)
    return (_merge_wans(extra_wans, wans) if extra_wans else (wans or None)), uplinks or None

def _legacy_target(payload, target):
    """Select the legacy device only by the already-qualified device id."""
    target_id = _identifier(target.get("id")) if isinstance(target, dict) else None
    if not target_id:
        return None
    records = _items(payload.get("data") if isinstance(payload, dict) else payload)
    for item in records:
        # Legacy records use either device_id, _id, or external_id for the
        # same controller identity. Accept only an exact match to the
        # already-qualified official target ID; never fall back to names/MACs.
        if any(_identifier(item.get(key)) == target_id for key in ("device_id", "_id", "external_id")):
            return item
    return None


def _poe_record(port, *, max_power_w=None):
    supported = _boolean(_first(port, "port_poe"))
    if supported is None:
        caps = _counter(port, "poe_caps")
        if caps is not None:
            supported = caps > 0
    if supported is None and not any(key in port for key in ("poe_enable", "poe_power", "poe_mode", "poe_class")):
        return None
    result = {"supported": supported}
    for output, keys in (("enabled", ("poe_enable", "poe_enabled")), ("good", ("poe_good", "poeGood"))):
        value = _boolean(_first(port, *keys))
        if value is not None:
            result[output] = value
    power = _decimal(_first(port, "poe_power", "power_w", "powerW"), minimum=0)
    if power is not None and supported is not False:
        result["power_w"] = power
        result["active"] = power > 0
    if max_power_w is None:
        max_power_w = _decimal(_first(port, "poe_max_power", "poe_max_power_w", "poe_max_watts", "max_power_w", "maxPowerW"), minimum=0)
    if max_power_w is not None and supported is not False:
        result["max_power_w"] = max_power_w
    for output, keys in (("state", ("poe_state",)), ("mode", ("poe_mode",)), ("class", ("poe_class", "poe_standard"))):
        value = _text(_first(port, *keys))
        if value:
            result[output] = value
    for output, keys in (("voltage_v", ("poe_voltage", "voltage_v")), ("current_ma", ("poe_current", "current_ma"))):
        value = _decimal(_first(port, *keys), minimum=0)
        if value is not None:
            result[output] = value
    return result


def _port_record(port, *, device_id, previous_samples, sample_time, max_power_w=None, static_port=None, model_id=None):
    if not isinstance(port, dict):
        return None
    if static_port is not None:
        index = _counter(static_port, "index", "port_idx", "idx", "portIndex")
    else:
        index = _counter(port, "port_idx", "idx", "portIndex")
    if index is None or index < 1 or index > 65535:
        return None
    result = {"device_id": device_id, "port_idx": index, "name": static_port["label"] if static_port is not None else f"Port {index}"}
    if static_port is not None:
        result["model_profile_status"] = "known"
        result["name"] = static_port["label"]
        result["connector"] = static_port["connector"]
        result["media"] = static_port["connector"]
        result["roles"] = list(static_port["roles"])
        result["poe_in"] = static_port["poe_in"]
        result["poe_out"] = static_port["poe_out"]
        if static_port["poe_standard"] is not None:
            result["poe_standard"] = static_port["poe_standard"]
        if model_id:
            result["model_id"] = model_id
    for output, keys in (
        ("name", ("name", "display_name", "displayName", "ifname")),
        ("media", ("media", "connector", "type")),
        ("duplex", ("full_duplex", "fullDuplex")),
        ("autoneg", ("autoneg", "auto_negotiation")),
        ("enabled", ("enable", "enabled")),
        ("up", ("up", "link_up", "is_up")),
        ("uplink", ("is_uplink", "uplink")),
    ):
        if output == "name" or (static_port is not None and output == "media"):
            continue
        value = _first(port, *keys)
        if output in {"duplex", "autoneg", "enabled", "up", "uplink"}:
            value = _boolean(value)
        else:
            value = _text(value)
        if value is not None:
            result[output] = value
    speed = _decimal(_first(port, "speed", "speedMbps", "speed_mbps", "linkSpeedMbps"), minimum=0)
    if speed is not None:
        result["speed_mbps"] = speed
    # Maximum speed is a static hardware fact. Only a catalog-resolved model
    # may provide it; an unknown model must not promote an API observation or
    # a current negotiated speed into a hardware maximum.
    maximum = _decimal(static_port.get("max_speed_mbps"), minimum=0) if static_port is not None else None
    if maximum is not None:
        result["max_speed_mbps"] = maximum
    counter_keys = {
        "rx_bytes": ("rx_bytes", "rxBytes"), "tx_bytes": ("tx_bytes", "txBytes"),
        "rx_packets": ("rx_packets", "rxPackets"), "tx_packets": ("tx_packets", "txPackets"),
        "rx_errors": ("rx_errors", "rxErrors"), "tx_errors": ("tx_errors", "txErrors"),
        "rx_dropped": ("rx_dropped", "rxDropped"), "tx_dropped": ("tx_dropped", "txDropped"),
        "rx_multicast": ("rx_multicast", "rxMulticast"), "tx_multicast": ("tx_multicast", "txMulticast"),
        "rx_broadcast": ("rx_broadcast", "rxBroadcast"), "tx_broadcast": ("tx_broadcast", "txBroadcast"),
    }
    counters = {}
    for output, keys in counter_keys.items():
        value = _counter(port, *keys)
        if value is not None:
            counters[output] = value
    result.update(counters)
    sample_key = (device_id, index)
    previous = previous_samples.get(sample_key)
    current_sample = {"time": sample_time, "speed_mbps": result.get("speed_mbps"), "up": result.get("up"), **{key: counters[key] for key in ("rx_bytes", "tx_bytes") if key in counters}}
    if previous and current_sample.get("up") is True and all(key in previous and key in current_sample for key in ("rx_bytes", "tx_bytes")):
        elapsed = sample_time - previous["time"]
        same_speed = previous.get("speed_mbps") == current_sample.get("speed_mbps")
        same_link = previous.get("up") == current_sample.get("up")
        if 0 < elapsed <= 3600 and same_speed and same_link:
            deltas = {key: current_sample[key] - previous[key] for key in ("rx_bytes", "tx_bytes")}
            max_bps = (current_sample.get("speed_mbps") or 0) * 1_000_000 * 2
            rates = {}
            for key, delta in deltas.items():
                if delta < 0:
                    continue
                rate_key = key.replace("_bytes", "_bps")
                # Counters are bytes; the public contract names these rates
                # in bits per second, matching the API rate fields.
                rate = int(round(delta * 8 / elapsed))
                # Validate each direction independently so one corrupt/reset
                # counter cannot hide a valid observation in the other.
                if max_bps and rate > max_bps:
                    continue
                rates[rate_key] = rate
            if rates:
                result.update(rates)
                speed = current_sample.get("speed_mbps")
                if speed:
                    for rate_key, utilization_key in (("rx_bps", "rx_utilization_pct"), ("tx_bps", "tx_utilization_pct")):
                        if rate_key in rates:
                            # `rates` is already bits per second. Applying a
                            # second byte-to-bit conversion here inflated the
                            # presentation by eight (for example 100 Mbps on
                            # a 1 Gbps link appeared as 80% rather than 10%).
                            result[utilization_key] = round(rates[rate_key] / (speed * 1_000_000) * 100, 2)
    previous_samples[sample_key] = current_sample
    poe_input = port
    if static_port is not None:
        poe_input = dict(port)
        poe_input["port_poe"] = static_port["poe_out"]
        if static_port["poe_standard"] is not None:
            poe_input["poe_standard"] = static_port["poe_standard"]
    poe = _poe_record(poe_input, max_power_w=max_power_w if static_port is None else static_port["poe_max_power_w"])
    if poe is not None:
        result["poe"] = poe
    if static_port is not None and "poe_passthrough" in static_port.get("roles", []):
        passthrough_enabled = _boolean(_first(port, "poe_enable", "poe_enabled"))
        passthrough_mode = _text(_first(port, "poe_mode", "poeMode"))
        mode_token = "".join(character for character in str(passthrough_mode or "").casefold() if character.isalnum())
        if passthrough_enabled is not None and mode_token in {"passthrough", "poepassthrough"}:
            result["poe_passthrough_enabled"] = passthrough_enabled
    connection = port.get("last_connection")
    if isinstance(connection, dict) and connection.get("connected") is True:
        result["peer_count"] = 1
    return result


def _detail_port_capabilities(target_detail):
    """Return fixed port-index capabilities from the official detail payload."""
    if not isinstance(target_detail, dict):
        return {}
    interfaces = target_detail.get("interfaces")
    ports = interfaces.get("ports") if isinstance(interfaces, dict) else None
    if not isinstance(ports, list):
        return {}
    result = {}
    for port in ports[:MAX_UNIFI_PORTS_PER_DEVICE]:
        if not isinstance(port, dict):
            continue
        index = _counter(port, "port_idx", "idx", "portIndex")
        if index is None or index < 1 or index > 65535:
            continue
        maximum = _decimal(_first(port, "maxSpeedMbps", "max_speed_mbps", "max_speed"), minimum=0)
        max_power = None
        poe = _first(port, "poe", "powerOverEthernet")
        if isinstance(poe, dict):
            max_power = _decimal(_first(poe, "maxPowerW", "max_power_w", "maxPower", "powerLimitW"), minimum=0)
        result[index] = {"max_speed_mbps": maximum, "max_power_w": max_power}
    return result


def _device_poe_totals(target_detail):
    if not isinstance(target_detail, dict):
        return None, None
    current = _decimal(_first(target_detail, "poe_total_power_w", "poeTotalPowerW", "total_poe_power_w", "totalPoePowerW"), minimum=0)
    maximum = _decimal(_first(target_detail, "poe_max_power_w", "poeMaxPowerW", "total_max_power_w", "totalMaxPowerW", "poe_budget_w", "poeBudgetW"), minimum=0)
    poe = _first(target_detail, "poe", "power_over_ethernet", "powerOverEthernet")
    if isinstance(poe, dict):
        if current is None:
            current = _decimal(_first(poe, "total_power_w", "totalPowerW", "power_w", "powerW"), minimum=0)
        if maximum is None:
            maximum = _decimal(_first(poe, "max_power_w", "maxPowerW", "budget_w", "budgetW"), minimum=0)
    return current, maximum


def _stable_port_record_key(item):
    return json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _static_port_for_runtime(port, static_ports):
    """Associate an explicit runtime uplink with one Catalog physical port."""
    runtime_index = _counter(port, "port_idx", "idx", "portIndex")
    runtime_uplink = _boolean(_first(port, "is_uplink", "uplink")) is True
    if not runtime_uplink:
        return static_ports.get(runtime_index)
    candidates = [
        item for item in static_ports.values()
        if "uplink" in item.get("roles", []) and "data_in" in item.get("roles", [])
    ]
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        # Some maintained switches report a runtime uplink on a normal data
        # port. With no role-qualified Catalog candidate, the only safe
        # association is the exact physical index.
        return static_ports.get(runtime_index)
    # Multiple role-qualified targets are ambiguous. Do not guess.
    return None


_WIRED_UPLINK_KIND_KEYS = (
    "connection_type", "connectionType", "medium", "network_type",
    "networkType", "link_type", "linkType", "uplink",
)
_WIRED_UPLINK_BOOL_KEYS = ("wired", "is_wired", "isWired")
_WIRED_UPLINK_STATE_KEYS = (
    "link_state", "linkState", "connection_state", "connectionState",
    "link_status", "linkStatus", "connected", "is_connected",
)
_WIRED_UPLINK_SPEED_KEYS = (
    "speed_mbps", "speedMbps", "link_speed_mbps", "linkSpeedMbps", "speed",
)
_WIRED_UPLINK_NESTED_KEYS = (
    "uplink", "uplinks", "interfaces", "interface", "connection", "link",
    "ethernet",
)


def _bounded_uplink_records(device, depth=0):
    if not isinstance(device, dict) or depth > 2:
        return
    yield device
    for key in _WIRED_UPLINK_NESTED_KEYS:
        value = device.get(key)
        if isinstance(value, dict):
            yield from _bounded_uplink_records(value, depth + 1)
        elif isinstance(value, list):
            for item in value[:8]:
                if isinstance(item, dict):
                    yield from _bounded_uplink_records(item, depth + 1)


def _explicit_wired_uplink_observation(device):
    wireless_seen = False
    for item in _bounded_uplink_records(device):
        kind = _text(_first(item, *_WIRED_UPLINK_KIND_KEYS))
        normalized = (kind or "").strip().lower().replace("-", "").replace("_", "").replace(" ", "")
        if any(token in normalized for token in ("wireless", "wifi", "wlan", "mesh")):
            wireless_seen = True
            continue
        wired = _boolean(_first(item, *_WIRED_UPLINK_BOOL_KEYS))
        explicit_kind = any(token in normalized for token in ("wired", "ethernet", "rj45", "sfp", "gbe", "2.5ge", "10ge"))
        if wired is not True and not explicit_kind:
            continue
        result = {}
        up = _boolean(_first(item, "up", "link_up", "is_up"))
        if up is None:
            up = _boolean(_first(item, "connected", "is_connected"))
        if up is None:
            up = _status_online(_first(item, *_WIRED_UPLINK_STATE_KEYS))
        if up is not None:
            result["up"] = up
        speed = _decimal(_first(item, *_WIRED_UPLINK_SPEED_KEYS), minimum=0)
        if speed is not None:
            result["speed"] = speed
        result["is_uplink"] = True
        return result
    return None


def _single_port_ap_runtime(device, model, static_ports, raw_ports):
    if not isinstance(model, dict) or model.get("device_type") != "ap":
        return None
    if any(
        _counter(port, "port_idx", "idx", "portIndex") is not None
        for port in raw_ports if isinstance(port, dict)
    ):
        return None
    # For a one-port AP, an explicitly observed wired uplink has exactly one
    # physical destination even when the static catalog does not classify its
    # port role. Do not generalize this positional association to multi-port
    # devices.
    candidates = list(static_ports.values()) if len(static_ports) == 1 else [
        port for port in static_ports.values()
        if "uplink" in port.get("roles", []) and "data_in" in port.get("roles", [])
    ]
    if len(candidates) != 1:
        return None
    observation = _explicit_wired_uplink_observation(device)
    if observation is None:
        return None
    observation["port_idx"] = candidates[0]["index"]
    return observation


ETHERNET_CATALOG_DEVICE_TYPES = frozenset({"gateway", "switch", "ap"})


def _is_ethernet_catalog_model(model):
    """Return whether a resolved V1 model has an Ethernet device contract."""
    return (
        isinstance(model, dict)
        and model.get("schema_version") == 1
        and model.get("device_type") in ETHERNET_CATALOG_DEVICE_TYPES
        and isinstance(model.get("ports"), dict)
        and isinstance(model["ports"].get("items"), list)
    )


def _static_ethernet_ports(model):
    """Read static ports only from a validated Ethernet-shaped Catalog model."""
    if not _is_ethernet_catalog_model(model):
        return {}
    return {
        port["index"]: port
        for port in model["ports"]["items"]
        if isinstance(port, dict) and isinstance(port.get("index"), int)
        and not isinstance(port.get("index"), bool)
    }


def _ports(legacy_payload, target, previous_samples, sample_time, target_detail=None, devices=None):
    target_id = _identifier(target.get("id")) if isinstance(target, dict) else None
    known_devices = {}
    device_models = {}
    for device in [target] + list(devices or []):
        if not isinstance(device, dict):
            continue
        device_id = _identifier(_first(device, "id", "device_id", "deviceId", "_id", "external_id"))
        if device_id:
            known_devices[device_id] = device
            model_name = _text(_first(device, "model", "model_name", "modelName", "device_model"))
            device_models[device_id] = resolve_model(MODEL_CATALOG, model_name)
    records = _items(legacy_payload.get("data") if isinstance(legacy_payload, dict) else legacy_payload)
    matched = False
    matched_device_ids = set()
    runtime_by_key = {}
    for legacy in records:
        device_id = next((device_id for device_id in known_devices if any(_identifier(legacy.get(key)) == device_id for key in ("device_id", "_id", "external_id"))), None)
        if device_id is None:
            continue
        model = device_models.get(device_id)
        # Catalog V2 RPS models are valid resolved models, but their six
        # outputs are DC telemetry and must never enter the Ethernet table.
        # Unknown models retain the existing runtime-only Ethernet behavior.
        if model is not None and not _is_ethernet_catalog_model(model):
            continue
        matched = True
        matched_device_ids.add(device_id)
        detail_capabilities = _detail_port_capabilities(target_detail) if target_id and device_id == target_id else {}
        static_ports = _static_ethernet_ports(model)
        raw_ports = legacy.get("port_table") if isinstance(legacy.get("port_table"), list) else []
        for port in raw_ports[:MAX_UNIFI_PORTS_PER_DEVICE]:
            index = _counter(port, "port_idx", "idx", "portIndex")
            static_port = _static_port_for_runtime(port, static_ports) if static_ports else None
            physical_index = static_port["index"] if static_port is not None else index
            detail = detail_capabilities.get(physical_index, {})
            item = _port_record(
                port,
                device_id=device_id,
                previous_samples=previous_samples,
                sample_time=sample_time,
                max_power_w=detail.get("max_power_w"),
                static_port=static_port,
                model_id=model["canonical_sku"] if model else None,
            )
            if item is not None:
                key = (device_id, item["port_idx"])
                current = runtime_by_key.get(key)
                if current is None or _stable_port_record_key(item) < _stable_port_record_key(current):
                    runtime_by_key[key] = item
        fallback_port = _single_port_ap_runtime(known_devices[device_id], model, static_ports, raw_ports)
        if fallback_port is not None:
            static_port = _static_port_for_runtime(fallback_port, static_ports)
            item = _port_record(
                fallback_port,
                device_id=device_id,
                previous_samples=previous_samples,
                sample_time=sample_time,
                static_port=static_port,
                model_id=model["canonical_sku"] if model else None,
            )
            if item is not None:
                runtime_by_key[(device_id, item["port_idx"])] = item
    # The Catalog is the left side of this join. A controller may omit a
    # device's runtime port observations entirely, while its resolved static
    # physical topology remains safe and useful to display.
    catalog_device_ids = {
        device_id for device_id, model in device_models.items()
        if _is_ethernet_catalog_model(model)
    }
    if not matched and not catalog_device_ids:
        return None, None
    matched_device_ids.update(catalog_device_ids)

    port_records = []
    for device_id in sorted(matched_device_ids):
        model = device_models.get(device_id)
        static_ports = _static_ethernet_ports(model)
        emitted = set()
        for static in sorted(static_ports.values(), key=lambda port: port["index"]):
            key = (device_id, static["index"])
            entry = runtime_by_key.pop(key, None)
            if entry is not None:
                port_records.append(entry)
            else:
                item = _port_record(
                    {},
                    device_id=device_id,
                    previous_samples=previous_samples,
                    sample_time=sample_time,
                    static_port=static,
                    model_id=model["canonical_sku"],
                )
                if item is not None:
                    port_records.append(item)
            emitted.add(key)
        for key in sorted(runtime_by_key):
            if key[0] == device_id and key not in emitted:
                port_records.append(runtime_by_key.pop(key))
    port_records.sort(key=lambda item: (item["device_id"], item["port_idx"]))
    port_records = port_records[:MAX_UNIFI_SITE_PORT_OBSERVATIONS]

    summary = {"total": len(port_records), "up": sum(1 for item in port_records if item.get("up") is True), "down": sum(1 for item in port_records if item.get("up") is False), "poe_active": 0, "poe_total_power_w": None, "poe_total_source": "unavailable", "poe_max_power_w": None}
    poe_items = [item.get("poe", {}) for item in port_records if isinstance(item.get("poe"), dict)]
    summary["poe_active"] = sum(1 for item in poe_items if item.get("active") is True)
    powers = [item.get("power_w") for item in poe_items if isinstance(item.get("power_w"), (int, float))]
    device_current, device_max = _device_poe_totals(target_detail)
    if device_current is not None:
        summary["poe_total_power_w"] = round(device_current, 2)
        summary["poe_total_source"] = "device_reported"
    elif powers:
        summary["poe_total_power_w"] = round(sum(powers), 2)
        summary["poe_total_source"] = "port_sum"
    if device_max is not None:
        summary["poe_max_power_w"] = round(device_max, 2)
    return port_records, summary

def _lag_records(payload):
    records = []
    for item in _items(payload)[:MAX_API_LAGS]:
        lag_id = _text(_first(item, "lag_id", "lagId", "id"))
        members = _first(item, "lag_member", "lagMember", "members", "ports")
        if isinstance(members, list):
            for member in members[:MAX_API_LAG_MEMBERS]:
                value = _text(member if isinstance(member, str) else _first(member, "id", "port_idx", "portIdx", "name"))
                if lag_id and value:
                    records.append({"lag_id": lag_id, "lag_member": value})
    return records


def _topology_summary(payload):
    links = []
    for item in _items(payload)[:MAX_API_TOPOLOGY_LINKS]:
        source = _identifier(_first(item, "sourceDeviceId", "source_device_id", "source"))
        target = _identifier(_first(item, "targetDeviceId", "target_device_id", "target"))
        state = _text(_first(item, "state", "status", "linkState"))
        if source or target or state:
            record = {}
            if source: record["source_device_id"] = source
            if target: record["target_device_id"] = target
            if state: record["state"] = state
            links.append(record)
    return {"link_count": len(links), "links": links}


def _anomaly_summary(payload):
    items = _items(payload)
    affected = set()
    recent = []
    for item in items[:MAX_API_ANOMALIES]:
        port = _text(_first(item, "port", "port_name", "portName", "port_idx", "portIdx"))
        kind = _text(_first(item, "type", "category", "severity"))
        if port: affected.add(port)
        if kind and len(recent) < 4: recent.append(kind)
    return {"anomaly_count": len(items), "affected_port_count": len(affected), "recent_types": recent}


def _latest_statistics(stats):
    if not isinstance(stats, dict):
        return None
    result = {}
    for output, keys, minimum, maximum in (
        ("cpu_utilization_pct", ("cpuUtilizationPct", "cpu_utilization_pct"), 0, 100),
        ("memory_utilization_pct", ("memoryUtilizationPct", "memory_utilization_pct"), 0, 100),
        ("load_average_1m", ("loadAverage1Min", "load_average_1m"), 0, None),
        ("load_average_5m", ("loadAverage5Min", "load_average_5m"), 0, None),
        ("load_average_15m", ("loadAverage15Min", "load_average_15m"), 0, None),
        ("uptime_seconds", ("uptimeSec", "uptime_seconds"), 0, None),
    ):
        value = _number(_first(stats, *keys), minimum=minimum)
        if value is not None and (maximum is None or value <= maximum):
            result[output] = value
    heartbeat = _text(_first(stats, "lastHeartbeatAt", "last_heartbeat_at"))
    if heartbeat:
        result["last_heartbeat_at"] = heartbeat
    uplink = stats.get("uplink")
    if isinstance(uplink, dict):
        rates = {}
        for output, keys in (("rx_bps", ("rxRateBps", "rx_bps")), ("tx_bps", ("txRateBps", "tx_bps"))):
            value = _number(_first(uplink, *keys), integer=True)
            if value is not None:
                rates[output] = value
        if rates:
            result["uplink"] = rates
    return result or None


def _telemetry(payloads, *, site=None, target=None, previous_samples=None, sample_time=None):
    info = payloads.get("info")
    devices = _items(payloads.get("devices"))
    clients = _items(payloads.get("clients"))
    networks = _items(payloads.get("networks"))
    target_detail = payloads.get("device_detail")
    # Latest statistics are required for target qualification, but the
    # current Device v2 API contract does not expose the raw statistics
    # object. Keep it out of the normalized projection unless each field is
    # explicitly represented by the server model.
    identity_target = dict(target) if isinstance(target, dict) else {}
    if isinstance(target_detail, dict):
        detail_values = dict(target_detail)
        if _text(_first(identity_target, "model", "model_name", "modelName", "device_model")):
            for key in ("model", "model_name", "modelName", "device_model"):
                detail_values.pop(key, None)
        identity_target.update(detail_values)
    identity = _identity(info, devices, identity_target or None)
    controller = _controller(info, target_detail or target)
    extra_wans = [payloads.get(name) for name, _ in WAN_ENDPOINTS if payloads.get(name) is not None]
    extra_wans.extend((_statistics_wans(payloads.get("device_stats")), _statistics_wans(payloads.get("legacy_stat_health")), _statistics_wans(payloads.get("legacy_stat_sysinfo")), _statistics_wans(payloads.get("legacy_stat_device"))))
    wans, uplinks = _wans_and_uplinks(devices, target_detail, extra_wans)
    ports, port_summary = _ports(payloads.get("legacy_stat_device"), target, previous_samples if previous_samples is not None else {}, sample_time if sample_time is not None else time.monotonic(), target_detail=target_detail, devices=devices) if payloads.get("legacy_stat_device") is not None else (None, None)
    site_model = None
    if isinstance(site, dict):
        site_model = {"integration_id": site.get("id"), "internal_reference": site.get("internal_reference"), "name": site.get("name")}
        site_model = {key: value for key, value in site_model.items() if value}
    telemetry = {
        "site": site_model,
        "identity": identity,
        "controller": controller,
        "wans": wans,
        "uplinks": uplinks,
        "temperatures": _temperature_records(devices) or None,
        "clients": _client_summary(clients),
        "devices": _device_summary(devices, target=target, target_detail=target_detail, ports=ports),
        "networks": _network_summary(networks),
        "ports": ports,
        "port_summary": port_summary,
        "lags": _lag_records(payloads["lags"]) if payloads.get("lags") is not None else None,
        "topology": _topology_summary(payloads["topology"]) if payloads.get("topology") is not None else None,
        "anomalies": _anomaly_summary(payloads["port_anomalies"]) if payloads.get("port_anomalies") is not None else None,
        "rps": _rps_projection(payloads.get("legacy_stat_device"), devices, _now()) if payloads.get("devices") is not None else None,
    }
    return telemetry if any(value is not None for value in telemetry.values()) else None


def _request(config, path: str, key: str):
    parsed = urlsplit(config.base_url)
    connection = None
    response = None
    body = b""
    try:
        expected = getattr(config, "tls_sha256", None)
        connection = HTTPSConnection(parsed.hostname, parsed.port or 443, context=_context(config.ca_file, expected), timeout=config.timeout_seconds)
        # Establish and authenticate the TLS peer before transmitting the API
        # credential.  This is essential for explicit pin-only deployments,
        # whose SSL context intentionally does not use the public CA store.
        connection.connect()
        cert = connection.sock.getpeercert(binary_form=True) if connection.sock else b""
        if expected and hashlib.sha256(cert).hexdigest().lower() != expected.lower():
            raise APIError("api_tls_failure")
        connection.request("GET", path, headers={"X-API-Key": key, "Accept": "application/json"})
        response = connection.getresponse()
        body = response.read(MAX_RESPONSE_BYTES + 1)
    except APIError:
        raise
    except TimeoutError as exc:
        raise APIError("api_timeout") from exc
    except ssl.SSLError as exc:
        raise APIError("api_tls_failure") from exc
    except OSError as exc:
        raise APIError("api_transport_failure") from exc
    finally:
        if connection is not None:
            try:
                connection.close()
            except OSError:
                pass
    if len(body) > MAX_RESPONSE_BYTES:
        raise APIError("api_http_error")
    if response is None:
        raise APIError("api_transport_failure")
    if response.status in (401, 403):
        raise APIError("api_auth_failure", status=response.status)
    if response.status == 404:
        raise APIError("api_endpoint_unsupported", status=response.status)
    if response.status < 200 or response.status >= 300:
        raise APIError("api_http_error", status=response.status)
    content_type = response.getheader("Content-Type", "").lower()
    if content_type and "json" not in content_type:
        raise APIError("api_parse_failure", status=response.status)
    try:
        return json.loads(body.decode("utf-8")), response.status
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise APIError("api_parse_failure", status=response.status) from exc


class UniFiAPICollector:
    def __init__(self, config, *, request=None, target_profile=None, ssh_target_host=None, clock=None):
        self.config = config
        self._request = request or _request
        # ``target_profile`` is accepted for source compatibility only. It
        # never participates in target selection or telemetry projection.
        self.ssh_target_host = ssh_target_host
        self.site_selector = getattr(config, "site_id", None)
        self._port_samples = {}
        self._clock = clock or time.monotonic

    def collect(self, *, ssh_identity=None):
        ssh_identity = ssh_identity if isinstance(ssh_identity, dict) else None
        attempted = _now()
        deadline = self._clock() + API_COLLECTION_MAX_SECONDS
        try:
            key = _read_key(self.config.api_key_file)
        except APIError as exc:
            return {"enabled": True, "status": "unavailable", "last_attempt": attempted,
                    "last_success": None, "endpoints": [], "summary": None,
                    "telemetry": None, "error": _safe_error(exc.code)}
        endpoint_results = []
        payloads = {}
        failures = []
        failure_details = {}

        def request_path(path):
            remaining = deadline - self._clock()
            if remaining <= 0:
                raise APIError("api_timeout")
            request_config = copy.copy(self.config)
            object.__setattr__(request_config, "timeout_seconds", min(float(self.config.timeout_seconds), remaining))
            return self._request(request_config, path, key)

        def call(name, path, *, required, report=True):
            try:
                payload, status = request_path(path)
            except APIError as exc:
                error = _safe_error(exc.code)
                if exc.status is not None:
                    error["http_status"] = exc.status
                failure_details[name] = error
                if report:
                    endpoint_results.append({
                        "name": name,
                        "required": required,
                        "status": "unsupported" if exc.code == "api_endpoint_unsupported" else "error",
                        "http_status": exc.status,
                        "error": error,
                    })
                failures.append((name, error, required))
                return None
            if report:
                endpoint_results.append({"name": name, "required": required, "status": "ok", "http_status": status, "error": None})
            payloads[name] = payload
            return payload

        def call_many(name, paths, *, required=False, identities=None):
            successes = []
            errors = []
            for index, path in enumerate(paths[:MAX_API_WANS]):
                try:
                    payload, status = request_path(path)
                    identity = identities[index] if identities is not None and index < len(identities) else None
                    successes.append(_annotate_wan_payload(payload, identity) if identity is not None else payload)
                except APIError as exc:
                    error = _safe_error(exc.code)
                    if exc.status is not None:
                        error["http_status"] = exc.status
                    errors.append(error)
                    if exc.code == "api_timeout" and self._clock() >= deadline:
                        break
            if successes and not errors:
                endpoint_results.append({"name": name, "required": required, "status": "ok", "http_status": 200, "error": None})
                payloads[name] = successes
                return successes
            if successes and errors:
                # A supplemental fan-out can legitimately hit a controller
                # version where only some optional paths exist. Preserve the
                # successful observations, while retaining an unsupported
                # diagnostic for the missing capability.
                if all(error.get("code") == "api_endpoint_unsupported" for error in errors):
                    error = errors[0]
                    endpoint_results.append({"name": name, "required": required, "status": "unsupported", "http_status": error.get("http_status"), "error": error})
                    payloads[name] = successes
                    failures.append((name, error, required))
                    failure_details[name] = error
                    return successes
                error = _safe_error("api_partial_failure")
                endpoint_results.append({"name": name, "required": required, "status": "error", "http_status": None, "error": error})
                payloads[name] = successes
                failures.append((name, error, required))
                failure_details[name] = error
                return successes
            if errors:
                error = errors[0]
                endpoint_results.append({"name": name, "required": required, "status": "unsupported" if error.get("http_status") == 404 else "error", "http_status": error.get("http_status"), "error": error})
                failures.append((name, error, required))
                failure_details[name] = error
            return None

        for name, path in API_ENDPOINTS:
            call(name, path, required=True)

        selected_site = None
        target = None
        sites = payloads.get("sites")
        if sites is not None:
            try:
                selected_site = _resolve_site(sites, self.site_selector)
            except APIError as exc:
                error = _safe_error(exc.code)
                failure_details["sites"] = error
                for item in endpoint_results:
                    if item["name"] == "sites":
                        item.update({"status": "error", "http_status": None, "error": error})
                        break
                failures.append(("sites", error, True))
        if selected_site is not None:
            site_id = selected_site["id"]
            devices = call("devices", _site_path(site_id, "devices"), required=True)
            device_records = _items(devices)
            if devices is not None:
                try:
                    target = _target_device(
                        device_records, target_host=self.ssh_target_host,
                        ssh_identity=ssh_identity,
                    )
                except APIError as exc:
                    error = _safe_error(exc.code)
                    failure_details["target_identity"] = error
                    endpoint_results.append({
                        "name": "target_identity", "required": True,
                        "status": "error", "http_status": None, "error": error,
                    })
                    failures.append(("target_identity", error, True))
                if target is not None:
                    device_id = _identifier(target.get("id"))
                    detail = call("device_detail", _site_path(site_id, "devices", device_id), required=True)
                    if detail is not None and _target_detail_conflicts(target, detail):
                        error = _safe_error("api_target_identity_mismatch")
                        failure_details["device_detail"] = error
                        for item in endpoint_results:
                            if item["name"] == "device_detail":
                                item.update({"status": "error", "http_status": None, "error": error})
                                break
                        failures.append(("device_detail", error, True))
                        payloads.pop("device_detail", None)
                        detail = None
                        target = None
                    if target is not None:
                        call("device_stats", _site_path(site_id, "devices", device_id, "statistics/latest"), required=True)

            # These endpoints describe the selected site, not a single
            # verified gateway. Keep collecting them even when cross-source
            # gateway identity is unresolved, so useful site inventory, ports
            # and RPS data are not discarded with a target-resolution error.
            call("clients", _site_path(site_id, "clients"), required=False)
            call("networks", _site_path(site_id, "networks"), required=False)
            internal_reference = _identifier(selected_site.get("internal_reference"))
            call("lags", _site_path(site_id, "switching/lags"), required=False)
            if internal_reference:
                call("legacy_stat_device", _legacy_site_path(internal_reference, "stat/device"), required=False)
                call("legacy_stat_health", _legacy_site_path(internal_reference, "stat/health"), required=False)
                call("legacy_stat_sysinfo", _legacy_site_path(internal_reference, "stat/sysinfo"), required=False)
                call("topology", _v2_site_path(internal_reference, "topology"), required=False)
                call("port_anomalies", _v2_site_path(internal_reference, "ports/port-anomalies"), required=False)
            call("wan_official", _site_path(site_id, "wans"), required=False)
            if internal_reference:
                call("wan_enriched", _v2_site_path(internal_reference, "wan/enriched-configuration"), required=False)
                call("wan_load_balance", _v2_site_path(internal_reference, "wan/load-balancing/status"), required=False)
                call("wan_load_balance_config", _v2_site_path(internal_reference, "wan/load-balancing/configuration"), required=False)
                call("wan_slas", _v2_site_path(internal_reference, "wan-slas"), required=False)
                groups = _network_groups(payloads.get("wan_enriched"))
                if groups:
                    call_many("wan_isp_status", [_v2_site_path(internal_reference, f"wan/{quote(group, safe='')}/isp-status") for group in groups], identities=groups)

        summary = None
        if "info" in payloads:
            try:
                summary = _summary("info", payloads.get("info"))
            except APIError as exc:
                error = _safe_error(exc.code)
                failure_details["info"] = error
                for item in endpoint_results:
                    if item["name"] == "info":
                        item.update({"status": "error", "error": error})
                        break
                failures.append(("info", error, True))
        telemetry = None
        try:
            telemetry = _telemetry(payloads, site=selected_site, target=target, previous_samples=self._port_samples, sample_time=self._clock())
        except Exception:
            # The HTTP adapter has already decoded JSON before this point.
            # Do not misreport a local projection bug as a response parse error.
            error = _safe_error("api_normalization_failure")
            failure_details["normalization"] = error
            endpoint_results.append({"name": "normalization", "required": True, "status": "error", "http_status": None, "error": error})
            failures.append(("normalization", error, True))
        else:
            endpoint_results.append({"name": "normalization", "required": True, "status": "ok", "http_status": None, "error": None})
        successful_count = sum(1 for item in endpoint_results if item["status"] == "ok" and item["name"] != "normalization")
        required_failures = [error for _, error, required in failures if required]
        optional_failures = [error for _, error, required in failures if not required and error.get("code") != "api_endpoint_unsupported"]
        if required_failures and successful_count:
            error = _safe_error("api_partial_failure")
            status = "partial"
            last_success = attempted if successful_count else None
        elif required_failures:
            error = required_failures[0]
            status = "unavailable"
            last_success = None
        elif optional_failures:
            error = _safe_error("api_partial_failure")
            status = "partial"
            last_success = attempted
        else:
            error = None
            status = "available"
            last_success = attempted
        return {
            "enabled": True,
            "status": status,
            "last_attempt": attempted,
            "last_success": last_success,
            "endpoints": endpoint_results,
            "summary": summary,
            "telemetry": telemetry,
            "error": error,
        }
