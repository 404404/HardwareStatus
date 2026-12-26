# HardwareStatus 3.2.1 维护说明

发布及部署资格见[部署说明](DEPLOYMENT.md#321-成对候选资格)。

- 缺少 Physical Registry 组件声明时，不再推断客户端版本落后。
- Docker daemon 的运行状态依据新鲜、成功且计数有效的 Docker API 观测。
- 区分 Hermes 明确禁用、未报告、数据过期和采集失败。
- 保持 3.2 Physical Client 与旧 Registry 兼容，继续隔离 Virtual 数据。

本版本不会自动迁移生产配置或凭据。补充 Physical 组件声明前，请核对 Client 实际启用状态。

## 正式发布与生产资格

- [HardwareStatus v3.2.1](https://github.com/404404/HardwareStatus/releases/tag/v3.2.1) 从 `b22ea0638ef667fea5632111df05a18e840c915e` 发布。
- [合并 CI](https://github.com/404404/HardwareStatus/actions/runs/51957205330) 通过。[Publisher](https://github.com/404404/HardwareStatus/actions/runs/51957918894) 首次运行通过。
- 成对资格 Artifact `17916818488` 的 SHA-256 为 `a8e0686acf91399a9078c4c42d59e90d9bba1de2faca9f1253b80b8d9fedbd44`。
- Server 镜像 `ghcr.io/404404/hardwarestatus-server@sha256:2c65f1ed138b5076959688c1498b7ccd8ce5c181c0d4a41447787d369b2dd050`。
- Client 镜像 `ghcr.io/404404/hardwarestatus-client@sha256:d25220a3c6d1417070b524471b9e6966d881ed036b12e89a3857c713c2184464`。
- RS820 生产资格通过，先验证原 3.2 Physical Client，再升级至 3.2.1。五次自然报告、持久化、Tokens、设备与 orphan 连续性，以及桌面和移动端 Chromium 检查均通过。GK50 保持原状，Virtual 实机资格继续延期。
- 候选验证命令行缺少 `pathlib` 导入。本次向同一验证器提供标准库模块后完成验证，检查逻辑保持不变。
