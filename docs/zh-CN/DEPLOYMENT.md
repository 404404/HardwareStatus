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
Device v2 identity。避开并发写入，私密地备份完整 Server 数据目录并校验 JSON 状态快照。内容包括
`stats.json`、`state-v2.json`、`tokens-state-v1.json`、相应 `~` 备份、Tokens 撤销标记及存在时的损坏隔离证据。Registry、凭据、TLS 材料和配置属于独立部署输入，必须通过单独受保护流程备份。旧 image 和匹配配置要保留到 candidate 被接受之后。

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

Server 版本迁移前，先冻结所有 Server 状态 writer，创建并验证完整 JSON 状态快照；再部署已取得资格的 Server，同时保留现有 Physical Client 镜像。确认历史、Device ID/重放代次、Tokens 状态、持久化健康和自然上报正常后，才能考虑升级 Client。JSON 快照仅包含显式指定的数据根目录；Compose、Device Registry、凭据文件、legacy mapping、TLS 密钥/证书及 Client 本地配置必须通过各自受保护流程备份。状态快照本身不是完整的可部署回滚集合。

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

### Server 回滚

1. 停止新 Server 及所有使用同一状态根目录的 writer；不得让旧 Server 先读写新状态。
2. 将失败/新版本状态另存为独立、校验和保护的诊断快照；不得用升级前快照覆盖它。
3. 验证冻结的升级前快照，并恢复完整状态集合到空目录。不要只恢复 `stats.json` 或只恢复 `state-v2.json`。
4. 从单独受保护的备份集合恢复匹配的旧 Server image digest、Compose、配置、Device Registry、凭据、legacy mapping、TLS/反代合同及服务所有权。
5. 校验渲染后的 Compose、恢复状态及权限；启动旧 Server。允许一个匹配 Client writer 前，先核验持久化健康、Device 身份、重放状态、历史和 Tokens 状态。
6. 确认自然新上报和预期诊断。快照冻结后已接受的 report 不在旧快照中；恢复可能丢失后续写入，不能承诺无损回滚。

不能把 JSON 语法兼容或 `version: 2` 标记当作可降级证明。如果没有验证旧 image/配置能读取恢复的快照，应停止并保留失败状态。

### GK50 或 RS820+ Physical Client 独立回滚

若一台 Client 升级失败而 Server 健康，只回滚该主机：

1. 停止该主机的新 Client，确认该 Device ID 已无活动 writer。
2. 恢复该主机记录的旧 Client digest、Compose/配置、本地采集状态及信任材料。除非独立要求轮换，否则保留原 Device ID 和获准的 Device Token。
3. 仅启动该主机旧 Client，核验实际镜像/配置并等待新鲜自然上报。
4. 保持另一台 Client 和 Server 不变。只有独立确认 Server 不兼容或状态缺陷时，才执行上方 Server 回滚。

不得让旧、新 Client 同时使用同一 Device ID/token。GK50 与 RS820+ 必须分别记录回滚集合；一台故障不授权改变另一台 writer。

状态格式仍使用 `version: 2`，但该字符串不是降级兼容承诺。2.7 之后首次写入的 collection-
diagnostics 状态不是 exact pre-change 2.7 Server 的已资格验证输入。不得清空 persistence 或
replay protection 强行降级；必须使用已捕获的升级前 state。

快照工具代码测试使用代表性合成 JSON 状态，覆盖 Physical 身份、历史投影、非空 Tokens last-good 快照、orphan、备份、撤销标记及隔离的损坏证据。这些测试仅证明工具归档往返，不等同于实际运行 Server 执行 3.1→3.2 迁移。本次代码级资格没有使用获准的生产状态副本。将精确 3.1 生产数据集恢复并由精确 3.2 镜像启动，仍是现场资格前置条件，不能标记为自动化 PASS。

## 状态快照与候选资格预检

