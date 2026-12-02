"""Generic, bounded UniFi normalization for Device v2 telemetry."""
import copy
import math
from datetime import datetime, timezone


def _timestamp(raw):
    return raw.get("collected_at") or datetime.now(timezone.utc).isoformat()


def _error(code):
    messages = {
        "host_key_configuration": "UniFi SSH host-key configuration is unavailable",
        "host_key_failure": "UniFi SSH host-key verification failed",
        "ssh_auth_failure": "UniFi SSH authentication failed",
        "ssh_timeout": "UniFi SSH timed out",
        "parse_failure": "UniFi telemetry parsing failed",
    }
    return {
        "code": code if code in messages else "ssh_transport_failure",
        "message": messages.get(code, "UniFi SSH transport is unavailable"),
        "source": "unifi",
        "retryable": code not in {"host_key_configuration", "host_key_failure", "ssh_auth_failure"},
        "http_status": None,
    }


def _parse_cpu(line):
    fields = line.split()
    if not fields or fields[0] != "cpu" or len(fields) < 5:
        raise ValueError("invalid /proc/stat cpu line")
    try:
        values = [int(value) for value in fields[1:]]
    except ValueError as exc:
        raise ValueError("invalid /proc/stat cpu line") from exc
    if any(value < 0 for value in values):
        raise ValueError("invalid /proc/stat cpu line")
    return sum(values), values[3] + (values[4] if len(values) > 4 else 0)


def _parse_mem(mem):
    required = {"MemTotal", "MemFree", "Buffers", "Cached", "SwapTotal", "SwapFree"}
    if not isinstance(mem, dict) or not required <= set(mem):
        raise ValueError("invalid meminfo keys")
    try:
        values = {key: int(value) * 1024 for key, value in mem.items()}
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid meminfo values") from exc
    if any(value < 0 for value in values.values()) or values["MemTotal"] <= 0:
        raise ValueError("invalid meminfo values")
    available = values.get("MemAvailable")
    source = "mem_available"
    if available is None:
        available = values["MemFree"] + values["Buffers"] + values["Cached"]
        source = "fallback_memfree_buffers_cached"
    if available < 0 or available > values["MemTotal"]:
        raise ValueError("invalid meminfo values")
    values["MemAvailable"] = available
    values["AvailableSource"] = source
    return values


def _cpu_delta(total, idle, previous):
    baseline = previous.get("_cpu_baseline") if previous else None
    if not baseline:
        return None, "insufficient_delta"
    old_total, old_idle = baseline.get("total"), baseline.get("idle")
    if not isinstance(old_total, int) or not isinstance(old_idle, int):
        return None, "invalid_sample"
    if total < old_total or idle < old_idle:
        return None, "counter_reset"
    delta_total, delta_idle = total - old_total, idle - old_idle
    if delta_total == 0:
        return None, "zero_delta"
    if delta_idle > delta_total:
        return None, "invalid_sample"
    return round((delta_total - delta_idle) / delta_total * 100, 2), None


def _state_for_rpm(rpm):
    return "observed_zero_rpm" if rpm == 0 else "observed"


def _cache_section(cache, names):
    if not isinstance(cache, dict):
        return None
    for name in names:
        value = cache.get(name)
        if isinstance(value, (dict, list)):
            return value
    for value in cache.values():
        if isinstance(value, dict):
            nested = _cache_section(value, names)
            if nested is not None:
                return nested
    return None


