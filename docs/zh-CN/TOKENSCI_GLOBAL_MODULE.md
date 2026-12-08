# Tokens.ci Global 模块（3.1 引入，3.2 保留）

Tokens.ci 是可选的 Server 全局模块，不是 Client 采集器，也不属于
Device v2 扩展。它不会创建设备身份或 writer，也不会读取本地 AI 会话、
Tokens CLI 状态或提交凭据。该模块已包含在通过资格的 3.1 Server 中，并保留于
3.2 源码候选。新部署默认禁用；生产实例仅能通过单独审核的
`tokens-config.json` 启用。本文说明模块行为，不代表 3.2 已发布。

## 隐私与启用

配置文件不存在或 `enabled` 为 false 时，模块保持禁用。启用后，Server
默认每 600 秒从固定 HTTPS 地址
`https://tokens.ci/api/users/{username}` 读取公开 Profile。采集器不接受任意
URL、代理、重定向或凭据。启用后，任何能够访问 Dashboard 现有公开 JSON
接口的人都可以读取所配置公开账户的统计。若 Dashboard 可从公网访问，除非
明确接受此披露，否则不要启用。浏览器只读取 Server 缓存，不直接访问
Tokens.ci。

将 [`../../deploy/config/tokens-config.example.json`](../../deploy/config/tokens-config.example.json)
复制为 Server 配置目录旁的 `tokens-config.json`。文件应由 root 所有，并在
容器中只读挂载。将 `enabled` 设为 true 并填写规范的公开 `username`；
`auth_mode` 保持为 `public`。未知字段、非法用户名、低于采集周期的 stale
阈值及非公开认证模式都会被拒绝。ADMIN_TOKEN 不会传给浏览器。

默认值：采集周期 600 秒、请求超时 15 秒、本地过期阈值 1,800 秒、保留
90 天历史、响应体上限 512 KiB。stale 阈值不得小于采集周期。支持 7、30、
90 天历史。费用为估算值，不是账单金额。

## API 与状态

- `GET /json/global/modules.json` 返回已启用的全局模块描述。
- `GET /json/global/tokens.json` 返回归一化缓存和采集状态；不会触发上游请求，
  禁用时返回 404。

两个接口均使用 `no-store`。API 合同见
[`../../schemas/global-tokens-api-v1.schema.json`](../../schemas/global-tokens-api-v1.schema.json)，
持久化合同见
[`../../schemas/global-tokens-v1.schema.json`](../../schemas/global-tokens-v1.schema.json)。
`null` 表示未观测；数字 0 保留为上游真实观测值。首次采集前允许没有快照。
部分有效数据保留已观测字段并列出缺失项。采集失败保留 last-good 文件且不推进
`last_success_at`。超过 stale 阈值后，公开响应隐藏指标，只保留脱敏状态和时间。
明确的访问拒绝、账户不存在或账户转为非公开时，会清除该账户缓存快照。

归一化状态原子写入现有 Server 可写数据挂载
`/app/data/tokens-state-v1.json`，不会写入只读 rootfs。快照绑定账户，且只保留
有限的历史备份。不要在普通配置变更中删除状态文件。修改 username 应作为账户和
数据边界变更进行审查。

## 页面作用域

Tokens 页面属于 Global scope，不依赖所选设备，也不会改变设备选择。其他页面仍
属于设备作用域。每日日期沿用上游值，不会补造缺失日期。公开 Profile 中未跟踪的
`messages` 不展示。模型和客户端分布仅表示图表窗口统计，不声称是账户全历史总量。
今日及累计 Tokens 卡片使用“万 / 亿 / 万亿”紧凑单位，悬停值仍保留精确整数。当前
已观测的公开贡献数据只有客户端和模型标识，没有经过验证的提交设备 ID，因此客户端
分布仅按客户端汇总，不推断设备归属。

## 验证

配置、持久化状态、模块发现和 API schema 均有合成示例及合同测试：

```sh
python3 -m unittest scripts.tests.test_tokens_design_schemas
node web/js/app.test.js
cd server && go test ./...
```

这些是开发验证，不代表 Tokens.ci 真实服务或生产环境资格通过。实现与设计记录见
[`../design/TOKENSCI_GLOBAL_MODULE_3.1.md`](../design/TOKENSCI_GLOBAL_MODULE_3.1.md)。
