# Tokens.ci global module — 3.1 design and implementation record

## Implementation status — feature branch

The Server collector, strict configuration loader, versioned persistence,
cached global API, synthetic contract tests, and Global-scope UI are now
implemented on the isolated `codex/tokens-ci-global-module` feature branch.
The design-only warnings and pre-implementation gates below describe the
original proposal and are superseded only where this status note and the
current implementation/schema/test files explicitly say so. This is not yet
merged to a trusted 3.0 mainline, published, or production-qualified. Do not
enable it in production based solely on branch tests.

Current implementation contracts live in `server/tokens_collector.go`,
`server/tokens_model.go`, `schemas/global-tokens-api-v1.schema.json`,
`schemas/global-tokens-v1.schema.json`, and `docs/TOKENSCI_GLOBAL_MODULE.md`.
The design-only sections below preserve the original 3.1 proposal and probe
record; where they conflict with the implementation status above or the
current user-facing module guide, the implemented source/schema/tests and
current guide are authoritative. This historical design note is not a 3.2
release or deployment qualification. Current checks include `go test ./...`,
`python3 -m unittest scripts.tests.test_tokens_design_schemas`, and
`node web/js/app.test.js`; the full CI and image/persistence qualification
remain pending a verified 3.0 mainline and PR.

Historical proposal status (superseded): the original design branch contained no collector, route, UI, persistence migration, or production configuration. Tokens.ci was later implemented and qualified on the 3.1 line; see the current module guide and the implementation status above. The proposal text below is retained as design history, not as current implementation status.

## Scope and privacy

Tokens.ci is a Server-global module, not a Device v2 extension. It adds no Client behavior, no per-device aggregation, and no device identity or writer. Device pages retain their existing scope and selected-device behavior. The Tokens page is independent of `selectedDeviceId`; entering it must not change the selected device, and returning to a device page restores the previous selection.

3.1 supports public profiles only. There is no upstream credential field, Private Read Token support, OAuth, or Tokens CLI integration. Never read local AI session files, Tokens CLI configuration, login/submission credentials, or local session stores. Enabling the module means that anyone who can view the HardwareStatus Dashboard can view the configured public account statistics. Do not enable it on a publicly reachable Dashboard unless that disclosure is intended. The future Private Read Token design is out of scope.

The module defaults to disabled. A missing config file is equivalent to `enabled:false`: do not start a collector, make no upstream request, do not expose a Tokens data route or navigation item, and do not disturb Device v2, RPS, or existing persistence.

## Existing Server boundary and route choice

The current Go Server serves the cached dashboard snapshot from unauthenticated `GET /json/stats.json` with `Cache-Control: no-store`; management/configuration routes are under authenticated `/api`. That makes the established dashboard JSON namespace a better fit than putting dashboard data under the management `/api` surface. Proposed endpoints are:

- `GET /json/global/modules.json`: enabled global modules only; return an empty list when none are enabled. It contains identifiers, labels and safe state only.
- `GET /json/global/tokens.json`: normalized cached projection for the active public account. It never causes an upstream request. Return 404 while disabled and do not expose a hidden/stale snapshot.

These endpoints follow the existing Dashboard read boundary; they are not protected by or given `ADMIN_TOKEN`. The browser never receives `ADMIN_TOKEN`. The API response contains no secret or raw upstream payload. If the project later needs private dashboard viewers, that requires a separate access-control design; it is not solved by forwarding an admin token to JavaScript.

## Upstream facts and date/statistics semantics

The sanitized read-only probe made one unauthenticated `GET https://tokens.ci/api/users/404404`: HTTP 200, JSON, 198,464 bytes. It observed account visibility, all-account stats, date ranges, upstream freshness, daily contributions and model/client breakdowns. No rate-limit headers were present on that one response; this does not establish that rate limits do not exist. A fabricated missing-user path returned 404. No 429, private profile, TLS error, timeout, malformed/oversized body, or access-denial path was induced.

