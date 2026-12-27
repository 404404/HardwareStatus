# Development environment

Status: PARTIAL. Local host audit only; no production service was changed.

- Linux x86_64, Ubuntu 26.04.1 LTS; 12 logical CPUs, 14 GiB RAM, approximately 405 GiB disk available at audit time.
- Git 2.53.0, Python 3.14.4, Node 22.14.0, npm 10.9.2, Codex CLI 0.180.0, Docker 29.10.2 and Compose 5.8.1.
- Go is not on PATH. Install the CI pinned Go 1.27.5 in /tmp/hardwarestatus33-tools from go.dev with the published SHA-256 verified.
- Docker read-only inventory: existing workloads, networks, resources and
  listening ports were inspected before preview creation. No existing container,
  network or volume was stopped or modified.
- Preview uses a dedicated loopback port after checking availability. Local
  workspace and operational inventory details are retained in private reports.
- The source is an independent writable checkout. No production credential files inspected.
- Network and Docker access require the execution sandbox's reviewed host access. GitHub connector reports repository read and push permissions.
