# 候选发布与资格验证

本文总结仓库内各发布线的实现合同。精确 Workflow 与可信脚本为权威；本文不能证明 GitHub Environment 设置、批准部署或正式发布。

## 发布线映射

| 发布线 | 发布镜像 | 合同 |
| --- | --- | --- |
| 2.8 | Server + Client | 历史成对 Publisher；保留其不可变候选记录。 |
| 3.0 | Server + Client | 历史成对 Publisher 与可信基线。 |
| 3.0.1 | Server + Client | 按 allowlist 限定源码的安全维护线；两个镜像缺一不可。 |
| 3.1 | Server only | 组件感知 Server-only 发布线；固定兼容测试使用 3.0.1、3.0 和 RC3 Client。 |
| 3.2 | Server + Client | 独立成对 Publisher；完整候选必须包含两个镜像。 |

组件映射由可信 Workflow 代码强制，不读取候选源码或调用者提供的组件列表。候选 tag 使用完整 40 位小写源码 SHA。历史候选不可变，发布不移动 `stable` 或 `latest`。

## 3.2 成对候选

当前 3.2 发布流程为 [`publish-hardwarestatus-3.2-candidate.yml`](../../.github/workflows/publish-hardwarestatus-3.2-candidate.yml)，从可信 `3.0` 分支手动触发，输入已合并源码 SHA。Source 门禁验证精确源码及其成功的完整 PR CI。Catalog 阶段校验锁定的 schema V2 revision、SHA-256，并确认其可从 Catalog 默认分支到达。

五项资格 Job 为 `source`、`catalog`、`validate`、`publish` 和 `published-image-validation`。精确源码 PR CI 包含固定 3.0.1 Physical Client 的认证 smoke。候选镜像资格步骤针对 `linux/amd64` 构建/测试两个组件，验证固定 3.0 与 RC3 Client 兼容路径，并记录运行时、持久化、SBOM 和 HIGH/CRITICAL 扫描证据。发布 Job 引用 `hardwarestatus-3.0-candidate-publish` GitHub Environment；触发前必须从仓库设置读取实际审核人与部署分支规则，因为 Workflow 中声明 `environment:` 并不能证明这些设置。只有 publish Job 具有 packages 写权限。最终 Job 拉取精确 Server/Client digest，对已发布镜像重复 provenance、运行时、Device v2、持久化、SBOM 和漏洞资格验证。

3.2 是成对发布：缺少镜像、Registry 状态未知、源码/Catalog/provenance 不匹配、digest 非法或安全门禁失败，均阻止候选完成。本次文档修改没有发布 3.2 候选。最终镜像 index、平台 manifest、config 和扫描身份必须来自精确候选 Workflow Run 及其资格 Artifact，不能以本文摘要代替。

## 历史组件感知发布线

独立的 [`publish-hardwarestatus-component-candidate.yml`](../../.github/workflows/publish-hardwarestatus-component-candidate.yml) 处理历史 3.0.1 成对维护线及 3.1 Server-only 线。3.0.1 源码合同固定在不含 Tokens 的基线并限制显式文件 allowlist。3.1 Server-only 验证使用固定 Client 身份；3.0.1 Client 身份固定在 [`client_compatibility_contract.py`](../../scripts/client_compatibility_contract.py)，并与旧 3.0、RC3 合同并列。调用者不能传入任意 Client 镜像。即使发布线只发布 Server，完整源码 CI 仍测试 Client 代码。

旧版 3.0 与组件感知 Workflow 不可互相替代，更不能用旧 Workflow 为新工作流 revision 取得资格。已发布镜像的 OCI revision 必须保持原构建源码 SHA，不能换成后续 PR Merge SHA。

## 部署边界

候选资格验证与生产部署相互独立。部署只能使用成功资格记录中的精确不可变 digest，并保留匹配的源码 revision 与 Catalog 身份；执行步骤见[部署与恢复指南](DEPLOYMENT.md)。人工 Environment 审批、生产变更授权、正式版本标签及 stable channel 调整均是独立决定。
