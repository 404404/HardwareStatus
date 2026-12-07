# 安全

HardwareStatus 以只读观测为设计目标。新部署使用 `HARDWARESTATUS_*`；匹配的 `HERMESSTATUS_*` 输入继续兼容，冲突时 fail closed。旧路径和部署产物是兼容输入，不代表可以扩大访问权限。

## 身份、范围与凭据

Device v2 使用 HTTPS/TLS 和逐设备 bearer 凭据；Server 保存凭据 digest，而非原始 token。Registry 管理设备 ID、显示名称、Client 类型、允许 Collector，以及 Virtual 设备的 target/source 范围。报告不能自行将 Physical 升级为 Virtual 或新增采集目标。缺少新类型 context 的旧 Physical 报文仍按原合同兼容。

Device Token、Server admin token、UniFi API key/密码、Lucky token、EasyTier Reporter token、TLS key、CA 私钥及 SSH 凭据必须分别存放于受保护文件或指定 secret manager。不得将 secret 放入源码、命令行、环境诊断、label、报告、日志、fixture、截图或公开 issue；Device token 不得复用于 Reporter 或其他集成凭据。

Tokens.ci 是可选的 Server 公开 Profile 缓存。启用后，现有 Dashboard JSON endpoint 的读取者都能查看所选公开账户统计。模块不读取 Tokens CLI 凭据、OAuth session 或本地 AI 会话。启用应视为有意的数据公开；不得把 Server admin token 传给浏览器。

## 传输及远端目标

- Device v2、Lucky Remote API 和 EasyTier Reporter HTTPS 必须正常验证证书及主机名。按需配置相应 CA；不要使用 `verify_tls: false`、`curl -k` 或忽略证书错误。
- UniFi API 还要校验配置的 TLS certificate pin；UniFi SSH 必须严格检查受管 `known_hosts`。密钥或证书轮换应经审核，不能静默接受。
- 参考 EasyTier Reporter 使用独立 bearer token 和经过验证的服务端 TLS，不发送客户端证书。接收器可选 mTLS 仅适用于明确支持客户端证书的其他 Reporter 实现；不要误将参考 Reporter 配置为支持 mTLS。
- 每个 Virtual Collector 均有独立 target、source、凭据、timeout 和诊断。远端超时/认证失败只影响该模块，不能导致无限重启或伪造数据。

Collector 使用固定 allowlist source 和有界输入。不提供任意命令、路径、target URL、redirect、主机/网络扫描、SSH 隧道、远端配置修改、风扇/PWM 控制或通用 Docker API。HardwareStatus 不会在被观测系统上安装密钥。

## 运行时与文件系统边界

禁止 privileged 容器、`SYS_ADMIN`、完整 `/dev`、宽泛宿主机根目录挂载或不受限 Docker socket。Physical 采集只使用已审核只读挂载和必要的设备/capability。Virtual Client 不得获得 host PID、Docker socket、SMART 设备或宿主机文件系统。EasyTier Receiver 绑定自身容器/网络命名空间中的地址；Compose 宿主机端口映射另行配置并限制来源。

Server 根文件系统保持只读，仅向独立数据目录写入。配置和 secret 文件只读挂载且所有权/权限严格。状态快照只包含数据；Registry、凭据、TLS 材料、Compose 和配置都需单独进行受保护备份。

## 状态及事件处理

在线/离线生命周期、Collector 启用/配置状态、运行/目标状态、采集结果、新鲜度和硬件健康是不同信号。`not_configured`、`not_installed`、`unsupported`、`not_observed`、`unavailable`、`partial` 和 `stale` 不可互换。缺失数值不等于零。采集成功不能证明设备或远端服务健康。

只部署通过源码信任、兼容性、运行时、SBOM、漏洞扫描及所需现场门禁的不可变 Server/Client digest。README、Schema 合法配置、单元测试、合成浏览器截图或 HTTP 200 单独都不是发布资格。生产、Preview 与测试 ID、凭据、Registry 和可写状态必须隔离。

## 漏洞报告

公开 issue 不得包含 secret 或真实基础设施标识。请通过维护者私有安全渠道提交最小化脱敏复现。
