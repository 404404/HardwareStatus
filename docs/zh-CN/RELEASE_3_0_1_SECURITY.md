# HardwareStatus 3.0.1 安全维护候选（提案）

本文记录成对发布 3.0.1 维护候选的建议范围，不是正式发布公告，也不授权生产部署。

## 范围与源码边界

- Server 与 Client 必须由同一个经过审查的完整源码 SHA 构建。
- 基于已审查且不含 Tokens 功能的 3.0 基线，不混入 Tokens.ci 3.1 功能。
- Alpine 3.24.4、Go 1.27.4、Python 3.14.10、Catalog V2、Device v2 及持久化合同保持不变。
- 候选必须使用新的不可变标签 `3.0.1-<完整源码SHA>`，不得覆盖历史镜像或移动 `stable`、`latest` 及正式版本标签。

## 安全资格验证

Server 和 Client 的 Dockerfile 均要求 `busybox`、`busybox-binsh`、`ssl_client` 版本不低于 `1.37.0-r32`。候选资格验证必须检查实际镜像中的已安装 APK 数据库，并使用 Alpine `apk version` 比较；仅检查 Dockerfile 或软件包缓存不够。

Server 与 Client 均须通过 digest 固定的 Registry 验证、OCI 源码/修订/Catalog provenance、运行时检查、SPDX SBOM 生成及 HIGH/CRITICAL Trivy 门禁。既有 OpenSSL 包版本检查、认证 Device v2 smoke、旧 Client 兼容性与持久化检查仍为必需项。任一组件失败，成对候选即不具备资格。

## 部署边界

只有可信 Publisher 的五个阶段全部成功，才可考虑进入独立的受控部署资格验证。必须保留当前生产镜像、配置、状态、凭据及回滚点。本文未记录任何候选 digest，也不声称 3.0.1 候选已构建、发布或部署。
