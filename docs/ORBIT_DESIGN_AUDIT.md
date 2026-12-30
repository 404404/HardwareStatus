# Orbit 设计审计

## 参考与许可证

参考 [ashhart/Orbit](https://github.com/ashhart/Orbit)，审阅提交 `8440ff243a18fb6cb7f99271cfe21acf4279d271`。
仓库根目录未发现 LICENSE、LICENSE.md、LICENSE.txt 或 COPYING，GitHub 也未提供明确的仓库许可证。
[第三方通知](https://github.com/ashhart/Orbit/blob/main/Orbit/Acknowledgments.txt)及 Packages 中的许可证覆盖各自依赖。
[README](https://github.com/ashhart/Orbit/blob/main/README.md) 提醒核查系统图标及美术资源的使用权限。
因此仅参考交互和信息组织理念，网页样式、线性图标及布局均独立编写。未引入 Orbit 代码、图片、字体、图标或品牌资源。

## 观察与采用

| 参考 | 观察 | HardwareStatus 方案 |
| --- | --- | --- |
| [README 截图](https://github.com/ashhart/Orbit/blob/main/Docs/OrbitBanner.png)、[浅色](https://github.com/ashhart/Orbit/blob/main/Docs/Gallery.png)、[深色](https://github.com/ashhart/Orbit/blob/main/Docs/GalleryDark.png) | 圆角卡片、清晰的名称与次要信息、状态点，导航操作集中 | 使用纯色分层表面、适度圆角、统一图标和状态点，避免背景图片与大面积光效 |
| [文件夹指南](https://github.com/ashhart/Orbit/blob/main/Docs/DashboardFolders.md)、[截图](https://github.com/ashhart/Orbit/blob/main/Docs/FoldersDashboard.png) | 设备可分组、展开，搜索覆盖设备和地址 | 站点分组可折叠，提供名称、IP、网段搜索和客户端及服务筛选 |
| [用户指南](https://github.com/ashhart/Orbit/blob/main/Docs/Guide.md) | 网格与列表切换，点击设备打开详情，布局偏好可保存 | 拓扑、卡片、列表共享投影与对象 ID，保存视图和语言偏好，提供侧边详情 |
| [ActivityBoard.swift](https://github.com/ashhart/Orbit/blob/main/Orbit/Views/ActivityBoard.swift) | 自适应网格、CPU/内存/磁盘紧凑展示，状态和测量时间分开 | 使用三列进度条和数值，保留未知、过期及网络速率语义。方案 A 保留圆环作为对照 |
| [HomeView.swift](https://github.com/ashhart/Orbit/blob/main/Orbit/Views/HomeView.swift)、[ConnectionTile.swift](https://github.com/ashhart/Orbit/blob/main/Orbit/Views/ConnectionTile.swift) | iPad 侧栏与紧凑导航，列表适合较窄空间 | 桌面显示拓扑关系，平板和手机堆叠卡片，列表保持可读 |
| [Design.swift](https://github.com/ashhart/Orbit/blob/main/Orbit/Views/Design.swift)、用户指南的外观章节 | 随系统明暗变化，考虑减少动态效果和对比度 | 提供明暗主题、键盘焦点及减少动态效果支持，延续现有主题切换 |
| [状态指南](https://github.com/ashhart/Orbit/blob/main/Monitoring/README.md) | 在线、未知、过期分别表达 | 复用现有状态判定，备用 WAN 不视为故障，缺失数据不推测 |

## 范围

拓扑保留 Internet、站点及网关、完整客户端与服务的逻辑关系。网关与站点信息合并展示。采集来源由现有投影选择。
不引入 SwiftUI，不改变 Device v2、Registry、认证、持久化及采集协议。
详情抽屉提供快速摘要，完整详情仍通过原有路由打开。

## 对照数据

两套对照页使用同一个只读预览适配器，将用户提供的名称、地址和归属应用到原有合成快照。状态、资源数值、WAN 运营商和摄像头数量均为合成数据。
额外保留无网关、未归属和异常场景，用于检查布局和状态表达。没有连接用户列出的设备。
