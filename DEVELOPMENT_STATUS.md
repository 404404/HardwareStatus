# HardwareStatus 3.3 开发状态

## 基线与范围

UI 冻结基线为 `3185f8ba9de03c65cfa59a4a1fbceb27ec3e0665`。继续使用 Draft PR #69，开发分支为 `codex/3.3-topology-dashboard`。Classic、A2 Liquid Glass、Auto 和共享背景保持现有布局及数据语义。历史材质实验保留在 Git 历史中。

本轮聚焦独立采集、来源选择、兼容性及隔离集成。背景上传和删除无需管理令牌，浏览器跨站写入仍会被拒绝。任何能访问面板的客户端均可更换背景，因此面板须限制在可信内网。其他受保护操作仍使用原有认证。

## 证据与资格

详见 [核心功能与现场资格](docs/development/3.3/CORE_QUALIFICATION.md)、[拓扑配置](docs/development/3.3/TOPOLOGY_CONFIGURATION.md)、[性能记录](docs/development/3.3/PERFORMANCE_COMPARISON.md) 和 [许可证说明](preview/design-lab/UI_FREEZE.md)。

UI 冻结截图和历史性能记录保留在开发机的独立证据目录。真实 Windows、macOS Safari、Android 和 Fold7 的设备性能资格仍为 PENDING。隔离测试不代表真实设备资格通过。

生产服务、采集器及网络配置均不在本轮修改范围。PR 保持 Draft，未经确认不合并、不发布。回滚时先保留当前工作，再从上述冻结提交建立独立恢复分支。服务端配置和数据库应按各自升级说明单独备份。
