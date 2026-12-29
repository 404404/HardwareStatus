#!/usr/bin/env python3
"""Run a site-scoped UniFi or EasyTier collector without host monitoring."""
import sys

from collector_runtime import build_virtual_collector
from device_client_config import ClientMode, load_client_selection
from device_client_transport import create_device_v2_runner, run_device_v2_with_collector
from multi_device_contracts import ClientContractError


def validate_collector_selection(selection):
    if selection.mode != ClientMode.DEVICE_V2 or selection.device_v2 is None:
        raise ClientContractError("virtual device configuration required")
    config = selection.device_v2
    if config.mode != "virtual" or config.unified_collectors is None:
        raise ClientContractError("virtual device configuration required")
    enabled = {name for name, value in config.unified_collectors.items() if value.get("enabled")}
    if not enabled or enabled - {"unifi", "easytier"}:
        raise ClientContractError("standalone collector supports UniFi and EasyTier")
    return config


def main(arguments=None):
    try:
        config = validate_collector_selection(load_client_selection(sys.argv[1:] if arguments is None else arguments))
        collector = build_virtual_collector(config)
        runner = create_device_v2_runner(
            config, collect_stats=collector.virtual_extension_payload,
            apply_monitors=lambda _monitors: None,
            logger=lambda _message: print("Collector transport event", file=sys.stderr),
        )
        run_device_v2_with_collector(runner, collector)
    except KeyboardInterrupt:
        return 0
    except Exception:
        # Configuration, URLs and transport exceptions may contain credentials.
        print("Collector configuration or runtime unavailable", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
