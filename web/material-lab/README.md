# HardwareStatus 第三方玻璃材质实验

入口为 `material-lab.html`，也可从「显示设置 → 开发预览 → 材质实验」进入。页面同时展示 Classic、A1、A2、B，使用同一组 Classic 卡片 HTML、尺寸、字体、样式和背景。卡片来自现有预览中的 UDM SE、RS820+、EasyTier；模拟刷新只更新各方案相同的合成 CPU 数值。该页面不修改监控数据或服务端。

## 渲染器来源

| 路径 | 上游精确提交 | 许可证 | 本地使用 |
| --- | --- | --- | --- |
| A1 / A2 | [archisvaze/liquid-glass](https://github.com/archisvaze/liquid-glass/tree/dd9e4acdbd614fa4335e51da0540f3b5e5811296) | MIT | A1 直接提取原始位移与反光贴图函数和 SVG 滤镜顺序；A2 使用原始顶点、片元着色器，去掉 Three.js 包装，改用单个原生 WebGL 上下文绘制三张卡片。加入可选 RGB 色散。 |
| B | [nordify/css-liquid-glass](https://github.com/nordify/css-liquid-glass/tree/25217b2231bcfdedf9e9ea3a08d2cb74b464ab5e) | MIT | 原 TypeScript 渲染器与贴图模块转译为本地 ES 模块，使用原 CSS；只调整模块导入、背景滤镜能力入口及实验参数。合并滤镜可选增加 RGB 色散。 |

版权及许可证保存在 `vendor/*-LICENSE.txt` 和 `../vendor/archisvaze/LICENSE.txt`。A2 着色器由 Dashboard 与实验页共用。运行时不需要 CDN、Three.js 或新框架。此前审阅的 [zeroCoder1/LiquidGlass](https://github.com/zeroCoder1/LiquidGlass/tree/c49a4038eecfe9f14ac26a778018964882ef0fab) 与 [shuding/liquid-glass](https://github.com/shuding/liquid-glass/tree/a2d2e847f793430e3409a52927af815a23f4d372) 也为 MIT；这两项未进入正式材质选项。

## 操作

选择「折射网格」，将模糊、反光、阴影调为 0，再比较折射强度 0 与 1.5。可调整模糊、折射、厚度、反光、透明度、色散及阴影；背景支持内置光影、纯色、本地图片和现有共享背景的只读加载。字体和监控指标由 HTML 绘制，不参与变形。自选本地图片仅在当前页面使用。

Chromium 的 SVG 背景路径经过网格像素验证；Linux WebKit 的 SVG 背景滤镜虽然可以解析，却没有产生位移，因此 A1/B 在未验证的引擎上保守回退 CSS 模糊。A2 在 WebGL 上下文、编译、链接、纹理或绘制失败时回退 Classic。入口中的浏览器特征判断只是选择已验证路径，不能替代实际浏览器像素测试。

## 验收复现

在应用已有的预览服务上访问页面。可选安装 Playwright 和 Pillow 到独立测试环境，然后运行：

```sh
LAB_URL=http://127.0.0.1:24135/material-lab.html \
OUT_DIR=/tmp/hardwarestatus-material-lab-qualification \
node web/material-lab/qualify.cjs
python3 web/material-lab/pixel-diff.py /tmp/hardwarestatus-material-lab-qualification
```

如 Playwright 或 Chrome 位于其他位置，可设置 `PLAYWRIGHT_MODULE`、`CHROME_PATH` 和 `PLAYWRIGHT_BROWSERS_PATH`。脚本记录 Chromium / Linux WebKit 的着色器状态、布局、截图、网格像素、禁用 WebGL 回退和 Chromium 分方案空闲、滚动、合成数据刷新指标。GPU 进程 CPU 时间不是硬件 GPU 利用率；真实 macOS Safari、Windows、Android 和物理 GPU 仍需实机验收。

完整 Dashboard 的验收可运行 `node web/material-lab/qualify-dashboard.cjs`。使用 `LAB_URL` 指定合成数据预览地址，`OUT_DIR` 指定结果目录。脚本比较卡片内部几何，验证拓扑交互、全屏、背景切换和回退，并保存截图及性能指标。
