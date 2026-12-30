# Orbit 对照预览

本目录仅用于界面验收。原始 Preview 继续运行于 `127.0.0.1:24133`，其镜像和数据卷保持原状。

## 对照方式

`review_server.py` 提供两个只读入口，方案 A 使用基线网页，方案 B 使用本分支网页。两个入口从同一个本机 Preview 读取合成数据。
适配器仅在预览响应中应用用户提供的站点、设备、地址与服务归属。它不修改原 Preview 或连接这些设备。
资源指标、状态、WAN 信息和摄像头数据均为合成测试值。对照预览仅展示用户提供的三个站点和物理机，移除合成站点及未归属测试设备。网关 CPU 使用率为预览合成值，内存使用率读取合成 UniFi 系统数据。上游测试场景仍保留边界数据。

访问仅绑定回环和 `192.168.88.13`，来源限制为回环和用户指定的四个网段。跨网段访问依赖现有路由。
如需在另一台机器复现，先准备基线网页、实验网页以及运行中的原始 Preview。

```bash
python3 preview/orbit/review_server.py \
  --original-web /home/a404/codex/hardwarestatus-3.3-orbit-review/baseline/web \
  --orbit-web /home/a404/.codex/worktrees/orbit-ui/hardwarestatus-3.3-dev/web \
  --lan-address 192.168.88.13
```

MQi12 上使用用户级临时服务 `hardwarestatus33-orbit-review.service` 管理对照入口。查看状态和停止服务分别使用

```bash
systemctl --user status hardwarestatus33-orbit-review
systemctl --user stop hardwarestatus33-orbit-review
```

服务停止不会影响原始 Preview。临时服务在系统重启后需要按上述命令或使用 systemd-run 重新启动。

## 浏览器验收

安装 Playwright 并准备 Chromium 后，执行 `node preview/orbit/qualify.mjs`。
可通过 `PLAYWRIGHT_MODULE`、`CHROMIUM_PATH` 和 `REVIEW_EVIDENCE` 指定模块、浏览器及证据目录。
脚本检查布局、连接线、筛选、抽屉、主题、语言、状态更新和视图偏好，保存同尺寸截图及性能数据。

## 恢复原方案

原始 Preview 的提交为 `58be0578efe03f3cc0a5bceee8289fe755dcaeea`，镜像为
`sha256:02f0e724e8bc12e7d1fc1eddbbf785e0c5290f2d68b4625eabeaf3a77bc9c012`。
若原容器仅被停止，可执行 `docker start hardwarestatus33-topology-preview-topology-preview-1`。
原始截图及镜像身份记录见 `/home/a404/codex/hardwarestatus-3.3-review/evidence/`。
容器和镜像仍保留在本机，恢复前应核对上述身份及原数据卷。
