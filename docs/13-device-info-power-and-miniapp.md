# 13 · 设备序列号、电源键、关机重启与 miniapp 开发（真机实测）

> 本篇是 **app 开发向** 的实操文档：怎么在第三方 miniapp 里拿到设备身份、怎么监听电源键、怎么调用关机/重启，以及重启后 ADB 的实测行为与恢复手段。
> 真机：X7 Pro（YDPX7-6，Y02-1 平台，固件 4.34.0），serial `MFB1400010602289`。
> 所有返回值均为 2026-12-07 在本机运行 `templates/sysinfo` 探针 app（appid `8099000000000013`）实测所得；证据截图 `artifacts/sysinfo.png`，原始日志 `/userdata/applog/DictPen_20261207_113622.log`。

---

## 1. 设备序列号（SN）到底存在哪

同一台机器上 SN 有 4 个可读来源，值完全一致：

| # | 来源 | 读法 | 值 |
|---|---|---|---|
| 1 | `/userdata/cfg/sys_config.conf` 首行 | `adb shell "head -1 /userdata/cfg/sys_config.conf"` | `dev_sn=MFB1400010602289` |
| 2 | vendor_storage 分区 | `adb shell "vendor_storage -r VENDOR_SN_ID"` | `VENDOR_SN_ID: MFB1400010602289` |
| 3 | `/userdata/cfg/system_info.bin`（400B 定长结构） | 偏移 `0x16` 起是 SN 字符串 | `MFB1400010602289` |
| 4 | USB gadget 序列号 | `adb shell "cat /sys/kernel/config/usb_gadget/rockchip/strings/0x409/serialnumber"` | 当前 = SN（开机时由 `/usr/bin/S98usbdevice` 从 `vendor_storage` 读出后写入） |

`system_info.bin` 的结构（按字节偏移，供需要直接解析的场合）：

| 偏移 | 内容 | 本机值 |
|---|---|---|
| `0x16` | SN | `MFB1400010602289` |
| `0x27` | 设备名 | `YDPX7-6` |
| `0x3A` | 固件版本 | `4.34.0` |
| `0x76` | SKU | `OVERHEAD_Y02-1_SKU_CHN_PLUS` |
| `0xBC` | 内核串 | `Linux 5.10.160` |
| `0xF6` | 屏幕 | `936*280` |
| `0x11D` | UUID（32 hex，无连字符） | `c40111434731303531b3dc818bbe7c00` |

另外 `/proc/cpuinfo` 里的 `Serial` 是 **SoC 唯一 ID**（本机 `b9f85f85a3c58b9c`），不是产品 SN；它不随刷机改变，适合做硬件指纹。

### 1.1 app 里怎么取（推荐）

`systemInfo` 模块的 default export 是**类**，不是实例；必须 `new`：

```js
import systemInfo from "systemInfo";
const info = new systemInfo.SystemInfo();

const sn   = info.getSNInfo();        // "MFB1400010602289"（string）
const uuid = info.getUUIDInfo();      // "c40111434731303531b3dc818bbe7c00"
const sku  = info.getDeviceSKUInfo(); // "OVERHEAD_Y02-1_SKU_CHN_PLUS"
```

### 1.2 systemInfo 运行时方法全表（2026-12-07 实测）

