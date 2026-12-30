# HardwareStatus 3.3 RC qualification

## 中文

候选版本使用 `3.3.0-rc.1-<完整提交 SHA>` 标记成对的 Server 和 Client 镜像。两个镜像必须来自同一提交，且版本、平台和 UniFi Catalog 锁定信息必须匹配。

相关变更的 PR 会自动执行资格构建。工作流进入默认分支后，也可在 GitHub Actions 手动运行 **Qualify HardwareStatus 3.3 RC**，选择要验证的开发分支。工作流只构建本地镜像，校验镜像标签、配置及镜像层，上传压缩镜像和清单作为短期构建产物。工作流不会推送镜像、创建发行标签或部署生产环境。正式发行仍需单独授权。

使用清单校验归档 SHA256 后导入镜像。先在隔离环境验证健康接口、客户端身份、数据新鲜度及来源切换。真实采集需使用已核验身份和授权的目标及 TLS 信任材料。合成测试、历史结果和真实现场证据分别记录。

升级前停止隔离实例的所有写入者，按快照工具要求冻结生命周期并创建、验证完整快照。升级后检查状态及数据一致性。回滚时停止新版本，将已验证快照恢复至空的隔离目录，再启动对应的旧版本镜像。保留原始镜像 digest 和快照，禁止覆盖生产数据。详细约束见 `UPGRADE_AND_ROLLBACK.md`。

背景写入对可信内网免管理令牌。浏览器的 Origin 检查无法限制非浏览器请求。若通过公网代理提供面板，应在外部入口拒绝 `PUT` 和 `DELETE /api/background`，仅允许经可信内网入口执行写入。不要信任客户端自行提供的转发地址。

## English

The paired Server and Client images use the tag `3.3.0-rc.1-<full commit SHA>`. Both images must share the same source revision, platform, product version and locked UniFi Catalog identity.

Pull requests that change relevant files run qualification automatically. Once the workflow is on the default branch, **Qualify HardwareStatus 3.3 RC** can also be run manually in GitHub Actions for the desired development branch. The workflow builds local images, verifies their labels, configuration and layers, and uploads a compressed image archive and manifest as short-lived artifacts. It does not push images, create release tags or deploy production. Formal publication requires separate authorization.

Verify the archive SHA256 against the manifest before importing. Qualify health, client identity, freshness and source failover in isolation. Live collection requires authorized targets with verified identities and TLS trust. Record synthetic, historical and live evidence separately.

Before upgrading, stop all writers to the isolated instance, freeze its lifecycle as required by the snapshot tool, and create and verify a complete snapshot. Check state consistency after upgrading. To roll back, stop the new version, restore the verified snapshot into an empty isolated directory, and start the matching old images. Retain original image digests and snapshots. Never overwrite production data. See `UPGRADE_AND_ROLLBACK.md`.

Background writes are token-free for trusted LAN access. Browser Origin checks cannot restrict non-browser requests. If a public proxy exposes the panel, deny `PUT` and `DELETE /api/background` at the external ingress and permit writes only through a trusted LAN ingress. Do not trust client-supplied forwarding headers.
