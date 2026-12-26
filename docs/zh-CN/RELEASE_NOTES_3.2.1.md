# HardwareStatus 3.2.1 维护说明

发布及部署资格见[部署说明](DEPLOYMENT.md#321-成对候选资格)。

- 缺少 Physical Registry 组件声明时，不再推断客户端版本落后。
- Docker daemon 的运行状态依据新鲜、成功且计数有效的 Docker API 观测。
- 区分 Hermes 明确禁用、未报告、数据过期和采集失败。
- 保持 3.2 Physical Client 与旧 Registry 兼容，继续隔离 Virtual 数据。

本版本不会自动迁移生产配置或凭据。补充 Physical 组件声明前，请核对 Client 实际启用状态。