def _cache_fans(cache):
    # UDW polling cache exposes system fan tachometers under thermal.
    # Check this top-level section before recursive compatibility lookup;
    # PSU records also contain a nested fan map.
    thermal = cache.get("thermal") if isinstance(cache, dict) else None
    if isinstance(thermal, dict):
        thermal_result = {}
        for key in sorted(thermal, key=lambda item: (not str(item).isdigit(), str(item))):
            child = thermal.get(key)
            if not isinstance(child, dict):
                continue
            rpm = child.get("fan_speed", child.get("rpm"))
            if isinstance(rpm, (int, float)) and not isinstance(rpm, bool) and rpm >= 0:
                thermal_result[f"fan{len(thermal_result) + 1}"] = rpm
            if len(thermal_result) >= 16:
                break
        if thermal_result:
            return thermal_result
    section = _cache_section(cache, ("fans", "fan"))
    if isinstance(section, dict):
        result = {}
        for key, value in section.items():
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                result[str(key)] = value
            elif isinstance(value, dict):
                rpm = value.get("rpm", value.get("speed"))
                if isinstance(rpm, (int, float)) and not isinstance(rpm, bool):
                    result[str(value.get("id", key))] = rpm
        return result
    if isinstance(section, list):
        result = {}
        for value in section[:16]:
            if isinstance(value, dict):
                rpm = value.get("rpm", value.get("speed"))
                ident = value.get("id", value.get("name"))
                if isinstance(ident, str) and isinstance(rpm, (int, float)) and not isinstance(rpm, bool):
                    result[ident] = rpm
        return result
    thermal = _cache_section(cache, ("thermal",))
    if isinstance(thermal, dict):
        thermal_result = {}
        for key in sorted(thermal, key=lambda item: (not str(item).isdigit(), str(item))):
            child = thermal.get(key)
            if not isinstance(child, dict):
                continue
            rpm = child.get("fan_speed", child.get("rpm"))
            if isinstance(rpm, (int, float)) and not isinstance(rpm, bool) and rpm >= 0:
                thermal_result[f"fan{len(thermal_result) + 1}"] = rpm
            if len(thermal_result) >= 16:
                break
        if thermal_result:
            return thermal_result
    result = {}
    def visit(value, depth=0):
        if depth > 4 or len(result) >= 16:
            return
        if isinstance(value, dict):
            for key, child in value.items():
                lowered = str(key).lower()
                if lowered.startswith("fan") and lowered[3:].isdigit():
                    if isinstance(child, (int, float)) and not isinstance(child, bool):
                        result[lowered] = child
                    elif isinstance(child, dict):
                        rpm = child.get("rpm", child.get("speed"))
                        if isinstance(rpm, (int, float)) and not isinstance(rpm, bool):
                            result[lowered] = rpm
                visit(child, depth + 1)
        elif isinstance(value, list):
            for child in value[:16]:
                visit(child, depth + 1)
    visit(cache)
    return result


def _cache_records(cache, names):
    section = _cache_section(cache, names)
    if isinstance(section, list):
        return [item for item in section[:8] if isinstance(item, dict)]
    if isinstance(section, dict):
        result = []
        for key, value in section.items():
            if isinstance(value, dict):
                item = dict(value)
                item.setdefault("id", str(key))
                result.append(item)
        return result[:8]
    return []


def _fan_item(fan_id, rpm, supported, present):
    if isinstance(rpm, bool) or not isinstance(rpm, int) or rpm < 0:
        rpm = None
    if rpm is not None:
        present = "present"
    return {
        "id": fan_id,
        "supported": supported,
        "present": present,
        "observed": rpm is not None,
        "rpm": rpm,
        "state": _state_for_rpm(rpm) if rpm is not None else "not_observed",
        "error": None,
    }


def _fans(raw_fans, hardware_cache=None, model=None):
    observed = raw_fans if isinstance(raw_fans, dict) else {}
    if not observed and hardware_cache is not None:
        observed = _cache_fans(hardware_cache)
    output, ignored = [], []
    catalog_fans = model.get("fans") if isinstance(model, dict) else None
    status = catalog_fans.get("status") if isinstance(catalog_fans, dict) else None
    count = catalog_fans.get("count") if isinstance(catalog_fans, dict) else None
    if status == "absent":
        for fan_id in observed:
            ignored.append({"id": str(fan_id), "reason": "catalog_absent"})
        return output, ignored
    if status == "present" and isinstance(count, int) and not isinstance(count, bool) and count > 0:
        fan_ids = [f"fan{index}" for index in range(1, min(count, 16) + 1)]
        for fan_id in fan_ids:
            output.append(_fan_item(fan_id, observed.get(fan_id), "supported", "present"))
        return output, ignored
    # An unknown Catalog fan capability, or an unrecognized model, may still
    # report a bounded runtime tachometer. Preserve it without a hardware
    # claim sourced from the collection profile.
    for fan_id, rpm in list(observed.items())[:16]:
        if not isinstance(fan_id, str) or not fan_id or not fan_id.lower().startswith("fan"):
            ignored.append({"id": str(fan_id), "reason": "invalid_fan_id"})
            continue
        output.append(_fan_item(fan_id, rpm, "unknown", "unknown"))
    return output, ignored


