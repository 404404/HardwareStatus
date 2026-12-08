# 运维与故障排查

## 解读当前投影

Server 生命周期时钟决定已认证 Client 的 online/offline 及最近接受报告是否 stale。恢复出的状态仍是历史/stale，直到新的自然上报被接受。采集成功、数据新鲜度和硬件/服务健康是不同信号。

对每个组件，应同时查看配置/启用状态、运行状态、采集结果、时间戳/新鲜度和诊断。近期的 `device.received_at` 只证明 Server 收到一份报告，不能证明该报告中的每个 Collector 都采集成功。

诊断状态包括 `available`、`degraded`、`unavailable`、`stale`、`not_reported`、`not_configured`、`not_installed`、`unsupported`、`partial` 和 `not_observed`。枚举以当前 API Schema 为准。缺失数值不等于零。合法空集合或未配置的可选组件不会自动成为错误。SMART 故障、非法观测、TLS/SSH 身份失败、认证拒绝或必需传输失败则是故障证据。

## Physical 与 Virtual 范围

Physical 设备应对照已接受采集时间、Server 接收时间、精确镜像 digest/revision 和相关域诊断。只有显式配置且挂载正确的本地 SMART/文件系统/Docker 观测才有效。

Virtual 设备应检查三个独立层面：Client online/freshness、网络/目标可达性，以及每个 Collector 的配置、采集和 stale 状态。UniFi、Lucky 和 EasyTier 使用独立身份与凭据。远端目标故障应限制在对应模块，不能让 Client 退出或用宿主机指标替代。执行容器资源不代表远端站点。

## 排障清单

1. 核实 Device ID 与 Registry 的显示名/类型；不要用上报 hostname 修复身份。
2. 确认每个 Device ID 只有一个活动 Client writer，且 digest/revision 匹配。旧、新实例不能共用同一身份/token 并行运行。
3. 验证 TLS CA/名称；UniFi 还需检查证书 pin 和 SSH `known_hosts`。不要关闭验证。
4. 检查具体 Collector 的最近尝试/成功及诊断 source/target；不能依据其他 Collector 或整体接收时间推断成功。
5. `not_configured` 时检查配置及 Registry 策略；`unsupported` 时检查平台/模式；`not_observed` 时确认目标/字段是否提供证据；`stale` 时核对该组件周期和最近成功时间。
6. 对 Tokens Global，区分明确禁用（模块缺失/endpoint 404）、模块发现/API 短暂失败和 stale last-good 数据。Dashboard 刷新仅读缓存，不会强制上游请求。

仅使用固定只读诊断。不要为了说明页面数值而扫描任意网络、执行临时远端命令、修改路由器/磁盘设置或触发硬件自检。

## 快照与恢复

遵循[状态快照及回滚流程](DEPLOYMENT.md#状态快照与候选资格预检)。元数据 inventory 不一致且不是备份。一致性 snapshot/restore 要求目标 Server 已停止、自动重启及计划部署已暂停、不存在冲突 writer，并在操作全程保持人工生命周期控制。`--lifecycle-frozen` 是操作人员声明，不是锁或进程管理器。工具会将目标路径与其他 Server 状态根比较；路径未知或重叠则 fail closed。

归档会保存并校验 UID/GID、mode 和可读取 xattr，但这不足以证明 DSM ACL 继承/权限语义。生产恢复资格前必须先在隔离 DSM 上完成实际 ACL 往返验证。配置、Registry、凭据、TLS 与 Compose 属于单独备份输入。回滚恢复旧状态可能丢失快照时点之后接受的报告；应将更新后的状态另行保留。
