# HardwareStatus 3.2 — Release Notes（草稿）

**状态：未发布候选。** 本文总结相对上一正式发布基线（2.7）的累计变化，并将当前 3.2 范围与早期 3.0、3.0.1、3.1 资格记录区分。本文不是发布公告；此处不填写发布日期、正式 tag、候选 digest 或 Publisher run。最终发布身份只能在受保护 Publisher 完成后补入。

## 重点

- 保留单设备 Physical Client 模型，增加由 Registry 授权的 Virtual Client 模式：每个逻辑站点一个独立 Client 进程和 Device v2 身份。
- 增加可选 Server 后台 Tokens.ci Global 用量观测；它独立于设备选择，不读取本地 AI 会话或 Tokens CLI 凭据。
- 扩展采集诊断，将进程生命周期、组件配置、目标/运行状态、采集结果、新鲜度和硬件健康分别表达。

## UI / UX

- 设备总览按 Physical / Virtual 分区，使用响应式、有界卡片布局，并展示组件运行/采集状态。
- Virtual 站点使用独立详情上下文，不把 Client 执行宿主机 CPU、内存、磁盘、RAID 或 Docker 显示为站点遥测。
- Tokens 保持 Global 页面，进入/离开 Global Scope 时保留设备选择；显示缓存状态、新鲜度和未知值，不将未知补成零。
- 今日/累计 Tokens 使用紧凑单位并可悬停查看精确值；提供 7/30/90 天视图及模型/客户端分布。客户端分布不推测提交设备 ID。
- 增加浏览器导航及响应式布局行为，并由合成 CI 浏览器测试覆盖。本 PR 截图使用合成 fixture，不含生产数据。

## Server

- 根据 Server Registry 校验 Physical/Virtual 类型及 Virtual 采集 context，不信任 Client 自报。
- 每个 Virtual Collector 独立绑定获准 target/source；拒绝 Virtual 报告中的宿主机遥测及未授权采集域。
- 保留 Device v2 身份、逐设备认证、重放保护、JSON 持久化、orphan 历史及旧 Physical payload 兼容。
- Tokens.ci 使用独立可选 Server 配置、后台 Worker、缓存 API 和账户绑定持久化快照；新部署默认禁用。
- 提供有范围和资源限制的 EasyTier Reporter HTTPS 接收端，使用独立凭据、重放/顺序检查及原子 last-good 持久化。

## Physical Client

- 省略 `mode` 时保持 Physical 行为；按显式配置和最小权限挂载保留主机、文件系统、SMART/RAID、Docker、Hermes、Lucky、EasyTier 和 UniFi 采集路径。
- 组件状态必须有自身证据；仅有近期设备报告不能推断每个 Collector 都成功。
- 凭据保持文件化，配置与运行时共同强制 Hardware/Virtual 数据范围。

## Virtual Client

- 增加显式 Virtual 运行模式，不初始化或上报执行容器宿主机指标和主机级 Collector。
- 支持每个 Collector 独立设置 target/source，不隐式共用一个 remote host。
- 当前 Virtual 集成范围为 **UniFi Pull、Lucky Remote API、EasyTier Reporter Push**。这些模式已进入代码/Schema/自动化范围；真实目标资格须按集成单独记录。
- 远端故障只影响对应模块并可重试；站点或目标不可达时，Client 不应退出，也不能用伪造/本地主机数据替代。

## Collectors

- 保持固定只读来源和有界输入；不提供任意命令、路径、目标 URL、网络扫描或远端配置操作。
- 在 Registry 校验、报告 context、持久化、诊断和 Dashboard 投影中区分来源身份、观测目标、执行位置和逻辑站点。

## UniFi

- Virtual 目标复用现有 API/SSH transport、generic gateway 策略、Catalog 身份解析、RPS 和端口归一化。
- 保持 TLS 验证、API 证书 pin、SSH `known_hosts` 及已验证 Catalog 身份要求。未知/歧义身份不能取得型号专属静态能力。

## EasyTier

- 增加单次 Reporter 上报路径，采用固定只读 CLI/RPC 合同及独立 HTTPS 接收凭据；Reporter 不是 Device v2 Client。
- 报告有界并绑定 site/source，拒绝重放/乱序数据，保留 last-good，并将 stale 与 Client offline 区分。
- 参考 Reporter 使用服务端证书验证 HTTPS 和 bearer token，不发送客户端证书。mTLS 不属于参考 Reporter 合同。

