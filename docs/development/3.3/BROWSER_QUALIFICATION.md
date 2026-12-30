# Browser qualification

PASS: pinned Playwright 1.65.0 / Chromium on synthetic fixtures. The browser gate
checks 1280, 1440, 1920, 2560, 3440 and 5120 desktop widths; 768, 820 and 1024
tablet widths; 360, 390 and 430 mobile widths. Additional scenarios exercise
10 gateways, 10 full clients, 24 services, multiple WANs, stale data and virtual
only branches. Geometry checks cover overflow, card overlap and connector paths
crossing card interiors. Theme, language, navigation and legacy fallback are
exercised. Browser errors and external requests fail the gate.

Screenshots: [synthetic captures](../../images/3.3/). Measurements and full run
output are in `evidence/`. The separate Compose preview smoke also checked its
HTTP projection and eight visible cards. Real devices and production services
were not queried.
