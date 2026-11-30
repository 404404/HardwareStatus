# GitHub Actions Node.js 24 migration

This document distinguishes the JavaScript runtime used by GitHub Actions from
the runtimes shipped by HardwareStatus. The active CI and HardwareStatus 3.0
candidate path use Node 24 actions; the frontend test process remains Node 22,
and the Client image remains Alpine 3.13 with Python 3.8.15.

## Active workflow inventory

| Workflow | Trigger/use | Treatment |
| --- | --- | --- |
| `ci.yml` | Pull requests and pushes to `2.0` | Migrated; all third-party actions are pinned to immutable commits. |
| `publish-2.7-candidate-images.yml` | Includes pull requests targeting `2.0` | Migrated because it participates in the active PR event path. Artifact name and extraction path are unchanged. |
| `publish-hardwarestatus-3.0-candidate.yml` | Manual dispatch from trusted `2.0` only | Migrated; remains dispatch-only and retains its exact-source, same-PR CI, Catalog reachability, immutable tag, isolated package-write, per-SHA concurrency, protected Environment, and registry verification gates. |

The manual-only `publish-2.5-candidate-images.yml`,
`publish-2.6-candidate-images.yml`, and `publish-hardwarestatus-candidate.yml`
(2.8) are frozen historical publishers. Their old action references are
intentionally retained with their historical release definitions; they are
not used by the 3.0 candidate path and must not be dispatched for this
migration. They should be migrated only if a separately authorized historical
republication is required.

## Pinned active action revisions

| Action | Revision | Release | Runtime |
| --- | --- | --- | --- |
| `actions/checkout` | `08c6903cd8c0fde910a37f88322edcfb5dd907a8` | v5.0.0 | Node 24 |
| `actions/setup-python` | `e797f83bcb11b83ae66e0230d6156d7c80228e7c` | v6.0.0 | Node 24 |
| `actions/setup-go` | `7a3fe6cf4cb3a834922a1244abfce67bcef6a0c5` | v6.2.0 | Node 24 |
| `actions/setup-node` | `2028fbc5c25fe9cf00d9f06a71cc4710d4507903` | v6.0.0 | Node 24 |
| `actions/upload-artifact` | `b7c566a772e6b6bfb58ed0dc250532a479d7789f` | v6.0.0 | Node 24 |
| `actions/download-artifact` | `37930b1c2abaa49bbe596cd826c3c89aef350131` | v7.0.0 | Node 24 |
| `docker/setup-buildx-action` | `4d04d5d9486b7bd6fa91e7baf45bbb4f8b9deedd` | v4.0.0 | Node 24 |
| `docker/login-action` | `b45d80f862d83dbcd57f89517bcf500b2ab88fb2` | v4.0.0 | Node 24 |
| `docker/build-push-action` | `d08e5c354a6adb9ed34480a06d141179aa583294` | v7.0.0 | Node 24 |

The setup-node action installs Node 22 for the frontend tests; its own action
implementation runs on the runner's Node 24. Automatic package-manager cache
setup is explicitly disabled so this action upgrade does not introduce a new
cache contract. GitHub-hosted runners are used; any future self-hosted runner
must meet the Node 24 action minimum runner version documented by the pinned
actions.

## Artifact and image contracts

The 3.0 Catalog artifact retains its source-SHA-qualified name
(`hardwarestatus-3.0-catalog-<full-source-sha>`), bundle directory, and
name-based download into `source/clients/unifi_catalog`. The 2.7 workflow
retains `hermesstatus-2-7-catalog` and downloads by name into
`clients/unifi_catalog`. Neither workflow relies on artifact IDs, hidden-file
inclusion, overwrite behavior, or changed retention settings. Existing
validation verifies the staged Catalog lock and checksum after transfer.

Docker action upgrades retain the existing Buildx context and Dockerfiles,
build arguments, cache scopes, GHCR login scope, metadata labels, digest
verification, and `linux/amd64` candidate platform. The 3.0 publisher still
grants `packages: write` only to its publish job, publishes immutable
full-source-SHA tags, and waits on
`hardwarestatus-3.0-candidate-publish`.

The `LUCKY_AUTH_MODE` build argument is a non-secret enum/default, not a token
or credential. No credential is added to image build arguments or environment
variables by this migration.

## Validation boundary

The action contract test checks immutable revisions, frontend Node 22,
disabled automatic Node caching, and artifact names/paths. Local tests cannot
prove GitHub's hosted runner executed these revisions; the infrastructure PR
must receive its own GitHub CI. The feature PR must then merge the trusted
`2.0` changes without dropping its Catalog, Python 3.8, authenticated image
smoke, or other full-CI jobs, and must obtain fresh CI for its resulting SHA.