def _model_power(model):
    if not isinstance(model, dict) or not isinstance(model.get("power"), dict):
        return None
    config = model["power"]
    slots = config.get("psu_slots")
    slots = slots if isinstance(slots, int) and not isinstance(slots, bool) else 0
    return {
        "supported": slots > 0,
        "psu_slots": slots,
        "psu_unit_capacity_w": config.get("psu_unit_capacity_w"),
        "controller_reference_capacity_w": config.get("controller_reference_capacity_w"),
        "max_device_consumption_w": config.get("max_device_consumption_w"),
        "absolute_max_poe_budget_w": config.get("absolute_max_poe_budget_w"),
        "power_profiles": copy.deepcopy(config.get("power_profiles", [])),
    }


def _model_poe(model):
    if not isinstance(model, dict):
        return None
    ports = model.get("ports", {}).get("items", [])
    power = model.get("power", {})
    limits = {
        str(port["index"]): port["poe_max_power_w"]
        for port in ports
        if port.get("poe_out") is True and port.get("poe_max_power_w") is not None
    }
    absolute = power.get("absolute_max_poe_budget_w")
    supported = any(port.get("poe_out") is True for port in ports)
    return {
        "supported": supported,
        "absolute_max_poe_budget_w": absolute,
        "total_max_power_w": absolute,
        "port_max_power_w": limits,
    }


def _power(hardware_cache=None, model=None):
    capability = _model_power(model)
    slots = capability["psu_slots"] if isinstance(capability, dict) else 0
    # `dynamic` is a model capability, not a runtime presence observation.
    # Preserve that uncertainty as `unknown` until a qualified sensor mapping
    # proves an individual PSU slot is present or absent.
    present = "unknown"
    result = [{
        "id": f"psu{index}", "supported": "supported", "present": present,
        "observed": False, "state": "not_observed", "error": None,
    } for index in range(1, slots + 1)]
    records = _cache_records(hardware_cache, ("power_supplies", "psus", "power_supply", "psu")) if hardware_cache else []
    if not isinstance(model, dict):
        result = []
        for position, record in enumerate(records[:8], 1):
            item = {"id": f"psu{position}", "supported": "unknown", "present": "unknown", "observed": False, "state": "not_observed", "error": None}
            if record.get("present") in {True, False}:
                item["present"] = "present" if record["present"] else "not_present"
            watts = record.get("power_w", record.get("power"))
            fan_rpm = record.get("fan_rpm", record.get("rpm"))
            if isinstance(watts, (int, float)) and not isinstance(watts, bool) and watts >= 0:
                item["power_w"] = watts
            if isinstance(fan_rpm, (int, float)) and not isinstance(fan_rpm, bool) and fan_rpm >= 0:
                item["fan_rpm"] = int(fan_rpm)
            if "power_w" in item or "fan_rpm" in item:
                item["present"] = "present"
                item["observed"] = True
                item["state"] = "observed"
            result.append(item)
        return result
    for record in records:
        # DSM cache uses zero-based keys and stable psu1/psu2 labels.
        ident = str(record.get("label", record.get("id", record.get("slot", ""))))
        index = next((i for i in range(len(result)) if result[i]["id"].lower() == ident.lower() or str(i + 1) == ident), None)
        if index is None and ident.isdigit():
            zero_based = int(ident)
            if 0 <= zero_based < len(result):
                index = zero_based
        if index is None:
            continue
        item = result[index]
        if record.get("present") in {True, False}:
            item["present"] = "present" if record["present"] else "not_present"
        watts = record.get("power_w", record.get("power"))
        fan_rpm = record.get("fan_rpm", record.get("rpm"))
        if fan_rpm is None and isinstance(record.get("fan"), dict):
            fan_values = [value for value in record["fan"].values() if isinstance(value, (int, float)) and not isinstance(value, bool)]
            fan_rpm = fan_values[0] if fan_values else None
        if isinstance(watts, (int, float)) and not isinstance(watts, bool) and watts >= 0:
            item["power_w"] = watts
        if isinstance(fan_rpm, (int, float)) and not isinstance(fan_rpm, bool) and fan_rpm >= 0:
            item["fan_rpm"] = int(fan_rpm)
        if "power_w" in item or "fan_rpm" in item:
            item["present"] = "present"
            item["observed"] = True
            item["state"] = "observed"
    return result


