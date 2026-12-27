# HardwareStatus 3.2.2 维护候选说明

- JSON 不可用时，兼容 smartctl 的 `Sector Size` 和 `Sector Sizes` 文本格式，使用报告的逻辑扇区大小换算。
- 拒绝冲突的逻辑扇区大小；JSON 与文本健康结果冲突时保留失败结果。不默认使用 512 字节，也不以物理扇区代替逻辑扇区。
- 原生 SMART RETURN STATUS 不可用时保留属性检查的部分结果。有效的属性检查不会单独导致 Hardware 或 Storage 报错。
- WD My Book Duo 25F6 实测两路 LUN 的序列号、WWN 和计数相同。字节换算依据设备报告的逻辑大小，但无法证明计数来自独立物理磁盘。
- 成对候选验证正式 3.2.1 Physical Client 与新 Server 的兼容性，并继续支持历史资格记录。

候选不会修改磁盘参数、RAID、凭据或生产配置。未启用自动 sysfs 回退。
