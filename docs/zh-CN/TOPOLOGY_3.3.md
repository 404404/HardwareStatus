# 3.3 拓扑配置

通过 `--topology` 或 `HARDWARESTATUS_TOPOLOGY_PATH` 指定只读 JSON， relative 路径相对于服务端配置目录。启动时加载；保留旧文件，仅重启隔离实例以应用或回滚。未配置、空配置或无效配置时仍可使用旧视图；无效时 stats 返回有限的 `topology_error`。

版本 1 节点包含稳定 ID、名称、类型、父节点、站点、排序和可见性。类型为 internet、site、gateway、device、service。站点支持多个 IPv4/IPv6 网段，设备及网关支持多个管理地址。设备绑定一个 Physical Registry ID。网关和服务声明 collector、target_id 和按优先级排列的采集设备绑定；Virtual 必须匹配 Registry 授权目标。Physical 的旧协议没有目标身份，绑定由操作者明确确认。每个 collector/target 只允许一个节点。未绑定服务显示未观测。

校验重复 ID、循环、无效引用和父类型。无父节点可独立展示，`site_id` 可关联站点。优先选择第一个新鲜来源，无新鲜来源时保留过期证据并标记。版本 0 的 `name` 在内存中迁移为 `display_name`，不改原文件。未知版本拒绝。示例见 config/examples/topology.example.json，须使用实际 Registry ID。配置不授予采集权限。