def _storage(hardware_cache=None, model=None, filesystem=None):
    result = {
        "emmc": {"supported": "unknown", "present": "unknown", "observed": False, "capacity_bytes": None},
        "ssd": {"supported": "unknown", "present": "unknown", "observed": False, "capacity_bytes": None},
        "hdd": {"supported": "unknown", "present": "unknown", "observed": False, "capacity_bytes": None},
        "nvme": {"supported": "unknown", "present": "unknown", "observed": False, "capacity_bytes": None},
        "sata_ssd": {"supported": "unknown", "present": "unknown", "observed": False, "capacity_bytes": None},
        "tf": {"supported": "unknown", "present": "unknown", "observed": False, "capacity_bytes": None},
    }
    if isinstance(model, dict):
        storage = model.get("storage", {})
        items = storage.get("items", [])
        if storage.get("complete") is True:
            for capability in result.values():
                capability["supported"] = "unsupported"
                capability["present"] = "not_present"
        aliases = {"emmc": "emmc", "ssd": "ssd", "hdd": "hdd", "nvme": "nvme", "sata_ssd": "sata_ssd", "microsd": "tf", "tf": "tf"}
        for capability in items:
            name = aliases.get(capability.get("type"))
            if name is None:
                continue
            result[name] = {
                "supported": "supported",
                "present": "not_present" if capability["default_presence"] == "not_populated" else capability["default_presence"],
                "observed": False,
                "capacity_bytes": capability["capacity_bytes"],
            }
    records = _cache_records(hardware_cache, ("storage", "storages", "disks", "block_devices")) if hardware_cache else []
    if hardware_cache:
        flash_meta = {item.get("id"): item for item in _cache_records(hardware_cache, ("flash",))}
        for record in _cache_records(hardware_cache, ("flash_sysfs",)):
            item = dict(record)
            metadata = flash_meta.get(record.get("id"), {})
            info = record.get("info") if isinstance(record.get("info"), dict) else {}
            item["category"] = "sata_ssd"
            item.setdefault("present", metadata.get("present", bool(record.get("node"))))
            if info.get("size") is not None:
                item.setdefault("capacity_bytes", info.get("size"))
            records.append(item)
        for record in _cache_records(hardware_cache, ("sdcard",)):
            item = dict(record)
            item["category"] = "tf"
            records.append(item)
    aliases = {
        "ssd": {"ssd"},
        "sata_ssd": {"sata_ssd", "sata"},
        "tf": {"tf", "sd", "mmc", "tf_card"},
        "nvme": {"nvme"},
    }
    for record in records:
        category = str(record.get("category", record.get("type", record.get("id", "")))).lower().replace("-", "_")
        name = next((key for key, values in aliases.items() if category in values or any(value in category for value in values)), None)
        if name == "sata_ssd" and result["sata_ssd"].get("supported") != "supported" and result["ssd"].get("supported") == "supported":
            # Older fixed-source records call the UDW's Catalog `ssd` device
            # a SATA SSD. Preserve that observation without changing the
            # Catalog's generic SSD media type or labeling UDM-SE storage as
            # SATA when the Catalog does not claim that interface.
            name = "ssd"
        if name is None or name not in result:
            continue
        item = result[name]
        # A runtime disk record cannot override an authoritative unsupported
        # capability. In particular, a generic block-device probe must not
        # turn UCG Max's unsupported SATA/TF entries into rendered storage.
        if item.get("supported") == "unsupported":
            continue
        if record.get("present") in {True, False}:
            item["present"] = "present" if record["present"] else "not_present"
        for output, keys in (("capacity_bytes", ("capacity_bytes", "total_bytes", "size_bytes")), ("used_bytes", ("used_bytes", "used")), ("available_bytes", ("available_bytes", "free_bytes", "available")), ("usage_percent", ("usage_percent", "used_percent", "usage_pct"))):
            value = next((record.get(key) for key in keys if record.get(key) is not None), None)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0:
                if output == "capacity_bytes" and item.get("capacity_bytes") is not None:
                    # A Catalog capacity is authoritative hardware metadata;
                    # a runtime disk probe may only fill an unknown value.
                    if value > 0:
                        item["present"] = "present"
                        item["observed"] = True
                    continue
                item[output] = value
                if output == "capacity_bytes" and value > 0:
                    item["present"] = "present"
                    item["observed"] = True
        if item.get("present") == "present" and item.get("capacity_bytes") is not None:
            item["observed"] = True
    if isinstance(filesystem, dict) and filesystem.get("status") == "available":
        item = result.get("sata_ssd")
        if item is None or item.get("supported") != "supported":
            item = result.get("ssd")
        if item is not None and item.get("supported") == "supported" and filesystem.get("mountpoint") == "/ssd1":
            filesystem_total_observed = False
            for output in ("filesystem_total_bytes", "used_bytes", "available_bytes", "usage_percent"):
                value = filesystem.get(output)
                if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0:
                    item[output] = value
                    if output == "filesystem_total_bytes" and value > 0:
                        filesystem_total_observed = True
            if filesystem_total_observed:
                item["present"] = "present"
                item["observed"] = True
    return result


