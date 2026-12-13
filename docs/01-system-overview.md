# 01 · 系统总览：X7 Pro 是一台什么样的设备

> 本文是整个文档集的地基。所有事实都标注来源：**【实测】** 来自真机命令/截图/日志；**【静态】** 来自二进制符号、字符串、反编译；**【推断】** 基于以上两者的推理。
> 设备：有道词典笔 X7 Pro，serial `MFB1400010602289`，hostname `YoudaoDictionaryPen-289`。

---

## 1. 一句话画像

X7 Pro = **RK3562（4×Cortex-A53, aarch64） + Linux 5.10.160 + Buildroot + 自研 Falcon UI 引擎（QuickJS + 原生渲染） + 936×280 MIPI-DSI 横屏**。
它不是 Android：没有 Binder、没有 `pm`/`am`/`logcat`/`getprop`、没有 `/dev/fb0`。
它的"应用"是 `.amr` 包（zip）里的 **QuickJS 字节码**，由一个叫 `miniapp` 的原生进程统一加载、渲染、管生命周期。

---

## 2. 硬件与内核

| 项 | 值 | 来源 |
|---|---|---|
| SoC | Rockchip RK3562，4×Cortex-A53 | `/proc/cpuinfo`【实测】 |
| 架构 | aarch64，纯 64 位（无 32 位兼容层需求） | `uname -m`【实测】 |
| 内核 | Linux 5.10.160 #24，aarch64-none-linux-gnu-gcc 10.3.1 编译 | `uname -a`【实测】 |
| RAM | 约 1 GB + 1 GB swap | `free`【实测】 |
| 存储 | eMMC（`/dev/mmcblk0`），多分区 | `mount`/`lsblk`【实测】 |
| 屏幕 | MIPI-DSI，936×280 横屏，rockchip-drm | `modetest -c`（connector 124 DSI-1, mode 280x936）【实测】 |
| 触摸 | Sitronix SPI 触摸，`/dev/input/event4` | `/dev/input/by-path`【实测】 |
| WiFi/BT | bes2600（`/dev/bes2600`） | 驱动节点【实测】 |
| 摄像头 | 主摄 sc2356 @ i2c-5；前置 gc08a8 @ i2c-2 | 驱动/设备树【实测】 |
| 音频 | 外放 aw883x（controlC0），麦克风 pdm-rk817codec（controlC1） | `/proc/asound`【实测】 |
| 安全 | 无 SELinux，CapEff 全能力，adb 直接 root | `getenforce`/`capsh`【实测】 |

---

## 3. 分区与文件系统

```
/             erofs, ro       根文件系统，只读（改不了，只能 bind mount 覆盖）
/oem          erofs, ro       厂商应用区：/oem/YoudaoDictPen/output（主 app 与 libs）、/oem/secondary/...
/usr          erofs, ro       全部原生二进制（miniapp、hal-*、guardian_run ...）
/etc          erofs, ro       配置（/etc/miniapp、/etc/init.d）
/system       erofs, ro       Rockchip 系统区
/vendor       erofs, ro
/userdata     ext4, rw        用户数据 + applog + cfg + shm
/userdisk     ext4, rw        **miniapp 真正的活动区**：/userdisk/secondary/miniapp/data/mini_app/
/udisk        u盘挂载点
/uresource    资源分区
```

【实测】单文件挂载的特殊手法（"配置分区"）：

```
/dev/mmcblk0p11 -> /etc/asound.conf            (erofs,ro)
/dev/mmcblk0p12 -> /usr/bin/bluealsa           (ext4,rw)
/dev/mmcblk0p12 -> /etc/input-event-daemon.conf(ext4,rw)
/dev/mmcblk0p13 -> /etc/hosts                  (ext4,rw)
```

→ **修改 `/etc/input-event-daemon.conf` 这类"只读区文件"时，实际写的是 p12 分区上的那个文件**，
所以可以持久化，不需要 remount 根分区。这是本机最重要的一条系统改造线索。

---

## 4. 启动链路（从上电到桌面）

```
U-Boot → kernel → /sbin/init → /etc/init.d/rcS → S01..S99 脚本
   S01DisableDebugUart  S01systeminit(21KB，最重)  S21mountall.sh
   S22-app-launcher     → freq_adj high; guardian_run runSoundRecord start
   S22syslogd S23klogd S23sysctl S40load_modules S41dhcpcd S49ntp
   S50launcher          → guardian_run_service(): run_uevent_monitor / run_input_event_monitor /
                          runBluez / runBlueAlsa / runBtMgr / runOtaMgr ... 然后 en_swap.sh
   S51meta_check S80dnsmasq S99-auto-reboot S99_run_test_scripts S99collect_panic
   S99crond S99input-event-daemon
```

【实测】`/usr/bin/runDictPen`（由 `guardian_run` 守护）干了这些事：

