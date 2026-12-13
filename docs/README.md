# 有道词典笔 X7 Pro · SDK 与逆向文档集

> 目标设备：X7 Pro（RK3562 / aarch64 / Linux 5.10.160 / Buildroot / Falcon+QuickJS / 936×280）
> 全部结论来自真机逆向实测：serial `MFB1400010602289`，固件 otaVersion 4.34.0。
> 官方未公开 SDK；这里的工具链（qjsc 编译器、打包器、部署器、反编译器）全部自建并已跑通。

---

## 快速开始（3 条命令）

```powershell
cd sdk
python -m x7sdk.cli build templates\island -o ..\_out\island.amr
python -m x7sdk.cli install ..\_out\island.amr --start
python -m x7sdk.cli shot ..\_out\shot.png
```

---

## 文档地图

| # | 文档 | 内容 | 规模 |
|---|---|---|---|
| 01 | [系统总览](01-system-overview.md) | 硬件、分区、启动链、运行时栈、进程、安全边界 | 13 KB |
| 02 | [包格式与安装](02-package-format-and-install.md) | .amr 结构、manifest schema、cert 非强制、安装/启动/卸载、A/B 双槽 | 72 KB |
| 03 | [桌面与卡片系统](03-desktop-and-card-system.md) | 桌面 app 结构、主题、卡片、图标排序、改样式方案 | 55 KB |
| 04 | [接口参考](04-jsapi-reference.md) | $falcon/$page/$npage、JSAPI 三层库、Manager 范式、Service、生命周期、API 清单 | 64 KB |
| 05 | [按键·电源·显示](05-keys-power-and-display.md) | 10 个 input 设备、电源键/Home 键链路、daemon 逐行、屏幕状态机与亮度映射 | 56 KB |
| 06 | [开机动画](06-boot-animation.md) | showBootLogoAnimation、22 帧 BGRA、三个 logo 优先级、时序、bind mount 替换 | 59 KB |
| 07 | [原生 HAL 与工具](07-native-hal-and-tools.md) | hal-* 全家桶（19 个）、设备节点、ydubus 32 个 topic、守护体系 | 83 KB |
| 08 | [工具链与工作流](08-toolchain-and-workflow.md) | qjsc 编译、.amr 打包、部署、调试、回滚 | 11 KB |
| 09 | [灵动岛与浮层](09-island-and-floating-window.md) | `<modal system="true">` 真机验证、后台刷新、四种常驻方案 | 12 KB |
| 10 | [开发者指南](10-developer-guide.md) | 从 0 到上桌面：代码、生命周期、12 条排错表、发布检查清单 | 11 KB |
| 11 | [刷新率与 60Hz](11-refresh-rate-and-60hz.md) | DSI mode 60.14Hz、PenChat 的 30/60 降级策略、miniapp 帧预算 | 4 KB |
| 12 | [桌面接管·电源·调试](12-launcher-power-and-debugging.md) | packages.json category=HOME 换桌面、崩溃计数与抗砖、空闲/休眠/关机链路、kmsgrab 抓屏、CLI 四个坑 | 18 KB |
| 13 | [序列号·电源键·关机重启·miniapp](13-device-info-power-and-miniapp.md) | SN 的 4 个来源与 systemInfo 实测返回值、电源键事件与注册时机、powerOff/reboot、ADB 重启失联根因与开机自启、开发调试速查 | 11 KB |
| 14 | [笔头扫描·扫描灯·开机动画·开机流程](14-pen-scan-led-boot-and-startup.md) | key 134 链路、4 个无效开关、EVIOCGRAB 真关扫描、LED GPIO 映射、BMP 格式/BGRA/替换/reload、inittab→S01/S22/S50/S99 | 23 KB |
| 15 | [安全持久化：ADB 自启与 A/B 首帧](15-safe-persistence-ab-slots.md) | S99 ADB 钩子的安全边界、A/B rootfs 布局、update_engine 槽元数据、首帧 logo 的唯一可逆路径与风险 | 6 KB |
| 16 | [显示栈与 Linux 桌面可行性](16-display-stack-and-desktop-feasibility.md) | 厂商桌面为何是 miniapp、DRM/输入归属、Buildroot 只读 rootfs、无 /home、Ubuntu 桌面为何不可行、六条替代路线 | 9 KB |

## SDK 代码

```
sdk/
├─ x7sdk/          Python SDK：config / qjs / amr / deploy / cli
├─ tools/          qjsc.exe + 反编译工具链 + x7_scan_off.sh / x7_boot_assets.sh / make_boot_bmp.py / x7_adb_autostart_*.py
├─ templates/
│  ├─ hello/       最小可运行 app（计数器，已验证）
│  ├─ island/      灵动岛浮层 demo（已验证，appid 8099000000000002）
│  └─ sysinfo/     设备信息探针（SN/API/按键实测，已验证，appid 8099000000000013）
└─ README.md       命令速查
```

