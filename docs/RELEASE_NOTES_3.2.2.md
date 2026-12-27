# HardwareStatus 3.2.2 maintenance release

- Accept both `Sector Size` and `Sector Sizes` smartctl text output for logical-sector conversion when JSON is unavailable.
- Reject conflicting logical-sector sizes and preserve a failed SMART verdict when JSON and text disagree. Never assume 512 bytes or substitute physical sector size.
- Preserve the partial, attribute-based health verdict when native SMART RETURN STATUS is unavailable. A usable attribute verdict does not by itself make Hardware or Storage fail.
- The WD My Book Duo 25F6 test exposed identical serial numbers, WWNs and counters on both LUNs. Byte conversion follows the reported logical size, but independent physical-disk counter provenance cannot be verified on that bridge.
- The paired release was validated with the official 3.2.1 Physical Client against the new Server. Historical qualification records remain supported.

No disk settings, RAID, credentials or production configuration are changed by this release. No automatic sysfs fallback is enabled.

## Published identity and field qualification

- [v3.2.2 release](https://github.com/404404/HardwareStatus/releases/tag/v3.2.2), source `bbed7567d97c584c4b204b91c76ac05db1e43252`.
- [Publisher](https://github.com/404404/HardwareStatus/actions/runs/52062780640), paired qualification artifact `17957553879`.
- Server `ghcr.io/404404/hardwarestatus-server@sha256:10d6cd2015bea06310f4a4ebb5dc0936eecef7750bf1e8dfe3f75e4aae2005ef`.
- Client `ghcr.io/404404/hardwarestatus-client@sha256:16a14b4cc2589c8d104e600c63625323865037d39b0dc9d093b2c418984cb52e`.
- RS820 Server and Physical Client passed production qualification, including five natural reports, persistence, identity and orphan continuity, Tokens and desktop/mobile browser checks.

The separate post-release [snapshot-tool fix](https://github.com/404404/HardwareStatus/pull/67) addresses temporary-file removal during a writer alias scan. The original error did not capture errno; a live reproduction returned ENOENT. The fix uses bounded full rescans for recognized temporary files and retains fail-closed checks. Its source and merge are separate from the released product images and tag.
