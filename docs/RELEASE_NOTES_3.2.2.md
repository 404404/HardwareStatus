# HardwareStatus 3.2.2 maintenance candidate

- Accept both `Sector Size` and `Sector Sizes` smartctl text output for logical-sector conversion when JSON is unavailable.
- Reject conflicting logical-sector sizes and preserve a failed SMART verdict when JSON and text disagree. Never assume 512 bytes or substitute physical sector size.
- Preserve the partial, attribute-based health verdict when native SMART RETURN STATUS is unavailable. A usable attribute verdict does not by itself make Hardware or Storage fail.
- The WD My Book Duo 25F6 test exposed identical serial numbers, WWNs and counters on both LUNs. Byte conversion follows the reported logical size, but independent physical-disk counter provenance cannot be verified on that bridge.
- The paired candidate validates the official 3.2.1 Physical Client against the new Server. Historical qualification records remain supported.

No disk settings, RAID, credentials or production configuration are changed by this candidate. No automatic sysfs fallback is enabled.
