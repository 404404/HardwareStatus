# Tokens.ci global module — 3.1 design proposal

Status: design only. No collector, API route, UI, or production configuration is implemented by this artifact. Keep this work separate from HardwareStatus 3.0 PR #40.

## Scope and ownership

Tokens.ci is a Server-global module, not a Device v2 extension. No Client changes are required. Device-scoped pages (Overview, Hardware, UniFi, Docker, Lucky, EasyTier, Diagnostics) keep their current selected-device semantics. The Tokens page is global and must not read, change, or depend on `selectedDeviceId`.

The module defaults to disabled. Missing `tokens-config.json` is equivalent to disabled. In either case: do not start a collector, make no request to `tokens.ci`, expose no Tokens navigation item, and do not disturb Device v2 collection, RPS, or persistence.

## API shape and normalization

The read-only probe found one public profile endpoint with profile/visibility, aggregate stats, date ranges, upstream freshness, daily contributions, and per-model/per-client breakdowns. `reports/tokens-ci-api-probe/sanitized-shape.json` preserves field names and types without personal metric values. The upstream date is a date string and the observed `timestampMs` is null; timezone semantics for “today” remain unverified.

Normalize to a versioned server-owned snapshot rather than pass through arbitrary upstream JSON:

```json
{
  "schema_version": 1,
  "status": "available | stale | unavailable | disabled | invalid_data",
  "username": "configured public identifier",
  "collected_at": "RFC3339 timestamp",
  "last_success_at": "RFC3339 timestamp or null",
  "upstream_updated_at": "RFC3339 timestamp or null",
  "upstream_is_stale": "boolean or null",
  "date_semantics": "upstream_calendar_date_timezone_unconfirmed",
  "stats": {
    "total_tokens": "integer",
    "input_tokens": "integer",
    "output_tokens": "integer",
    "cache_read_tokens": "integer",
    "cache_write_tokens": "integer",
    "reasoning_tokens": "integer",
    "estimated_total_cost": "number"
  },
  "rank": "integer or null",
  "daily": "bounded array of normalized daily records",
  "model_usage": "bounded array",
  "client_usage": "bounded array",
  "error": "sanitized error code or null"
}
```

This is a proposed contract, not an existing API response. Counts must be validated as finite non-negative integers within explicit limits; costs as finite non-negative numbers. Unknown/missing fields remain unavailable, never zero-filled. The `estimated_total_cost` label must say “估算” because upstream terms disclaim invoice accuracy. Do not claim a local calendar-day total until timezone semantics are documented or independently established.

Suggested endpoints, subject to route audit:

- `GET /api/global/modules`: enabled module descriptors only (`id`, `label`, `status`, `stale`), no upstream secrets or raw payload.
- `GET /api/global/tokens`: normalized snapshot, no-store; private mode requires local authorization.

The current Go server places management `/api` endpoints behind `ADMIN_TOKEN`; the static frontend currently has no safe API credential/session flow. Before implementation, choose an explicit local read authorization mechanism. Preferred: a narrowly scoped, read-only global-module credential or same-origin authenticated session. Do not put upstream Tokens.ci read tokens in the browser, public stats JSON, logs, or the persisted snapshot. A UI credential must not be stored in localStorage; use a secure session or ephemeral memory and protect against CSRF/XSS.

## Collector and SSRF boundary

- A dedicated Go collector is created only when configuration validation says `enabled=true`.
- Request only `https://tokens.ci/api/users/{validated-username}`. Do not accept arbitrary schemes/hosts, userinfo, non-default ports, query, fragment, or arbitrary path. Disable redirects or permit only same-origin HTTPS redirects after revalidation.
- `auth_mode` is `public` or `read_token`. For the latter, read only the fixed secret mount `/run/secrets/hardwarestatus-tokens-read-token`; enforce regular-file/mode checks and never copy bytes into config snapshots or logs. The upstream credential is read-only per Tokens.ci docs.
- Defaults: 8-second timeout, 512 KiB maximum body, 30-minute interval, 2-hour stale threshold, 30-day history. Bounds are specified in `schemas/tokens-config.schema.json`. Retry at most once for transient network/5xx/429; no retry for 401/403/404, malformed data, or TLS verification failures. Bound `Retry-After` and never induce rate limiting.
- Treat 401/403 as auth/config error, 404 as user not found, 429 as rate-limited, 5xx/network/TLS as upstream unavailable, and malformed/oversized JSON as invalid data. Preserve the last successful snapshot on every failure; update only a sanitized current error and staleness state.
- Persist in a separate file under the existing controlled writable data directory using temp-file + fsync + atomic rename. Root filesystem remains read-only. Store only normalized bounded data, never the token or raw response. Limit daily history to configured 7/30/90 days and bound model/client arrays.

## Global UI scope and navigation

On discovery that the module is enabled, show a `Tokens` tab. When disabled or config is absent, hide the tab and render no placeholder. Entering Tokens hides the device selector and device-only toolbar, leaves the prior selected device untouched, and fetches only global module data. Returning to a device page restores the previous device.

Navigation must support URL hash, refresh restoration, keyboard activation, focus handling, and safe fallback if the module becomes disabled. A global page load must continue working when GK50/RS820 are offline. Do not group metrics by device or invent a host/device inventory.

Initial layout: top cards for today tokens, cumulative tokens, estimated costs, rank; a daily trend selector (7/30/90 days); separate Input/Output/Cache Read/Cache Write/Reasoning summary; model distribution; client distribution; freshness footer with upstream last submission/update and local last success. Distinguish `upstream stale` from `local collector stale` and show sanitized error status without replacing last-good values.

## Configuration and compatibility

`schemas/tokens-config.schema.json` is a design artifact for an independent `tokens-config.json`; it is not yet wired into the production configuration loader. Unknown fields are rejected. Missing file and `enabled:false` are safe disabled states. A configured `api_url`, if accepted for operator convenience, must be exact fixed-origin/path and match `username` at runtime; never make it an SSRF-capable arbitrary URL option.

No Device v2 schema, identity, writer, replay protection, Client protocol, or per-device persistence changes are proposed.

## Open questions before implementation

1. Confirm the timezone/date boundary used by Tokens.ci for daily contributions.
2. Select the local read authorization/session contract for a private module without exposing `ADMIN_TOKEN` or the upstream read token to persistent browser storage.
3. Confirm acceptable rate/interval policy with Tokens.ci documentation or operator guidance; the proposed 5-minute minimum is conservative, not a documented upstream limit.
4. Confirm retention/backup policy for the separate normalized snapshot.
5. Add independently versioned schema and migration tests before any public API contract is frozen.