The public profile code accepts `period=all|week|month`. Week and month ranges use inclusive UTC calendar dates (today and the preceding 6 or 29 UTC dates); the all-period graph range is a rolling approximately one-year UTC range. With `period=all`, account-level stats are unfiltered, while the upstream `modelUsage` / client distribution is calculated from the chart-scoped daily contributions, not guaranteed to represent all account history. The `messages` total in a daily public contribution is explicitly emitted as fixed zero because that public breakdown does not track messages. Do not display it or treat it as an observed zero. [The public profile implementation](https://github.com/missuo/tokens/blob/main/web/src/lib/publicProfileData.ts) shows the UTC ranges, period-scoped contribution totals and distribution construction.

The CLI daily aggregator groups each `UnifiedMessage` by its already-populated `date` string; the aggregation step itself does not reinterpret timestamps or assign a timezone. The upstream profile's date strings and range boundaries are therefore authoritative inputs. `timestampMs` was null in the observed API response. Preserve upstream dates/ranges exactly, do not derive dates from `timestampMs`, re-bin by HardwareStatus host timezone, or fill absent daily records with zero. [The CLI date aggregator](https://github.com/missuo/tokens/blob/main/cli/tokens-core/src/aggregator.rs) establishes the grouping behavior; it does not establish a universal timezone for every session parser.

The selected design makes exactly one `period=all` profile request per collection. Use its all-time stats for cumulative cards; derive 7/30/90-day trend, interval totals, model mix and client mix from the returned per-day records. The selector changes only these range-derived views. The all-time totals, current-day card, and all-time rank do not move with the selector. Use the upstream `chart_range.end` as the current source date, preserve every source date/range, and label the interval using the source's reported date boundaries. The public-profile implementation currently uses UTC calendar ranges; do not apply HardwareStatus host timezone conversion.

Metric scope and denominators:

| Display | Source and meaning | Denominator / missing-data rule |
| --- | --- | --- |
| Today | A daily record whose exact date equals `chart_range.end` returned by that same successful upstream `period=all` response | Treat the upstream end date as the source's current-day boundary; do not derive it from Server local time or re-bin records. No matching record means unknown (`null`), not zero. Show the source date so a page cached across its day boundary cannot silently relabel yesterday as today. |
| Cumulative | Unfiltered `stats` from a `period=all` response | Upstream all-account totals; selector-independent. Missing source fields stay null. |
| 7/30/90-day trend and interval totals | Present daily contribution records whose original date lies inside the inclusive UTC window | Sum only known values; mark the aggregate partial when a date/field is missing. Do not synthesize absent calendar rows. |
| Model/client distribution | Nested daily client/model breakdowns in the same selected window | Token share = item's known tokens divided by the sum of known item tokens in that same window. If the denominator is zero or incomplete, percentage is null or explicitly partial. Label the exact date window and denominator. |
| Rank | `user.rank` from the all-period response | All-time rank only; null remains unavailable. |
| Messages | Not a supported metric in the observed daily public profile | Do not show. Its constant `0` is not a measurement. |

Do not present the upstream chart-scoped `modelUsage` as an all-time model distribution. Do not turn missing profile fields, missing dates, or nulls into zero. A numeric zero is preserved only when the upstream actually returned zero for that field. Every monetary value is an estimate, never an invoice amount.

## Configuration contract

Use a separate Server `tokens-config.json`; it is not part of Client/Device v2 configuration. The strict Go loader and `schemas/tokens-config.schema.json` share the documented defaults and bounds:

- `enabled`: required; default behavior is false when file absent.
- `username`: required only when enabled; 1–64 safe account characters, starts with alphanumeric, no slash, dot-segment, URL or path control.
- `auth_mode`: only `public` in v1.
- `collection_interval_seconds`: default 600; 300–86,400.
- `timeout_seconds`: default and maximum 15; minimum 2.
- `stale_threshold_seconds`: default 1,800; 300–604,800 and must be greater than or equal to the configured collection interval. JSON Schema expresses the scalar bounds; the loader must enforce this cross-field relation.
- `history_window_days`: default 90; only 7, 30 or 90.
- `display_options`: booleans only; omission uses documented defaults.
- Response body cap: fixed 512 KiB, not operator-controlled.

The request target is fixed in code as `https://tokens.ci/api/users/{validated-username}`. No config `api_url`, arbitrary host, scheme, port, query, fragment, proxy, or redirect is accepted. Disable redirects (including canonical-name redirects) and require an operator to configure the canonical public username if the server responds with a redirect. Do not inherit a configurable HTTP proxy for this collector. Read at most cap+1 bytes; a body over 512 KiB is a bounded `response_too_large` failure, never parsed partially.

The username validator excludes `.` and `..` path segments by requiring an alphanumeric first character; the fixed route builder must URL-escape the validated segment and must not concatenate arbitrary paths. Reject unknown fields and unsafe config even when disabled; do not weaken global config validation to accommodate this module.

## Collector schedule, retry and status state machine

The collector is a dedicated Go background worker, created only after a valid enabled config. It runs independently of device reporters and serially, with a single in-flight request. The browser reads cached Server state only.

Normal cadence is one request at the configured interval (default 600 seconds), with a 15-second request timeout. For network errors and HTTP 5xx, allow at most three total attempts for one scheduled poll, with 1-second then 2-second bounded delays; after the attempt budget, set a persisted `retry_not_before_at` no earlier than the next scheduled poll. Do not retry 401/403/404, TLS verification failure, malformed JSON, invalid values or an oversized response.

For HTTP 429, make no immediate retry. Parse `Retry-After` as delta-seconds or HTTP-date, persist the resulting `retry_not_before_at`, and do not request before it. Do not cap a valid server instruction downward. If the header is missing or malformed, use a bounded fallback delay no shorter than the normal collection interval, increasing on repeated 429s. After restart, the scheduler must honor persisted `retry_not_before_at` before any request.

The persisted `collector.status` describes the latest collector state and is separate from `last_good_snapshot`:

| State | Entry condition | Snapshot and public behavior |
| --- | --- | --- |
| `disabled` | Config absent or disabled | Stop worker; never call upstream. Tokens module is absent from module discovery and `/json/global/tokens.json` returns 404. A prior account-bound snapshot may remain internal for bounded recovery, but is inaccessible while disabled and may only be reused after the same account is configured and freshness/account checks pass. The `disabled` state is not a public stats response. |
| `initial` | Enabled, before the first attempt | No snapshot; no error yet. |
| `available` | Latest response is identity-verified and all supported fields validate | Replace last-good snapshot; clear current error and missing fields. |
| `partial` | Response identity and structure validate, but one or more supported fields are missing/null/unsupported | Save only the valid observed values; preserve null for missing metrics and record safe missing-field pointers. |
| `unavailable` | Network/5xx or access path fails without an explicit privacy denial | Preserve last-good snapshot on disk; current error is separate. |
| `invalid_data` | JSON, size, type, range or semantic validation fails | Preserve last-good snapshot on disk; never replace it with zeros or partially parsed arbitrary data. |
| `stale` | `last_success_at` is older than stale threshold | Takes precedence over `unavailable`/`invalid_data` for freshness. Keep last-good data on disk, but omit metric payload from unauthenticated Dashboard JSON while stale; show status and timestamps only. |

After any successful accepted response, clear the current error; historical events, if later needed, belong in a distinct bounded history and not in current status. After a failed poll, do not advance `last_success_at`. `last_attempt_at` advances for every actual request attempt. A valid partial observation is a successful collection for freshness but its status remains `partial`.

An explicit HTTP 401/403/404 or a response whose user is private/non-public is an access/visibility revocation signal: immediately stop serving that account's snapshot and purge its active and backup snapshots; never keep stale public data visible after known revocation. A network outage cannot reveal a simultaneous privacy change; stale redaction bounds Dashboard exposure if the upstream cannot be checked. A username/config change must never serve the prior account's data.

## Normalized state and persistence

`schemas/global-tokens-v1.schema.json` defines a versioned persisted envelope with two independent parts: `collector` (latest lifecycle, timestamps, retry time, current error and missing fields) and nullable `last_good_snapshot` (last accepted public observation). `initial` allows a null snapshot. Null is an explicit not-observed value; zero is a real observed zero. A first malformed/unavailable response also allows null snapshot and carries an error. The state is not a pass-through of arbitrary upstream JSON.

The snapshot is bound to both fixed source `https://tokens.ci` and the canonical username returned by the upstream profile. The active account key is a safe hash of `(source, canonical username)`; it is never inferred from device ID. On config username change, clear the active public projection before starting a new account's poll. A retained backup is usable only after source and canonical username match the active config. Never cross-serve cache between accounts.

Persist only bounded normalized values in the existing controlled writable data directory, even when Server root filesystem is read-only. Write temp file, fsync, atomic rename, and preserve restrictive directory/file ownership and modes. Keep the active last-good snapshot and at most two validated prior snapshot backups. Persist `retry_not_before_at`. Bound retained daily rows to the configured 7/30/90-day window; preserve upstream dates, preserve gaps, and retain no daily `messages` field. The body cap, schema item caps, and bounded failure retries jointly limit memory and disk use.

On startup/reload, accept only known schema versions and verify account/source binding before using a cache. Unknown future schema versions fail closed; do not silently coerce fields or loosen validation. If current snapshot is corrupt, quarantine it without serving/logging its contents and try the newest validated, matching-account backup. If none is valid, start with null snapshot and `invalid_data/snapshot_corrupt`. A migration must be an explicit tested vN→vN+1 transformation, atomic, and retain the pre-migration file as one bounded backup; do not delete replay/device state as part of this module.

When public visibility is explicitly revoked or access is denied (401/403/404), purge all snapshot copies for that account, including backups, and expose only a sanitized status. When disabled, stop the worker and return 404 from the data route; do not leak cached metrics through module discovery or stats JSON. A same-account snapshot may remain on disk but is never served while disabled; re-enabling requires source/account binding and freshness validation. Configuration removal and username switch must close the prior public projection immediately. Transient failure retains the last-good snapshot on disk, but the HTTP projection suppresses metrics after stale threshold.

## UI scope and first release

The frontend has two explicit scopes: Device and Global. Existing Overview, Hardware, UniFi, Docker, Lucky, EasyTier and Diagnostics remain Device-scoped. Tokens is Global-scoped. Its URL hash, refresh restoration, keyboard activation and fallback must be tested. Entering Tokens hides the device selector and device-specific tools; leaving restores the prior selected device. Tokens works when every device is offline and must never create per-device totals.

When enabled, show a Tokens navigation item and fetch `/json/global/tokens.json`; when disabled, show neither a tab nor a placeholder. The page displays:

- Today and cumulative token/cost-estimate cards, plus all-time rank; the selected 7/30/90 interval does not change these cards.
- A 7/30/90 inclusive-UTC-date selector for trend, interval totals and model/client distribution. Only show ranges supported by configured retained history.
- Input, output, cache read/write and reasoning values; each value may be unavailable. Do not render daily messages.
- Exact selected date range, distribution denominator, observed-day coverage, upstream update/last submission, local last-success, collector status, stale state, and sanitized error code.

Use `null` as “not observed”; render it as `—`, not `0`. If data is partial, label aggregates and distribution percentages partial. If the token denominator is zero, show percentage unavailable. Distinguish upstream `isStale` from local collector staleness. A browser refresh never calls Tokens.ci and never forces a collector request.

## Design validation artifacts

`schemas/examples/tokens-config-enabled.json` and `schemas/examples/global-tokens-*.json` are synthetic schema instances only; they contain no observed account metrics. `scripts/tests/test_tokens_design_schemas.py` runs Draft 2020-12 schema validation plus state-transition and config cross-field checks. It covers real zero versus null, null first snapshot, partial/stale/unavailable/invalid/disabled states, unknown properties, missing metrics, negative values, unsafe usernames, and stale threshold below poll interval. Run with:

```sh
python3 -m unittest scripts.tests.test_tokens_design_schemas
```

The test-only `jsonschema` dependency is not a runtime dependency. Runtime validation is performed by the strict Go loader; the JSON Schemas are used as versioned contracts and are validated in tests. The collector, API projection, persistence, and frontend are implemented on the isolated feature branch; trusted CI, image qualification, and compatibility testing remain pending.

## Remaining qualification decisions

Before merge or deployment, maintainers still need to review:

1. The exposure boundary: v1 follows the existing Dashboard JSON boundary, so enabling a public profile exposes it to every Dashboard viewer. Publicly reachable deployments must keep the module disabled unless that is acceptable.
2. Live behavior when the source changes public-profile fields or disables/deletes an account has not been exercised; local tests cover sanitized 401/403/404/private responses and cache purge behavior.
3. The upstream publishes no confirmed rate-limit policy in the one-response probe. 600 seconds and the bounded retry policy are HardwareStatus conservative defaults, not a claimed Tokens.ci guarantee.
4. The persisted state is versioned and corruption/backup recovery is covered locally; operational backup restore and old/new Server compatibility still require isolated release qualification.

No Device v2 schema, identity, credential, single-writer, replay-protection, Client report, UniFi Catalog, or device persistence contract changes are proposed.
