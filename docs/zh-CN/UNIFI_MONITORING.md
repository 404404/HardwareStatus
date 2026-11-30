# UniFi 监控设计

UniFi 是通用只读远端观测域，并可按 runtime identity 选择可选 adapter；不是 controller manager、设备发现服务、资产数据库、
remote shell 或配置通道。

```text
固定 symbolic source → 有界 SSH/API 观测 → 运行时 identity
       → verified frozen Catalog alias → 静态能力 + 运行时 telemetry
       → Device v2 → Server → /json/stats.json → UniFi 与组件诊断页
```

## 权威性与归属

`clients/unifi_catalog/` 中随镜像固定的 deterministic bundle 是已维护静态硬件事实的唯一权威。
配置提示不选择 source，也不是硬件 identity。API runtime identity 必须通过 verified Catalog
alias resolve，才可投影静态 port、connector、PoE、storage、power 或 processor 数据。未知/候选
identity 仍可保留运行时观测，但不会获得推测静态事实。

配置字段 `profile` 只是受限提示：省略等价于 `auto`；旧值 `udw`、`ucg-max` 与安全格式的
未来机型 slug（如 `udm-se`）均加载同一固定通用策略。提示不会被拼成文件路径、模块、命令或
目标评分。API Gateway 目标仅由明确 Gateway 角色或 verified Catalog gateway alias 识别，并排除明确
离线项。绑定必须有跨来源正向证据：配置/API IP 精确匹配、API 管理地址出现在已通过 SSH 主机密钥
验证的主机本地地址中，或 API inventory MAC 出现在该主机本地接口 MAC 中；且证据必须唯一指向一个
Gateway。证据冲突为 `api_target_identity_mismatch`，多个候选为 `api_target_ambiguity`，证据不足为
`api_target_identity_unresolved`。单一 Gateway、profile、名称或共享平台字符串都不是身份证据。身份
未解析时仍保留站点级 API 观测，但不请求 Gateway 专属 detail/statistics，也不投影其静态能力。设备名称
不参与匹配，也不对 DNS 名称做模糊解析。API 不可用时，通用 SSH 采集仍继续，但不选择专属
adapter，也不投影静态能力。UDW 与 UCG Max 保留已验证 adapter；UDM SE 的脱敏现场证据没有
证明需要额外机型专属 source，因此使用固定通用策略。升级顺序必须先 Server 后 Client。

身份无法绑定时会记录必需的逻辑 `target_identity` endpoint（不是 HTTP 请求）。该 endpoint 属于
3.0 扩展合同，严格的 RC3 Server 不接受它。RC3 Client → 3.0 Server 受支持，但 3.0 Client → RC3
Server 不受支持。回滚必须先停止 3.0 Client，再一起恢复匹配的 RC3 Server/Client、兼容配置和升级前
状态快照。

物理端口归属键为 `(device_id, port_idx)`。运行时 port record、static row、WAN、uplink、fan、
storage 和 power 都必须附着于它们所属的 verified device/interface。numeric management-IP 排序独立
于 physical port 排序。latest speed-test 只能附着于显式合格的 WAN identity，不能成为 link speed。

## 能力与观测语义

`supported`、`present` 和 `observed` 相互独立。unsupported storage 或 power telemetry 应隐藏，
而非渲染为空 failure；supported 但未安装的介质仍显示为未安装。静态 hardware capacity 不能被
mounted filesystem usable capacity 覆盖。

运行时 fan RPM 是观测，不是 physical-fan fault 证明。零 RPM 可为 `observed_zero_rpm`；缺失输入
为 `not_observed`。物理能力以 verified Catalog 或已资格验证的 evidence 为准；不读取 fan/PWM
或 storage control path 用于控制，更不会写入。

PoE column visibility 和 maximum port speed 都是静态能力决策。运行时缺失不是非 PoE 证明，协商
速度也不是硬件 maximum。

## 可选 USP-RPS 组件

RPS 遥测是独立、可选的 `unifi.rps` 组件，复用现有有界只读
`legacy_stat_device` API 观测；不增加任意 endpoint 或远程命令。先用固定 Catalog 中精确且
verified 的 `USP RPS` API identity 识别 controller device，再仅通过精确内部 device identity
关联 Legacy 观测。名称、IP、列表顺序或型号能力本身都不能建立受保护设备关系。

Catalog model schema v2 将六个编号 DC 输出与 RJ45 管理接口分开。11.5 V / 350 W 和
52 V / 600 W 是两项独立静态电源轨额定能力，不相加成单一可用容量、不复制为运行时读数，也不在
证据不足时分配到每个输出。运行时遥测仅保留为每口观察到的 12 V / 54 V 输出总线读数，
不映射到 Catalog 中名称不同的静态额定轨。

`connected_standby` 与 `delivering_power` 是不同状态；`power_active` 和
`power_delivering` 是分别采集、可为空的观测。只有同一端口的 12 V 和 54 V 输出总线功率读数
都存在时才显示该口实测功率；总功率仅在同次采样六路完整时求和，并标为
`same_sample_port_sum`，否则功率保持 null。
不解释未经验证的 `power_source` 数值映射，也不把 RPS 正在供电视为 AC 故障——受保护设备的
AC 输入可能是有意断开。

RPS 使用独立有界 schema version 和 `unifi/rps` 组件诊断。`not_observed`、`partial`、
`unavailable` 和 `stale` 仅作用于 RPS，不降低普通 UniFi 设备监控状态。不会通过触发故障切换或
电源切换来获取遥测。

## 失败与安全边界

host-key、authentication、timeout、TLS、transport 和 parsing failure 会在有旧快照时保留它、标记
该 UniFi domain stale，并展示有界安全 error；不会改变 collector host 的 Device v2 identity 或
无关 domain health。有效观测恢复后，当前 UniFi error/stale 会清除。

source 是代码侧 symbolic ID。transport 使用固定 argv、有界 output、timeout、严格 known-host
verification、受保护 file-backed credential 和 API TLS pinning。remote command、任意 path、原始
response、私有配置和 credential 都不会进入 persistence 或 UI。

兼容性：Device v2 中的 `profile` 字段仍保留，但表示配置提示。新 Client 省略时发出 `auto`，
不支持 CPU 温度的设备将其作为不可用观测。候选镜像 CI 必须使用 digest 固定的 RC3 Client
真实镜像向新 Server 发送报告；仅检查源码合同不算二进制兼容验证。严格 RC3 Server 不支持
新提示值或新增 storage 成员，因此 3.0 Client → RC3 Server 不属于受支持回滚路径。回滚须恢复
匹配的旧 Server/Client、对应配置和升级前状态，停止 Client 本身不会降级 Server 持久化格式。

UDM SE 脱敏现场证据支持通用 `/proc`、温度、风扇遥测通道、存储和 API 观测，但不能证明
物理风扇数量、HDD bay 已装盘、eMMC block device 存在、PSU 存在、AC fault 或 power-source
映射。无法观察的能力保持 unknown/not_observed，不从 profile 或相邻能力推断。
