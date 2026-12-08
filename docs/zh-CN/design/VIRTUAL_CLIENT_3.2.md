# HardwareStatus 3.2 Virtual Client（MVP）设计与运维说明

本文件描述 3.2 候选分支已实现的 Virtual Client 合同及资格边界，不代表正式发布或真实目标现场资格。示例中的地址、设备 ID、用户名、SSH key 与路径均为合成值。未经独立发布和现场授权，不得用于生产切换。

## 目标与边界

每个逻辑站点运行一个独立 Client 容器和一个独立 Device v2 身份。Virtual Client 复用 Python Client 入口、UniFi API/SSH Transport、通用网关采集器、Catalog resolver、RPS/端口规范化及既有 Device v2 上报协议。未指定 `mode` 时仍按 Physical 模式运行。

Virtual 使用独立的 `VirtualExtensionCollector`，不会实例化 `HostExtensionCollector`，也不会初始化运行容器所在宿主机的 hostname、CPU、内存、负载、uptime、磁盘、文件系统、SMART/RAID、网络/I/O、进程/线程、Docker 或 Hermes 读取器。即使误配置这些 Collector 为启用，配置验证也会拒绝启动；Server 还会以 Registry 为权威拒绝 Virtual 报文中的本地主机字段及未授权域。

最终 Virtual Client 实机资格范围为 **UniFi Pull + EasyTier Push + Lucky Remote API**。配置合同允许各模块分别绑定目标、认证、超时及来源：UniFi、Lucky、EasyTier 不共用隐式 `remote_host`。Lucky 支持 local/remote API；EasyTier 支持本地固定 CLI 或经独立 Reporter TLS 接收器 push。首轮远程 Collector 实现及现场资格以这三个模块为界；远端主机、SMART、Docker、EasyTier Peer/路由控制、SSH 隧道及集中式 Multi-site Worker 不属于本 MVP。

| 概念 | 权威字段 | 含义 |
| --- | --- | --- |
| 逻辑站点/设备身份 | Device Registry `id`、`display_name` | Dashboard 页面及 Device v2 token 绑定对象 |
| Client 类型 | Registry `client_type` | `physical` 或 `virtual`；Virtual 不得由 Client 自行声明改变 |
| 执行位置 | Registry `execution_location` 与报文上下文 | 运行 Client 容器的受控位置，不是站点硬件身份 |
| 观测对象 | 每 Collector 的 `target_id` | 管理员预先登记的准确目标；不按名称/IP在线状态推测 |
| 数据来源 | `collection_context.collectors[*].sources` | 例如 UniFi `remote_api`、`remote_ssh`，EasyTier `push` |
| 采集状态 | 模块诊断、采集时间及 stale 标记 | Client 在线不代表目标在线、模块已配置或数据新鲜 |

目标不可达、TLS/SSH 身份校验失败或认证失败均是模块级失败，不终止 Client 主循环。恢复连通后 Collector 按自身周期重试。不得用容器宿主机数据填补远端观测缺失。

## 配置与 Registry

- UniFi-only 配置/Registry 示例：[`client-virtual-unifi.example.json`](../../../config/examples/client-virtual-unifi.example.json)、[`device-registry-virtual.example.json`](../../../config/examples/device-registry-virtual.example.json)。
- 三模块完整合成示例：[`client-virtual-mixed.example.json`](../../../config/examples/client-virtual-mixed.example.json)、[`device-registry-virtual-mixed.example.json`](../../../config/examples/device-registry-virtual-mixed.example.json)。示例分别将 UniFi 指向已登记网关、Lucky 指向独立 API 设备、EasyTier Push 绑定独立站点/source；所有地址、身份和凭据均不可用于生产。
- Registry 必须登记 `client_type`、执行位置、允许/配置的 Collector、来源及精确目标；缺失或不匹配时拒绝报文。
- JSON Schema：`schemas/client-config.schema.json`、`schemas/client-v2-config.schema.json`、`schemas/device-registry.schema.json`、`schemas/device-update-v2.schema.json`、`schemas/stats-v2.schema.json`、`schemas/persistence-v2.schema.json`。
- `collection_context` 中每个模块恰好绑定 Registry 授权的目标和来源；Virtual 报文不得带 `device.hostname` 或 Physical 主机统计。
- 实际零值仍是零；缺失/未观测字段保持缺失或 null，不以 Go 零值伪装为观测。Virtual Dashboard 不显示宿主机资源卡。

