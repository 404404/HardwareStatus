# HardwareStatus

**3.2.2 已正式发布**，修复 SMART 逻辑扇区解析并保留原生状态不可用提示。详见 [3.2.2 维护说明](docs/zh-CN/RELEASE_NOTES_3.2.2.md)及 [GitHub Release](https://github.com/404404/HardwareStatus/releases/tag/v3.2.2)。

[English](README_EN.md) · [中文文档](docs/zh-CN/README.md) · [English documentation](docs/README.md) · [GitHub](https://github.com/404404/HardwareStatus)

HardwareStatus 是自托管的多设备状态与硬件观测系统。Python Client 只读取明确授权的本地主机或远端目标；Go Server 校验 Device v2 上报、保存 JSON 状态并提供只读 Web Dashboard。设备凭据、采集来源和数据归属由 Server Registry 与严格配置共同约束。

> **版本与资格**：3.2 系列已正式发布。部署须使用对应版本经过资格验证的成对镜像；3.2.2 的正式身份见维护说明。截图使用隔离合成数据，不代表现场资格。

3.3 拓扑面板正在独立开发，尚未发布。见[候选说明](docs/zh-CN/RELEASE_NOTES_3.3.md)、
[拓扑配置](docs/development/3.3/TOPOLOGY_CONFIGURATION.md)和[资格矩阵](docs/development/3.3/FINAL_QUALIFICATION.md)。

## 功能概览

- **Physical Client**：在运行 Client 的主机边界采集已启用的主机、文件系统、SMART/RAID、Docker、Hermes，以及配置的 Lucky、EasyTier 和 UniFi 数据。每个活动 Device ID 只允许一个有效 writer。
- **Virtual Client**：每个逻辑站点使用一个独立 Client 容器和 Device v2 身份。它不会把容器宿主机的 CPU、内存、磁盘、Docker 等数据归属给远端站点。按 Registry 授权的 Virtual Collector 可独立指定目标与来源。
- **远端采集模式**：UniFi 使用固定 API/SSH 传输；Lucky 可使用固定策略的远端 HTTPS API；EasyTier 可通过独立 HTTPS Reporter Push 接收只读快照。来源、认证、超时和错误状态彼此隔离。
- **只读 Dashboard**：设备总览按 Physical / Virtual 分组；设备详情含 Home、Hardware、UniFi、Docker、Lucky、EasyTier、Diagnostics（仅呈现适用页面和已接收数据）。运行状态、采集状态、freshness 与设备健康互相独立。
- **Tokens.ci Global 模块**：Server 侧可选的公开 Profile 缓存，不是 Client Collector，也不按设备汇总。配置默认禁用；启用后现有 Dashboard JSON 读取者可查看该公开账户统计。
- **身份与兼容**：Device v2 TLS、逐设备凭据、Registry 权威名称、重放保护和持久化；旧 Physical Client 报文继续按兼容合同处理。

## 3.2 界面（合成数据）

真实 Chromium 浏览器从 PR #61 CI 的隔离 fixture 渲染以下界面。样例含六个 Physical、六个 Virtual 设备及合成 Tokens 统计；不访问生产服务或 Tokens.ci。详细截图、Artifact 和 SHA-256 见[截图说明](docs/README.md#hardwarestatus-32-browser-captures)。

![HardwareStatus 3.2 Physical 与 Virtual 设备总览，使用合成数据](docs/images/3.2/dashboard-six-each-1920.png)

## 架构

```text
本地 Physical 主机 ─┐
远端 UniFi/Lucky ───┼→ 独立 Python Client / HTTPS Reporter
                    │            ↓ Device v2 / scoped report
                    └──────→ Go Server + Registry + JSON persistence
                                      ↓
                         /json/stats.json · Web UI
                                      ↑
                     Tokens.ci 后台缓存 Collector（可选）
```

Virtual Client 的执行位置不等于观测对象；每个 Collector 必须使用已登记的 target/source。Server 不接受 Virtual 身份自报越权域或本地主机遥测。HardwareStatus 不提供远程 shell、任意命令、网络扫描、设备配置控制、告警服务或时序数据库。

## Quick Start

1. 从[部署与升级指南](docs/zh-CN/DEPLOYMENT.md)选择已经批准的 3.2 成对候选，并将 Compose 中的 Server / Client 固定为该候选记录的 OCI digest；不要使用 `latest`、仅版本 tag 或本地未资格验证构建。
2. 从[配置示例](config/examples/)准备 Server Registry、Client JSON 与独立凭据文件。先校验配置并渲染 Compose；启用的 Collector、目标和来源必须与 Registry 合同一致。
3. 先启动/升级 Server，再逐台切换 Client；确认镜像 revision、TLS、单 writer、持久化健康和多条自然上报后再继续。

基础示例：[`deploy/compose/server.example.yml`](deploy/compose/server.example.yml)、[`deploy/compose/client-linux.example.yml`](deploy/compose/client-linux.example.yml)、[`deploy/compose/client-virtual.example.yml`](deploy/compose/client-virtual.example.yml)。这些模板含占位路径/值，需要按受保护的现场配置审核；不是可直接部署的生产 Compose。

## 文档入口

- [架构](docs/ARCHITECTURE.md) · [配置](docs/CONFIGURATION.md) · [Device 配置](docs/DEVICE_CONFIGURATION.md) · [统一 Client 配置](docs/UNIFIED_CLIENT_CONFIG.md)
- [部署、升级与恢复](docs/DEPLOYMENT.md) · [安全](docs/SECURITY.md) · [运维与故障排查](docs/OPERATIONS.md)
- [Virtual Client 3.2 设计与资格边界](docs/design/VIRTUAL_CLIENT_3.2.md) · [Tokens.ci Global](docs/TOKENSCI_GLOBAL_MODULE.md)
- [3.2 Release Notes 草稿（未发布）](docs/RELEASE_NOTES_3.2.md) · [文档索引及截图](docs/README.md)
- [API](#api-%E4%B8%8E%E6%95%B0%E6%8D%AE%E5%90%88%E5%90%8C) · [许可](#license)

## API 与数据合同

主要读取端点为 `GET /api/health`、`GET /api/schema`、`GET /api/openapi.json`、`GET /json/stats.json` 和 Global 模块的 `GET /json/global/modules.json`、`GET /json/global/tokens.json`。Device v2 上报使用认证的 `POST /api/v2/device-updates`；EasyTier Reporter 接收器使用独立认证的 `POST /api/v1/reports/easytier`。管理 API 由 Server 管理员凭据保护，不能把管理员凭据传给浏览器。各合同以 `schemas/` 和运行时 OpenAPI 为准。

缺失观测不等于数值零。设备 online/offline、Collector 是否配置、采集成功/失败、部分可用、stale、unsupported、not observed 等状态应按各自字段解释；不能用单个设备接收时间推断所有 Collector 都成功。

## 平台、安全与兼容性

- 发布镜像资格当前以 `linux/amd64` 精确 digest、OCI revision、Catalog 身份、SBOM、Trivy HIGH/CRITICAL 门禁和实际镜像 smoke 为准。其他 CPU 架构需单独资格验证。
- Physical Client 面向 Linux 与 Synology DSM；Collector 能力依赖平台、宿主挂载和权限。配置 Schema 接受 macOS/Windows 标识并不代表这些平台已实现完整采集或获得资格。
- Virtual Client 是容器内单站点进程，默认不使用 host PID、Docker socket、`SYS_RAWIO`、设备节点或 privileged。3.2 Virtual 真实目标资格与 Physical 发布轨道分开，未通过前不得标记 Virtual 生产就绪。
- 保持严格 TLS 验证、UniFi TLS pin、SSH `known_hosts` 和最小权限。遇到信任错误时应修复证书/身份配置，不要关闭校验。
- 保留 `HERMESSTATUS_*` 与旧路径等兼容接口；新部署优先使用 `HARDWARESTATUS_*` 和 HardwareStatus 路径。兼容不等于可并行运行同一身份的多个 Client。

## License

[MIT License](LICENSE)