def _api_observation(raw, previous=None):
    value = raw.get("api")
    if isinstance(value, dict):
        return value
    if isinstance(previous, dict) and isinstance(previous.get("api"), dict):
        return previous["api"]
    return {"enabled": False, "status": "disabled", "last_attempt": None, "last_success": None, "endpoints": [], "summary": None, "error": None}


def _api_and_rps_observation(raw, previous=None):
    api = copy.deepcopy(_api_observation(raw, previous))
    telemetry = api.get("telemetry") if isinstance(api, dict) else None
    rps_raw = telemetry.pop("rps", None) if isinstance(telemetry, dict) else None
    if isinstance(rps_raw, dict):
        return api, _normalize_rps(rps_raw)
    old_rps = previous.get("rps") if isinstance(previous, dict) else None
    if isinstance(old_rps, dict):
        old_rps = copy.deepcopy(old_rps)
        old_rps["stale"] = True
        for device in old_rps.get("devices", []):
            if isinstance(device, dict):
                device["stale"] = True
    return api, old_rps if isinstance(old_rps, dict) else None


def _normalize_rps(raw):
    """Keep the optional RPS component bounded and separate from host power."""
    if not isinstance(raw, dict):
        return None
    devices = []
    for device in raw.get("devices", [])[:8] if isinstance(raw.get("devices"), list) else []:
        if not isinstance(device, dict):
            continue
        ports = []
        for port in device.get("ports", [])[:6] if isinstance(device.get("ports"), list) else []:
            if not isinstance(port, dict):
                continue
            ports.append({
                "index": port.get("index"),
                "connection_state": port.get("connection_state", "unknown"),
                "power_active": port.get("power_active"),
                "power_delivering": port.get("power_delivering"),
                "protected_device_id": port.get("protected_device_id"),
                "protected_device_model": port.get("protected_device_model"),
                "relationship_status": port.get("relationship_status", "not_observed"),
                "observed_at": port.get("observed_at"),
                "output_12v": copy.deepcopy(port.get("output_12v", {"voltage_v": None, "current_a": None, "power_w": None})),
                "output_54v": copy.deepcopy(port.get("output_54v", {"voltage_v": None, "current_a": None, "power_w": None})),
                "measured_power_w": port.get("measured_power_w"),
                "power_quality": port.get("power_quality", "unavailable"),
            })
        devices.append({
            "device_id": device.get("device_id"),
            "model": device.get("model"),
            "legacy_model": device.get("legacy_model"),
            "model_id": device.get("model_id"),
            "model_profile_status": device.get("model_profile_status", "unknown"),
            "capabilities": copy.deepcopy(device.get("capabilities")),
            "status": device.get("status", "unknown"),
            "firmware": device.get("firmware"),
            "identity_status": device.get("identity_status", "unmatched"),
            "telemetry_observed": bool(device.get("telemetry_observed")),
            "observed_at": device.get("observed_at"),
            "stale": bool(device.get("stale", True)),
            "ports": ports,
            "total_output_power_w": device.get("total_output_power_w"),
            "total_output_power_quality": device.get("total_output_power_quality", "unavailable"),
        })
    return {
        "schema_version": raw.get("schema_version", 1),
        "source": raw.get("source", "legacy_stat_device"),
        "supported": bool(raw.get("supported")),
        "collection_status": raw.get("collection_status", "not_observed"),
        "observed": bool(raw.get("observed")),
        "collected_at": raw.get("collected_at"),
        "stale": bool(raw.get("stale")),
        "error": copy.deepcopy(raw.get("error")),
        "devices": devices,
    }