## 三条硬规则（写错就黑屏）

1. 页面模块 default export 必须是 `class extends $falcon.Page`，并在 `onLoad` 里 `this.setRootComponent(组件)`。
2. 样式必须**内联**：运行时不会把 `staticClass` 解析成组件 `style` 映射表（`size(style)=0` → 全黑）。
3. `.js` 必须预编译成 `.js.bin`（QuickJS 2020-07-05 字节码，不带 bignum），源码不进包。

## 四条设备事实

1. 所有 app 跑在**同一个** `miniapp` 进程里；装到 `/userdisk/secondary/miniapp/data/mini_app/pkg/<appid>/{a,b}/`（A/B 双槽）。
2. 调试走 `miniapp_cli`（`/run/miniapp-dbg.socket`）；socket 挂了会**假成功（exit 0）**。
3. 连续 kill `miniapp` 超过 5 次（间隔 <15s）会触发 `update_engine --misc=clear; reboot`（这是「变砖」的唯一已知路径，见 docs/12 §2.4）。
4. 系统桌面 = `packages.json` 里 `category == HOME` 的那个 app；HOME 缺失或渲染失败时引擎**只黑屏、不进恢复模式**（docs/12 §2）。

## 已验证的成果

| 成果 | 证据 |
|---|---|
| 端到端工具链（写 JS → 编译 → 打包 → 装 → 启动 → 截图） | `artifacts/island.amr` / `hello.amr` 可复现；早期截图 `hello.png` 原始文件已丢失，用 `sdk/templates/hello` 重建 |
| 灵动岛浮层（跨 app 悬浮、app 暂停后仍每秒刷新） | `../artifacts/island1.png`、`../artifacts/ov1.png`、`../artifacts/t1.png`、`../artifacts/t2.png` |
| 黑屏根因定位（内联样式） | A/B 对照图 `h_mixed.png` 原始文件已丢失；结论与复现步骤见 `10-developer-guide.md` 排错表 |
| 可卸载的示例 app | `8099000000000001`（Hello）、`8099000000000002`（Island）、`8099000000000013`（sysinfo） |
| 设备身份/API 真机实测 | `artifacts/sysinfo.png`（SN/API 返回值/电源 API 类型） |
| 笔头扫描真禁用 | `artifacts/scan-page.png`（触发后的扫描页）+ docs/14 §1.3 的 EVIOCGRAB 实测 |
| 开机图 BGRA 判据 | `artifacts/boot-bgra-compare.png`（RGBA 解成橙色 vs BGRA 解成蓝色） |
| 开机图替换 | `sdk/tools/x7_boot_assets.sh` 的 bind mount + `reload` 真机重放（docs/14 §3.4） |

## 脚本

- `docs/scripts/install-boot-animation.sh` —— 早期 bind mount 草稿；真机请用 `sdk/tools/x7_boot_assets.sh`
- `sdk/tools/x7_scan_off.sh` + `x7_scan_grab.pl` —— 用 EVIOCGRAB 真关/恢复笔头扫描（start/stop/status）
- `sdk/tools/x7_boot_assets.sh` —— 开机 logo/动画 bind mount（install/reload/uninstall/status）
- `sdk/tools/make_boot_bmp.py` —— 横屏 936×280 图 → 936×288 BGRA 裸 buffer
- `sdk/tools/x7_adb_autostart_enable.py` —— Windows 本机运行：启用开机自启 ADB（自动找 adb、备份、`sh -n` 校验、幂等）
- `sdk/tools/x7_adb_autostart_restore.py` —— 恢复系统默认：删自启块，默认同时关闭当前 ADB；`--keep-current` 只删持久化
- `sdk/tools/enable_adb_on_boot.sh` —— 设备端 shell 版：把 ADB 自启插到 `skip_login.sh` 的 while 之前（带备份/幂等/语法校验）
- `tools/make_boot_frames.py` —— 生成/转换 936×288 BGRA 帧序列（整屏输入版）

---

*初版 2026-11-27；最近修订 2026-12-13（新增 16：显示栈与 Linux 桌面可行性；厂商桌面/miniapp/DRM 实测、只读 rootfs 与无 /home、Ubuntu 桌面不可行性；详见 [CHANGELOG](../CHANGELOG.md)）。所有设备改动均可回滚，备份约定见 [08 §7](08-toolchain-and-workflow.md)。*
