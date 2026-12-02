# 配置

HardwareStatus 配置显式且 fail-closed。新部署使用 `HARDWARESTATUS_*`；对应的
`HERMESSTATUS_*` 变量仍为受支持 alias。若新旧 alias 同时设置且值不同，启动将拒绝继续。
已有数据目录与秘密路径不会自动改名。

## Server 与 Device Registry

Server 需要 Device Registry、只保存凭据 digest 的目录和持久化状态路径。Registry/配置文件
应在容器中只读，状态只能写入专用数据路径。启动前执行：

```sh
hardwarestatus-server --validate-device-config \
  --device-registry /absolute/path/devices.json \
  --device-credentials /absolute/path/credentials.d \
  --legacy-device-mapping /absolute/path/legacy-device-mapping.json
```

容器仍保留 `serverstatus` 可执行文件兼容路径，供既有脚本调用。

每个 Client 必须使用独立 Device v2 identity/token，Registry display name 是权威名称。不得把
Device token、Server admin token 或 CA 私钥写入仓库、环境变量、命令行或状态文档。

## 统一 Client 配置

新部署使用由 `HARDWARESTATUS_CONFIG_FILE`（旧 alias `HERMESSTATUS_CONFIG_FILE`）选择的严格 JSON，
惯例只读挂载到 `/run/secrets/hardwarestatus/client-config.json`。Device v2 token 单独只读挂载到
`/run/secrets/hardwarestatus-device-token`。部署示例保留旧容器内凭据目标，供既有配置使用；
宿主机凭据源路径保持不变。

文档使用 `schema_version: 1`，并显式声明 `server`、`device`、`collection` 与
`collectors`。未知字段、未知采集 source、任意命令字段和任意 probe path 都会被拒绝。Legacy
`client-v2.json` 仅用于有计划的回滚，不应与 unified 配置混用。

使用 root-owned、`0600`（或更严格）常规文件和只读挂载。采集器秘密只在 Client 私有
`/run/hardwarestatus` tmpfs 中短暂 materialize，不得出现在环境变量、参数、遥测、日志、fixture
或 UI。

## 硬件与 Docker

硬件采集需要显式设备和文件系统 allowlist。仅只读映射已批准磁盘，并且只在 SMART 必需时
授予 `SYS_RAWIO`。禁止 `privileged`、`SYS_ADMIN`、完整 `/dev`、`/dev/sg*` 或宿主机根目录
挂载。文件系统 probe 只能使用经过审核的只读 bind mount 下固定路径。

Docker socket 只读挂载本身并不够；Client 的实现限制为固定只读 Docker 查询，不得暴露通用
Docker API 或 Docker CLI 配置字段。

## 可选采集器

- **Hermes**：可选 profile 观测；`not_installed` 不是设备故障。
- **Lucky**：固定 loopback HTTP(S) target 与文件 token；不支持任意 URL、redirect 或环境变量 token。
- **EasyTier**：固定只读 CLI 与 loopback RPC 策略；管理预期只诊断观测结果，不认证或注册设备。
- **UniFi**：显式启用状态、可选 profile 提示（省略为 `auto`）、固定 target/SSH/API 策略、受保护的
  password/API-key/known_hosts 文件及 API TLS pin。提示不代表硬件身份，不授予任意命令、host、path
  或静态能力；必须先升级兼容 Server，因为旧 Server 可能拒绝新提示或不可用的 null CPU 温度。

示例和挂载规则见[统一 Client 配置](../UNIFIED_CLIENT_CONFIG.md)与[设备配置](DEVICE_CONFIGURATION.md)。

可选的 Server 全局 Tokens.ci 模块使用独立的 `tokens-config.json`，默认禁用，
仅在现有 Server 数据挂载中持久化归一化状态。启用会向 Dashboard 访问者公开所选
公开账户的用量；启用前请阅读[Tokens.ci 全局模块](TOKENSCI_GLOBAL_MODULE.md)。