| 方法 | 返回类型 | 本机实测值/说明 |
|---|---|---|
| `getSNInfo()` | string | `MFB1400010602289` |
| `getUUIDInfo()` | string | `c40111434731303531b3dc818bbe7c00` |
| `getDeviceName()` | string | `YDPX7-6` |
| `getDeviceType()` | string | `YDPX7-6 CHN PLUS` |
| `getDeviceSKUInfo()` | string | `OVERHEAD_Y02-1_SKU_CHN_PLUS` |
| `getSKU()` | number | `0` |
| `getSKUSerial()` | number | `36` |
| `getSKUCfg()` | number | `4` |
| `getVersion()` | string | `4.34.0` |
| `getMacInfo()` | string | `60:7D:09:CB:95:AB` |
| `getSystemFlashSize()` | number | `65536`（MB，即 64GB） |
| `getAvailableSpace()` | number | `43905`（MB） |
| `getStorageInfo()` | object | `{"totalSpace":64,"firmware":10276,"resource":6816,"user":4539,"available":43905}` |
| `getSystemTime()` | string | `20:26`（HH:MM） |
| `getHandedness()` | bool | `false`（右手？） |
| `getAdbEnable()` | bool | `true`（反映**当前** `/tmp/.usb_config`，不是持久设置） |
| `getCompanyMainBody()` | string | `beijing` |
| `getCommonParams()` | object | 见下 |
| `getNetCodeId()` | number | `-1`（无 4G） |
| `getCmei()` | number | `-1` |
| `getCMCCSN()` | string | `""` |
| `getShakeControlScanModeEnabled()` | bool | 未单独取值 |
| `getSwitchScanModeEnabled()` | bool | 未单独取值 |

`getCommonParams()` 返回的就是 App 请求云端时用的公共参数，做埋点/上报可以直接复用：

```json
{
  "product": "dictpen",
  "appVersion": "4.34.0",
  "client": "y02-1",
  "deviceSn": "MFB1400010602289",
  "mid": "Linux5.10.160",
  "screen": "936x280",
  "model": "YDPX7-6",
  "imei": "MFB1400010602289",
  "deviceSku": "OVERHEAD_Y02-1_SKU_CHN_PLUS"
}
```

其余方法：`feedWatchdog()`、`closeBootLogo()`、`setHandedness(bool)`、`updateCurrentSystemTime()`、`setAdbEnable(bool)`（见 §5）。

> **纠错**：旧文档把 `getPlatform`、`isThirdParty`、`isAIPro`、`isLowMemoryPlatform` 归到 systemInfo。实测 `getPlatform`/`isThirdParty`/`isLowMemoryPlatform` 在 `global` 模块上；在 systemInfo 实例上调用会得到 `NO_FN`。

---

## 2. 电源键：app 里怎么监听

### 2.1 模块与事件对象

```js
import buttonEvent from "buttonEvent";
const be = new buttonEvent.ButtonEvent();
```

`ButtonEvent` 实例上挂着几十个事件对象（每个都有 `.on(cb)` / `.off(cb)`），电源键相关的是：

```
powerButtonPress   按下瞬间
powerButtonRelese  松开（注意拼写是 Relese，少一个 a）
powerButtonClick   单击（短按）
powerButtonLongPress 长按
powerButtonDoubleClick 双击
```

其余同类事件命名规律一致：`homeButton*`、`headButton*`、`playButton*`、`backButton*`、`forwardButton*`、`volumeUpButton*`、`volumeDownButton*`、`headCameraPreviewButton*`，另有 `hallTop`/`hallBottom`/`rotaryTurn`/`bottomSwipeBackEvent`。

### 2.2 注册时机（踩过的坑）

**必须在页面组件的 `created()` 里注册**，不能在 `Page.onLoad` 里 `setRootComponent` 之前注册——实测前者不触发，后者正常。

```js
// index.js
class Comp extends VueComponent {
  created() {
    this.be = new buttonEvent.ButtonEvent();
    this.be.powerButtonPress.on(() => console.error("[app] power press"));
    this.be.powerButtonClick.on(() => console.error("[app] power click"));
  }
  render() { /* ... */ }
}

export default class Page extends $falcon.Page {
  onLoad() { this.setRootComponent(Comp); }
}
```

探针日志（同一秒内，事件顺序稳定）：

```
20:26:25.947 ERROR ... [probe-key] powerButtonPress fired
20:26:26.750 ERROR ... [probe-key] powerButtonClick fired
```

同时系统侧打印 `[YButtonEventModule][onPowerButtonClick]`——说明 native 先处理屏幕 toggle，再把事件回调给 JS。

### 2.3 注意：短按会切屏

短按电源键的语义在 native 层就完成了（亮↔灭背光），app 只是“旁听”。所以：

- 不要指望在 `powerButtonPress` 里阻止切屏；
- 屏幕熄灭时普通按键会被丢弃，只有 Power/Home 能唤醒（见 docs/05 §4.1）；
- 需要“保持亮屏”用 `global.keepScreenOn()` / `startAlwaysScreenOn()`。

