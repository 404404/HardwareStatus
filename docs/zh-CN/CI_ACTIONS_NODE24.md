# GitHub Actions Node.js 24 迁移

> **历史迁移记录：** 下方 Workflow 清单描述 3.0 线的 Node 24 迁移阶段，
> 不是当前 3.2 发布策略清单。当前行为见[候选发布与资格验证](../COMPONENT_CANDIDATE_PUBLISHING.md)
> 及仓库中的活跃 Workflow。

本文区分 GitHub Actions JavaScript 执行时与 HardwareStatus 应用自身运行时。活跃 CI 和 HardwareStatus 3.0 候选发布路径使用 Node 24 Actions；前端测试进程仍为 Node 22，Client 镜像运行时以 3.0 镜像资格报告为准。

## 活跃 Workflow

| Workflow | 触发/用途 | 处理 |
| --- | --- | --- |
| `ci.yml` | 对 `3.0` 的 PR 与推送 | 已迁移；第三方 Actions 均固定到不可变提交。 |
| `publish-2.7-candidate-images.yml` | 历史配置仍引用 `2.0` | 冻结的历史工作流，不属于 3.0 默认分支 PR 路径。 |
| `publish-hardwarestatus-3.0-candidate.yml` | 仅从可信 `3.0` 手动触发 | 已迁移；保留精确源码、同 PR CI、Catalog 可达性、不可变标签、隔离的 packages 写权限、按 SHA 并发、受保护 Environment 和 Registry 验证门禁。 |

默认分支改名后，仓库规则和 Environment 部署分支策略仍是独立设置，不能仅凭 Workflow 文件证明。下次发布前，管理员必须确认 `3.0` 要求完整 CI 检查，且候选 Environment 对 `3.0` 仍要求审核人批准；不得扩大或绕过这些规则。

`publish-2.5-candidate-images.yml`、`publish-2.6-candidate-images.yml` 和 `publish-hardwarestatus-candidate.yml`（2.8）是冻结的历史手动发布工作流。为保留历史发布定义，本次不改写其旧 Action 引用；它们不参与 3.0 候选路径，本次迁移不得手动触发。只有另行授权历史重发时才应单独迁移。

## 活跃 Action 固定版本

| Action | 固定提交 | Release | 执行时 |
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

setup-node Action 本身由 Runner 的 Node 24 执行；它为前端测试安装的 Node 仍为 22。显式关闭 package-manager 自动缓存，避免升级 Action 后引入新的缓存合同。当前使用 GitHub-hosted runners；将来若改用 self-hosted runner，必须满足上述固定 Actions 所要求的 Node 24 最低 runner 版本。

## Artifact 与镜像合同

3.0 Catalog Artifact 继续使用包含完整源码 SHA 的名称 `hardwarestatus-3.0-catalog-<full-source-sha>`，保留原 bundle 目录，并按名称下载到 `source/clients/unifi_catalog`。2.7 Workflow 保留 `hermesstatus-2-7-catalog` 并按名称下载到 `clients/unifi_catalog`。两者均不依赖 Artifact ID、隐藏文件、覆盖行为或变更后的保留时长；传输后仍校验 Catalog lock 和 checksum。

Docker Action 升级保留原 Buildx context、Dockerfile、build args、缓存 scope、GHCR 登录范围、metadata 标签、digest 验证及 `linux/amd64` 候选平台。3.0 Publisher 仍仅给 publish job `packages: write`，使用不可变完整 SHA 标签，并等待 `hardwarestatus-3.0-candidate-publish` Environment。

`LUCKY_AUTH_MODE` build arg 是非秘密的模式枚举/默认值，不是 token 或凭据。本次迁移不会把凭据加入镜像 build args 或环境变量。

## 验证边界

Action 合同测试检查不可变提交、前端 Node 22、自动缓存关闭和 Artifact 名称/路径。本地测试不能证明 GitHub hosted runner 已实际执行这些 Action；基础设施 PR 必须通过自己的 GitHub CI。之后功能 PR 合入可信 `3.0` 时，必须保留 Catalog、Python runtime、authenticated image smoke 及其他完整 CI jobs，并为新 SHA 取得新的 CI 结果。
