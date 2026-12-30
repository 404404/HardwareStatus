# 3.3 qualification matrix

This is a development candidate, not a release. Exact candidate identity,
image digests and CI links are recorded in the external candidate report.

| Gate | Status | Evidence / limitation |
| --- | --- | --- |
| MQI12_DEVELOPMENT_ENVIRONMENT | PASS | Environment and baseline audit |
| EXISTING_WORKLOADS_PROTECTED | PASS | Only the dedicated preview project was changed |
| GIT_BASELINE_VERIFIED | PASS | BASELINE_AUDIT.md |
| MAINTENANCE_DEPENDENCIES_REVIEWED | PASS | PR 66–68 and exact base CI reviewed |
| TOPOLOGY_DATA_MODEL | PASS | Go validation tests |
| TOPOLOGY_CONFIG_VALIDATION | PASS | Invalid references, cycles and bindings |
| TOPOLOGY_PERSISTENCE | PASS | Operator file and preview state volume |
| TOPOLOGY_RELATIONSHIP_RENDERING | PASS | Browser geometry |
| MULTI_SITE_SUPPORT | PASS | Synthetic scenarios |
| MULTI_SOURCE_DEDUPLICATION | PASS | Stable targets and ordered bindings |
| PHYSICAL_CARD_COMPATIBILITY | PASS | Existing rings and component evidence |
| PHYSICAL_NETWORK_TRAFFIC | PASS | Sampler and presence tests; live rates not qualified |
| UNIFI_GATEWAY_CARD | PASS | Synthetic browser and Go projection |
| UNIFI_MULTI_WAN | PASS | Synthetic browser scenario |
| UNIFI_ISP_DISPLAY | PASS | Missing ISP stays unknown |
| SERVICE_NODE_RENDERING | PASS | Synthetic scenarios |
| VIRTUAL_ONLY_TOPOLOGY | PASS | Browser scenario |
| STATUS_SEMANTICS | PASS | State tests and synthetic evidence |
| LEGACY_CLIENT_COMPATIBILITY | PARTIAL | Regression passed; live pairing not run |
| PHYSICAL_VIRTUAL_ISOLATION | PASS | Go and Python tests |
| EXISTING_API_REGRESSION | PASS | Full Go regression |
| DESKTOP_LAYOUT / ULTRAWIDE_LAYOUT | PASS | Chromium geometry |
| TABLET_LAYOUT / MOBILE_LAYOUT | PASS | Chromium geometry |
| DARK_LIGHT_THEME | PASS | Browser qualification |
| I18N_QUALIFICATION | PARTIAL | New topology bilingual; existing pages retain original language |
| BROWSER_NAVIGATION | PASS | Browser routes and fallback |
| LAYOUT_STRESS_TEST | PASS | 10 gateways, 10 clients, 24 services |
| SERVER_PERFORMANCE | PARTIAL | Synthetic projection benchmark; no sustained production load |
| CLIENT_PERFORMANCE | PARTIAL | Synthetic network sampler benchmark only |
| FRONTEND_PERFORMANCE | PARTIAL | Local browser timings, not production traffic |
| SECURITY_REVIEW | PARTIAL | Source review and tests; no independent penetration test |
| PREVIEW_DEPLOYMENT | PASS | Dedicated local Compose preview |
| DOCUMENTATION | PASS | Reports and bilingual entry points |
| CI_QUALIFICATION | PENDING | Exact candidate CI must complete |
| ROLLBACK_READY | PASS | UPGRADE_AND_ROLLBACK.md |
| PRODUCTION_UNCHANGED | PASS | No production connection or modification |
| READY_FOR_USER_PREVIEW | PASS | Local synthetic preview |
| READY_FOR_DRAFT_PR_REVIEW | PENDING | Candidate push and draft review |
| READY_FOR_RELEASE | BLOCKED | Live qualification, handoffs, CI and approval pending |

No 24-hour stability, real multi-site, live Keystone, or production image
qualification is implied by a synthetic pass. Source packages remain pending.
