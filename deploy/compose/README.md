# Canonical Compose contract

New deployments use canonical `hardwarestatus-*` service/container names,
`ghcr.io/404404/hardwarestatus-*` packages, and `HARDWARESTATUS_*` tag/config
variables. New container-internal defaults use `/etc/hardwarestatus`,
`/run/secrets/hardwarestatus`, and `/run/hardwarestatus`. The examples retain
old in-container credential targets as read-only aliases to the same host
files; existing host-side source paths and persistent host directories remain
unchanged. See [the migration contract](../../docs/RENAME_COMPATIBILITY.md).

New deployment templates use `HARDWARESTATUS_SERVER_TAG` and
`HARDWARESTATUS_CLIENT_TAG` for the same approved candidate revision. Prefer an
exact image digest in the final Compose service; do not use `latest`, an
unqualified broad version tag, or local qualification tags. Verify the Server
and Client OCI revision before creating either container.

Mount unified Client configuration read-only as:

```text
Linux/GK50:  /home/hermes/status/config/client-config.json:/run/secrets/hardwarestatus/client-config.json:ro
Synology DSM: /volume1/docker/status/config/client-config.json:/run/secrets/hardwarestatus/client-config.json:ro
```

Mount the Device v2 token separately:

```text
/etc/hermesstatus/secrets/device-token:/run/secrets/hardwarestatus-device-token:ro
```

The Client needs a private tmpfs:

```text
/run/hardwarestatus:size=4m,mode=0700,nosuid,nodev,noexec
```

Do not pass collector secrets through environment values or command arguments.
The operator verifies the candidate digest and OCI revision before recreation.
The Synology template preserves host network/PID, read-only rootfs,
no-new-privileges, bounded tmpfs, reviewed read-only Docker socket/DSM version
mounts, and only explicitly approved SMART/data-volume mounts.

Never overlap an old and new Client that share `device.id` and token. Keep the
old image/container and the corresponding Server state backup as rollback
material until the candidate is accepted.

The Server example also mounts `tokens-config.json` read-only from
`TOKENS_CONFIG_HOST` (default `./tokens-config.json`). Create this file from
`deploy/config/tokens-config.example.json` before starting Compose; leave
`enabled` false unless public usage disclosure to all Dashboard readers is
intended. The collector cache remains under the existing Server state mount.
