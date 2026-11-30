# Unified Client configuration

The preferred Client configuration is the strict JSON document validated by
`schemas/client-config.schema.json`. Set `HARDWARESTATUS_CONFIG_FILE` (legacy
alias `HERMESSTATUS_CONFIG_FILE`) to a read-only mount, conventionally
`/run/secrets/hardwarestatus/client-config.json`; keep the Device v2 token as
the separate read-only `/run/secrets/hardwarestatus-device-token` mount. The
deployment examples retain old in-container credential mount aliases for
existing config documents; host-side source paths are unchanged.

`schema_version: 1` contains explicit `server`, `device`, `collection`, and
`collectors` objects. Current collector objects are `hardware`, `filesystem`,
`smart`, `docker`, `hermes`, `lucky`, `easytier`, and `unifi`. Unknown fields,
unknown symbolic sources, arbitrary commands, and arbitrary host/probe paths
are rejected.

The root-owned configuration may reference collector secret files. At startup
the Client materializes only the required values into its private
`/run/hardwarestatus` tmpfs (`0700`, `nosuid,nodev,noexec`); it never puts them in
environment values, arguments, logs, Device v2, diagnostics, or the UI.

UniFi settings are conditional on the enabled collector and include only
bounded target, optional profile hint, protected credential/known-hosts/API-key
files, and TLS-pinning information. Omitted profile means `auto`; `udw` and
`ucg-max` remain compatible, and safe future model slugs (for example
`udm-se`) are accepted without a per-model file. The hint always uses the
fixed generic strategy and never establishes hardware identity or selects an
adapter. Runtime API identity plus a verified Catalog alias is required for
static capabilities; without API, generic SSH observations remain available.
A profile is not a remote shell, arbitrary path, or hardware identity.
Lucky and EasyTier remain fixed-policy collectors. The legacy `client-v2.json`
schema remains a rollback input, not a reason to loosen the unified schema.

Hardware entries are allowlists: specify each approved SMART device and each
fixed filesystem probe. Explicit SMART transport configuration wins over auto
discovery; automatic candidates are path-deduplicated and use qualified
transport evidence. Do not hard-code model-specific transports or use a
permissive `smartctl` mode merely to suppress validation.

Upgrade the Server before the Client. Candidate image CI exercises an actual
digest-pinned RC3 Client against the candidate Server; source and schema
inspection alone are not binary compatibility evidence. The new Client emits
`auto` when profile is omitted and may report temperature as unavailable on
gateways without the optional sensor command. A 3.0 Client's new profile,
storage members, and logical `target_identity` endpoint are not supported by
a strict RC3 Server. Rollback uses matching previous Server and Client images,
configuration, and pre-upgrade
persistent state; stopping the Client alone does not downgrade Server
persistence.
