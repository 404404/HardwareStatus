# UDM SE integration evidence qualification

Status: sanitized read-only field evidence was supplied and reviewed for the
3.0 integration. This note records that evidence; it is not a new live probe,
candidate-image result, or production qualification.

## Identity evidence

The sanitized inventory and device-detail observations identify the gateway
through three independent API/SSH representations:

- Integration API model: `UniFi Dream Machine PRO SE`.
- Legacy model and sysid: `UDMPROSE`, `0xea2c` (59948).
- SSH model: `UniFi Dream Machine SE`.
- Catalog resolution: canonical SKU `UDM-SE` from the locked Catalog V2
  aliases.

The shared platform string `Annapurna Labs Alpine V2 UBNT` is not used as a
unique identity. The fixture preserves pseudonymous identifiers only for
same-site and RPS peer joins.

## Observations and limits

The supplied files are explicitly marked as sanitized live read-only
observations. Their recorded times are retained in the source JSON. The API
inventory was captured at `2026-11-29T13:09:59Z`; API detail, legacy port/RPS
data at `2026-11-29T13:11:51Z`; and SSH, storage, and thermal observations at
`2026-11-29T13:29:54Z`.

- Generic SSH sources for `/proc/stat`, `/proc/meminfo`, `/proc/uptime`, and
  `/proc/loadavg` are present. Only one `/proc/stat` sample is included, so
  this evidence does not establish CPU utilization.
- `ubnt-systool cputemp` reported 48.25 C (normalized to 48.2 C). The separate
  thermal-zone reading was 62 C; the two sensors are not conflated.
- Four bounded fan tachometer channels are present, one at 1200 RPM and three
  at 0 RPM. The physical fan count and PWM semantics remain unknown. No fan
  control value was written.
- `lsblk` observed a 128,035,676,160-byte non-rotational disk and an ext4
  partition mounted at `/ssd1`; the fixture explicitly labels attribution to
  the integrated SSD as consistent but unproven. No separate rotating HDD or
  eMMC block device was observed. HDD-bay installation remains unknown.
- SMART health was read-only and reported `OK`; no self-test was started.
- PSU presence, AC fault, and runtime power-source mapping were not observed.
- The same RPS response snapshot contained six separate DC outputs. Exact
  sanitized peer joins associate 24 W with UDM SE, 23 W with USW Pro HD 24,
  and 79 W with USW Pro Max 24 PoE: 126 W total for that snapshot. This is a
  regression fixture value, not a fixed live acceptance threshold.
- The runtime inventory exposed 11 UDM SE Ethernet ports. WAN/LAN roles remain
  dynamic observations, not inferred from fixed port positions.

## Fixture inventory

| File | Evidence used |
| --- | --- |
| `sanitized/site-inventory.json` | API identities and same-site device set |
| `sanitized/integration-device-detail.json` | Integration API identity/interface observation |
| `sanitized/legacy-port-telemetry.json` | Legacy identity, explicit port indices and WAN observation |
| `sanitized/rps-stat-device.json` | Six-output same-snapshot power and pseudonymous peer links |
| `sanitized/api-target-resolution.json` | Gateway target-selection evidence |
| `sanitized/ssh-generic.json` | Generic read-only SSH sources and system observations |
| `sanitized/thermal-hwmon.json` | Thermal zone, hwmon/sensors values and uncertainty |
| `sanitized/storage.json` | Block device, filesystem and read-only SMART observation |

The `sanitized/README.md` records the sanitization boundary. No private/raw
capture directory is included in this repository. The integration tests
consume only these sanitized files; synthetic vectors remain separately
identified in the test helper and documentation.

## Software qualification boundary

Offline fixture tests and the candidate image smoke validate parsing,
identity resolution, storage semantics, port ownership, Server contracts,
and UI markup. They do not replace the final immutable-candidate deployment,
natural-report, persistence-restart, single-writer, or live-browser checks on
GK50 and RS820+.