### 2.4 长按：会进入关机页，别在调试时注入

桌面 app 把 `powerButtonLongPress` 绑到 `gotoPowerOff(true)`：关闭所有 app → 显示“滑动来关机/重启”页。该页 mounted 后还有 3 秒定时器把提示改成“正在关机”并调用 `powerOff()`（docs/05 §6.4）。**长按注入极易直接关机**，调试阶段不要做；要测只能接受失联。

---

## 3. 关机 / 重启 API

`global` 模块同样是“default export 是类”：

```js
import global from "global";
const g = new global.Global();

g.powerOff();        // 关机（走 YSystemInfoModule::powerOff → HAL）
g.reboot();          // 重启
g.rebootRecovery();  // 重启进 recovery
```

实测 `typeof g.powerOff === "function"`、`typeof g.reboot === "function"`（见截图 `powerOff: function / reboot: function`）。

调用链（反编译 + 日志）：

```
JS g.powerOff()
  -> JSGlobalProxy::powerOff
  -> YSystemInfoModule::powerOff
  -> HAL（libydhal_devices：power_off / set_power_off）
  -> /bin/system_power_off（或直接 poweroff）
```

`/usr/bin/system_power_off` 不是立即关：它先检查 OTA 升级、`/tmp/mp3playing`、`/tmp/miniapp_downloading`、`/tmp/in_call`、USB 充电等状态；忙则每 60 秒复查并 `SIGUSR1` 重置 idle，空闲才写 `/userdata/syslog/poweroff.log` 然后 `poweroff`。所以“调了 powerOff 没立刻关”是正常的。

**本轮没有真的执行 powerOff/reboot**：执行即失联（见 §4），无法继续调试。API 的存在性、类型、调用链已确认；真机断电行为留给有串口/自动恢复手段时验证。

其他常用的 Global 方法（实测存在）：

| 方法 | 用途 |
|---|---|
| `screenOnOff(bool)` / `getScreenState()` | 屏幕开关/状态 |
| `setBrightness(n)` / `getBrightness()` | 亮度 |
| `keepScreenOn()` / `startAlwaysScreenOn()` / `stopAlwaysScreenOn()` | 常亮 |
| `showToast(text)` | 全局 toast |
| `showSystemDialog(...)` | 系统弹窗 |
| `execShell(cmd)` | 执行 shell（能力大，慎用） |
| `restartMiniapp()` | 重启 miniapp 进程 |
| `getPlatform()` / `isThirdParty()` / `isLowMemoryPlatform()` | 平台判断（本机：`unknown` / `false`） |
| `fileExists` / `createFile` / `createDirectory` / `md5sum` / `getDirectorySize` | 文件工具 |
| `getEnvValue` / `getSelfEnvValue` | 环境变量 |
| `sendHomeStartSignal` / `sendExitAppSignal` | 桌面/退出信号 |

> 完整方法表可用探针 app 的 `protoNames()` 重新打印（`templates/sysinfo/index.js`）。

---

## 4. 重启后 ADB 消失：根因与恢复

### 4.1 根因

USB gadget 由 `/usr/bin/S98usbdevice` 在开机时按 **`/tmp/.usb_config`** 组装；该文件不存在时从 **`/etc/init.d/.usb_config`** 复制。而设备上 `/etc/init.d/.usb_config` 只有一行：

```
usb_mtp_en
```

`/` 是 erofs 只读，改不了这个文件。于是每次重启只枚举 MTP（+ WinUSB），`adbd` 不启动，ADB 消失。

当前之所以能连，是因为本次开机后有人往 `/tmp/.usb_config` 追加了 `usb_adb_en` 并重启了 gadget：

```
usb_mtp_en
usb_adb_en
```

**关键事实：`/tmp` 是 tmpfs，重启即清空。** `systemInfo.setAdbEnable(true)` 也只是执行等价于

```sh
grep usb_adb_en /tmp/.usb_config || echo usb_adb_en >> /tmp/.usb_config
/usr/bin/S98usbdevice restart
```