Preview 中的信任材料必须分离：Server HTTPS CA、Device v2 token、UniFi API pin/SSH known_hosts/SSH 凭据、Lucky API CA/token、Reporter 服务端证书/私钥及 Reporter token 各自独立配置。默认 Reporter 使用严格验证的单向 HTTPS 和独立 bearer token，不加载客户端证书。接收器的 `client_ca_file` 仅为支持客户端证书的其他 Reporter 实现保留 mTLS 可选模式；当前参考 Reporter 不支持客户端证书，因此默认配置不得启用该字段。UniFi SSH/API secret 由现有 loader 在容器私有 tmpfs 上以 0600 文件物化；Device token 和其他文件凭据使用各自只读挂载。仅使用 TLS 校验、UniFi TLS pin 和 SSH `known_hosts`；禁止 `verify_tls=false`、未知 Host Key 接受及跳过证书验证。所有示例凭据均为合成占位符。

## EasyTier Reporter（按需启用）

EasyTier Reporter 是一条单模块、单向上报通道，不是 Device v2 Client，也没有 Device token、SSH、任意 CLI 参数或配置转发能力。参考 Reporter 仅支持严格校验服务端证书与主机名的 HTTPS，并使用独立 bearer token；它不会加载或发送客户端证书。接收器的 `client_ca_file` 可为其他明确支持客户端证书的 Reporter 实现启用可选 mTLS，但与当前参考 Reporter 不兼容，默认必须留空。Reporter 只调用固定路径的只读 EasyTier CLI 命令，目标 RPC 固定为 `127.0.0.1:15888`；每次报告有大小/结构/时间限制。接收器绑定站点 ID 与 source ID，校验独立 Reporter bearer secret、TLS、report UUID、时间顺序和重放；last-good 快照原子持久化，异常报告不能覆盖有效数据。GET/管理/配置操作不开放。

Reporter 配置 Schema 与无凭据样例：[`schemas/easytier-reporter.schema.json`](../../../schemas/easytier-reporter.schema.json)、[`config/examples/easytier-reporter.example.json`](../../../config/examples/easytier-reporter.example.json)。运行时还验证 `stale_seconds >= interval_seconds`。Reporter 输出不包含 network secret、token、命令行、stderr 或原始配置。Reporter 与 Client 使用独立身份/secret；不得把生产 Device token 复用于 Reporter。

Virtual Client Preview Compose 示例：[`deploy/compose/client-virtual.example.yml`](../../../deploy/compose/client-virtual.example.yml)。它使用独立 Bridge、只读 rootfs、drop-all capabilities、no-new-privileges、有限 tmpfs 与独立状态目录；不挂 host PID、Docker socket、设备节点或宿主机文件系统，不启用 privileged。Receiver 在容器内绑定该 Bridge 分配给容器的 `172.30.68.2`，宿主机发布地址由 `REPORTER_HOST_BIND_IP` 单独指定；不得在 Bridge 容器内绑定宿主机 IP。防火墙只允许预期 Reporter 来源访问发布端口。

## Server、持久化与兼容性

Registry 决定每个设备的 Physical/Virtual 类型、显示名、执行位置和允许域。Server ingestion、Dashboard 投影、诊断与历史快照均根据该定义处理 Virtual；未知设备、来源/目标不符、未授权采集域、本地主机字段及重复/不匹配身份均 fail closed。Virtual Stats 不含 `host`、在线网卡、本地主机 CPU/内存/磁盘等属性。

Device v2 的 HTTP endpoint、每设备认证和 generation/replay 保护保持不变。3.0.1 Physical payload 仍使用旧 Physical 合同；其缺失 `client_type` 继续按 Physical 兼容。Virtual collection context 按所有已配置 Collector 验证并可恢复，不改变 3.1 的 Stats/State 数据版本；既有设备及 orphan 不会因 Virtual 设备新增而重绑定或删除。恢复后设备仍需等待新报告才恢复 online/fresh。

