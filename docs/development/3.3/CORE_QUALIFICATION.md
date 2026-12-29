# Core functionality and field qualification

## Implementation and evidence

| Area | Source implementation | Isolated evidence | Field status |
| --- | --- | --- | --- |
| UniFi | `clients/unifi_collector.py` supports configured SSH and API collection, with model profiles and normalized results. A virtual client can run separately from a physical host. | Collector and configuration tests, API/SSH fixtures and Device v2 transport tests. | PENDING per gateway and firmware. |
| EasyTier | `clients/easytier_collector.py` projects CLI state. A virtual client or the scoped HTTPS `clients/easytier_reporter.py` can report it. | Collector, reporter, receiver and freshness tests. | PENDING per node and CLI version. |
| Keystone | `scripts/collect_keystone_status.py` validates exports or polls explicit status URLs. `server/keystone_api.go` also supports one direct endpoint. | Synthetic HTTP, validation, projection, failover and server adapter tests. | PENDING deployed version and endpoint policy. |
| Topology | Stable site, gateway, device and service IDs bind targets independently of the collecting device. A site can own multiple subnets and clients. Services can attach to a gateway or site. | Validation, frontend source selection, topology browser scenarios and synthetic preview. | PENDING live ownership verification. |
| Compatibility | Existing legacy client path remains separate from Device v2. Lucky continues to run on the full client. | Existing legacy, configuration and migration regression suites. | PENDING actual 3.2.x pairing. |

Source selection prefers fresh successful reports in configured order. A target explicitly reported offline or stopped remains a valid observation. Failed collection may fall back to a healthy alternative. Stale observations do not establish health. A virtual collector's target binding must match the registry. Physical bindings require operator verification because the report does not identify the remote authority.

## Deployment examples

Start from the synthetic [virtual UniFi](../../../config/examples/client-virtual-unifi.example.json), [virtual EasyTier](../../../config/examples/client-virtual-easytier.example.json), [mixed client](../../../config/examples/client-virtual-mixed.example.json), [registry](../../../config/examples/device-registry-virtual-mixed.example.json), [topology](../../../config/examples/topology.example.json) and [Reporter](../../../config/examples/easytier-reporter.example.json) examples. Each virtual client needs its own registered identity and scoped token. Match the registry target authority and topology source IDs. Examples do not authorize network access.

The client image includes `/app/collector_client.py`. For a dedicated collector, run it with the existing Device v2 configuration file using `HARDWARESTATUS_CONFIG_FILE`. It accepts only UniFi and EasyTier, and never initializes host metrics. The regular client entry points remain available for mixed collection. Provide configuration and credential files with the required private permissions, a trusted CA, and verified SSH host keys. Do not put real secrets in examples or shell history.

Use `scripts/collect_keystone_status.py --sources SOURCE_FILE --output EXPORT_FILE` for ordered Keystone endpoints. The [sources example](../../../config/examples/keystone-sources.example.json) contains placeholders. The sources file must be a regular, non-symlink file owned by root or the running user, without group or world write permission. The collector validates the entire configuration before connecting, writes one observation per target, and returns failure if any target is unavailable. An unavailable target has unknown state and no invented counts. The export is written atomically with mode 0600. Configure the Server's read-only Keystone export path for multiple targets. The direct URL option and export option are mutually exclusive. HTTPS verification remains enabled and redirects and proxies are disabled. Schedule only after approving the endpoint and access policy.

## Field qualification checklist

All items below are read-only plans. Obtain explicit authorization for device access and credential use before execution. No production device was contacted by the synthetic qualification.

| Device | Read-only checks |
| --- | --- |
| MQi12 Keystone | Confirm deployed version and status endpoint allowlist. Compare paired and transmitting counts with the API, verify analysis state and missing metrics, then validate the isolated export. |
| UDM SE | Confirm target identity, both intended subnets and WAN roles. Compare normalized WAN status, addresses and supported disk metrics with the authorized API or SSH source. |
| RS820+ EasyTier | Confirm node identity and CLI version, compare peer and connection summaries, then verify the reporter's scoped identity and freshness in an isolated receiver. |
| UCG Max | Confirm gateway identity, subnet and WAN mapping. Verify unsupported metrics remain unavailable. |
| UDM | Confirm gateway identity and subnet, test direct site service attachment and the no-physical-client layout. |
| Legacy client | Pair an authorized 3.2.x test client with an isolated Server, verify legacy metrics and no duplicate target, and record the exact version. |

For each check record the exact software versions, anonymous target reference, observation time, freshness, expected and actual results, and rollback plan in a protected local report. Keep credentials, raw responses and production addresses out of Git and CI. Physical UI performance qualification remains PENDING until tested on the actual devices.

## Rollback and boundaries

Keep a protected copy of the existing configuration and registry before changing any deployment. Restore those files and the previous binary or image under the site's normal change procedure. The frozen UI anchor is `3185f8ba9de03c65cfa59a4a1fbceb27ec3e0665`. No production service, gateway, EasyTier network or Keystone instance is changed by the isolated tests.

Background writes are intentionally available to any reachable client. Enforce private-network access at the network boundary. Browser cross-origin checks do not authenticate non-browser clients. A public deployment requires a separate security review.

## Separate review pass

The implementation was reviewed separately for credential handling, source identity, fallback behavior, packaging and unchanged UI geometry. The review checked that the new standalone entry point cannot initialize physical host probes, that the client image includes its modules, that unavailable Keystone sources cannot manufacture counts, and that background access changes do not remove authentication from other API routes. Automated checks cover these boundaries. This is a self-review. An independent human review remains open on the Draft PR.

The preview also checks card geometry and ensures the background painting area reaches the document bottom. The body establishes a formatting context to keep the footer margin inside that area.
