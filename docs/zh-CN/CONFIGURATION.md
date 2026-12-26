# 配置

## Physical 组件状态

可选的 `configured_collectors` 应与 Client 实际启用的组件一致。缺少声明不能证明客户端版本落后。版本和 Revision 以 `client_build` 为准。没有声明时，总览仅显示有独立证据的组件。Docker 只有在 daemon API 成功返回有效且未过期的计数时才显示运行中。明确禁用的 Hermes 显示未开启，旧版未报告值保留为未观测。

配置显式且 fail-closed。新部署使用 `HARDWARESTATUS_*`；匹配的 `HERMESSTATUS_*` alias 仍受支持。新旧 alias 冲突时会拒绝启动。旧状态路径和 secret 路径不会自动迁移。

## Server 与 Registry

Go Server 在启动时读取配置与 Device Registry，校验只保存 digest 的 Device 凭据目录，并把 JSON 持久化数据写入专用可写挂载。容器中的配置、Registry、凭据材料及 Tokens 配置保持只读；Preview 不得与生产共享可写状态目录。启动前按当前 CLI 和 API schema 校验配置。

Registry 是设备 ID、显示名称、启用状态、Physical/Virtual 类型、执行位置、允许/配置的 Collector、target 和 source 的权威来源。Client 不能自我授权 Virtual 模式或更改身份名称。Virtual Registry 记录必须提供相应策略字段；不要将这些字段复制到 Physical 记录。

## 统一 Client JSON

使用由 [`schemas/client-config.schema.json`](../../schemas/client-config.schema.json) 校验的严格配置，并通过 `HARDWARESTATUS_CONFIG_FILE`（旧 alias `HERMESSTATUS_CONFIG_FILE`）指定。Schema 版本为 `1`，文档包含 `server`、`device`、`collection` 和全部八个 `collectors` 项（`hardware`、`filesystem`、`smart`、`docker`、`hermes`、`lucky`、`easytier`、`unifi`）。禁用组件需显式写成 `{"enabled": false}`。未知字段、source、命令及任意路径都会被拒绝。

省略 `mode` 时保持 Physical 行为。Physical 配置使用获准的本地 allowlist/挂载，并可启用已支持的本地集成。Virtual 必须设置 `execution_location`；面向宿主机的 `hardware`、`filesystem`、`smart`、`docker`、`hermes` 必须禁用，且不能配置文件系统 probe。Virtual 中启用 UniFi、Lucky 或 EasyTier 均需各自的 `target_id`；source/target 还必须获得对应 Registry 记录授权。

| Virtual Collector | Client 配置支持的 source | target/source 归属 |
| --- | --- | --- |
| UniFi | `remote_api`、`remote_ssh` | 独立目标主机及 API TLS pin 和/或 SSH `known_hosts`/凭据。 |
| Lucky | `remote_api` | 独立 HTTPS base URL、严格 TLS、可选 CA 和专属 API token。 |
| EasyTier | `push` | 独立 target/站点范围的 HTTPS Reporter receiver 及 Reporter token。 |

Source 是固定 allowlist，不是任意插件 URL。Physical 默认不会静默启用可选 Collector；每个组件的 `enabled` 状态都应明确配置。Schema 接受 `macos`、`windows` 标识不等于 Collector 已实现完整平台兼容。

## 身份与凭据文件

Client 配置只读挂载到 `/run/secrets/hardwarestatus/client-config.json`，Device v2 token 单独只读挂载到 `/run/secrets/hardwarestatus-device-token`。源文件应由 root 所有且权限为 `0600`（或更严格）。启动时，受支持的采集器凭据只临时物化到 Client 私有 `/run/hardwarestatus` tmpfs；不得进入环境变量、命令行、遥测、日志、fixture、label 或 UI。既有 `/run/secrets/hermesstatus` alias 继续兼容。

UniFi 使用既有严格 API/SSH transport 配置；profile 只作提示，不能用作身份、目标、命令或静态能力选择器。Lucky Remote API 要求 HTTPS 严格验证。EasyTier Reporter 使用独立凭据和 TLS 身份；仓库中的 Reporter 配置均为合成示例。Device token 不得复用于 UniFi、Lucky 或 Reporter 认证。

## 硬件与本地 Docker 访问

Physical 硬件采集必须显式 allowlist SMART 设备和文件系统 probe。每个获准块设备只读映射。仅在已资格验证的 SMART 操作必需时授予 `SYS_RAWIO`。禁止 `privileged`、`SYS_ADMIN`、完整 `/dev`、`/dev/sg*` 或宿主机根目录挂载。只读 Docker socket 仍是敏感控制 API；Client 仅使用受限固定查询合同，Virtual Client 不得挂载 socket。

## Server 全局 Tokens.ci

Tokens 配置是独立的 Server-only `tokens-config.json`，不属于 Client 配置或 Device v2。文件缺失或 `enabled: false` 时禁用。它只读取固定 Tokens.ci 公开 Profile，不读取任意上游 URL、OAuth/session、Tokens CLI 凭据或本地 AI 会话。启用后，Dashboard JSON 读取者都可以看到所选公开账户的归一化用量；应有意确认数据暴露范围。浏览器只读取 Server 缓存，不直接调用上游 API。

见 [`deploy/config/tokens-config.example.json`](../../deploy/config/tokens-config.example.json) 和 [Tokens.ci Global](../TOKENSCI_GLOBAL_MODULE.md)。缺失指标保持 unknown/null；实际观测到的零仍是数值零。采集失败或缓存过期不能伪装成实时零值。

## Schema 与示例

- Physical Client：[`client-config.example.json`](../../config/examples/client-config.example.json)、[`device-registry.example.json`](../../config/examples/device-registry.example.json)。
- Virtual 仅 UniFi：[`client-virtual-unifi.example.json`](../../config/examples/client-virtual-unifi.example.json)、[`device-registry-virtual.example.json`](../../config/examples/device-registry-virtual.example.json)。
- Virtual UniFi + Lucky + EasyTier：[`client-virtual-mixed.example.json`](../../config/examples/client-virtual-mixed.example.json)、[`device-registry-virtual-mixed.example.json`](../../config/examples/device-registry-virtual-mixed.example.json)、[`client-virtual.example.yml`](../../deploy/compose/client-virtual.example.yml)。
- EasyTier Reporter：[`easytier-reporter.example.json`](../../config/examples/easytier-reporter.example.json)、[`easytier-reporter.schema.json`](../../schemas/easytier-reporter.schema.json)。
- Device v2 envelope：[`device-update-v2.schema.json`](../../schemas/device-update-v2.schema.json)；Registry：[`device-registry.schema.json`](../../schemas/device-registry.schema.json)。

所有预览示例中的地址、凭据、key、Device ID 和 target 均为合成值。Schema 合法不代表网络可达、认证成功或现场资格通过。
