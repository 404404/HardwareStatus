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

## 3.2.2 快照工具边界

正式 3.2.2 镜像固定于源码
`bbed7567d97c584c4b204b91c76ac05db1e43252`。停写快照使用独立复核的发布后工具，
其合并版本为 `38dddab4a4b02362db8225297d734b72f5b8a7c3` 或经过复核的后续版本。
PR #67 修复临时文件扫描竞争。原始异常未捕获 errno，现场重现为 ENOENT。
仅对已识别且消失的临时文件进行有界全量重扫。未知路径、权限错误、身份变化和真实别名
继续拒绝操作。请独立核验工具源码和产品镜像 digest。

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

仍处于 3.0 发布线的安装，不得仅凭 Device v2 wire 兼容性推断状态数据可直接升级至 3.2。适用时应先走单独资格验证过的 3.0→3.1/3.0.1 路径，再执行精确的 3.1→3.2 状态迁移步骤。任何更旧状态的直接迁移都需要对应精确版本的恢复/重启资格；必须保留升级前快照，缺少该证据时停止。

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

工具按请求的状态目录检查 Server，而不再因为任意同名进程全局拒绝。它从命令行参数及环境变量别名解析 Server 持久化路径，并检查进程 root、mount namespace 元数据、设备/inode路径祖先关系及文件身份。因此，若能证明生产 Server 使用完全独立的数据树，它可以继续运行而不阻止隔离 Preview 操作。共享、重叠、无法解析或不可读取的路径均 fail closed。Docker bind mount 通过运行中进程的有效 mount namespace 判断；打开文件描述符检查只是补充证据，不能用来证明不存在 writer。

Mount identity 不再简化为比较 `stat.st_dev` 与 mountinfo 的 `major:minor`。Btrfs 的 `stat` 可能报告每个子卷的 cooked device，与 mountinfo raw device 不同。工具仅在已打开目录的 `fdinfo` `mnt_id` 唯一对应 mountinfo 记录，且该挂载点报告相同 cooked `st_dev` 时接受这种文件系统特定差异。配置路径和目标对象仍通过 device/inode 及祖先关系比较；mount ID 或文件系统 UUID 本身均不能证明状态目录隔离。`mnt_id` 缺失/不匹配、挂载点元数据不一致或文件系统不受支持时仍 fail closed。Linux 从 3.15 起提供 `mnt_id`，但必须在目标 DSM 内核上实际确认；代码兼容性不等同于 DSM 现场资格。

工具本身不能关闭服务管理器的自动重启、串行化 Container Manager 部署或隔离任意旧版 writer。执行一致性 inventory、快照或恢复前，操作人员必须停止目标 Server、禁用自动重启、暂停计划任务/并发部署，并在命令结束前保持该生命周期冻结。`--lifecycle-frozen` 是明确的操作人员声明，不替代上述控制。无法维持该边界时不得执行 apply。单次进程扫描不能消除 TOCTOU 风险。

默认 inventory 和 create dry-run 仅盘点元数据，并明确标记为非一致性；它们不校验状态 JSON，也不构成可恢复备份：

```sh
python3 scripts/server_state_snapshot.py inventory \
  --data-dir data=/absolute/path/to/server-data
python3 scripts/server_state_snapshot.py create \
  --data-dir data=/absolute/path/to/server-data \
  --output /absolute/path/inside-a-0700-directory/server-state.tar.gz
```

元数据盘点返回路径、类型、大小、mode、数字 UID/GID及可见 xattr 名称；采集期间目录可能变化，因此不是快照。完整只读校验也要求同一生命周期冻结，并要求两次内容扫描一致：

```sh
python3 scripts/server_state_snapshot.py inventory \
  --data-dir data=/absolute/path/to/server-data \
  --consistent --lifecycle-frozen
```

建立目标服务生命周期冻结后，创建实际归档必须显式同时提供两个门禁：

```sh
python3 scripts/server_state_snapshot.py create \
  --data-dir data=/absolute/path/to/server-data \
  --output /absolute/path/inside-a-0700-directory/server-state.tar.gz \
  --apply --lifecycle-frozen
```

工具会自动识别标准 `state-v2.json` 及由 stats 路径派生的 `<stats-path>.state-v2`。其他自定义 Device v2 持久化文件名必须在一致性 inventory 和快照创建时通过 `--device-state-file LABEL=相对路径` 指明相对于带标签数据根目录的精确路径；自动发现不会猜测非标准名称。该文件路径会记录在归档 manifest 中，供后续校验和恢复使用。例如，若状态文件为 `/absolute/path/to/server-data/custom/state.corrupt~`，应指定 `--device-state-file data=custom/state.corrupt~`。

