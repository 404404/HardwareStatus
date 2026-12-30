# Security review

The topology file is read with the existing bounded, no-follow runtime path
reader; schema validation rejects extra fields and invalid references. It cannot
authorize ingestion, select credentials or execute commands. Virtual bindings
must match Registry target authority. Physical remote target association is an
operator assertion and needs field verification. The optional Keystone adapter
reads a bounded local file and validates an allowlist. The separate collector
can query an explicitly configured HTTPS status URL with certificate validation,
no redirects or proxy, or a literal loopback HTTP URL. No live endpoint was used.
The export producer's authenticity is outside the file adapter's guarantee.

HTML interpolation escapes names and addresses. Topology links use existing
navigation rather than external URLs. No new public write endpoint, network
scanner, TLS bypass or SSH connection was added. The preview uses synthetic
data, a dedicated loopback port and bridge, a read-only container filesystem,
no capabilities and no production mounts. Its bridge permits outbound traffic
at the Docker level; the test harness starts no collectors or network probes.
Production authentication and certificate verification remain unchanged.

Review boundary: source and automated tests were inspected; no independent
penetration test or real Keystone provenance audit has been performed.
