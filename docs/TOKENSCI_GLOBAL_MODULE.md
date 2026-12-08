# Tokens.ci Global module (introduced in 3.1; retained in 3.2)

Tokens.ci is an optional Server-wide module, not a Client collector and not a
Device v2 extension. It does not create a device identity or writer, and it
does not read local AI sessions, Tokens CLI state, or submission credentials.
The module is part of the qualified 3.1 Server and remains available in the
3.2 source candidate. It is disabled by default for a new deployment; the
production instance may enable it only through its separately reviewed
`tokens-config.json`. This page documents behavior and does not announce a 3.2
release.

## Privacy and enablement

The module is disabled when its config file is absent or `enabled` is false.
When enabled, the Server reads the public profile at the fixed HTTPS endpoint
`https://tokens.ci/api/users/{username}` every 600 seconds by default. The
collector does not accept arbitrary URLs, proxies, redirects, or credentials.
Enabling the module makes the selected public account's statistics readable to
anyone who can access the Dashboard's existing public JSON endpoints. Do not
enable it on a publicly reachable Dashboard unless that exposure is intended.
The browser reads only the Server cache and never calls Tokens.ci directly.

Copy [`../deploy/config/tokens-config.example.json`](../deploy/config/tokens-config.example.json)
to `tokens-config.json` beside the Server config. Keep the file root-owned and
read-only in the container. Set `enabled` to true and set the canonical public
`username`; retain `auth_mode: "public"`. Unknown fields, invalid usernames,
intervals below the configured stale threshold, and non-public auth modes are
rejected. No admin token is sent to the browser.

Defaults: collection interval 600 seconds; request timeout 15 seconds; local
stale threshold 1,800 seconds; retained history 90 days; response cap 512 KiB.
The stale threshold must be at least the collection interval. Supported
history windows are 7, 30, and 90 days. Costs are estimates, not invoices.

## API and state

- `GET /json/global/modules.json` returns enabled global module descriptors.
- `GET /json/global/tokens.json` returns the normalized cached projection and
  collector status. It never triggers an upstream request. It returns 404 when
  disabled.

Both responses are `no-store`. The module data contract is in
[`../schemas/global-tokens-api-v1.schema.json`](../schemas/global-tokens-api-v1.schema.json);
the persisted envelope is in
[`../schemas/global-tokens-v1.schema.json`](../schemas/global-tokens-v1.schema.json).
`null` means not observed; a numeric zero is preserved as a real upstream
observation. Initial collection may have no snapshot. Partial valid data keeps
its observed fields and reports missing fields. A failed poll preserves the
last-good file without advancing `last_success_at`. After the stale threshold,
the public response hides metric values while retaining sanitized status and
timestamps. Known access denial, missing account, or non-public visibility
purges that account's cached snapshots.

Normalized state is written atomically under `/app/data/tokens-state-v1.json`
on the existing writable Server data mount; it is not written to the
read-only root filesystem. The active snapshot is account-bound, and only a
bounded prior backup is retained. Do not delete this state during routine
configuration changes. A username change is an account/data boundary change.

## UI scope

Tokens is a Global-scope page. It does not depend on the selected device and
does not alter that selection. Existing device pages remain device-scoped.
Daily source dates are retained as supplied; missing days are not synthesized.
The public profile's untracked `messages` value is not displayed. Model and
client distributions are chart-window statistics, not asserted all-time
totals. Today and all-time token cards use compact Chinese units (`万`, `亿`,
`万亿`) for readability and retain the exact integer in the value tooltip.
The observed public contribution contract identifies clients and models but
does not provide a verified submitting-device ID; client distribution is
therefore grouped by client only, without inferred device attribution.

## Validation

The config, persisted-state, module-discovery, and API schemas have synthetic
examples and contract tests. Run:

```sh
python3 -m unittest scripts.tests.test_tokens_design_schemas
node web/js/app.test.js
cd server && go test ./...
```

These are development checks, not live Tokens.ci or production qualification.
See [`design/TOKENSCI_GLOBAL_MODULE_3.1.md`](design/TOKENSCI_GLOBAL_MODULE_3.1.md)
for the design and implementation record.