的临时操作（字符串来自 `libydhal_base.so`），**不持久化**。

> 2026-12-12 20:09:51 的真实重启验证了这一点：重启后 ADB 确实不在，是用户随后在**设置里手动打开 ADB**（20:10:14）才恢复的。日志里同秒出现的 `SystemInfo.setAdbEnable` 就是这次手动操作，**不是开机自动调用**；不要据此推断“重启后 ADB 会自动回来”。

### 4.2 已经失联了怎么救（下一次开机）

前提：能通过串口/其他方式拿到 shell，或重新烧录。仅靠 USB 不行——因为 ADB 根本没起来。可选：

1. 用 MTP 把脚本放进设备？MTP 只暴露媒体目录，不能执行；
2. 串口登录后执行：
   ```sh
   echo usb_adb_en >> /tmp/.usb_config
   /usr/bin/S98usbdevice restart
   ```
3. 或改持久化钩子（见 4.3）后重启。

### 4.3 让 ADB 开机自启（已真机重启验证）

开机脚本 `/etc/init.d/S99_run_test_scripts` 会在 S98 之后后台执行 `/userdisk/skip_re/skip_login.sh`。该脚本可写（ext4），但**末尾是一个死循环**：

```sh
while true; do
  /bin/touch /tmp/.adb_auth_verified
  sleep 3
done &
```

所以“在文件末尾 append”永远不会执行。必须在 `while` **之前**插入，例如放在启动 dropbear 之后：

```sh
# x7-adb-autostart: S99 晚于 S98，重启 gadget 重新枚举 ADB
if ! grep -q '^usb_adb_en' /tmp/.usb_config 2>/dev/null; then
  echo usb_adb_en >> /tmp/.usb_config
  /usr/bin/S98usbdevice restart
fi
```

Windows 本机推荐两个 Python 工具（无注释、自动找 `System\adb.exe`）：

```powershell
python sdk\tools\x7_adb_autostart_enable.py
python sdk\tools\x7_adb_autostart_restore.py --keep-current
```

设备端 shell 脚本 `sdk/tools/enable_adb_on_boot.sh` 仍然可用：自动备份、幂等插入、只插一次。用法：

```powershell
adb shell "mkdir -p /userdata/tmp_x7"
adb push sdk\tools\enable_adb_on_boot.sh /userdata/tmp_x7/
adb shell "sh /userdata/tmp_x7/enable_adb_on_boot.sh"
```

脚本只改 `/userdisk/skip_re/skip_login.sh`，**不会立刻重启**；下次重启才会生效（Python enable 的 `--now` 才会立刻启用）。**生效前务必确认脚本语法**（设备上 `sh -n` 检查），否则可能连 MTP 都受影响（概率低，但要有串口兜底）。

> 2026-12-12 20:34 已在真机安装：备份为 `/userdisk/skip_re/skip_login.sh.bak.20261212203433`，`sh -n` 通过。用户随后重启验证：**ADB 在 S99 后自动出现，钩子生效**。

> S99 晚于 S98；这个钩子的意义是**不依赖设置里手动打开 ADB**，开机自动把 `usb_adb_en` 加回去。`/tmp` 每次重启都是空的，所以必须每次开机重新写。安全边界、备份/回退与“为什么它改不了首帧 logo”见 [15-safe-persistence-ab-slots.md](15-safe-persistence-ab-slots.md)。

### 4.4 不想冒险时的替代后路

- `dropbear` 已在跑（`/usr/sbin/dropbear -R`），但本机 `wlan0` 未关联 WiFi，无法远程；配好 WiFi 后可作为 ADB 之外的 SSH 后路。
- `/userdata/bin/adb_auth.sh` 是此前为免密 ADB 放的假验证脚本（`touch /tmp/.adb_auth_verified`），不要删。

---

## 5. miniapp 开发与调试速查

### 5.1 最小工作流