| 方向 | 支持/证据 |
| --- | --- |
| 3.0.1 Physical Client → 3.2 Server | 保留旧 Physical 合同；PR CI 使用固定镜像执行认证 smoke，精确正式候选仍须通过自身 CI 和镜像资格验证 |
| 3.2 Physical Client → 3.2 Server | 同版本认证 Device v2 CI 与持久化回归 |
| 3.2 Virtual Client → 3.2 Server | Registry 精确授权、来源上下文、禁止宿主遥测及投影/持久化回归 |
| 多 Collector 混合目标/来源 | 配置/Registry/恢复合同测试；每目标真实认证资格仍待隔离实机 |
| 生产部署 | 本分支不代表候选或现场资格；不得以本地测试替代 GH CI 与人工部署批准 |

Virtual Device ID 必须独立于其他正在上报的 Device ID。正式 Physical-to-Virtual 身份切换需先停止旧 Writer、撤销/轮换旧凭据，再启用 Virtual Writer；同一有效 token 同时运行两个进程仍会形成并发 Writer，token 轮换不是分布式租约。

## Dashboard

设备列表分组呈现 Physical 与 Virtual；全局设备概览对两类使用不同卡片。Virtual 页面提供站点名称、Client 在线/新鲜状态、执行位置、Collector 配置/目标来源及目标采集状态；不渲染载体 CPU、内存、磁盘、RAID 或网络资源。UniFi、端口、RPS 继续复用现有页面投影。Diagnostics 显示各 Collector 配置、来源、错误与 stale 状态；未配置、not observed、unavailable、stale 不互相等同。

Tokens 保持 Global Scope，不依赖所选设备。页面 Hash、设备导航/返回、历史设备选择及 Tokens 页面现有行为有自动化回归；前端静态测试不构成真实浏览器截图或 .68 现场验收。

## 状态、升级及回滚

Virtual Client 使用自己的只读配置、独立 token 文件、单独状态卷及独立 Compose 项目。正常升级采用精确镜像 digest；更新前备份 config、Registry 变更和 state。回滚 Virtual Client 不删除 Server 的 Device v2 状态；若本地 Reporter cache schema 不兼容，应按其独立 Schema/备份策略处理。切换回 Physical 前必须先停止 Virtual writer，确认其 token 失效/轮换后再恢复 Physical；禁止同一 ID 两边同时写入。

初次预览须使用专用测试 Device ID、测试 token、合成凭据和独立 Registry/持久化目录，不连生产 21443 或发送生产身份。撤销预览 token 并停止预览容器后才能清理测试数据。

## .68 站点隔离预览计划

1. 等待精确 PR SHA 的完整 CI 和本地资格任务生成 `3.2-preview-<full-source-sha>` 离线 Server/Client Artifact；此身份仅用于隔离 Preview，不是正式发布或 Publisher 输入。
2. 在 RS820+ 建立单独目录、Compose 项目、bridge、配置、状态卷、测试 Registry 和测试凭据；不更改现有生产项目/Client。
3. 使用三模块合成配置：UniFi Pull 指向已登记网关，Lucky Remote API 指向独立已登记目标，EasyTier Push 仅接受 site/source-scoped TLS Reporter。现场目标地址须由管理员核验，不从历史假设推断。
4. 确认 Client 在线与 UniFi 目标状态分开；TLS pin、SSH Host Key、端口、身份、Catalog SKU、11/20 个端口及 RPS（如确实存在）逐项核验。不接受真实凭据进入 Git、Artifact、日志或报告。
5. 检查 Virtual Overview 无 RS820 硬件统计，设备列表与导航正确，Global Tokens 不因设备选择改变。
6. 每项结果按 **UniFi Pull、EasyTier Push、Lucky Remote API** 分别标记 PASS/FAIL/NOT_TESTED；真实 .68 连通、浏览器视觉验收及现场状态须在目标环境实际完成。未具备路由/凭据时保持 unavailable，不伪造数据。
7. 验收结束后由操作员撤销测试凭据、停止独立预览并保留审计结果；不得触碰 GK50 Physical Client。

## 验证清单

自动化必须覆盖 Physical 默认兼容、Virtual 无宿主读取/上报、缺失字段不变成零、Registry 来源/目标/域授权、每模块独立目标、TLS pin/SSH Host Key、安全凭据隔离、Reporter 限流/体积/时间/replay/last-good/重启、持久化及旧 orphan 保留、Dashboard Physical/Virtual/Global Scope、 Tokens 回归以及 Client 独立重启。Gofmt、Go test/race/vet/build、govulncheck、Python、Schema、前端、Compose、镜像与 security CI 均需在精确 PR HEAD 上运行；本地通过不能替代远端 CI、实际容器或浏览器验收。
