# Isolated preview deployment

Requires Linux amd64, Docker Compose and Go 1.27.5. Run from a clean candidate
checkout after checking that port 24133 and the project name are free:

```sh
bash scripts/build_topology_preview.sh
export PREVIEW_REVISION=<full SHA printed by the script>
docker compose -p hardwarestatus33-topology-preview -f <PREVIEW_DIR>/compose.yml up -d --build
curl --fail http://127.0.0.1:24133/api/health
```

Open `http://127.0.0.1:24133/#devices`. The build context lives under a new
temporary directory. The preview is a test harness using the actual Server
router and stats projection with synthetic in-memory observations, a temporary
Registry, test-only token and a dedicated named volume for persistence. It starts no collectors,
production listeners or background probes. The dedicated bridge publishes only
to loopback. An internal-only bridge was tested but this Docker host did not
publish its port; the harness itself makes no outbound requests.

To remove only this preview, use the same project and context:

```sh
docker compose -p hardwarestatus33-topology-preview -f <PREVIEW_DIR>/compose.yml down
```

The named volume is retained by `down`; remove it separately only if the
synthetic preview data is no longer needed. Reusing the same project reuses it.

Do not add production mounts or credentials. Image identity and current SHA are
recorded in the external candidate report. Preview image is a test harness;
production candidate images are built and qualified separately.
