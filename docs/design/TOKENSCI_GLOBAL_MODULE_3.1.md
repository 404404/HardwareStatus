# Tokens.ci global module — 3.1 design proposal

Status: design only. No collector, API route, UI, or production configuration is implemented by this artifact. Keep this work separate from HardwareStatus 3.0 PR #40.

## Scope and ownership

Tokens.ci is a Server-global module, not a Device v2 extension. No Client changes are required. Device-scoped pages (Overview, Hardware, UniFi, Docker, Lucky, EasyTier, Diagnostics) keep their current selected-device semantics. The Tokens page is global and must not read, change, or depend on `selectedDeviceId`.

The module defaults to disabled. Missing `tokens-config.json` is equivalent to disabled. In either case: do not start a collector, make no request to `tokens.ci`, expose no Tokens navigation item, and do not disturb Device v2 collection, RPS, or persistence.

The 3.1 first release is public-account-only. Private Read Token support is reserved for a later design revision; it is not accepted by the 3.1 config schema and must not trigger an OAuth/session implementation in this phase. Never inspect or reuse Tokens CLI credentials, local AI sessions, or submission credentials.

## API shape and normalization

The read-only probe found one public profile endpoint with profile/visibility, aggregate stats, date ranges, upstream freshness, daily contributions, and per-model/per-client breakdowns. `reports/tokens-ci-api-probe/sanitized-shape.json` preserves field names and types without personal metric values. The upstream date is a date string and the observed `timestampMs` is null; timezone semantics for “today” remain unverified.

Normalize to a versioned server-owned snapshot rather than pass through arbitrary upstream JSON:

```json
{
  "schema_version": 1,
  "status": "available | stale | unavailable | disabled | invalid_data",
  "collection": {
    "last_attempt_at": "RFC3339 timestamp or null",
    "last_success_at": "RFC3339 timestamp or null",
    "upstream_updated_at": "RFC3339 timestamp or null",
    "upstream_last_submission_at": "RFC3339 timestamp or null",
    "upstream_is_stale": "boolean or null",
    "local_is_stale": "boolean",
    "retry_not_before_at": "RFC3339 timestamp or null"
  },
  "account": {"username": "configured public identifier", "visibility": "public | private | unknown", "rank": "integer or null"},
  "totals": {
    "total_tokens": "integer",
    "input_tokens": "integer",
    "output_tokens": "integer",
    "cache_read_tokens": "integer",
    "cache_write_tokens": "integer",
    "reasoning_tokens": "integer",
    "estimated_cost": "number",
    "submissions": "integer",
    "active_days": "integer",
    "sessions": "integer"
  },
  "history_window_days": 30,
  "date_semantics": "upstream_ranges_preserved_without_timezone_reinterpretation",
  "upstream_ranges": {
    "date_range": {"start": "exact upstream string", "end": "exact upstream string"},
    "chart_range": {"start": "exact upstream string", "end": "exact upstream string"}
  },
  "daily": [{"date": "upstream date preserved exactly", "usage": {"total_tokens": "integer", "input_tokens": "integer", "output_tokens": "integer", "cache_read_tokens": "integer", "cache_write_tokens": "integer", "reasoning_tokens": "integer", "estimated_cost": "number"}, "messages": "integer"}],
  "model_usage": [{"name": "bounded model label", "tokens": "integer", "estimated_cost": "number", "percentage": "number"}],
  "client_usage": [{"name": "bounded client label", "tokens": "integer", "estimated_cost": "number", "percentage": "number"}],
  "error": "sanitized error code or null"
}
```

This is a proposed contract, not an existing API response. Counts must be validated as finite non-negative integers within explicit limits; costs as finite non-negative numbers. Unknown/missing fields remain unavailable, never zero-filled. Preserve the upstream `dateRange`, `chartRange`, and each daily `date` exactly; do not convert, re-bin, or reinterpret dates using the Server timezone. A “today” card must use the upstream's own current-period semantics rather than calculate a local day. Every cost field must be labelled “估算” because upstream terms disclaim invoice accuracy.

Suggested endpoints, subject to route audit:

- `GET /api/global/modules`: enabled module descriptors only (`id`, `label`, `status`, `stale`), no upstream secrets or raw payload.
- `GET /api/global/tokens`: normalized cached snapshot, no-store. A browser page refresh reads this Server cache only and never triggers or waits for an upstream request. Local authorization for serving this global page remains an implementation decision; a private upstream account is not supported in the first release.

