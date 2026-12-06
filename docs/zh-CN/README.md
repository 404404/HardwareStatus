# HardwareStatus 文档

[English documentation](../README.md) · [仓库](https://github.com/404404/HardwareStatus)

本文档描述 `2.0` 当前主线：包含已发布的 2.7 功能以及 PR #37 合入的第一轮采集诊断
改进。PR #40 包含待审查的 HardwareStatus 3.0 提案；本次文档变更不代表其已合并或发布，
也不能替代候选镜像 provenance 与受保护发布要求。

新部署资源与未来 GHCR 包统一使用 HardwareStatus 命名。已有兼容接口在迁移期继续有效；
详见[命名兼容与迁移](RENAME_COMPATIBILITY.md)和根目录 [README](../../README.md)。

| 文档 | 内容 |
| --- | --- |
| [架构](ARCHITECTURE.md) | 组件、单一投影数据流、身份、诊断与边界。 |
| [配置](CONFIGURATION.md) | Server、Device v2、统一 Client、可选采集器与兼容名称。 |
| [设备配置](DEVICE_CONFIGURATION.md) | Registry 身份、凭据文件、严格配置与已审核挂载。 |
| [部署](DEPLOYMENT.md) | 不可变镜像、升级顺序、验证、持久化与回滚。 |
| [安全](SECURITY.md) | 信任边界、秘密、TLS/SSH 与最小权限。 |
| [运维](OPERATIONS.md) | freshness、诊断、备份恢复与排障。 |
| [开发](DEVELOPMENT.md) | 检查、文档要求与 PR 流程。 |
| [命名兼容与迁移](RENAME_COMPATIBILITY.md) | 新名称、保留别名与安全单 writer 迁移。 |
| [HardwareStatus 3.0 集成](HARDWARESTATUS_3.0.md) | 通用 UniFi 网关、UDM SE 证据、存储语义及候选兼容边界。 |
| [2.8 候选发布](CANDIDATE_PUBLICATION_2_8.md) | 精确 SHA 源码信任、CI 门禁、不可变镜像与受保护审批。 |
| [EasyTier 设计](EASYTIER_MONITORING.md) | 只读采集、汇总/展示上限与不确定性。 |
| [硬件设计](HARDWARE_MONITORING.md) | SMART、文件系统、资源诊断与安全回退。 |
| [Client 运行时兼容性](design/CLIENT_RUNTIME_COMPATIBILITY.md) | 2.8 历史 Python 3.8 合同、拟议的 3.0 Python 3.14/Alpine 3.24 基线及群晖资格边界。 |
| [UniFi 设计](UNIFI_MONITORING.md) | Catalog 权威性、运行时身份、WAN/端口归属与只读传输。 |
| [Tokens.ci 全局模块](TOKENSCI_GLOBAL_MODULE.md) | Server-only 公开 Profile 采集、隐私边界、缓存 API 与全局页面作用域。 |
| [Virtual Client 3.2 设计](design/VIRTUAL_CLIENT_3.2.md) | Draft 站点级 Client、独立采集目标、Registry 权威性、Dashboard、持久化与预览资格。 |

同一次文档更新中应保持中英文语义同步。