## Lucky

- 增加 Virtual 远端 API 采集，使用固定 HTTPS 策略、target 身份、独立凭据和严格 TLS。远端 API 故障仅影响 Lucky。

## Tokens

- 保留可选 Tokens.ci 公开 Profile Collector，固定 HTTPS 来源，并提供有界响应/超时/历史、缓存读取、stale/error/partial/disabled 语义、隐私撤销和原子持久化。
- 保留上游日期及缺失日期语义；费用为估算。启用后，现有 Dashboard JSON 读取者可查看该公开 Profile 数据。

## 安全

- 保留不可变源码和 Server/Client 成对发布资格、精确 OCI revision/digest、SBOM 生成及 HIGH/CRITICAL 漏洞门禁。
- 在 Server 侧强制 Virtual Collector 授权，并隔离 Device、UniFi、Lucky 与 Reporter 凭据。
- 增加按目标状态目录判断 writer 和归档路径/所有权/xattr 校验。`--lifecycle-frozen` 是操作员声明，不是自动锁；metadata inventory 不具备一致性。
- 本次文档工作没有资格验证 DSM ACL 语义。生产恢复资格仍要求实际隔离 DSM ACL 测试。

## 部署 / 恢复

- 要求使用已批准的不可变 Server/Client digest、匹配的源码 revision 和 Catalog 身份；先升级 Server，再逐台切换 Client writer。
- 增加 schema-v2 JSON 状态快照/校验/恢复工具，包含 fail-closed 路径重叠/writer 检查、metadata inventory 与一致快照区分、校验值、UID/GID、mode 和可读取 xattr。
- 配置、Registry、凭据、TLS 材料和 Compose 与数据归档分开。回滚到旧快照可能丢失冻结点之后已接收的报告；需另存更新后的状态。
- Preview、生产和合成身份/状态必须隔离。Virtual 生产启用属于独立资格及授权步骤。

## 兼容性

- `client_type`/Virtual context 缺失的旧 Device v2 Physical 输入继续兼容；Virtual 必须显式设置模式并获得 Registry 授权。
- PR CI 合同包含使用固定 3.0.1 Physical Client 的认证兼容 smoke；这不代表任意生产数据集或 DSM 主机均已兼容。最终精确候选 CI 才是该候选测试结果的权威证据。
- 已有 3.0.1 和 3.1 生产资格记录与 3.2 候选源码身份分开。不能从旧发布线的 Server-only 迁移说明推断新的 Client 已发布。

## 修复

- 修正组件状态推断：单一设备接收时间或一条成功诊断不能遮蔽同组件其他缺失/失败证据。
- 修正响应式总览和详情页宽度，并在窄屏与超宽屏保持组件状态文本可读。
- 将 Tokens 模块发现不确定性与明确禁用分开，避免把 stale/未知指标显示成当前零值。

## 已知限制与资格状态

- 本次文档冻结起点记录的资格证据：源码 `6fc610935853db5236a3367dafd2605bf8339e21`、完整 CI [47855396777](https://github.com/404404/HardwareStatus/actions/runs/47855396777)（9/9）及脚本测试 335/335。用户报告的人工 UI 资格为 8/8。另行记录的 Physical Preview revision 为 `63744f996a4220a9e6bddb6443639a612093d442`，它是 Preview 来源身份，不是 PR 源码 SHA。上述基线结果不代表后续文档提交或已发布镜像通过资格；仍须取得精确最终 HEAD CI 及受保护镜像资格。
- 3.2 尚未正式发布；受保护发布及最终发布身份仍待完成。
- PR 自动 CI 和合成浏览器证据不等于生产部署或现场验收。
- Virtual 真实目标资格（UniFi Pull、Lucky Remote API、EasyTier Push）必须分别记录。Physical 上线不能证明 Virtual 采集通过。
- Schema 接受 macOS/Windows 配置枚举不代表 Collector 已完整支持；除非某一候选另有证明，镜像资格目标为 `linux/amd64`。
- DSM ACL 继承/恢复仍是现场资格未完成项。仅有 UID/GID、mode 或 xattr 测试不能声称 ACL 通过。
- Tokens.ci 属公开 Profile 数据：启用后所选统计会暴露给既有 Dashboard JSON 读取者。文档示例和截图中的数值均为合成数据。
