# Keystone status and shared background

Configure one explicit read-only Keystone endpoint with `-keystone-api-url` and
`-keystone-target-id`, or the corresponding
`HARDWARESTATUS_KEYSTONE_API_URL` and
`HARDWARESTATUS_KEYSTONE_TARGET_ID` environment variables. The URL must end
in `/api/status` and must not contain credentials, query parameters or fragments.
Use the target ID from the topology. HTTPS uses normal certificate verification.
Redirects and environment proxies are disabled. The existing `-keystone-status`
local export remains available as an alternative. The two sources cannot be
enabled together.

The adapter reads `aiport.pairedCameras` from the Keystone status response.
Its length is the paired count, and `relayRunning` supplies the transmitting
count when every camera reports it. `analysisStream.status` and
`analyzerStalled` determine the analysis state. Mixed or incomplete states
remain unknown. A successful, validated status response indicates the service
is running. Failed requests do not produce fabricated metrics. Polling is
asynchronous and cached for 15 seconds.

The background is read from `GET /json/background` and written or removed via
`PUT /api/background` and `DELETE /api/background`. Background writes do not
require a management token. Browser requests with a different origin or a
cross-site fetch context are rejected. Other protected operations retain their
existing authentication. The image is stored beside the configured state file with a
`.background` suffix and mode 0600. Ensure that directory is writable and
persistent. Browsers check for changes every minute and when the tab becomes
visible. An existing browser-local background can be explicitly shared from
the background dialog.

Any client that can reach the Server can change the shared background. Keep the
panel on a trusted private network and enforce access at the network boundary.
For a reverse proxy, preserve the public Host header so same-origin checks work.
