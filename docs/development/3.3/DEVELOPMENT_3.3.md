# 3.3 development requirements

Topology Dashboard is a feature candidate. GitHub source and verified Git
history are authoritative; incoming GK50 and RS820 handoffs are pending and
cannot establish live qualification. User requirements take precedence.

## Topology and collection

Show Internet → site / gateway → full client → service, with direct services
under an upstream node when no full client exists. Logical ownership does not
describe where collection runs. Support multiple sites, subnets, clients and
EasyTier nodes, independent hosts and unbound nodes. Deduplicate by stable target
identity; preserve ordered source preferences. Keep Physical / Virtual protocol
and permission boundaries. Present functional client names in the UI. Existing
full clients keep UniFi / EasyTier compatibility; independent collection can be
adopted gradually. Lucky remains locally collected by full clients for now.

The private handoff records the user supplied site mapping: two sites have
two subnets each and another has one. Without UniFi, use a site subnet node.
The mapping is not default runtime configuration. Keystone independent collection
uses the audited optional adapter; validate the deployed endpoint separately.

## Interface

Retain existing overview tiles, device cards, CPU / memory / disk rings and
diagnostics. Add management IPs and real RX/TX rates, WAN link / reachability /
role / ISP, and EasyTier IP. Missing observations remain unknown; stale evidence
cannot establish health. Use logical lines, text and existing visual language;
no product renders. Support desktop, ultrawide, tablet and mobile layouts and
retain Global, Tokens, Diagnostics and detail navigation. Reference data must
never become production configuration.

## Qualification

Run full regression, browser geometry and synthetic preview gates. Preserve
evidence, exact revisions and rollback instructions. Do not modify production,
merge a PR or publish a release without explicit approval. Real multi-site,
long duration and deployed Keystone qualification remain separate gates.
