# 设备配置

设备配置定义身份和最小权限观测，不提供远程控制。严格 Client Schema 为 [`schemas/client-config.schema.json`](../../schemas/client-config.schema.json)；Server 管理的 Registry 为 [`schemas/device-registry.schema.json`](../../schemas/device-registry.schema.json)。仓库示例中的 ID 和凭据均为合成值。

## 身份与兼容性

Registry 管理 Device ID、显示名称、启用状态、Physical/Virtual 模式、采集器范围及（Virtual）target/source 授权。每个 ID 只能有一个活动 Device v2 writer。上报 hostname 只是观测，不能重命名 Registry 记录。缺少显式 `client_type` 的旧 Physical 报文仍按 Physical 兼容处理。

新 Client 配置使用 `HARDWARESTATUS_CONFIG_FILE`（旧 alias `HERMESSTATUS_CONFIG_FILE`），Schema 版本为 1。省略 `mode` 保持 Physical 行为。Virtual Registry 记录必须明确声明允许/已配置 Collector、执行位置、允许来源和 target；Client 配置中每个启用的 Virtual Collector 都要使用自己的 `target_id` 并与 Registry 匹配。Server 会拒绝范围不符和本地主机字段，不信任 Client 自报授权。

示例：

- [Physical Client](../../config/examples/client-config.example.json) 与 [Physical Registry](../../config/examples/device-registry.example.json)
- [Virtual UniFi Client](../../config/examples/client-virtual-unifi.example.json) 与 [Registry](../../config/examples/device-registry-virtual.example.json)
- [三模块 Virtual Client](../../config/examples/client-virtual-mixed.example.json)、[Registry](../../config/examples/device-registry-virtual-mixed.example.json) 和 [Compose](../../deploy/compose/client-virtual.example.yml)

三模块示例使用相互独立的目标/来源：UniFi Pull（`remote_api`/`remote_ssh`）、Lucky Remote API（`remote_api`）和 EasyTier Reporter Push（`push`）。它只证明配置合同示例存在，不证明真实站点的网络或凭据可用。

## 受保护文件与传输

Client JSON 只读挂载至 `/run/secrets/hardwarestatus/client-config.json`，Device Token 挂载至 `/run/secrets/hardwarestatus-device-token`；CA/SSH/API/Reporter trust material 使用审核过的固定路径。文件应为 root 所有的普通文件，权限 `0600`（或更严格）。排障时不要打印 secret 内容。既有 `/run/secrets/hermesstatus` 输入路径仍兼容。

使用 `verify_tls: true` 的 HTTPS，并按需配置获准 CA。UniFi API 还使用固定 TLS pin；UniFi SSH 必须严格校验 `known_hosts`。Lucky Remote API 使用独立 TLS/CA 和 token。参考 EasyTier Reporter 使用服务端证书验证的 HTTPS 与独立 bearer token，不发送客户端证书。不能通过关闭验证来解决连通性，也不能在集成之间复用 Device Token。

## Physical 主机访问

Physical 主机指标来自 Client 执行主机，仅 Physical 模式允许。SMART 和文件系统来源均为显式 allowlist。只读映射单个获准磁盘；仅在审核后的 SMART 路径需要时授予 `SYS_RAWIO`。禁止 privileged、完整 `/dev`、宽泛宿主机根目录挂载；host PID 只可由单独审核过的 Physical 部署合同要求。

Virtual 模式不得挂载 host PID、Docker socket、SMART 设备或宿主机文件系统，也不得把 Client 容器/宿主机 hostname、CPU、内存、磁盘、Docker 等执行端遥测归属到远端站点。

## 部署前检查

1. 按当前 Schema 和跨记录校验规则验证 Client 与 Registry JSON。
2. 审查每个启用 Collector 的模式、目标、source、凭据、信任根、timeout 和采集周期。
3. 在不打印 secret 的前提下确认文件类型、所有者、权限和只读挂载。
4. 渲染 Compose，并在启动前检查网络/子网/端口冲突。
5. 固定已批准 Server/Client digest 并核对 OCI revision。
6. 身份切换前先停止旧 writer 并确认进程退出；严禁旧、新 Client 使用同一 ID/token 并行运行。
