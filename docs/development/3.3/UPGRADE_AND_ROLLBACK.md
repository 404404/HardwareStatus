# Upgrade and rollback

3.3 is a candidate. Production upgrade requires separate approval and a qualified
paired image digest. Before any authorized upgrade, back up Server configuration,
Registry, credentials and persisted state using the existing protected backup
procedure; keep the prior paired image digests and configuration. Never copy
credentials into the repository or handoff reports.

The optional topology and Keystone files can be omitted. Preserve the old file
before changing it; restore it and restart only the authorized Server to roll
back. An invalid topology falls back to the legacy list. Upgrade the Server
before Clients and keep exactly one writer per device identity. Validate TLS,
freshness, persistence and natural reports before proceeding to another Client.
If rollback is authorized, stop the new writer first, restore the previous
approved image pair and compatible state from backup, then verify reports.
Do not run two writers against one identity or overwrite newer state blindly.

No production rollback or deployment was performed for this candidate.
