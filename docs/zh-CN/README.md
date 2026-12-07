# HardwareStatus 文档

[English documentation](../README.md) · [仓库](https://github.com/404404/HardwareStatus) · [中文 README](../../README.md)

本文档描述 PR #61 当前源码候选。3.2 尚未正式发布，当前没有正式生产镜像 digest 或发布日期。代码/CI 资格、合成浏览器资格和真实目标现场资格是不同证据。当前范围及已知限制见 [3.2 Release Notes 草稿](../RELEASE_NOTES_3.2.md)。

规范项目、部署资源和新 GHCR 包使用 HardwareStatus 名称。保留的 `hermesstatus` 输入与路径是兼容合同，见[命名兼容](../RENAME_COMPATIBILITY.md)。

| 文档 | 内容 |
| --- | --- |
| [架构](ARCHITECTURE.md) | Physical/Virtual 职责、Collector/target/source、身份、API、状态语义与数据流。 |
| [配置](CONFIGURATION.md) | Server/Registry、Physical 和 Virtual Client、采集来源、凭据边界及示例。 |
| [设备配置](DEVICE_CONFIGURATION.md) | Registry 权威身份、逐设备凭据、信任文件、已审核挂载及部署前检查。 |
| [统一 Client 配置](../UNIFIED_CLIENT_CONFIG.md) | 严格 Client JSON、兼容性、Collector 限制和平台说明。 |
| [部署](DEPLOYMENT.md) | Digest 固定成对镜像、升级顺序、备份、一致性 JSON 快照、恢复和回滚。 |
| [安全](SECURITY.md) | 身份/范围、TLS/SSH/Reporter trust、secret、最小权限和状态边界。 |
| [运维](OPERATIONS.md) | 生命周期/新鲜度、Collector 状态、排障、快照与 DSM ACL 限制。 |
| [Tokens.ci Global](TOKENSCI_GLOBAL_MODULE.md) | 可选 Server-only 公开 Profile 采集、缓存 API、持久化、UI 作用域及隐私。 |
| [Virtual Client 3.2](design/VIRTUAL_CLIENT_3.2.md) | 单站点 Client 合同、独立 Collector 目标、Registry、Reporter、Preview 与现场资格。 |
| [HardwareStatus 3.0 历史记录](HARDWARESTATUS_3.0.md) | 历史 3.0 Catalog/UniFi/候选证据；状态文字保留候选时期语境。 |
| [3.0.1 安全资格记录](RELEASE_3_0_1_SECURITY.md) | 历史安全维护记录，不是当前 3.2 发布身份。 |
| [3.2 Release Notes 草稿](../RELEASE_NOTES_3.2.md) | 相对上一正式发布版本的拟议变更摘要，尚未发布。 |
| [开发](DEVELOPMENT.md) | 本地/CI 检查与 PR 流程。 |
| [候选发布与资格验证](COMPONENT_CANDIDATE_PUBLISHING.md) | 2.8、3.0、3.0.1、3.1 与 3.2 发布线、成对镜像及受保护资格边界。 |
| [Client 运行时兼容性](../design/CLIENT_RUNTIME_COMPATIBILITY.md) | 运行时/镜像门禁及 CI 与 DSM 资格边界。 |
| [UniFi 监控设计](UNIFI_MONITORING.md) | 只读来源、身份及 Catalog 权威性。 |
| [EasyTier 监控设计](EASYTIER_MONITORING.md) | 本地观测、有界语义及不确定性。 |
| [硬件监控设计](HARDWARE_MONITORING.md) | SMART、文件系统、资源诊断和安全回退。 |

## HardwareStatus 3.2 浏览器截图

以下图片由 PR #61 CI 浏览器任务使用仓库中的 fixture 生成器，经实际 Chromium 渲染。数据仅为合成值（六个 Physical、六个 Virtual 示例及伪造 Tokens Profile），浏览器记录的外部请求数为零。源码 SHA 为 `6fc610935853db5236a3367dafd2605bf8339e21`，CI Run 为 [47855396777](https://github.com/404404/HardwareStatus/actions/runs/47855396777)，浏览器 Artifact ID 为 `16075277846`。Artifact 测量记录显示 Chromium `158.0.8127.18`，测试七种 viewport 宽度和七种 Physical/Virtual 数量组合。这些是源码渲染截图，不是生产 UI 或 Virtual 现场资格。

| 截图 | 页面 |
| --- | --- |
| 一个 Physical + 一个 Virtual，1920 px | ![1920 px 合成 Physical 与 Virtual 总览](../images/3.2/dashboard-physical-virtual-1920.png) |
| 每类六个，1920 px | ![每类六个设备的合成总览](../images/3.2/dashboard-six-each-1920.png) |
| 每类六个，移动端 390 px | ![390 px 响应式合成 Dashboard](../images/3.2/dashboard-mobile-390.png) |
| 3840 px viewport 下的 Diagnostics 有界内容 | ![3840 px 下的诊断页面内容宽度](../images/3.2/diagnostics-max-width-3840.png) |
| Tokens Global 页面 | ![合成 Tokens Global 页面](../images/3.2/tokens-global-page.png) |

当前 CI Artifact 包含总览、Diagnostics 和 Tokens 页面截图。Hardware、UniFi、Docker、Lucky、EasyTier 详情页截图未包含；CI 浏览器测试测量了这些页面布局，但若有页面级文档需要，还应补充对应截图。README 不会拿历史生产截图冒充 3.2 证据。

截图文件哈希和来源见 [`images/3.2/README.md`](../images/3.2/README.md)。

## 语言与范围

英文和中文的架构、配置、部署、安全、运维及 Release Notes 同步维护。详细设计/历史记录保留原始范围，并在适用时标明历史语境。文档不能替代精确源码 CI、受保护镜像资格或所需的操作员/现场验收。