def normalize(profile, raw, previous=None, model=None, *, profile_hint=None):
    now = _timestamp(raw)
    configured_hint = profile_hint or profile.get("profile_hint", "auto")
    api_observation, rps_observation = _api_and_rps_observation(raw, previous)
    transport = raw.get("transport", {})
    if not transport.get("ok"):
        return {
            "profile": configured_hint,
            "transport": {"status": "unavailable", "last_attempt": now,
                          "last_success": previous.get("updated_at") if previous else None},
            "api": api_observation,
            "rps": rps_observation,
            "power": _model_power(model),
            "poe": _model_poe(model),
            "system": previous.get("system") if previous else None,
            "fans": previous.get("fans", []) if previous else [],
            "power_supplies": previous.get("power_supplies", _power(model=model)) if previous else _power(model=model),
            "storage": previous.get("storage", _storage(model=model)) if previous else _storage(model=model),
            "diagnostics": previous.get("diagnostics", {"collection_status": "unavailable", "ignored_observations": []}) if previous else {"collection_status": "unavailable", "ignored_observations": []},
            "updated_at": previous.get("updated_at") if previous else None,
            "stale": True,
            "error": _error(transport.get("error")),
        }
    generic = raw["generic"]
    mem = _parse_mem(generic["meminfo"])
    total, idle = _parse_cpu(generic["proc_stat_cpu"])
    cpu_pct, cpu_reason = _cpu_delta(total, idle, previous)
    try:
        uptime = float(generic["uptime_raw"].split()[0])
        load = [float(value) for value in generic["loadavg_raw"].split()[:3]]
    except (TypeError, ValueError, IndexError) as exc:
        raise ValueError("invalid generic observation") from exc
    temperature = None
    try:
        candidate_temperature = float(generic.get("cpu_temperature_raw"))
    except (TypeError, ValueError):
        candidate_temperature = None
    if (candidate_temperature is not None and math.isfinite(candidate_temperature)
            and -100 <= candidate_temperature <= 250):
        temperature = candidate_temperature
    if (
        len(load) != 3
        or not math.isfinite(uptime)
        or uptime < 0
        or any(not math.isfinite(value) or value < 0 for value in load)
    ):
        raise ValueError("invalid generic observation")
    diagnostics_raw = raw.get("diagnostics", {}) if isinstance(raw.get("diagnostics", {}), dict) else {}
    hardware_cache = diagnostics_raw.get("hardware_cache") if isinstance(diagnostics_raw.get("hardware_cache"), (dict, list)) else None
    fan_observations = diagnostics_raw.get("fans", {})
    fans, ignored = _fans(fan_observations, hardware_cache, model)
    diagnostic_status = "available" if raw.get("diagnostics") else "not_collected"
    if raw.get("diagnostics", {}).get("collection_status") == "unavailable":
        diagnostic_status = "unavailable"
    return {
        "profile": configured_hint,
        "transport": {"status": "available", "last_attempt": now, "last_success": now},
        "api": api_observation,
        "rps": rps_observation,
        "power": _model_power(model),
        "poe": _model_poe(model),
        "system": {
            "cpu_model": (model.get("processor", {}).get("model") if isinstance(model, dict) and isinstance(model.get("processor"), dict) else None),
            "cpu_usage_percent": cpu_pct,
            "cpu_usage_reason": cpu_reason,
            "cpu_temperature_c": temperature,
            "memory": {
                "total_bytes": mem["MemTotal"], "available_bytes": mem["MemAvailable"],
                "free_bytes": mem["MemFree"], "buffers_bytes": mem["Buffers"],
                "cached_bytes": mem["Cached"], "swap_total_bytes": mem["SwapTotal"],
                "swap_free_bytes": mem["SwapFree"], "used_bytes": mem["MemTotal"] - mem["MemAvailable"],
                "used_percent": round((mem["MemTotal"] - mem["MemAvailable"]) / mem["MemTotal"] * 100, 2),
                "available_source": mem["AvailableSource"],
            },
            "uptime_seconds": uptime,
            "load_average": {"one_minute": load[0], "five_minutes": load[1], "fifteen_minutes": load[2]},
        },
        "fans": fans,
        "power_supplies": _power(hardware_cache, model),
        "storage": _storage(hardware_cache, model, raw.get("filesystem")),
        "diagnostics": {"collection_status": diagnostic_status, "ignored_observations": ignored, "hardware_cache_status": diagnostics_raw.get("hardware_cache_status", "unavailable")},
        "updated_at": now,
        "stale": False,
        "error": None,
        "_cpu_baseline": {"total": total, "idle": idle},
    }
