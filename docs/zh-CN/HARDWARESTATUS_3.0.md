# 历史记录：HardwareStatus 3.0 集成候选

> **历史快照：** 以下候选状态及未完成门禁记录于 3.0 正式发布前，不代表当前
> 3.2 PR 状态。3.0/3.0.1/3.1 后续生产资格已另行完成；当前候选和发布门禁见
> [部署文档](DEPLOYMENT.md)与 [3.2 Release Notes 草稿](../RELEASE_NOTES_3.2.md)。

以下段落保留 PR #40 发布前阶段的原始表述及证据。当时 PR #40 仍需代码审查、完整 CI、
受保护候选发布和现场资格验证。这些状态均属历史记录，不代表当前 3.2 候选状态。2.8
RC1–RC3 记录及镜像保持历史状态，不作修改。

## 运行时现代化状态

拟议的 3.0 构建将两个镜像固定到 Alpine 3.24.4，Client 使用 Alpine 稳定仓库中的
Python 3.14，Server 使用 Go 1.27.4 编译（修复版 x/net 要求最低 `go 1.26.0`）。
Server 继续以 CGO 关闭、linux/amd64、GOAMD64=v1 构建。CI 核验实际镜像运行时版本，
生成软件包清单及 SPDX SBOM，并在镜像存在已知 HIGH/CRITICAL 漏洞时失败。这些是候选
构建证据，不代表 RS820+/DSM 设备兼容性已经通过。宣布生产资格前仍需完成 DSM 只读测试；
详见[Client 运行时兼容性](design/CLIENT_RUNTIME_COMPATIBILITY.md)。

## 候选身份与资格验证

3.0 候选标签必须精确为 `3.0-<完整40位小写源码 SHA>`。OCI revision、Client
runtime revision 和 Server binary revision 必须全部等于该完整源码 SHA。PR merge-tree CI
仍测试合并后的树；本地镜像资格步骤则 checkout 并构建精确 PR head，不把合成 merge commit
当作可发布源码。PR 镜像 job 和受保护 Publisher 的发布后验证使用同一个镜像资格入口：前者使用
本地 `push:false` 镜像，后者要求精确 Registry digest 引用。部署记录必须固定已验证的 OCI index
digest，不能只记录候选 tag。

历史 2.x provenance 继续兼容原有 12 位候选标签，也兼容后续 2.x 候选使用的完整 SHA 标签；这不
代表允许 3.x 使用短 SHA。源码为
`4a62c50f0bcdabaff7c81b58dc953373a01b98f8` 的第五组 3.0 候选仍保留为
`PUBLISHED_BUT_NOT_QUALIFIED`；不得改写其 Registry 镜像或失败验证记录，也不得将其当作资格证据。

## Catalog 与运行时身份

Client 内嵌 Catalog 锁定至 UniFi_Catalog revision
`1387116c9daa723ef29c7dee6164ee27b696e147`，schema 2，SHA-256
`dda1aaef0664afbb29101a3a67ad22b9c19ebc1fc34e9b5a58a94cfcd27fcdc6`（22 个型号）。
旧 21-model schema-2 bundle 继续作为回归输入。HardwareStatus 不维护第二份机型规格表。

`profile` 是可选且有界的提示。省略和 `auto` 都使用同一固定通用策略；旧 `udw`、
`ucg-max` 仍有效。`udm-se` 等安全格式 slug 也只作为提示，不可选择文件、模块、命令、
API 目标或静态能力。静态能力必须由运行时实际身份匹配 verified Catalog alias 后才能投影。
Gateway 选择有歧义或观测身份不匹配时，API 域失败关闭；独立通用 SSH 观测仍可保留。

脱敏 UDM SE 证据记录 Integration API 型号 `UniFi Dream Machine PRO SE`、legacy sysid
`0xea2c`（十进制 59948）、SSH 型号 `UniFi Dream Machine SE`，以及 Catalog SKU
`UDM-SE`。共享平台字符串 `Annapurna Labs Alpine V2 UBNT` 不用作唯一型号 alias。Catalog
定义 11 个 Ethernet 端口，其中 8 个 PoE 输出。WAN/LAN 角色仍按运行时观测，不按端口位置
推断。

## UDM SE 观测与能力边界

