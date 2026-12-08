# 历史记录：HardwareStatus 3.0.1 安全资格

本文记录已完成的 3.0.1 现场资格，不是 3.2 发布公告。候选源码为 `f1c968be3eda7fb932197acf1e7b86d9f01bfbf9`，可信 Publisher revision 为 `7239c33c18ccc2a1d67bbc437e66e8cab6b9804a`，Publisher Run 为 [47064249422](https://github.com/404404/HardwareStatus/actions/runs/47064249422)（五项资格 Job）。3.0.1 生产 Dashboard 已由操作员验收；该历史结果不能替代 3.2 候选资格。

## 成对镜像身份

| 组件 | OCI index digest | linux/amd64 manifest | config |
| --- | --- | --- | --- |
| Server | `sha256:2c56da3e0965885a5ac20e1793bac3ccbf4a0d7b59aa4f8814d9aa887e2baaf0` | 见精确 Publisher 资格 Artifact | `sha256:2a4e0abbfe6ad9d41cede62ec7e0b4b55e595ab8f6be7d946ef8741e2d73383e` |
| Client | `sha256:b56ed25cb1fff2ba99d872fad2f9788fcdf654b17dced24cb7cd985f175c390c` | `sha256:c4befdb1dbf21c7976a79ffa8a092614650b01030fd058bdb531975622609e8f` | `sha256:dd7f91327bb53dce730468002584b8eb3c748e0bc69c714db57b80577605b881` |

候选源码 SHA 仍是实际 OCI revision。后续 PR/归档合并 SHA 不得替换为这些已构建镜像的 revision。完整 manifest 证据以精确 Publisher Artifact 和 Registry 身份链为准。

## 安全与运行时证据

- `busybox`、`busybox-binsh`、`ssl_client` 使用 Alpine 包版本比较通过已安装版本 `1.37.0-r32` 或更高门槛。
- 两组镜像的 `libcrypto3`、`libssl3` 均记录为 `3.5.10-r0`；最终扫描报告未发现 CVE-2026-124709 和 CVE-2026-140044。
- Server 和 Client 分别通过发布后 provenance、runtime、SPDX SBOM 和 Trivy HIGH/CRITICAL 门禁。每个镜像的扫描 Artifact 及数据库元数据见 Publisher Run 47064249422。
- 资格记录保留 Alpine 3.24.4、Server Go 1.27.4、Client Python 3.14.10、Device v2 认证、持久化及旧 Client 兼容合同。

## 现场资格

3.0.1 Server-first 部署已在 GK50/RS820 验收。RS820 Client 经核验为上表的 Client index/config 身份，并通过 Docker 检查范围内单 writer 核验及操作员 Dashboard 验收。用户记录生产浏览器检查为 6/6。以上都是历史 3.0.1 证据，不能复用于 3.2 现场资格。

## 范围边界

该维护候选不包含 Tokens.ci 功能代码、不修改 UniFi Catalog，也不授权移动 `stable`/`latest`。应保留本记录及其 digest 不变；后续发布决策必须使用精确 3.2 候选源码及其自身资格 Artifact。
