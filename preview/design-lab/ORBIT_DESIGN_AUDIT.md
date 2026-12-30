# Orbit 材质参考审计

## 参考内容

本轮检查了 [Orbit](https://github.com/ashhart/Orbit) 的 README、[设备网格截图](https://github.com/ashhart/Orbit/blob/8e740ebdfa4ca65424cb402cfc8799c094ebd63d/Docs/Gallery.png)、[用户指南](https://github.com/ashhart/Orbit/blob/8e740ebdfa4ca65424cb402cfc8799c094ebd63d/Docs/Guide.md)及 [Design.swift](https://github.com/ashhart/Orbit/blob/8e740ebdfa4ca65424cb402cfc8799c094ebd63d/Orbit/Views/Design.swift)、[ConnectionTile.swift](https://github.com/ashhart/Orbit/blob/8e740ebdfa4ca65424cb402cfc8799c094ebd63d/Orbit/Views/ConnectionTile.swift)。检查时的上游提交为 `8e740ebdfa4ca65424cb402cfc8799c094ebd63d`。

截图中的背景光影会透过卡片呈现，圆角和渐变边缘使卡片与背景分层。源码在支持的系统上使用原生玻璃效果，在其他系统上使用系统材质及描边。指南也说明了降低透明度和提高对比度时的替代显示方式。

## 授权与实现

[根目录许可证](https://github.com/ashhart/Orbit/blob/8e740ebdfa4ca65424cb402cfc8799c094ebd63d/LICENSE)为 MIT。README 明确指出第三方软件及美术资源保留各自条款。本项目没有复制 Orbit 源码、截图、壁纸、图标或品牌资产。

HardwareStatus 使用共享的 Classic 卡片结构。Liquid Glass 以独立 CSS 实现背景模糊、饱和度、渐变边缘及内外阴影，并提供 Subtle、Balanced、Crystal 三档。原生光学折射不在此实现中。可选光影背景由项目内的生成脚本独立生成，供所有方案使用。
