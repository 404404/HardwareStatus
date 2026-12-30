# Topology configuration (3.3)

The optional read-only JSON file is selected with `--topology` or
`HARDWARESTATUS_TOPOLOGY_PATH`. Relative paths are resolved against the
Server configuration directory. It is loaded at startup. Keep a previous
copy and restart only the isolated Server to apply or roll back changes.
An absent, empty or invalid file leaves the legacy view available; invalid
files expose a bounded `topology_error` in stats. Registry authorization is
unchanged. The example uses documentation addresses and requires matching
Registry IDs before use.

Version 1 nodes have stable IDs, display names, type, parent, optional site,
order and visibility. Types are internet, site, gateway, device and service.
Sites may list IPv4/IPv6 subnets. Devices and gateways may list management
addresses. Device nodes bind exactly one Physical Registry device. Gateway
and service nodes declare a collector and stable target ID; ordered bindings
identify the authorized reporting devices. Virtual bindings must match the
Registry's allowed target. Physical bindings are an explicit operator
assertion because legacy Physical reports do not identify remote targets.
Do not bind a Physical collector to a different gateway. A target may occur
only once per collector. An unbound service remains unobserved.

Parent relationships are validated, including cycles, missing references,
duplicate IDs and invalid types. An independent node may omit its parent;
`site_id` can associate it with a site. A hidden node is omitted from the
visual layout. Source order is a preference: use the first fresh observation,
then retained stale evidence if no fresh source is available. A stale source
never proves current health.

Version 0 is the initial draft format with `name` instead of `display_name`;
it is migrated in memory to version 1 without rewriting the file. Unknown
versions are rejected. Use `config/examples/topology.example.json` as a
synthetic template. Configuration does not authorize collectors or access
remote systems.