```sh
APP_PATH=/oem/YoudaoDictPen/output
export LD_LIBRARY_PATH=$APP_PATH/libs:$LD_LIBRARY_PATH:/etc/miniapp/jsapis:/etc/miniapp/messageknife
/usr/bin/switchPartition
/usr/bin/miniapp > /userdata/applog/DictPen_<date>.log 2>&1
```

⚠️ `/usr/bin/runDictPen` 54-80 行有崩溃计数：两次退出间隔 <15s 则 `/tmp/app_crash_count` +1，
`count > 5` 且 SLOT != `_r` 时执行 `update_engine --misc=clear; reboot`。
**做实验时不要连续 kill miniapp 超过 5 次（间隔要 >15s）。**

启动耗时（`dmesg | grep test_start_up_time`，【实测】）：show logo 开始 → initial 1348ms → startup 46ms → preload 5221ms → home 394ms → bootComplete，**总计 ≈7.04s**。
注意：这是「首次/引导（guide）开机 + 全量预置包校验」那一次的耗时；同一台机器**常规开机**的绝对值是 show logo `1.749s` → home start `4.013s` → bootComplete `4.131s`（即 show logo 之后仅 ≈2.38s）【实测】。差异集中在 preload 段（5221ms vs ≈1688ms），原因【推断】是首次开机要安装/校验 39 个预置包。两种情形都记下来，别只拿一个数当基准。完整时序表见 docs/12 §3.1。

---

## 5. 运行时栈（最关键的一张图）

```
┌──────────────────────────────────────────────────────────┐
│ .amr 应用（QuickJS 字节码 .js.bin + 资源 + 可选 .so）      │
│   app.js.bin  → class extends $falcon.App                 │
│   index.js.bin→ class extends $falcon.Page                │
│                  └ this.setRootComponent(Vue组件)          │
│   render() → _c('div',{style:{...}},[...])                │
├──────────────────────────────────────────────────────────┤
│ Falcon JS 框架（js-framework.min.bin / jsfm-nvue.js.bin）  │
│   $falcon.navTo / $page / $npage / env.custom / showToast │
├──────────────────────────────────────────────────────────┤
│ libfalcon.so（10.7MB）  10 个核心类族：                     │
│   FalconStack  FalconApp  FalconPage  JSAms               │
│   JQuick::{WXInstance, ModalWindow, FloatingWindow}       │
│   greenui::{Window, DRMNativeWindow}  VComponent/VNode     │
├──────────────────────────────────────────────────────────┤
│ /usr/bin/miniapp（原生主进程，PID 恒为第一个业务进程）        │
│   socket: /run/miniapp-dbg.socket （调试 CLI 通道）         │
├──────────────────────────────────────────────────────────┤
│ 原生服务：libjsapi_export_core.so / libydhal_*.so /        │
│           libyddal_*.so（业务）/ hal-* 命令行工具            │
├──────────────────────────────────────────────────────────┤
│ Linux 5.10 / DRM / ALSA / input / ubus / dbus             │
└──────────────────────────────────────────────────────────┘
```

关键路径：

| 路径 | 是什么 |
|---|---|
| `/etc/miniapp/` | JS 引擎配置与 jsapi 原生库（`jsapis/libjsapi_export_core.so`、`messageknife/libgetdevicename.so`、`resources/`） |
| `/etc/miniapp/resources/` | `cfg.json`（屏幕/设备/调试开关）、`local_packages.json`、`boot_animation/`、`fonts/`、`framework/` |
| `/oem/YoudaoDictPen/output/` | 主业务 app（ResourceManager/SoundPlayer/SoundRecord + `libs/` 一堆 `libyddal_*` + ASR/TTS/OCR/NMT 模型） |
| `/userdisk/secondary/miniapp/data/mini_app/pkg/<appid>/{a,b}/data` | **已安装的 .amr 解包目录（A/B 双槽）** |
| `/userdata/miniapp/data/mini_app/` | 旧路径/缓存（`cache/lru`、`sharedpreferences`）；桌面排序等偏好也在这里 |
| `/userdata/applog/DictPen_*.log` | 唯一有用的业务日志（stdout/stderr + 框架 Lifecycle 日志） |
| `/userdata/cfg/` | `input-event-daemon.conf`、`sys_config.conf`、`debug.cfg`、`system_info.bin` |
| `/userdata/shm/`、`/dev/shm/` | 跨进程共享内存（录音、拍照） |

---

## 6. 应用模型（和 Android 完全不同的地方）

