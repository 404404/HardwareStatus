# 部署

只能部署已记录 candidate 的 GitHub CI 不可变镜像。新候选使用 HardwareStatus canonical
镜像包名：

```yaml
image: ghcr.io/404404/hardwarestatus-server@sha256:<已批准的-server-digest>
image: ghcr.io/404404/hardwarestatus-client@sha256:<已批准的-client-digest>
```

不得改用 `latest`、宽泛版本 tag 或本地 build。任何变更前，确认每个 image 的 OCI revision
等于已批准源码 SHA；含 UniFi 的 Client 还须核对 candidate 记录中的 Catalog revision 与 bundle
hash。

## 准备回滚集合

记录当前 Server/Client digest、Compose/配置 revision、mount、network/PID/security option 和
Device v2 identity。避开并发写入，私有地备份并校验 Server 状态文件及其 `~` 备份。旧 image
和配置要保留到 candidate 被接受之后。

资格环境与生产环境不得共享可写 Server state。保持既有只读 mount、tmpfs、设备 mapping、
TLS/SSH 材料和单 writer 身份约束。

Server root filesystem 保持只读，并将独立可写状态目录挂载到 `/app/data`。显式设置
`HARDWARESTATUS_STATS_PATH=/app/data/stats.json` 和
`HARDWARESTATUS_PERSISTENCE_PATH=/app/data/state-v2.json`；不要再向 `/app/web` 写入。
启动时会验证 stats 目录支持原子写入。legacy stats 投影失败会单独报告，不会阻止 Device v2
状态独立落盘。`GET /api/health` 将 HTTP/Agent 进程可用性与
`persistence.stats`、`persistence.device_v2_state` 分开返回（`not_yet_checked`、`ok`、`error`、
`not_configured`）；HTTP 200 本身不代表任一文件已成功写入。

## 标准顺序

1. 不启动容器，先验证渲染后的 Compose。
2. 仅用已批准 image 更新/重建 Server；在旧 Client 仍是唯一 writer 时核对 digest/revision、
   health、dashboard 和 stats。
3. 停止某个 Device v2 identity 的旧 Client，确认该 identity 已无 writer。
4. 仅以匹配的不可变 image 重建该 Client，确认 digest/revision、`restart_count=0` 和唯一 writer。
5. 观察自然 Client report；浏览器刷新或读取 Server 不能算采集周期。核对 online/non-stale、
   已启用组件 freshness 和资源级诊断。

进行受控 Server restart 时，恢复状态在下一次自然 report 被接受前必须显示 stale。不要在实机
上人为制造故障来覆盖某条诊断分支。

## Synology DSM

DSM 通常只需要 Client image。操作员在保留当前配置与状态后，只改既有 Compose service 的
image 引用。保持 host network/PID、只读 rootfs、有界 tmpfs、已审核设备 mapping 和受保护的
token/配置 mount。旧/新 Client 绝不能同时使用同一个 Device v2 token。

`deploy/compose/` 模板是经过审核的起点，不能作为扩大 mount 或权限的理由。

## HardwareStatus 3.2 Physical 生产升级资格

现有 Physical Server/Client 升级单独作为一条发布资格轨道。Virtual Client 真实目标现场验收有独立状态，不是本次 Physical 上线的前置条件。不得以自动化测试或 Physical 部署结果将 Virtual 现场资格标为 PASS。

3.2 生产候选上线前，以下项目必须全部通过：精确审查的 PR 源码通过全部必需 CI；候选发布受保护环境的审批已完成；不可变 Server/Client 镜像 digest 通过来源、兼容性、运行时、SBOM 及 HIGH/CRITICAL 安全门禁；数据库迁移、恢复、重启持久化、API/UI/Tokens 及现有 Physical Collector 回归检查通过；并且操作员持有一致性升级前备份和可执行回滚集合。单独升级 Server 前，先确认 3.1 Server 能正常接受当前 3.0.1 Physical Client 上报。按单 Writer 顺序升级，保留每台设备的 Device ID、Token、配置、信任材料和数据目录；每次 Client 升级后至少确认五条不同采集时间的自然报告。

本次升级期间保持生产 Virtual 身份及 Virtual Collector 禁用。UDM UniFi Pull、Lucky Remote API、EasyTier Reporter Push 和 Virtual 混合采集仍单独标记为 NOT_TESTED，直到其独立现场资格完成。候选镜像可以包含 Virtual Client 设计，但不得因此在现有 Physical 设备上启用这些采集器。

数据库回滚必须保留一致的升级前快照及旧版不可变镜像/配置。仅凭 schema 版本号不能保证可降级；未针对精确版本验证时，不得假定旧 Server 能读取新 Server 写入的数据。若无法降级验证，应停止 Writer，并与旧 Server/Client 组合一起恢复升级前快照。

## 回滚

回滚是一套有版本关联的材料，不只是停止新 Client：

1. 停止新 Client，并确认 identity 没有 writer。
2. 停止新 Server。
3. 恢复匹配的旧 Server/Client image、Compose/配置和升级前 state 及其 `~` 备份。
4. 验证 Compose，先启动旧 Server，再启动匹配的旧 Client。
5. 核对唯一 writer、fresh accepted report 和预期诊断。

状态格式仍使用 `version: 2`，但该字符串不是降级兼容承诺。2.7 之后首次写入的 collection-
diagnostics 状态不是 exact pre-change 2.7 Server 的已资格验证输入。不得清空 persistence 或
replay protection 强行降级；必须使用已捕获的升级前 state。