The current Go server places management `/api` endpoints behind `ADMIN_TOKEN`; the static frontend currently has no safe API credential/session flow. Before implementation, choose an explicit local read authorization mechanism for the global page (or document and enforce a trusted-network-only exposure model). Do not expose `ADMIN_TOKEN`, upstream Tokens.ci read tokens, or credentials in the browser, public stats JSON, logs, or persisted snapshots. A UI credential must not be stored in localStorage; use a secure session or ephemeral memory and protect against CSRF/XSS. This decision does not require implementing OAuth/session machinery for the public upstream account itself.

## Collector and SSRF boundary

- A dedicated Go collector is created only when configuration validation says `enabled=true`.
- Request only `https://tokens.ci/api/users/{validated-username}`. Do not accept arbitrary schemes/hosts, userinfo, non-default ports, query, fragment, or arbitrary path. Disable redirects or permit only same-origin HTTPS redirects after revalidation.
- 3.1 v1 accepts only `auth_mode=public`; it has no upstream credential field and never reads Tokens CLI credentials. Private Read Token is a future reserved option only: if introduced later, it must use a dedicated read-only secret file and must never enter API responses, logs, browser storage, or persisted snapshots. No OAuth/session system is needed for the public-account first release.
- Defaults: 600-second collector interval, 15-second timeout, 1800-second local stale threshold, 512 KiB maximum body, and 30-day history. Bounds are specified in `schemas/tokens-config.schema.json`.
- On HTTP 429, honor `Retry-After` (delta-seconds or HTTP-date). Set `retry_not_before_at` and make no request before that instant; do not spin or apply ordinary backoff in a way that retries earlier. For transient network errors and 5xx only, use bounded exponential backoff (proposed: three attempts total with 1-second then 2-second delays). Do not retry 401/403/404, malformed data, or TLS verification failures.
- Treat 401/403 as auth/config error, 404 as user not found, 429 as rate-limited, 5xx/network/TLS as upstream unavailable, and malformed/oversized JSON as invalid data. Preserve the last successful snapshot on every failure; update only a sanitized current error and staleness state.
- Persist in a separate file under the existing controlled writable data directory using temp-file + fsync + atomic rename. Root filesystem remains read-only. Store only normalized bounded data, never the token or raw response. Limit daily history to configured 7/30/90 days and bound model/client arrays.

## Global UI scope and navigation

On discovery that the module is enabled, show a `Tokens` tab. When disabled or config is absent, hide the tab and render no placeholder. Entering Tokens hides the device selector and device-only toolbar, leaves the prior selected device untouched, and fetches only the Server's cached global module data. A browser refresh must never force collection from tokens.ci. Returning to a device page restores the previous device.

Navigation must support URL hash, refresh restoration, keyboard activation, focus handling, and safe fallback if the module becomes disabled. A global page load must continue working when GK50/RS820 are offline. Do not group metrics by device or invent a host/device inventory.

Initial layout: top cards for today tokens, cumulative tokens, estimated costs, rank; a daily trend selector (7/30/90 days); separate Input/Output/Cache Read/Cache Write/Reasoning summary; model distribution; client distribution; freshness footer with upstream last submission/update and local last success. Distinguish `upstream stale` from `local collector stale` and show sanitized error status without replacing last-good values.

## Configuration and compatibility

`schemas/tokens-config.schema.json` is a design artifact for an independent `tokens-config.json`; it is not yet wired into the production configuration loader. Unknown fields are rejected. Missing file and `enabled:false` are safe disabled states. A configured `api_url`, if accepted for operator convenience, must be exact fixed-origin/path and match `username` at runtime; never make it an SSRF-capable arbitrary URL option.

No Device v2 schema, identity, writer, replay protection, Client protocol, or per-device persistence changes are proposed.

## Open questions before implementation

1. Confirm the timezone/date boundary used by Tokens.ci for daily contributions; until then, preserve upstream ranges and dates verbatim.
2. Decide whether the public global page is served only on a trusted private network or needs a local read-authorization mechanism. This is separate from upstream auth and must not expose `ADMIN_TOKEN`.
3. Confirm acceptable rate/interval policy with Tokens.ci documentation or operator guidance; the 600-second default is a conservative local policy, not a documented upstream limit.
4. Confirm retention/backup policy for the separate normalized snapshot and how `retry_not_before_at` survives restart/config reload.
5. Add independently versioned schema and migration tests before any public API contract is frozen.
