# UniFi monitoring design

UniFi is a generic, read-only remote-observation domain with optional
runtime-identity adapters. It is neither a
controller manager, device-discovery service, inventory database, remote shell,
nor configuration channel.

```text
fixed symbolic sources → bounded SSH/API observations → runtime identity
       → verified frozen Catalog alias → static capability + runtime telemetry
       → Device v2 → Server → /json/stats.json → UniFi and Diagnostics tabs
```

## Authority and ownership

The vendored deterministic bundle in `clients/unifi_catalog/` is the sole
authority for maintained static hardware facts. A configured hint selects no
source or hardware identity. API runtime identity must resolve
through a verified Catalog alias before static ports, connector type, PoE,
storage, power, or processor data is projected. Unknown/candidate identity
retains runtime observations but receives no inferred static facts.

The configured `profile` is only a bounded hint: omitted means `auto`, and
legacy `udw`/`ucg-max` plus safe future slugs such as `udm-se` all load the same
fixed generic strategy. The hint is never used as a file path, module name,
remote command, target score, or static capability source. Runtime API gateway
selection requires an explicit gateway role or verified Catalog gateway
alias; explicitly offline records are excluded. Binding requires positive
cross-source evidence: exact configured/API IP, an API management address
observed on the SSH-authenticated host, or an API inventory MAC observed on
that host. Evidence must identify one unique gateway. Conflicting evidence is
`api_target_identity_mismatch`, multiple candidates are
`api_target_ambiguity`, and missing evidence is
`api_target_identity_unresolved`. A sole gateway, profile, name, or shared
platform string is not identity proof. Site-level API observations remain
available when identity is unresolved, while gateway-specific detail,
statistics, and static capabilities are withheld. Device names and configured
hints cannot select a target. DNS names are not resolved for fuzzy identity
matching. Optional model adapters are selected
from an internal canonical-SKU registry after Catalog resolution. UDW and UCG
Max retain their qualified adapters; UDM SE uses the fixed generic strategy
because the sanitized field evidence did not establish an additional
model-specific source. Without API identity, generic SSH collection remains
available and model-specific observations/static capabilities remain unknown.

An unresolved binding is recorded as a required logical `target_identity`
endpoint (not an HTTP request). This endpoint is part of the 3.0 extension
contract; a strict RC3 Server does not accept it. RC3 Client → 3.0 Server is
supported, but 3.0 Client → RC3 Server is not. Rollback must stop the 3.0
Client before restoring the matching RC3 Server/Client, compatible
configuration, and pre-upgrade state snapshot.

Physical port ownership uses `(device_id, port_idx)`. Runtime port records,
static rows, WAN data, uplinks, fan readings, storage, and power remain attached
to the verified device/interface they belong to. Numeric management-IP ordering
is independent from physical port ordering. Latest speed-test data attaches
only to an explicitly qualified WAN identity; it never becomes link speed.

## Capability and observation semantics

`supported`, `present`, and `observed` are separate. Unsupported storage or
power telemetry is hidden rather than rendered as an empty failure; supported
but unpopulated media remains visible as not installed. Static hardware capacity
is not overwritten by mounted filesystem usable capacity.

Runtime fan RPM is an observation, not proof of a physical-fan fault. A zero
RPM reading can be `observed_zero_rpm`; missing input is `not_observed`.
Physical capability remains what the verified Catalog or qualified evidence
states. No fan/PWM or storage control path is read for control or written.

PoE visibility and maximum port speed are static capability decisions. Runtime
absence is not proof of non-PoE, and negotiated speed is not a hardware maximum.

## Optional USP-RPS component

RPS telemetry is a separate optional `unifi.rps` component. It reuses the
existing bounded, read-only `legacy_stat_device` API observation; it does not
add an arbitrary endpoint or remote command. The controller device list is
resolved through the pinned Catalog's exact verified `USP RPS` API identity,
then joined to the legacy observation only by an exact internal device
identity. Names, IPs, list positions, and model capability alone never create
a protected-device relationship.

Catalog model schema v2 represents six numbered DC outputs separately from the
RJ45 management interface. Static 11.5 V / 350 W and 52 V / 600 W rail ratings
remain two independent capabilities. They are not added as one available
capacity, copied into runtime measurements, or assigned to an individual
output without evidence. Runtime telemetry stays on the observed 12 V and 54 V
output buses for each port; these bus labels are not mapped onto the differently
named static Catalog ratings.

`connected_standby` and `delivering_power` are distinct states; `power_active`
and `power_delivering` are independently nullable observations. Measured
output watts are shown only when both same-port output-bus power readings are
available. The total is shown only as a complete six-port same-snapshot sum,
explicitly labeled `same_sample_port_sum`; otherwise power remains null. No
`power_source` numeric mapping is interpreted, and RPS delivery is not an AC
failure signal—the protected device may intentionally have its AC input
disconnected.

RPS has its own bounded schema version and `unifi/rps` component diagnostic.
`not_observed`, `partial`, `unavailable`, and `stale` remain scoped to RPS and
do not degrade ordinary UniFi device monitoring. No failover or supply-switch
operation is performed to obtain telemetry.

## Failure and security boundary

Host-key, authentication, timeout, TLS, transport, and parsing failures keep a
previous valid UniFi snapshot where available, mark that domain stale, and
expose a bounded safe error. They do not change the collector host Device v2
identity or unrelated domain health. Recovery clears current UniFi error/stale
state after a valid observation.

Sources are code-side symbolic IDs. Transport uses fixed argv, bounded output,
timeouts, strict known-host verification, protected file-backed credentials,
and API TLS pinning. No remote command, arbitrary path, raw response, private
configuration, or credential reaches persistence or the UI.

Compatibility: the Device v2 field remains named `profile`, but describes the
configured hint. The new Client emits `auto` when the hint is omitted and
treats unsupported CPU-temperature collection as unavailable. Existing
`udw`/`ucg-max` hints remain accepted. Candidate image CI exercises a
digest-pinned RC3 Client against the new Server; source-level schema inspection
alone is not a binary compatibility result. A 3.0 Client reporting new hints
or storage members to a strict RC3 Server is unsupported. Rollback must restore
matched old Server/Client images together with corresponding configuration
and pre-upgrade state; stopping the Client does not downgrade Server
persistence.

Sanitized UDM SE field evidence supports generic `/proc`, temperature,
fan-channel, storage, and API observations. It does not establish a physical
fan count, HDD-bay population, eMMC block-device presence, PSU presence, AC
fault, or power-source mapping. Those remain unknown/not observed rather than
being inferred from a model hint or neighboring capability.
