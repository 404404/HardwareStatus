# 架构

HardwareStatus 是只读观测系统，浏览器只消费 Server 生成的权威投影。公开项目及规范镜像/配置名称为 HardwareStatus；保留的 `hermesstatus` 路径和协议输入属于兼容接口。

```text
Physical 主机输入 ───────────────→ Physical Python Client ─┐
UniFi API/SSH / Lucky 远端 API ───→ 站点 Client ────────────┼─→ Go Server
EasyTier 节点 ─→ HTTPS Reporter Push ─────────────────────┘    │
Tokens.ci 公开 Profile ─→ 可选后台缓存 Collector ──────────────┤
                                                               ├─ Registry + 认证/重放检查
                                                               ↓
                                                JSON 持久化 → Web UI/API
```

Device v2 与 EasyTier Reporter 是不同的合同和身份。浏览器读取 Server 投影/缓存，不直接轮询 Collector 或 Tokens.ci。

## Physical 与 Virtual Client

Client 未设置 `mode` 时保持 Physical 默认行为。Physical 只读取明确配置的来源和已批准的挂载/设备。可选集成相互隔离：单个组件故障不会改变 Client 生命周期，也不会压制其他组件的观测。

Virtual 是每个逻辑站点一个独立 Client 进程/容器和 Device v2 ID。其运行时不会初始化或上报执行容器宿主机的 hostname、CPU、内存、负载、uptime、文件系统、SMART/RAID、网络/I/O、进程/线程、Docker 或 Hermes 数据。设备类型和允许的采集范围由 Registry 决定，不能由 Client 自报覆盖。

Virtual 不意味着所有 Collector 共用一个远端主机。每个启用 Collector 都单独绑定 Registry 授权的目标和来源：

| Collector | 当前 source 模式 | 典型边界 |
| --- | --- | --- |
| UniFi | `remote_api`、`remote_ssh` | 固定只读 Controller/设备传输；运行时身份和 Catalog 决定静态能力。 |
| Lucky | Virtual 为 `remote_api`；Physical 可本地 API | 固定 HTTPS 目标、严格 TLS、独立凭据。 |
| EasyTier | Virtual 为 `push`；Physical 使用固定本地 CLI | 独立站点/source 范围的 HTTPS Reporter 和 bearer 凭据。 |
| 主机 / 文件系统 / SMART / Docker / Hermes | 仅 Physical | 不属于有效 Virtual 遥测域。 |

远端超时、TLS/SSH 身份失败和认证失败只影响对应目标与 Collector，不会终止 Client 主循环；恢复重试遵循该 Collector 的周期。路由不可达时不能伪造遥测。

## 身份、目标与数据归属

| 概念 | 权威来源 | 含义 |
| --- | --- | --- |
| 逻辑设备/站点 | Registry `id`、`display_name` | Dashboard 身份及 Device v2 凭据主体。 |
| Client 类型 | Registry `client_type` | Physical/Virtual 分类，Client 上报不能更改；旧 Physical 记录缺少此字段时保持兼容。 |
| 执行位置 | Registry/上报 context | Virtual Client 运行的位置，不是被观测站点的硬件身份。 |
| 被观测对象 | 每个 Collector 的 `target_id` | 精确预登记网关/服务/节点；不按名称、IP 或在线状态推测。 |
| 来源 | 每个 Collector 的 `sources` | 例如 UniFi `remote_api`、Lucky `remote_api`、EasyTier `push`。 |
| 凭据 | 独立的设备、API、SSH 或 Reporter secret | 不同通道的凭据不可互换。 |

Server 按 Registry 校验上报模式、目标/来源 context、允许的 Collector、身份和字段。Virtual 报文不能包含宿主机身份或 Physical 主机指标。缺失数值保持缺失/null，不能伪装为观测到的零。

Device v2 使用 TLS、逐设备凭据、generation/replay 检查和 Server 生命周期时钟。已接受状态原子写入。非法、过期、冲突或未授权的上报不会覆盖最近一次已接受状态。恢复的数据只作为历史诊断，必须等新的自然上报被接受后才能恢复 fresh/online。

## 采集与状态语义

以下信号不可混为一谈：

| 信号 | 含义 |
| --- | --- |
| 设备生命周期 | Server 生命周期规则所见的已认证 Client。 |
| Collector 配置 | 权威模式下已启用/已配置、关闭/未配置、未安装或不适用。 |
| 运行/目标状态 | Client 进程或被观测远端目标是否有明确运行状态。 |
| 采集结果 | 域级成功、部分结果、失败/不可用、不支持、未观测或 stale。 |
| 新鲜度 | 观测是否仍处于其自身采集策略的有效时间。 |
| 健康状态 | 硬件/服务/网络解释；采集成功不等于设备健康。 |
| 诊断 | 附着于当前投影的、有界资源/来源证据。 |

诊断状态值由当前 Schema 定义，包括 `available`、`degraded`、`unavailable`、`stale`、`not_reported`、`not_configured`、`not_installed`、`unsupported`、`partial` 和 `not_observed`。它们不能替代设备生命周期。合法空集合、未配置的可选组件或有效的部分读数不会自动被认定为 Client 故障。

## Server 投影与 API

Server 校验 Device v2 扩展、持久化已接受设备状态，并生成所有设备页和组件诊断共享的 `/json/stats.json`。Global Tokens.ci 使用独立的可选后台 Collector、持久化封装、模块发现及缓存 API。浏览器刷新只读取 Server 缓存，不触发 Tokens.ci 上游请求。

| Endpoint | 用途/边界 |
| --- | --- |
| `GET /api/health` | 进程及独立持久化健康；单独 HTTP 200 不能证明状态文件可写。 |
| `GET /api/schema`、`GET /api/openapi.json` | 运行时 API 合同说明。 |
| `GET /json/stats.json` | 归一化设备/Dashboard 投影。 |
| `POST /api/v2/device-updates` | 认证的 Device v2 上报，经配置的 TLS/可信代理边界。 |
| `GET /json/global/modules.json`、`GET /json/global/tokens.json` | 已启用的 Global 模块和 Tokens 缓存；Tokens 明确关闭时返回 404。 |
| `POST /api/v1/reports/easytier` | Client 接收器的可选 EasyTier Reporter endpoint，使用独立 Token 和 TLS 合同。 |

Server 管理 endpoint 使用管理员凭据，不能把该凭据传给浏览器。Server 不读取 Client Docker socket、原始 Client 配置、采集器凭据、EasyTier 原始输出或 UniFi 原始响应。

## UniFi 权威边界

Client 使用固定只读传输和通用归一化。配置 `profile` 只是提示，不是硬件身份。只有运行时身份解析后才能从固定 Catalog 选择型号专属 adapter/静态能力。未知或有歧义的身份不会获得猜测的静态能力。端口、WAN/uplink、RPS peer、存储、电源和型号观测都必须关联到已验证设备/资源身份。

## 明确排除

HardwareStatus 不是远程 shell、网络扫描器、自动注册服务、配置管理器、风扇/PWM 控制器、告警系统、时序数据库或任意命令/路径执行器。Virtual 模式不实现远程主机、SMART、Docker、SSH 隧道或集中式多站点调度。
