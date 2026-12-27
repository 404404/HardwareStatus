# Architecture review

Status: PASS for source review. Base: d685ec52ec46dee75e996f25feeb48803eacf1fb. Scope: read-only source analysis.

Registry and Device v2 remain authoritative for identity, authorization and collection context. Server ingestion validates generation, source and scope; node runtime and persisted snapshots retain last accepted data. Server projects /json/stats.json for UI. Restored data is stale until a new report. Virtual has no host telemetry.

Physical collectors: host CPU/memory/filesystem, SMART, Docker, Hermes, UniFi, Lucky and EasyTier. Virtual collectors are independently scoped UniFi, Lucky and EasyTier. Reporter pushes use separate TLS and credentials. UniFi normalized WAN fields can include role, link state, online, ISP and SLA; each may be absent.

UI uses static HTML, CSS and JS; existing global cards, resource rings, status helpers, device details, Global/Tokens and Diagnostics remain reusable. Current UI has a 16-device limit. Existing browser qualification uses Playwright and generated synthetic fixtures. CSS uses theme variables and responsive breakpoints; current UI text is primarily Chinese.

3.3 design: optional versioned topology configuration separate from Registry, stable IDs and explicit ordered bindings to devices/targets. Site nodes represent networks even without UniFi. A gateway or service may have multiple collector bindings but only one target node. Validate references, cycles, parent types and duplicate targets. Keep unassigned nodes and old view. Use CSS layout and measured SVG edges; no new graph framework. Prefer existing projections and diagnostics, with explicit freshness and missing values.

Network RX/TX legacy fields are byte/s, but legacy client samplers aggregate by name heuristics and initialize to zero. New sampling must distinguish missing/first/reset and avoid physical/logical duplicate interfaces. Legacy reports cannot prove interface provenance. UniFi ISP must come from normalized observations or labeled operator configuration. Keystone has no verified existing source: implement only an isolated adapter contract and fixtures until authorized integration is available.

Security: no online configuration write API in first increment; read-only configuration file. No production endpoints or credentials. Separate Preview state, network and port. Rollback via branch commits and previous config file.