Server 在各配置的持久化目录内持有独占 `.hardwarestatus-server-writer.lock`，直至进程退出。旧版 Server 还通过进程身份和打开文件描述符检查。若权限不足以确认没有 writer，工具会 fail closed；应使用获准且能完整检查进程表的账户运行，不得削弱检查。快照工具必须显式指定路径；默认只读 inventory 或 dry-run：

```sh
python3 scripts/server_state_snapshot.py inventory \
  --data-dir data=/absolute/path/to/server-data
python3 scripts/server_state_snapshot.py create \
  --data-dir data=/absolute/path/to/server-data \
  --output /absolute/path/inside-a-0700-directory/server-state.tar.gz
```

停止全部 Server 写入进程后，先检查 dry-run 计数，再添加 `--apply`。活动 Server/锁、符号链接、特殊文件、组/其他用户可写状态文件、损坏 JSON、不安全目标及覆盖操作都会被拒绝。归档只允许所有者访问，并为每个条目记录 SHA-256、大小、mode、UID/GID。传输或恢复前执行验证：

```sh
python3 scripts/server_state_snapshot.py verify \
  --archive /absolute/path/server-state.tar.gz --expected-sha256 <64位小写十六进制>
python3 scripts/server_state_snapshot.py restore \
  --archive /absolute/path/server-state.tar.gz \
  --expected-sha256 <64位小写十六进制> \
  --target-dir data=/absolute/path/to/an-empty-target
```

restore 默认是 dry-run，只有指定 `--apply` 才写入；非空目标绝不覆盖。多个目标必须互不重叠，且目标的现存父目录不能由组/其他用户写入。恢复窗口及所有权/配置检查结束前，必须保持全部 Server writer 停止。工具记录源文件所有权，但不会恢复任意 UID/GID。应明确设置经审核的 Server 服务所有权，并在启动匹配 image 前复核。配置、Device Registry、凭据及 legacy mapping 不属于此数据归档，必须分别版本化/备份。快照冻结后新接收的上报不包含在归档中；恢复可能丢失该时间点之后的写入。

3.2 生产源码信任严于 Preview：源码必须是同仓库 PR 合并到 `3.0` 的精确 merge commit、仍可从 `3.0` 到达，并且该精确 SHA 在 `3.0` 上存在完整成功的 `push` CI。Preview PR-head 来源规则仍独立保留。只有已发布 Server/Client 的资格验证 Job 成功后，3.2 Publisher 才会生成成对资格 Artifact。部署前下载并验证该 Artifact，可检查 GitHub Artifact digest、精确 Workflow run/attempt 及必需 Job、已合并源码、当前候选 tag 和 GHCR 中 index → amd64 manifest → config 链。此操作仅为部署预检，不会部署：

```sh
PUBLISHER_RUN_ID=<run-id>
SOURCE_SHA=<40位小写十六进制>
RUN_ATTEMPT=<attempt>
ARTIFACT_NAME="hardwarestatus-3.2-qualification-${SOURCE_SHA}-${PUBLISHER_RUN_ID}-${RUN_ATTEMPT}"
ARTIFACT_ID="$(gh api "repos/404404/HardwareStatus/actions/runs/${PUBLISHER_RUN_ID}/artifacts" \
  --jq ".artifacts[] | select(.name == \"${ARTIFACT_NAME}\") | .id")"
gh api "repos/404404/HardwareStatus/actions/artifacts/${ARTIFACT_ID}/zip" \
  > ./qualification-artifact.zip
GH_TOKEN="$(gh auth token)" python3 scripts/verify_candidate_qualification.py \
  --artifact-id "$ARTIFACT_ID" --artifact-zip "$PWD/qualification-artifact.zip"
```

必须使用 Artifact 接口下载的原始 ZIP，不能替换为复制出的 JSON 或重新打包文件。缺失/失败/取消的 attempt、部分发布、源码混配、记录篡改、候选 tag 改指、Registry digest 不可用或缺少 CI Job 均 fail closed。GHCR 不被假设为双镜像原子事务。资格记录不是正式版本或部署授权。
