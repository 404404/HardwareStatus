# Configuration

HardwareStatus configuration is explicit and fail-closed. New deployments use
`HARDWARESTATUS_*`; matching `HERMESSTATUS_*` variables remain accepted aliases.
If both aliases are supplied with different values, startup fails closed.
Existing data and secret paths are not renamed automatically.

## Server and Device Registry

The Server needs a Device Registry, a digest-only credential directory, and a
persistent state path. Keep registry/configuration files read-only in the
container and state writable only at its dedicated data path. Validate the
device configuration before start:

```sh
hardwarestatus-server --validate-device-config \
  --device-registry /absolute/path/devices.json \
  --device-credentials /absolute/path/credentials.d \
  --legacy-device-mapping /absolute/path/legacy-device-mapping.json
```

The legacy `serverstatus` executable path remains available in the container
as an invocation alias for existing scripts.

Use a separate Device v2 identity and token for every Client. Registry display
names are authoritative. Do not put device tokens, Server admin tokens, or CA
private material in the repository, environment, command line, or status
document.

## Unified Client configuration

New deployments use the strict JSON document selected by
`HARDWARESTATUS_CONFIG_FILE` (legacy alias `HERMESSTATUS_CONFIG_FILE`),
conventionally mounted read-only at `/run/secrets/hardwarestatus/client-config.json`.
The Device v2 token stays in a separate read-only file at
`/run/secrets/hardwarestatus-device-token`. Deployment examples retain old
container-internal credential targets for existing configuration documents;
host-side credential source paths are unchanged.

The document has `schema_version: 1` and explicit `server`, `device`,
`collection`, and `collectors` sections. Unknown fields, unknown collector
sources, arbitrary command fields, and arbitrary probe paths are rejected.
Legacy `client-v2.json` is retained only for planned rollback compatibility;
do not mix its authority with a unified configuration in one Client.

Use root-owned regular files with mode `0600` (or a stricter documented mode)
and read-only mounts. Collector secrets materialize only into the Client's
private `/run/hardwarestatus` tmpfs; they never belong in environment values,
arguments, telemetry, logs, fixtures, or UI text.

## Hardware and Docker

Hardware collection needs explicit device and filesystem allowlists. Map an
individual approved disk read-only and grant `SYS_RAWIO` only when SMART needs
it. Do not use `privileged`, `SYS_ADMIN`, complete `/dev`, `/dev/sg*`, or host
root mounts. Filesystem probes must use fixed probe paths under reviewed
read-only bind mounts.

A read-only Docker socket mount is not sufficient security by itself. The
Client is constrained to its fixed read-only Docker query set; never expose a
general Docker API or Docker CLI configuration field.

## Optional collectors

- **Hermes**: optional profile observation; `not_installed` is not a device
  failure.
- **Lucky**: fixed loopback HTTP(S) target and file-backed token. No arbitrary
  URL, redirect, or token-in-environment support.
- **EasyTier**: fixed read-only CLI path and loopback RPC policy. Administrative
  expectations diagnose observed state; they do not authenticate or register a
  device.
- **UniFi**: explicit enabled state, optional configured profile hint (omitted means `auto`), fixed target/SSH/API policy,
  protected password/API-key/known-hosts files, and TLS pinning when API is
  enabled. A hint never selects a hardware identity, arbitrary command, host,
  path, or static capability. Upgrade the compatible Server first because
  older Servers may reject new hints or an unavailable (null) CPU temperature.

See [Unified Client configuration](UNIFIED_CLIENT_CONFIG.md) and
[Device configuration](DEVICE_CONFIGURATION.md) for examples and mount rules.

The optional Server-global Tokens.ci module uses a separate
`tokens-config.json`, defaults to disabled, and persists normalized state in
the existing Server data mount. Enabling it exposes the selected public
account's usage to Dashboard readers; see [Tokens.ci global module](TOKENSCI_GLOBAL_MODULE.md)
before enabling it.