```powershell
cd X7P_SDK\sdk
python -m x7sdk.cli toolchain
python -m x7sdk.cli build templates\sysinfo -o ..\_out\sysinfo.amr
python -m x7sdk.cli install ..\_out\sysinfo.amr
python -m x7sdk.cli start 8099000000000013 --page index
python -m x7sdk.cli shot ..\_out\sysinfo.png
python -m x7sdk.cli log -g probe -n 60
```

- `start` 的页码参数是 `--page index`（不是 `index`，也不是 `--index`）。
- 重装同一 appid 前先 `adb shell "/usr/bin/miniapp_cli uninstall <appid>"`，否则可能复用旧页面、`onLoad` 不重跑。
- 所有 app 共用一个 `miniapp` 进程；`console.error` 才进 `/userdata/applog/DictPen_<date>_<time>.log`，`console.log` 只对系统 app 转发。

### 5.2 裸导入（`import x from "systemInfo"`）是怎么编译的

QuickJS 2020-07-05 的 `qjsc` 把模块名当**文件名**，不会补 `.js`。直接在临时目录编译会报找不到 `systemInfo`。`x7sdk.qjs.compile_js` 的处理：

1. 正则扫描源码里的裸导入；
2. 在临时目录为每个裸模块写一个**无扩展名**的空 stub：`export default {};`；
3. 以临时目录为 cwd 调 `qjsc`；
4. 从生成的 C 里取**最后一个** `uint8_t` 数组（主模块；stub 的数组在前）。

所以包内只有真正的页面/应用代码，stub 不会进包。这是本轮对 SDK 的关键修复，之前 `sysinfo` 模板编译不过就是缺这一步。

### 5.3 页面硬规则（再强调）

1. 页面模块 default export 必须是 `class extends $falcon.Page`，并在 `onLoad` 里 `setRootComponent`；
2. 样式必须内联（`{style:{...}}`），不要用 class 映射；
3. 布局只有 flex；
4. `.js` 必须编译成 `.js.bin`；
5. `.amr` 就是 ZIP，空 `cert` 可装；
6. 不要 import 别家 app 的私有模块。

### 5.4 探针模板

`sdk/templates/sysinfo/` 是一个可直接改的“设备信息页”：

- 屏显 10 行：SN / SKUSerial / UUID / DeviceSKU / SKU / Name / Type / Version / Platform / ThirdParty；
- 右侧显示 `powerOff`/`reboot` 的 `typeof` 与已发现模块数；
- 完整方法表、所有 getter 返回值、按键事件全部 `console.error` 到日志。

把 `appid` 改掉即可作为自己 app 的起点。

---

## 6. 真机验证记录（可复现）

| 时间 | 操作 | 结果 |
|---|---|---|
| 20:26:25.947 | `send_event rk8xx_pwrkey press` | app 收到 `powerButtonPress` |
| 20:26:26.750 | `send_event rk8xx_pwrkey release` | app 收到 `powerButtonClick`；系统同时 `[onPowerButtonClick]` |
| 20:26:47 | 探针读取所有 systemInfo getter | 值见 §1.2 |
| 20:27 | `build` + `install` + `start` | `{"ret":0}`，936×280 渲染正常，截图 `artifacts/sysinfo.png` |
| 20:33:47 | 重新 `build` + `install` + `start`（包 9031 B） | 全部 getter 复测值与 §1.2 一致；截图 SHA256 与 20:27 完全相同 |

未做：真实长按、真实 `powerOff()`/`reboot()` API 调用。已观察：2026-12-12 20:09:51 用户真实整机重启一次，重启后 ADB 消失，需在设置里手动打开；见 §4.1。

---

## 7. 一句话结论

- **SN**：`new systemInfo.SystemInfo().getSNInfo()`，或读 `sys_config.conf` 的 `dev_sn`；两条路值一致。
- **电源键**：`new buttonEvent.ButtonEvent()`，在组件 `created()` 里 `.on`；短按会切屏，长按会进关机页。
- **关机/重启**：`new global.Global().powerOff()/reboot()`；内部先走 `system_power_off` 的状态检查。
- **ADB**：只在 `/tmp/.usb_config` 有 `usb_adb_en` 时存在，重启必失；重启后可在设置里手动打开，或改 `skip_login.sh` 的 `while` 之前实现开机自启。
