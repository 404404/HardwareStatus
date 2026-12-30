# First topology UI review

The running preview uses a synthetic scenario with three gateways, three
configured full clients, multiple subnets and WANs, direct services, and
unassigned devices. The review banner identifies the data as synthetic. The
configured subnet examples are confined to the preview harness.

Unassigned physical clients appear in their own group until an operator assigns
a device node. Collector-only clients do not become physical devices. The
legacy device list remains available. Preview authentication is generated for
the isolated process and the review volume has its own Compose name. The
previous preview volume and images are retained.

Build from a clean checkout with `scripts/build_topology_preview.sh`. Set
`PREVIEW_REVISION` to the printed SHA and use the printed Compose file with
project `hardwarestatus33-topology-preview`. The image carries the OCI
revision label and the response includes the compiled revision.

The live browser check is read-only. Set `PLAYWRIGHT_MODULE` and, when needed,
`CHROMIUM_PATH`, `PREVIEW_REVISION` and `PREVIEW_QA_ARTIFACT_DIR`, then run
`node scripts/browser_topology_preview_live.mjs`. It checks viewport geometry,
navigation, themes, language, legacy fallback and the running revision. Keep
screenshots and measurements with the review evidence. Live device qualification
and production deployment remain outside this review.