脱敏观测支持通用 `/proc/stat`、`/proc/meminfo`、`/proc/uptime`、`/proc/loadavg` 和
`ubnt-systool cputemp`；捕获的 CPU 温度为 48.2 C。只捕获一个 `/proc/stat` 样本，不能据此
得出 CPU 使用率；采集器必须收到两个有效样本才计算百分比。Catalog 将
`Annapurna AL324` 记录为 UDM-SE 的操作员确认静态型号事实，不作为身份 alias。

观测到四个有界风扇转速通道，其中一个为 1200 RPM。Catalog 物理风扇数量仍未知；四条遥测
通道不等于四个物理风扇，0 RPM 也不单独表示故障。现场观察到一个 128 GB 非旋转设备；Catalog
分别描述 16 GB eMMC、集成 128 GB SSD 和 3.5 英寸 HDD bay。该 block device 观测不能证明 HDD
bay 已装盘，因此 HDD presence 保持 `unknown`。未观察到 eMMC block device。PSU presence、AC
fault 和 power source mapping 均未观察，不推断为 false 或赋予未经验证的语义。

同一份 RPS 响应观察到六路独立 DC 输出。三项精确 peer 关联分别记录 UDM SE 24 W、Pro HD 24
23 W、Pro Max 24 PoE 79 W，该快照合计 126 W。这些动态值不是后续固定验收目标。RPS DC 输出与
Ethernet/PoE 记录分离；静态电源轨额定值不是运行时输出功率。

回归同时检查 UDM SE 11 个 Ethernet 端口、UDW 20 个端口及 Pro Max 24 PoE 全部 26 个端口，并
保留已有 101 W 脱敏 RPS fixture 和 99 W synthetic 向量。fixture 或 CI 成功都不等于生产现场资格
验证。

## Storage 合同与兼容性

Catalog V2 的存储类型分别投影为 `emmc`、`ssd`、`hdd`、`nvme`、`sata_ssd`、`tf`。新增
`emmc`、`ssd`、`hdd` wire 字段在 Server 合同中为可选，因此省略这些字段的旧 Client 仍可解码。
`hdd` 表示静态盘位能力及独立资格确认的 presence 状态，不代表磁盘实际存在。UI 对未知 presence
显示未知，不从集成 SSD 推断 HDD 已安装。

新 Server 保留 Device v2 identity、认证、重放检查和现有持久化 schema。当前源码合同测试覆盖旧
wire 形状和新字段，但不等于旧二进制回滚资格。严格的 RC3 Server 早于 `auto` profile hint、新增
storage 成员及逻辑 `target_identity` endpoint，因此 3.0 Client 将 UniFi 数据报告给该 Server 不属于
受支持回滚路径。不得将 3.0 Client 指向 RC3 Server，也不得让新旧 Client 同时写入同一 Device v2
identity。

升级时先升级 Server，保留现有状态目录，并制作一致且带校验值的升级前状态快照及对应 `~` 备份。
然后停止旧 Client、确认 writer 数为零，再启动匹配的 3.0 Client。回滚必须先停止 3.0 Client，随后
恢复匹配的 RC3 Server/Client 镜像、RC3 可用配置、升级前状态快照及其 `~` 备份。不得假定 RC3
可读取升级后的状态，不得删除状态或清空 replay protection。更换网关后，不能复用旧 UCG Max 的
SSH host key 或 TLS pin。

| Client | Server | 状态 |
| --- | --- | --- |
| RC3 Client | 3.0 Server | 目标兼容范围；源码/合同覆盖不代表真实设备结果。 |
| 3.0 Client | 3.0 Server | 候选镜像 smoke 与现场资格验证的必需项。 |
| 3.0 Client | RC3 Server | UniFi 报告不支持；RC3 严格合同早于新 hint、storage 字段及 `target_identity` endpoint。 |

## 发布与部署边界

集成分支准备了 3.0 OCI 元数据，但本文不声称存在 3.0 candidate digest。Catalog 与 Publisher PR
仍需用户合并/审批，之后才可发布受保护候选。生产部署仍要求核验不可变 Server/Client digest、
一致备份、单 writer 切换、自然报告、持久化恢复证据及真实 UI/现场检查。本文和本地 fixture 通过
均不代表已变更生产。
