# Client 运行时兼容性

> **历史发布线记录：** 本文包含原始 2.8 与拟议 3.0 运行时证据。3.0.1
> 候选后来已发布并完成现场资格，见[3.0.1 资格记录](../RELEASE_3_0_1_SECURITY.md)。
> 这些历史检查不构成当前 3.2 候选资格，也不证明 DSM ACL 恢复兼容。

## 2.8 历史运行时合同

2.8 Client 镜像继续基于 `alpine:3.13`，其系统包提供 Python 3.8。仓库中首次
引入该基础镜像的是提交 `d1ad6b0`（2026-02-27，“client alpine images”）。该提交的
Dockerfile diff 将 `python:3.11-slim` 和通过 apt/pip 安装的工具替换为 Alpine 及其
apk Python、psutil、iproute2、procps 包。该提交及现有文档没有记录选择或固定 Alpine
3.13 的明确原因，因此这不是已证实的群晖专属要求。

本次保留现有基础镜像，因为已观察到的问题是应用调用了不兼容的 Python API，并无
证据表明基础镜像本身不足。升级 Alpine 也会改变 Python 运行时/补丁版本、依赖
musl 的包（如 `psutil`）及 `smartmontools`、OpenSSH 等宿主机探测工具，可能影响
DSM 内核探测、SMART transport/输出和挂载设备行为。应另行资格验证，不与本次修复
捆绑。

## 必需检查

`client-runtime` CI job 使用 Python 3.8 运行完整 Client 单元测试，并编译镜像中
复制的全部 Python 源文件。该 job 先从失败候选的精确历史 SHA 复现
`removeprefix` 异常；静态兼容性测试只检查 `Dockerfile.client` 实际复制的运行时文件，
包括已知的 Python 3.8 之后 API 和运行时求值的注解。测试覆盖 canonical/legacy 元数据、
Catalog V2、USP-RPS fixture 和 Pro Max 24 PoE 型号解析。

2.8 的 `images` job 构建实际 `linux/amd64` Server/Client 镜像，校验 revision 与 Catalog
标签，记录 Client 镜像内 Python 版本，从镜像加载内嵌 Catalog，并通过正常 Client
entrypoint 向隔离的真实 Server 上报。测试使用生成的测试 token/Device ID，通过已验证
TLS 和仅信任测试代理地址的 proxy 进行；必须收到有效 Device v2 报告、revision 匹配，
且 Client 持续运行、重启次数为零。不会使用生产设备或凭据。

2.8 候选源码门禁要求精确 PR HEAD SHA 对应的 `client-runtime` 和 `images` 均成功。
候选发布仍受 `hardwarestatus-2.8-candidate-publish` GitHub Environment 人工审批保护。

## 拟议的 3.0 运行时基线

HardwareStatus 3.0 将 Server 和 Client 统一迁移到 digest 固定的
`alpine:3.24.4`。Client 使用 Alpine 稳定版 `v3.24/main` 与
`v3.24/community` 仓库，以及 Python 3.14、发行版提供的 psutil、PyYAML、
smartmontools、util-linux、OpenSSH、iproute2、procps 和 CA 证书。禁止使用
`edge`、`testing` 或第三方 APK 仓库。基础镜像 digest 和软件包清单进入镜像元数据
或 CI 工件；每个候选的不可变镜像 digest 是已解析软件包集合的最终记录。

Server 使用官方 Go 1.27.4 Alpine 3.24 builder，按多架构索引 digest 固定。
`server/go.mod` 使用 `go 1.26.0`，并声明 `toolchain go1.27.4`。由于镜像漏洞门禁在
`golang.org/x/net v0.60.0` 中发现 HIGH 级 HTML parser 分配问题，现将其固定到
`v0.62.0`，并同步固定兼容的 `x/crypto`、`x/sys`、`x/term`、`x/text` 最低版本。
生产构建继续使用 `CGO_ENABLED=0`、`linux/amd64` 和
`GOAMD64=v1`；Docker 构建会检查实际编译器及二进制 build information。Server
运行时与 Client 使用同一 digest 固定的 Alpine 3.24.4 基础镜像。
Go CI 还会使用固定版本的官方 `govulncheck` 检查 Server 模块中可达代码的已知漏洞；
镜像层漏洞扫描仍作为独立门禁执行。

3.0 的 `python` 与 `client-runtime` job 明确使用 Python 3.14.10。实际
linux/amd64 Client 镜像 smoke 会记录 Alpine、Python、psutil、PyYAML、
smartmontools、OpenSSH、TLS、软件包版本及稳定仓库来源，并运行正常 Client
entrypoint，向隔离 Server 提交经过认证的 Device v2 报告。RC3 兼容性阶段仍保留
旧镜像 Python 3.8 检查；它只证明旧镜像兼容，不是 3.0 的运行时要求。

`images` job 为实际镜像生成 SPDX SBOM；若 Trivy 在任一镜像发现已修复或未修复的
HIGH/CRITICAL 漏洞，job 失败。Trivy 从官方 release 下载，并对固定的 checksum
文件摘要进行验证。发布完成后，独立的只读权限 job 会按 registry digest 拉取精确镜像，
重新验证 provenance、authenticated Device v2 smoke 并扫描该发布镜像。候选发布会包含
BuildKit provenance 和 SBOM attestations；生产部署仍必须使用独立核验的不可变镜像 digest。

### 群晖兼容性边界

CI 不等于 DSM 7.2.1 主机/设备资格验证。生产切换前，先在 RS820+ 上用正在审查的精确
digest 运行以下隔离、无网络检查（将镜像地址替换为候选 digest）：

```sh
CLIENT_IMAGE='ghcr.io/404404/hardwarestatus-client@sha256:<verified-digest>'
sudo docker run --rm --network none --read-only \
  --security-opt no-new-privileges:true \
  --tmpfs /tmp:size=16m,mode=1777,nosuid,nodev,noexec \
  --entrypoint sh "$CLIENT_IMAGE" -ec '
    cat /etc/alpine-release
    python3 --version
    python3 -c "import psutil, yaml, ssl; print(psutil.__version__, yaml.__version__, ssl.OPENSSL_VERSION)"
    smartctl --version | head -n 1
    ssh -V 2>&1
    lsblk --version | head -n 1
    lscpu --version | head -n 1
    apk info -vv
    cat /etc/apk/repositories
  '
```

随后使用现有已资格验证的挂载、device、网络、PID 和安全参数运行只读 collector，但禁用
Device v2 上报且不挂载生产 token。将 SMART 命令行为和脱敏输出与已资格验证的 fixture
对比；不得执行 SMART 自检、磁盘写入或电源管理命令。保持 SSH host-key 校验、TLS pin
和现有最小权限边界不变。第二阶段是操作员主机测试，不由镜像 smoke 覆盖。

### 维护策略

定期复查 Alpine 稳定分支安全补丁，并仅通过新源码 SHA 和完整测试/候选资格验证更新基础
镜像 digest 与软件包清单。定期应用 Go 安全补丁，至少每半年审查 Go 主版本。Python
跟随所选 Alpine 稳定分支支持的版本。通过独立 Node.js 24 workflow 迁移任务审查
GitHub Actions runtime 弃用和 action 固定版本。未经完整测试及运行资格验证，禁止自动发布
新基础镜像。
