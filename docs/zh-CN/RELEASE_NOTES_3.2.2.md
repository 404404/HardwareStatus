# HardwareStatus 3.2.2 维护发布说明

- JSON 不可用时，兼容 smartctl 的 `Sector Size` 和 `Sector Sizes` 文本格式，使用报告的逻辑扇区大小换算。
- 拒绝冲突的逻辑扇区大小；JSON 与文本健康结果冲突时保留失败结果。不默认使用 512 字节，也不以物理扇区代替逻辑扇区。
- 原生 SMART RETURN STATUS 不可用时保留属性检查的部分结果。有效的属性检查不会单独导致 Hardware 或 Storage 报错。
- WD My Book Duo 25F6 实测两路 LUN 的序列号、WWN 和计数相同。字节换算依据设备报告的逻辑大小，但无法证明计数来自独立物理磁盘。
- 成对发布镜像已验证正式 3.2.1 Physical Client 与新 Server 的兼容性，并继续支持历史资格记录。

本版本不会修改磁盘参数、RAID、凭据或生产配置。未启用自动 sysfs 回退。

## 正式身份与现场验收

- [v3.2.2 发布](https://github.com/404404/HardwareStatus/releases/tag/v3.2.2)，源码 `bbed7567d97c584c4b204b91c76ac05db1e43252`。
- [Publisher](https://github.com/404404/HardwareStatus/actions/runs/52062780640)，成对资格 Artifact `17957553879`。
- Server `ghcr.io/404404/hardwarestatus-server@sha256:10d6cd2015bea06310f4a4ebb5dc0936eecef7750bf1e8dfe3f75e4aae2005ef`。
- Client `ghcr.io/404404/hardwarestatus-client@sha256:16a14b4cc2589c8d104e600c63625323865037d39b0dc9d093b2c418984cb52e`。
- RS820 Server 和 Physical Client 的五次自然报告、持久化、身份与 orphan 连续性、Tokens 和桌面及移动端浏览器检查均通过。

独立的发布后[快照工具修复](https://github.com/404404/HardwareStatus/pull/67)处理 writer 别名扫描时临时文件消失的竞争。原始异常未捕获 errno，现场重现为 ENOENT。仅对已识别临时文件执行有界全量重扫，保留 fail-closed 检查。工具源码与合并版本独立于正式产品镜像和标签。