工具会拒绝活动 writer lock、有效持久化路径与目标共享/重叠、Server 路径未知、`/proc` 可见性不完整、符号链接、特殊或不安全文件、损坏状态 JSON及覆盖操作。schema-v2归档仅所有者可访问；每项及根目录记录内容 SHA-256、大小、mode、UID/GID和可完整读取的 xattr。DSM 原生 ACL 与 POSIX ACL 元数据不受支持，绝不会转换为 Unix mode。元数据盘点会列出可见 ACL xattr 名称，并报告 `dsm_acl_support: unsupported`。源目录含有可识别的 DSM/POSIX ACL 元数据时，一致性快照会拒绝创建；xattr 或权限元数据无法完整检查时也会 fail closed。验证器会在恢复写入前拒绝包含不支持 ACL 元数据的归档；恢复前会检查现存目标父目录及已存在的空目标目录。该工具不会调用 `synoacltool`，也不恢复 DSM ACL 规则。若源状态或目标目录存在 ACL，或无法检查其权限元数据，不要使用此工具执行恢复。无 DSM ACL 的权限模型可单独使用隔离 DSM fixture 进行资格验证，fixture 应匹配 UID/GID、Unix mode、普通 xattr 和 Server 访问行为；这不构成通用 DSM ACL 往返支持，`DSM_NATIVE_ACL_SUPPORT=UNSUPPORTED`、`DSM_ACL_ROUNDTRIP=UNSUPPORTED`。任何发布门禁调整都必须有独立证据、独立 Review 及操作员批准。schema-v1归档不能由schema-v2验证器接受，需在新的生命周期门禁下重新生成。传输或恢复前验证归档：

```sh
python3 scripts/server_state_snapshot.py verify \
  --archive /absolute/path/server-state.tar.gz --expected-sha256 <64位小写十六进制>
python3 scripts/server_state_snapshot.py restore \
  --archive /absolute/path/server-state.tar.gz \
  --expected-sha256 <64位小写十六进制> \
  --target-dir data=/absolute/path/to/an-empty-target
# 审核 dry-run 后，保持生命周期冻结并添加：
python3 scripts/server_state_snapshot.py restore \
  --archive /absolute/path/server-state.tar.gz \
  --expected-sha256 <64位小写十六进制> \
  --target-dir data=/absolute/path/to/an-empty-target \
  --apply --lifecycle-frozen
```

restore 不带 `--apply` 时仍为 dry-run；apply 也必须有操作人员生命周期声明。非空目标绝不覆盖。多个目标必须互不重叠，且目标的现存父目录不能由组/其他用户写入。恢复期间及所有权/ACL检查结束前，目标 Server 和自动部署控制必须保持冻结。配置、Device Registry、凭据及 legacy mapping 不属于此数据归档，必须分别处理。快照冻结后新接收的上报不包含在归档中；恢复可能丢失该时间点之后的写入。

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

## 3.2.1 成对候选资格

从 `3.0` 分支以完整合并源码 SHA 触发
`Publish HardwareStatus 3.2.1 Candidate`。源码必须是同仓库 PR 的精确合并提交，
且该提交的完整 push CI 已通过。镜像写入由受保护的发布环境审批。工作流验证两张
镜像、Registry 身份、SBOM、漏洞门禁及固定 3.2 Physical Client 的认证上报。
保留成功运行及其 `hardwarestatus-3.2.1-qualification-<sha>-<run>-<attempt>` Artifact。

从该运行下载资格 ZIP，通过环境变量提供 GitHub 只读 Token，勿将其放入命令行。

```sh
python3 scripts/verify_candidate_qualification.py --version 3.2.1 \
  --artifact-zip qualification.zip --artifact-id "$ARTIFACT_ID"
```

验证工具检查 Artifact 摘要、运行次数、精确源码 CI、已合并 PR 及在线 Registry
身份链。仅使用已验证记录中的两个完整 digest。验证历史记录时默认版本仍为 3.2。
禁止将本地 Preview 标签用于生产。

RS820 保留生产 Nginx、入口、设备身份及凭据。使用现有快照工具，在 Server 停写后
验证完整快照和权限模型，先在隔离副本演练迁移及恢复。先升级 Server，保留 3.2
Physical Client 并验证自然上报及持久化，再单独升级该 Client，观察至少五个不同采集
时间。保留原镜像、Compose、配置及完整快照。回滚时先停止新版 Server，再恢复完整
旧状态并启动旧 Server。单个 Client 失败时独立回滚。本次不修改 GK50、EasyTier 或
隔离 Virtual Preview。