| 概念 | Android | X7 Pro |
|---|---|---|
| 安装包 | .apk（zip + dex） | **.amr（zip + QuickJS 字节码 + 可选 arm64 so）** |
| 代码 | Java/Kotlin → dex | JS → `qjsc` → `.js.bin`（QuickJS 2020-07-05 字节码，**未加密**） |
| 签名 | v1/v2/v3 强校验 | `manifest.cert` 表（md5+size）；**空 cert 也能装**（实测） |
| 界面 | View/Compose | VDOM（`_c/_vm._v`）+ **原生渲染**，不是 WebView |
| 布局 | XML/Compose | **只有 flex**（flexDirection/justifyContent/alignItems…），**没有 block/absolute 流式** |
| 样式 | XML/CSS | **必须内联 style 对象**；类名映射在官方 .vue 工具链编译期完成，运行时不做 |
| 生命周期 | Activity/Fragment | `$falcon.App` + `$falcon.Page`，`onLoad/onShow/onHide/onUnload` |
| 进程 | 每 app 一进程 | **所有 app 同一个 miniapp 进程**，各 app 一个 JSContext |
| 通信 | Binder/AIDL | ubus（4 个 uevent 对象）+ 共享内存 + dbus（BlueZ） |
| 调试 | adb/logcat | `miniapp_cli`（socket） + `/userdata/applog` |

详见 docs/02（包格式）、docs/03（桌面与卡片）、docs/04（JS API）、docs/10（开发指南）。

---

## 7. 进程与守护

【实测】`ps` 关键进程：

```
/usr/bin/miniapp                  ← 主 UI + 所有 app（所有 .amr 都跑在它里面）
/usr/bin/guardian_run <cmd>       ← 万能守护（每个子进程一个 guardian_run 实例）
/usr/bin/CaptureFrame             ← 摄像头抓图
/oem/.../SoundPlayer / SoundRecord← 音频
/usr/bin/sysconfig-manager <serial> OVERHEAD_Y02-1_SKU_CHN_PLUS
/usr/bin/input-event-daemon -v    ← 按键/触摸/空闲状态机（SIGUSR1 = 重载配置）
/usr/bin/input_subsytem_monitor
/usr/bin/ubusd  /usr/bin/dbus-daemon
wpa_supplicant / wifi-manager 1 / bt-manager 0 / bluealsa / bluetoothd / ota_mgr / mtp-server / adbd
rkaiq_3A_server                   ← 摄像头 ISP
```

`S50launcher` 的 `stop()` 会杀掉上面几乎所有进程 —— 重启整条业务链的正确方式是
`/etc/init.d/S50launcher restart`（而不是乱 kill）。

---

## 8. 安全边界与"可以做 / 不要做"

| 可以做（可逆） | 不要做（不可逆或高风险） |
|---|---|
| 安装/卸载自己的 .amr（`miniapp_cli install/uninstall`） | `cat /sys/sitronix_ts_attrs/*`（除 `sticinfo`）→ 触摸驱动异常 |
| 改 `/userdata`、`/userdisk` 下任意文件（先备份） | `echo ... > /dev/bes2600` → WiFi/BT 状态机异常 |
| 改 `/etc/input-event-daemon.conf`（实际落在 p12 可写分区，先 `cp` 备份） | `echo ... > /tmp/.screen_state` → 屏幕状态机错乱 |
| bind mount 覆盖 `/etc/miniapp/resources/` 下资源（需备份+重启恢复） | 向 `/dev/shm/cam_ctrlmsg_*` 乱写 → 触发摄像头 |
| `hal-screen on/set/keep`、`send_event`、`miniapp_cli injectKey` | `devmem 0xff080018 32 0x110000` → 关闭调试串口，**不可逆** |
| 重启 `S50launcher` / `kill -9 miniapp` 单次（间隔 >15s） | 连续 kill miniapp 6 次 → 触发 `update_engine --misc=clear; reboot` |

**一切修改前先备份**，推荐目录：`/userdata/backup_x7/<日期>/`。回滚脚本模板见 docs/08。

---

## 9. 文档地图

| 文档 | 内容 |
|---|---|
| docs/01（本文） | 系统总览、分区、启动链、运行时栈、进程、安全边界 |
| docs/02-package-format-and-install.md | .amr 结构、manifest schema、cert、安装/启动/卸载全流程 |
| docs/03-desktop-and-card-system.md | 桌面 app 结构、主题、卡片、图标排序、改桌面样式的可逆方法 |
| docs/04-jsapi-reference.md | `$falcon`/`$page`/`$npage` API、原生 jsapi 符号、服务注册、生命周期 |
| docs/05-keys-power-and-display.md | 按键链路、电源键 toggle、Home 键、input-event-daemon 逐行、屏幕状态机、背光 |
| docs/06-boot-animation.md | `showBootLogoAnimation` 逆向、22 帧 bmp、三个 logo 优先级、替换方案 |
| docs/07-native-hal-and-tools.md | `hal-*` 全家桶、设备节点表、音频、ubus/dbus、guardian 体系 |
| docs/08-toolchain-and-workflow.md | qjsc 编译链、.amr 打包、安装部署、调试与截图、回滚 |
| docs/09-island-and-floating-window.md | **灵动岛实战**：`<modal system="true">` 浮层，已真机验证 |
| docs/10-developer-guide.md | 从 0 写一个能上桌面的 app：完整代码 + 踩坑清单 |

---

*本文由 lead 撰写；事实核验时间 2026-11-27 20:0x，设备固件版本 otaVersion=4.34.0，桌面 app 版本 2.34.0。*
