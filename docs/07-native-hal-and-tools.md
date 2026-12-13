# 07 X7 Pro 原生 HAL、命令行工具与底层节点手册

> 适用设备：X7 Pro（有道词典笔，Rockchip RK3562S，aarch64，Buildroot + Linux 5.10.160，无 Android、无 X11/Wayland）
> 文档版本：v1（骨架 + 已确认内容，持续补全）  写作日期：2026-11-27
> 工作区：`C:/Users/Administrator/Desktop/System`  本地逆向目录：`_re/`
> 读者：不想写 JS、希望直接在 shell 层调用系统能力的开发者；以及要封装原生 SDK 的工程师

## 目录

0. 本文档的证据基础
1. 总体结构：JS → HAL 库 → 命令行 → 内核节点
2. `/usr/bin/hal-*` 全家桶
3. 关键设备节点与 sysfs 映射表
4. 屏幕 / 背光状态机（重点）
5. 音频子系统（aw883x / pdm-rk817 / SoundPlayer / SoundRecord）
6. ubus / ydubus / dbus 总线
7. 守护进程体系（guardian_run / init 脚本 / runDictPen）
8. 原生能力速查表
9. 危险命令黑名单（不要执行）
10. 未解问题
附录 A：hal-* 用法字符串原文索引
附录 B：本地复现分析的命令

---

## 0. 本文档的证据基础

本文所有结论都标注来源，标注规则：

| 标注 | 含义 |
| --- | --- |
| 【实测】 | 作者在真机上用只读命令真实执行/读取过，或读取了由真机 pull 到本地的原始副本 |
| 【推断】 | 由字符串、反编译、配置或日志推断，尚未在真机上验证（可能受平台分支影响） |
| 危险：不要执行 | 会改变设备状态、持久化配置、关调试口或影响用户使用的命令，本文只解释不推荐执行 |

### 0.1 五类数据来源

| 编号 | 来源 | 具体位置 |
| --- | --- | --- |
| S1 | 真机只读命令 | `ls -l /dev/*`、`cat /proc/bus/input/devices`、`cat /sys/class/backlight/backlight/*`、`amixer -c 0/1 controls/scontents`、`ubus list -v`、`ipcs -m`、`ps -w`、`cat /data/cfg/*.conf` 等（全部只查询，不写入） |
| S2 | 真机二进制本地副本 | `_re/bin/`（19 个 `hal-*`、`runDictPen`、`guardian_run`、`miniapp`、`miniapp_cli`、`CaptureFrame`、`send_event`、`SoundPlayer`、`SoundRecord` 等）与 `_re/lib/`（`libydhal_devices.so`、`libydhal_base.so`、`libydubus_center.so`、`libydubus_sender.so`、`libydhal_comm.so`） |
| S3 | ELF 静态字符串提取 | 自写解析器 `_re/tools/halstrings.py` 按 section 输出 `.rodata/.data/.dynstr` 可打印串，产物在 `_re/strings_hal/<工具名>.strings.txt` 与 `_re/strings_new/` |
| S4 | Ghidra 12.1.4 反编译 | `_re/ghidra_out/*.c`：`hal-screen.c`、`hal-key.c`、`libydhal_devices.c`、`input-event-daemon.c`、`input_subsytem_monitor.c`、`send_event.c`、`miniapp_cli.c` |
| S5 | 真机脚本副本 | `_re/scripts_device/` 与 `_re/scripts_x7/`：`S50launcher`、`S22-app-launcher`、`S99input-event-daemon`、`runDictPen`、`runSoundPlayer`、`runSoundRecord`、`runGsorChger`、`runCapFrame`、`screen_onoff`、`input-event-handle`、`input-event-daemon.conf` 等 |

另有两条辅助参考：

- `WORKSPACE_NOTES.md`（工程约定与已验证事实：屏幕 936x280、只读根 erofs、miniapp_cli 调试 socket 行为等）。
- 同项目的 S7 Pro 逆向文档（`S7pro/youdao-dictpen-s7pro-guide-main/docs/`，59 篇）。**S7 Pro 是 Cvitek CV1813H、ARMv7、240x1020 屏幕、不同框架版本，只作概念参考**；本文凡涉及 S7 Pro 的地方都会明确标注“沿用自 S7 Pro 的概念”，并且都用 X7 Pro 的实测/本地文件复核过。

### 0.2 安全边界（本文写作时遵守，也建议读者遵守）

- 真机只有一块前台，用户正在使用。**不要**在真机上执行 `adb install/start/kill/reboot`，不要写 `/userdata`、`/userdisk`、`/tmp` 下的状态文件（尤其 `/tmp/.screen_state`）。
- 本文命令默认是**只读查询**。凡涉及写节点、改配置、发按键的都单独标“危险：不要执行”或“会改变状态，仅限测试机”。
- 主机侧 adb.exe 位于工作区根目录，后文用 `adb shell "..."` 表示“在设备上只读执行”。

---

## 1. 总体结构：JS → HAL 库 → 命令行 → 内核节点

X7 Pro 的能力栈从下到上可以分成四层。理解这张分层图，就知道“不写 JS 时该从哪层下手”。

```
+-------------------------------------------------------------+
| 应用层  /usr/bin/miniapp + libfalcon.so（QuickJS 字节码）    |
|          JS 侧调用 falcon.audio / falcon.device 等 API       |
+-------------------------------------------------------------+
| 服务层  SoundPlayer / SoundRecord / CaptureFrame /          |
|          sysconfig-manager / ota_mgr / ueventmon /           |
|          input_subsytem_monitor / input-event-daemon         |
|          总线：系统 ubusd + 私有 ydubus（libydubus_*）        |
+-------------------------------------------------------------+
| HAL 层  /usr/bin/hal-*（CLI 外壳） + libydhal_devices.so     |
|          libydhal_base.so（平台/配置） libydhal_comm.so（shm）|
+-------------------------------------------------------------+
| 内核层  DRM(/dev/dri) RGA(/dev/rga) ALSA(/dev/snd) input     |
|          (/dev/input/event*) V4L2(/dev/video*) sysfs /dev/shm |
+-------------------------------------------------------------+
```

要点：

1. **`hal-*` 命令行只是 `libydhal_devices.so` 的薄外壳**。例如 `hal-screen` 动态链接 `libydhal_devices.so / libydhal_base.so / libydubus_sender.so / libydubus_center.so / libydhal_comm.so / libcjson.so.1`（【实测】`_re/bin/hal-screen` 依赖串），真正的背光计算 `map2brightness` 在 `libydhal_devices.so` 里（反编译 `_re/ghidra_out/libydhal_devices.c` 的 `FUN_0010e664`）。
2. **事件总线有两条**：内核 uevent → `ueventmon` 注册到系统 `ubusd` 的 4 个状态对象；而 HAL/多媒体之间的控制流走私有 **ydubus**（`libydubus_center.so / libydubus_sender.so`），不在系统 `ubus list` 里，绝不能用 `ubus call playTts` 之类的命令去调（见第 6 节）。
3. **屏幕没有 /dev/fb0**：DRM 直出，面板节点在 `/dev/dri/card0` + `/sys/class/drm/card0-DSI-1`；背光走 `/sys/class/backlight/backlight`。
4. **所有 hal-* 二进制同一天同一版本**：`ls -l /usr/bin/hal-*` 显示均为 2025-06-02 20:57、`root:root 755`（【实测】）。产品机除任务列出的 16 个外，还额外存在 `hal-lte / hal-quectel / hal-ccamera / ota_hal_test`（【实测】）。

---

## 2. /usr/bin/hal-* 全家桶

### 2.1 通用行为约定

从 `hal-screen` 的 Ghidra 反编译（`_re/ghidra_out/hal-screen.c`）可以归纳出这批工具的公共骨架，其它 hal-* 在字符串结构上高度一致（【推断】适用于多数工具）：

1. `main(argc, argv)`；`argc < 2` 时打印 usage 并返回 `-1`（shell 里表现为退出码 255）。
2. 先 `ydubus_sender_init(0)`，再 `yd_hal_xxx_module_new()`；返回 NULL 时打印 `"%s yd_hal_xxx_module_new return NULL."` 并返回 `-1`。
3. 用 `strncmp(argv[1], cmd, strlen(cmd))` 做**前缀匹配**分派：`hal-screen s 50` 与 `hal-screen set 50` 等价（【推断】由反编译代码结构得出）。
4. 子命令回调返回 0 视为成功；未匹配任何子命令时打印 usage，但**仍然 exit 0**（✅ 注意：不能靠退出码判断命令是否被识别）。
5. 结束时 `module_destory` + `usleep(10000)` + `ydubus_sender_deinit`。

**提取任意 hal-* 用法字符串的方法**（本地，无需设备）：

```
C:/Users/Administrator/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/python.exe _re/tools/halstrings.py _re/strings_hal _re/bin/hal-screen
```

产物看 `_re/strings_hal/hal-screen.strings.txt` 的 `.rodata` 段即可（`halstrings.py` 已对 19 个 hal-* 全部跑过）。

**共享事件词汇表**：每个 hal-* 二进制的 `.rodata` 里都带同一份 32 条 ubus/uevent topic 表（【实测】，逐字见第 6.2 节）。这说明它们共同链接 `libydubus_*` 并共享事件命名。

### 2.2 hal-screen（屏幕与背光，重点）

#### 2.2.1 用法原文（来自 `_re/strings_hal/hal-screen.strings.txt` 的 `.rodata`，含原作者的拼写错误）

```
set [0-100]:set screen brightness value
get:get screen brightness
on:set screen power on
off:set screen power off
switch:set screen power swithch
state:get screen power state
down:set screen brightness down
restore:set screen brightness restore
reset: reset screen state on
keep: keep screen on 30s
bright_time [time]: set/get bright_time
```

格式串：`"%s [Usage]:"`、`"\t%s %s"`、`"%s: %s Invalid argument!"`、`"get_brightness: %d"`、`"get_screen_state: SCREEN_ON"`、`"get_screen_state: SCREEN_OFF"`、`"bright_time:%d"`。

#### 2.2.2 子命令与内部函数对应（Ghidra 反编译证据）

`DAT_00113138` 是 `yd_hal_screen_module_new()` 返回的函数表指针，按 +0x08 递增：

| 子命令 | vtable 偏移 | 反编译函数 | 行为要点 |
| --- | --- | --- | --- |
| `keep` | +0x00 | `FUN_00101568` | 保持屏幕常亮 30s |
| `set <0-100>` | +0x08 | `FUN_0010129c` | 先 `hal_check_params(argc>=3)`，参数不足打印 `Invalid argument!` 返回 -1；`atoi(argv[2])` |
| `get` | +0x10 | `FUN_00101308` | 打印 `get_brightness: %d` |
| `down` | +0x18 | `FUN_001014d8` | 亮度下调一档（idle 150s 用） |
| `restore` | +0x20 | `FUN_00101508` | 恢复下调前的亮度 |
| `reset` | +0x28 | `FUN_00101538` | 复位屏幕状态为亮 |
| `on / off / switch` | +0x30 | `FUN_00101390/13c4/13f8` | power(0=on,1=off,2=switch) |
| `state` | +0x38 | `FUN_0010142c` | 打印 `screen_state:%d sys_br:%d bl_br:%d map2brightness:%d` |
| `bright_time <time>` | +0x40 | `FUN_00101598` | 带参则 `atoi` 设置空闲超时（秒） |
| `bright_time`（无参） | +0x48 | 同族 getter | 打印 `bright_time:%d` |

> 状态编码补充【实测 2026-11-30】：`screen_state:0` = **亮**，`screen_state:4` = **灭**（反直觉，脚本里别写反）；`bl_br` 就是 `/sys/class/backlight/backlight/brightness`（0..255）。想按屏幕状态做低延迟边沿检测，优先读背光节点（纯 `read`，不用起进程），再用 `hal-screen state` 定期复核——两者不一致时退回慢路径。空闲/休眠/关机整条链路见 **docs/12 §4**。

#### 2.2.3 直接可用的只读命令（【实测】/lead 实测 m00153）

```
# 读当前屏幕状态与三路亮度值（只读，安全）
hal-screen state
# 实测输出示例：screen_state:0 sys_br:80 bl_br:185 map2brightness:185

# 读配置层亮度百分比（只读）
hal-screen get
# 输出示例：get_brightness: 80

# 读空闲熄屏时间（只读）
hal-screen bright_time
# 输出示例：bright_time:180
```

字段含义（证据：`libydhal_devices.c:4579` 的 printf 与相邻读取逻辑；lead 实测输出）：

| 字段 | 含义 | 数据来源 |
| --- | --- | --- |
| `screen_state` | 内部屏幕电源状态：**0 = SCREEN_ON（亮），1 = SCREEN_OFF（灭）** | `get_screen_state` 分支打印 `SCREEN_ON/SCREEN_OFF` |
| `sys_br` | 系统配置里的亮度百分比 0–100（`/data/cfg/sys_config.conf` 的 `brightness=` 键） | `get_brightness`：先 `youdao_load_sys_config("brightness",...)`，失败再直接解析 `sys_config.conf` |
| `bl_br` | 直接读到的背光节点值（0–255） | `/sys/class/backlight/backlight/brightness` |
| `map2brightness` | 按平台公式把百分比映射得到的背光目标值 | `map2brightness()`，见下 |

#### 2.2.4 map2brightness 平台映射公式（反编译 `_re/ghidra_out/libydhal_devices.c` 的 `FUN_0010e664`）

设百分比为 p，平台版本号为 `youdao_get_platform_version()`：

| 平台版本（十六进制） | 公式 | p=80 时结果 |
| --- | --- | --- |
| 5, 6 | `p*80/100 + 15` | 79 |
| 7, 8, 9, 0xa, 0xb, 0x21 | `p*175/100 + 5` | 145 |
| 0xc | `p*240/100 + 15` | 207 |
| 0xd, 0xe, 0x12, 0x13, 0x27 | `p*135/100 + 5` | 113 |
| 0xf, 0x10, 0x11, 0x16 | `p*90/100 + 5` | 77 |
| 0x17, 0x25 | `p*250/100 + 5` | 205 |
| 0x18, 0x24 | `p*215/100 + 5` | 177 |
| 0x19 | `p*2 + 5` | 165 |
| 0x1d | `p*195/100 + 5` | 161 |
| 0x1f, 0x28 | `p*2 + 5` | 165 |
| **0x20** | `((p*90/100) * 250/100) + 5` | **185** ✅ |
| 默认 | 打印 `Failed to map2brightness`，返回 0 | 0 |

**重要【推断，数值完全吻合】**：本机 `hal-screen state` 输出 `sys_br:80 → map2brightness:185`，只有 0x20 分支能算出 185（`80*90/100=72；72*250/100=180；+5=185`）。因此 X7 Pro（RK3562_Y02-1_V0，sku `OVERHEAD_Y02-1_SKU_CHN_PLUS`）的平台版本号很可能就是 **0x20**；可用只读命令 `hal-base get_platform_version` 验证（见 2.9 节）。

#### 2.2.5 亮度写入路径（反编译 + 相关节点）

- `set <p>`：把百分比写回系统配置（`brightness=` 键），再由 `map2brightness(p)` 换算成背光值写 `/sys/class/backlight/backlight/brightness`。
- 背光节点候选（反编译字符串，按平台可能不同）：
  - `/sys/class/backlight/backlight/bl_power`
  - `/sys/class/backlight/backlight/brightness`（本机实测存在，值 185）
  - `/sys/devices/platform/ffb10000.dsi/ffb10000.dsi.0/backlight/dcs-backlight/{bl_power,brightness}`
  - `/sys/devices/platform/backlight/backlight/backlight/brightness`
- 库内还有 `youdao_console_run("echo 0 > .../backlight/brightness")` 一类调用（反编译字符串）。**危险：不要模仿**，直接 echo 背光节点可能绕过 HAL 状态机。
- 本机只读实测：`brightness=185`、`max_brightness=255`、`bl_power=0`、`actual_brightness=185`（`/sys/class/backlight/backlight/*`）。范围 0–255，但 HAL 只会写 5–250 附近的映射值。

#### 2.2.6 灭屏 / 亮屏的副作用（文档必须讲清）

`hal-screen off` 不只是关背光：它同时会被 `input-event-daemon` 视为“进入空闲态”，并触发 `runGsorChger` 调整充电电流（见 4.3）。所以：

- **不要**在用户正常使用时执行 `hal-screen off / on / switch / reset`。
- 只读观察用 `hal-screen state`、`hal-screen get`、`hal-screen bright_time` 即可，这三条不会改变状态。
- `hal-screen down` 会降亮度、`hal-screen restore` 恢复；`keep` 会重置 30s 计时——都属于“会改变状态”，仅测试机使用。

### 2.3 hal-key（物理按键监听）

用法字符串只有一条（【实测】`_re/strings_hal/hal-key.strings.txt`）：

```
usage: %s [key_id]
```

键位编号注释（同文件 `.rodata`，逐字）：

```
0:power   1:home   2:head
3:play  4:back  5:forward
6:volume_up 7:volume_down
```

行为（Ghidra `_re/ghidra_out/hal-key.c` + 字符串）：

- 无参数：打印 usage 后退出（退出码 255 一类，符合 2.1 的通用骨架）。
- 带 `key_id`：`yd_hal_key_module_new()` → `pthread_create(...)` 起监听线程 → 等待按键，循环打印 `"id=%d,action=%d."`；参数真/假经`"check [%s]!"`输出。
- `pthread_join` 说明它是**长驻进程**，需要 Ctrl+C 或 `timeout` 结束。
- 运行输出示例（【推断】格式来自格式串）：`id=0,action=1.`

只读观察命令（会读设备输入，不改状态；建议加超时）：

```
# 观察 power 键（按一下电源键看输出；超时自动退出）
timeout 5 hal-key 0
```

键位编号与内核键值的关系【推断】：`id` 是 HAL 内部逻辑编号，不是 Linux keycode；具体映射在 `libydhal_devices.so` 的 key 模块里，靠 `/etc/hal_key_config.json` 配置（反编译 `libydhal_devices.c:3662` 的 `youdao_hal_config_init(..., "/usr/configs/hal_key_config.json")`）。

### 2.4 hal-camera（按键触发抓拍 demo）

没有 usage 文本，是一段**事件循环 demo**（【实测】字符串 + 反编译）：

- 依赖 CaptureFrame 共享内存：`"share_resource_init failed"`、`"get_sharedmem_frame error!"`。
- 收到相机键（`KEY_ACTION_PRESS/KEY_ACTION_RELEASE`）后把一帧存成 raw 文件：`"%s/test_%ux%u_S%u.raw"`，路径前缀 `/tmp/image`，并打印 `"save pic len = %d"`。
- 状态串：`"camera capture already started"`、`"capture done,waiting for the next trigger!"`、`"key id = %d, is not wanted key event!"`。
- 还依赖 LED 模块（`"new led module failed!"`）与信号量 `sem_open/sem_wait`。

**谨慎**：运行它会往 `/tmp/image/` 写 raw 帧（几十 MB 级别），不是纯只读；不要在做文档/取证时跑。

```
# 仅供了解用法（会写 /tmp/image/*.raw，建议不要执行）
# timeout 10 hal-camera
```

### 2.5 hal-audio（音频命令行）

用 `getopt_long`，选项串为 `hlD:t:r:c:b:p:gs:mv`（【实测】字符串），长选项：`help / list-devices / device / rate / channels / bluealsa / profile / volume_get / volume_set / memanalysis / file-type / verbose`。

用法原文（`_re/strings_hal/hal-audio.strings.txt`）：

```
-g, --volume_get=#  valume get
-s, --volume_set=#  valume set
-b, --bluealsa=# a2dp dev mac addr
-p, --profile=# a2dp or hfp profile select
-l, --list-devices
```

支持的设备类型输出串：`"SPK = %s"`、`"Digital HS = %s"`、`"Analog HS typec = %s"`、`"Analog HS 3.5mm = %s"`、`"A2DP dev = %s, mac=%s."`；音量：`"Volume get value = %d"`、`"Volume set value = %d"`；测试结果：`"TEST type=%d, volume=%d, is_okay=%d."`；文件类型只认 `raw`/`wav`，否则 `"unrecognized file format %s"`，wav 头校验 `RIFF/WAVEfmt`。

只读命令（【推断】参数名，建议先跑 `-l`）：

```
# 列出当前音频设备（只读）
hal-audio -l
# 读某设备音量（只读；-D 的取值来自 -l 输出：SPK / Digital HS / ...）
hal-audio -g -D SPK
```

会改变状态的命令（**不要**在用户机上跑）：`hal-audio -s 50 -D SPK`（设置音量）。真正的播放/录音不走这个命令，而是 SoundPlayer/SoundRecord（见第 5 节）。

### 2.6 hal-gsensor（重力加速度 / 姿态）

用法字符串（`_re/strings_hal/hal-gsensor.strings.txt`）：

```
wakeup [1/0]
report [1/0]
thd
thd x y z
angle
continuous_orient
```

输出串：`"value cb: %5d %5d %5d"`（三轴原始值）、`"hal-test angle x=%.1f, y=%.1f, z=%.1f"`、`"hal-test orient=%d,%d,%d"`、`"[err] module: NULL."`、提示 `"run: hal-gsensor report 1"`。

只读观察命令：

```
# 读一次角度（只读，立即退出）
hal-gsensor angle
# 连续上报三轴值（只读；Ctrl+C 退出）
hal-gsensor report 1
# 读一次阈值/姿态
hal-gsensor thd
hal-gsensor continuous_orient
```

不推荐执行（会改传感器上报状态）：`hal-gsensor wakeup 1/0`、`hal-gsensor report 0`。

设备节点对应关系（【实测】`/proc/bus/input/devices`）：`event5=gsensor_wakeup`、`event6=gsensor_xyz`、`event7=gsensor_orient`，均挂在 `ffa00000.i2c/i2c-1/1-0026` 上（I2C 1 地址 0x26）。

### 2.7 hal-motor（马达 / 震动）

只有两个子命令（【实测】字符串）：

```
start:start motor
stop:stop motor
```

还有运行提示 `"程序运行中,按Ctrl+C退出..."`，说明 `start` 后会持续运行（按住马达）直到进程退出或 `stop`。失败串：`"%s yd_hal_motor_module_new return NULL."`。

```
# 会震动！仅测试机使用
# hal-motor start
# hal-motor stop
```

若只是想验证马达是否存在，可先看节点：`ls /sys/class/leds`（部分平台马达挂在 led 子系统）/ `dmesg | grep -i motor`（【推断】本机具体节点未在只读探测中确认）。

### 2.8 hal-pedestal（充电座）

用法原文（【实测】字符串逐字，注意原文带前导空格）：

```
     hal-pedestal get  : get pedestal status
     hal-pedestal test : test pedestal press and release
```

输出与错误串：`"Pedestal: %s"`（状态串含 `"OFF"` 等）、`"Wrong platform version"`、`"This device doesn't support charging on the pedestal"`、`"Pedestal status get failed!"`。

配置：`/etc/hal_pedestal_config.json`（本地副本 `_re/configs/hal_pedestal_config.json`），键 `pedestal_id`（形如 `platform-gpio-keys-event`）与 `pedestal_code`（RK3562_Melon/Olive = 87，CV1826 = 249）。本机平台为 RK3562_Y02-1，对应码值未在配置中直接命中【推断】。

只读安全命令：

```
hal-pedestal get
```

`hal-pedestal test` 会阻塞等待“放上/拿起”事件，属于被动观察，不改状态；但会占用前台 shell，建议 `timeout 10 hal-pedestal test`。

### 2.9 hal-led / hal-battery / hal-storage / hal-log / hal-base / hal-rtc

这几个工具没有完整 usage 文本（或只在出错时打印），用法主要靠字符串与模块行为推断，实测前请先用 `timeout 3 <工具> -h` 之类只读方式确认。

#### hal-led

- 无子命令串；仅 `"new led module failed!"`、`"module.init failed!"`、`"check [%s]!"`。
- 依赖 `/etc/hal_led_config.json`（本地副本 `_re/configs/hal_led_config.json`）：按平台映射 `ir_gpio_number / white_gpio_number`。RK3562_Melon/Olive/Orange/Y02/Y02-1/Y07/Y16/Y03 = **43 / 44**；Mango、Cherry、Apollo 等 = 0/15；Cherry-3566 = 85/84；CV1826 = 491/492。
- 内核侧有 `/dev/input/by-path/led_control → event2`（设备名 `led_control`，KEY 位含 0x40）与 `/sys/class/misc/aw_smartpa` 等节点。
- 运行 `hal-led` 大概率会点灯/闪灯（【推断】），**不建议**在用户机上运行。

#### hal-battery

- 无 usage；唯一 printf 格式：`"capacity:%d voltage_now %d charger_insert %d health %s"`（【实测】字符串）。
- 说明它一次查询就输出电池容量/电压/充电器插入/健康度，属于**安全只读**工具（【推断】由 printf 结构判断）。

```
hal-battery
# 等价只读 sysfs（已实测）：
cat /sys/class/power_supply/battery/capacity        # 94
cat /sys/class/power_supply/battery/voltage_now     # 4375000 (µV)
cat /sys/class/power_supply/ac/online               # 0
```

#### hal-storage

- 无 usage；打印 `"start storage test"`、`"mac:%s"`、`"sn:%s"`、`"CMEI ID:%s"`、`"pcba_version:%s"`、`"####(%s)(%d) sku (serial=%d,region=%d,hw_cfg=%d,ip_type=%d)."`、`"version:%s"`、`"sys_info->sku_str:%s"`、`"os_version"`、`"screen_info"`、`"hass_hash_id:%s"`、`"lte_code_id:%s"`、`"y03_mark_line_id:%s"`、`"company_id:%d"`。
- 读的是 `/data/cfg/system_info.bin`（400 字节，【实测】存在）一类结构体。属于只读查询（【推断】），但输出信息量大，建议重定向到本地文件。

#### hal-log

- 打印 `"hal_log_test"`，读配置 `/usr/configs/zlog_hal_log_test.conf`，成功串 `"test log print %d pass!"`。属于 zlog 日志通路自检，只写日志文件，不碰业务。

#### hal-base（平台信息 / 系统配置 / 电源，功能最杂）

子命令原文（【实测】字符串逐字）：

```
get_pcba_version
get_platform_version
get_usb_status
save_sys_cfg [cfg_item] [cfg_value]
load_sys_cfg [cfg_item]
safe_powerdown [delay_time]
set_mtp_readonly [1:enable/2:disable]
set_system_time [time]
```

输出串：`"pcba_version: %s"`、`"platform_version: %d"`、`"usb_status = %s"`、`"value = %s"`、`"new system time:%s"`、`"input parameters error!"`。

| 命令 | 安全性 | 说明 |
| --- | --- | --- |
| `hal-base get_pcba_version` | ✅ 只读 | 打印板型字符串（如 `RK3562_Y02-1_V0`） |
| `hal-base get_platform_version` | ✅ 只读 | 打印整数平台号；可用来验证 2.2.4 的 0x20 推断 |
| `hal-base get_usb_status` | ✅ 只读 | USB 状态 |
| `hal-base load_sys_cfg <key>` | ✅ 只读 | 读 `sys_config.conf` 某项，如 `load_sys_cfg bright_time` |
| `hal-base save_sys_cfg ...` | ❌ 危险：不要执行 | 会写持久化配置 |
| `hal-base safe_powerdown <sec>` | ❌ 危险：不要执行 | 关机 |
| `hal-base set_mtp_readonly ...` | ❌ 危险：不要执行 | 改 MTP 只读标志 |
| `hal-base set_system_time ...` | ❌ 危险：不要执行 | 改系统时间，影响 OTA/证书 |

#### hal-rtc（休眠唤醒 / 闹钟）

子命令（【实测】字符串）：`rtc_sup`、`request_sleep`、`get_alarm`、`set_alarm 0/1 uuid duration`、`clear_alarm`、`set_sleep`、`get_avatime`、`request_wakeup`。

输出串：`"uboot support rtc! %d"`、`"not support! %d"`、`"uuid: %s"`、`"time: %d"`、`"sleep: %d"`、`"duration: %d"`、`request_sleep ok/fail`、`set_wakealarm ok/fail`、`clear_wakealarm ok/fail`、`get_avatime_wakealarm ok/fail`、`request_wakeup ok/fail`。

| 命令 | 安全性 |
| --- | --- |
| `hal-rtc rtc_sup` | ✅ 只读（看 uboot 是否支持 RTC） |
| `hal-rtc get_alarm` | ✅ 只读 |
| `hal-rtc get_avatime` | ✅ 只读（读 AVA 时间唤醒配置） |
| `hal-rtc request_sleep / set_alarm / clear_alarm / set_sleep / request_wakeup` | ❌ 危险：不要执行（会让设备休眠/唤醒） |

### 2.10 其余 hal-*（简表）

| 工具 | 是否有子命令 | 关键能力 | 只读安全示例 |
| --- | --- | --- | --- |
| `hal-wifi` | 有：`open / close / scan / connect [ssid] [psk] / connect_hidden [hidden_ssid] [psk] / remove [ssid] / state` | 管理 wlan0；列表字段 `[ssid]=%-32s [qual]=%s [conn]=%-3s [privacy]=%s [history_connected]=%s` | `hal-wifi state`（读 psk/ssid），`hal-wifi scan`（触发扫描，网络层面只读） |
| `hal-bt` | 有：`open/close <bt|ble>`、`scan <on|off>`、`connect [name address]`、`disconn [name address]`、`remove [name address]`、`state <bt|ble|color|battery>`、`write <battery|text> data` | A2DP 连接管理 + BLE GATT 写（battery 特征 00002A19、text 00002A3D） | `hal-bt state bt` |
| `hal-lte` | 有：`get_imei_info / get_iccid_info / get_revision_info / get_csq_info / get_sleep_mode / set_sleep_mode / entry_airplane_mode / exit_airplane_mode / get_online_mode / lte_set_lte_open / lte_set_lte_close / lte_get_plmn_info / lte_get_airplane_mode` | LTE 模组信息 | `hal-lte get_imei_info` |
| `hal-quectel` | 有：`get_sim_state / get_oper_name / get_signal_strength / get_network_type / get_device_id / enter_sim_pin / enter_sim_puk / set_data_flow / get_data_flow / get_net_use / set_power_off / get_cnum_id` | 移远模组；另有通话控制（call/answer/hangup/vts）内部串 | `hal-quectel get_signal_strength` |
| `hal-press` | 产测工具（无常规子命令） | AW8680x 压力传感器产测：访问 `/proc/cs_press/*`、`/sys/bus/i2c/drivers/aw8680x_sensor/0-005c/*`，会写 `/userdata/cs_press/` | ❌ 不要运行（会写 /userdata，且产测模式影响压力传感器） |
| `hal-ccamera` | 有（getopt）：`-u -c -i -w -h -f -t -l -p -d -r` 及长选项 help/camera/picture/info/device/width_set/height_set/format_set/log_level_set/rotate_set` | 摄像头调试：/dev/video0、/dev/dri/card0 预览、/tmp/image.jpg、触摸节点 jadard-touchscreen/hyn_ts | ❌ 不要运行（会拍照/写 /tmp 文件） |
| `ota_hal_test` | 待分析 | OTA HAL 自测 | ❌ 不要运行（可能触发 OTA 状态） |

---

## 3. 关键设备节点与 sysfs 映射表

### 3.1 /dev 总览（全部为真机只读 `ls -l` 实测）

| 节点 | 类型/主次设备号 | 说明 | 证据 |
| --- | --- | --- | --- |
| `/dev/dri/card0` | char 226,0 | 主 DRM 设备（MIPI-DSI 输出，面板 936x280/288） | 【实测】 |
| `/dev/dri/card1` | char 226,1 | 第二 DRM 设备（writeback/虚拟） | 【实测】 |
| `/dev/dri/renderD128` | char 226,128 | 渲染节点（Mali GPU 或软件渲染） | 【实测】 |
| `/dev/dri/renderD129` | char 226,129 | 第二渲染节点 | 【实测】 |
| `/dev/rga` | char 10,124（动态 misc） | Rockchip RGA 2D 硬件加速 | 【实测】ls，节点存在 |
| `/dev/video0` … `/dev/video35` | char 81,0 – 81,35 | 36 个 V4L2 节点（rkaiq ISP/CaptureFrame/相机调试） | 【实测】 |
| `/dev/snd/controlC0` | char 116,0 | aw883x 外放声卡控制节点 | 【实测】 |
| `/dev/snd/controlC1` | char 116,32 | pdm-rk817 麦克风声卡控制节点 | 【实测】 |
| `/dev/snd/pcmC0D0p` | char 116,16 | card0 播放 PCM | 【实测】 |
| `/dev/snd/pcmC0D0c` | char 116,24 | card0 采集 PCM | 【实测】 |
| `/dev/snd/pcmC1D0c` | char 116,56 | card1 采集 PCM（麦克风） | 【实测】 |
| `/dev/snd/seq` / `timer` | char 116,1 / 116,33 | ALSA sequencer / timer | 【实测】 |
| `/dev/input/event0` … `event9` | 标准 evdev | 见 3.2 映射表 | 【实测】 |
| `/dev/bes2600` | char 246,0 | BES2600 WiFi/BT 组合芯片字符设备（misc） | 【实测】ls + `/proc/devices` |
| `/dev/shm/…` | tmpfs | POSIX 共享内存 + 命名信号量（见 3.7） | 【实测】 |
| `/dev/input/by-path/*` | symlink | 按板级路径命名的稳定别名（见 3.2） | 【实测】 |

**没有** `/dev/fb0`、没有 `/sys/class/graphics/fb0`（【实测】）：屏幕走 DRM 直出，不存在传统 framebuffer。任何“往 fb0 画图”的方案在 X7 Pro 上都不成立。

### 3.2 /dev/input/event0..9 与 by-path 映射表（重点）

#### 3.2.1 by-path 符号链接（真机 `ls -l /dev/input/by-path/` 逐条实测）

| by-path 别名 | → 指向 | 设备名（/proc/bus/input/devices） |
| --- | --- | --- |
| `rk805-pwrkey` | event0 | rk805 pwrkey |
| `lcd_gamma` | event1 | lcd_gamma |
| `led_control` | event2 | led_control |
| `gpio-keys` | event3 | gpio-keys |
| `sitronix_ts_spi` | event4 | sitronix_ts_spi（触摸屏） |
| `gsensor_wakeup` + `platform-gsensor_wakeup-event` | event5 | gsensor_wakeup |
| `gsensor_xyz` | event6 | gsensor_xyz |
| `gsensor_orient` | event7 | gsensor_orient |
| `fake-keys` | event8 | fake-keys（虚拟按键注入通道） |
| `Typec_Headphone` | event9 | Typec_Headphone（Type-C 耳机检测） |

#### 3.2.2 完整设备属性（`cat /proc/bus/input/devices` 实测）

| event | 设备名 | Sysfs 路径 | Handlers | 事件能力位 |
| --- | --- | --- | --- | --- |
| event0 | rk805 pwrkey | `/devices/platform/ff200000.i2c/i2c-0/0-0020/rk805-pwrkey/input/input0` | `kbd event0 dmcfreq` | `EV=3`（EV_SYN/EV_KEY） |
| event1 | lcd_gamma | `/devices/platform/ffb10000.dsi/ffb10000.dsi.0/input/input1` | — | `EV=3` |
| event2 | led_control | `/devices/platform/led_control/input/input2` | — | `EV=3`，`KEY=40` |
| event3 | gpio-keys | `/devices/platform/gpio-keys/input/input3` | `kbd event3 dmcfreq` | `KEY=4000000000` |
| event4 | sitronix_ts_spi | `/devices/platform/ff220000.spi/spi_master/spi0/spi0.0/input/input4` | `kbd event4 dmcfreq` | `PROP=2`，`EV=b`，`ABS=661800000000000` |
| event5 | gsensor_wakeup | `/devices/platform/ffa00000.i2c/i2c-1/1-0026/input/input5` | — | `EV=3`，`KEY=8000` |
| event6 | gsensor_xyz | 同 `1-0026` | — | `EV=9`（EV_ABS），`ABS=7` |
| event7 | gsensor_orient | 同 `1-0026` | — | `EV=9`，`ABS=38` |
| event8 | fake-keys | `/devices/virtual/input/input8` | `kbd event8 dmcfreq` | `KEY=200000000000000` |
| event9 | Typec_Headphone | `/devices/platform/ff200000.i2c/i2c-0/0-0060/input/input9` | — | `EV=21`，`SW=4` |

解读：

- **event3 gpio-keys** 是物理按键主通道（音量键等）；**event0 rk805-pwrkey** 是 PMIC 电源键；两者都带 `dmcfreq` handler（按键时上调 CPU/DDR 频率）。
- **event4 触摸**：Sitronix SPI 触摸，支持 ABS_MT（多点）与按键；`PROP=2` 表示 DIRECT（直接输入，无指针）。
- **event5/6/7** 都是 gsensor（I2C1 地址 0x26，与 `/sys/class/misc/mir3da` 相关【推断】）：wakeup 唤醒中断、xyz 三轴、orient 姿态。
- **event8 fake-keys** 是虚拟按键节点，**可以注入**：`/usr/bin/send_event` 就是往它写 input_event 来模拟按键（见 2.4、第 8 节）。
- **event9 Typec_Headphone** 检测 Type-C 耳机插拔（SW 开关事件）。

#### 3.2.3 只读观察按键/触摸事件（安全）

Linux evdev 支持多个读者，打开设备读取**不会**独占（除非 EVIOCGRAB）。因此下面的命令只读安全，不会影响 miniapp 收键（【推断】，基于 evdev 语义；本机未长时间验证）：

```
# 观察 gpio-keys 原始事件 3 秒（每行 24 字节 = 1 个 input_event）
timeout 3 od -An -tx1 -w24 /dev/input/event3
# 观察电源键
timeout 5 od -An -tx1 -w24 /dev/input/event0
# 观察触摸原始事件
timeout 3 od -An -tx1 -w24 /dev/input/event4
```

更友好的观察器是 `evtest`/`getevent`，但本机 Buildroot 镜像**不一定带**；先用 `which evtest` 确认（【推断】）。

### 3.3 DRM（/dev/dri）

- `/sys/class/drm/` 下条目：`card0`、`card0-DSI-1`、`card0-Writeback-1`、`card1`、`renderD128`、`renderD129`、`version`（【实测】）。
- `card0-DSI-1/status` = `connected`（【实测】）。
- 面板分辨率 936x280，物理面板 936x288（`WORKSPACE_NOTES.md`）；DSI 控制器在 `/devices/platform/ffb10000.dsi/`，其下还有 `backlight/dcs-backlight` 候选节点（反编译字符串）。
- 只读查看方式：

```
cat /sys/class/drm/card0-DSI-1/status     # connected
cat /sys/class/drm/card0-DSI-1/modes      # 预期 936x280 模式（只读，安全）
cat /sys/class/drm/version                # DRM 版本
```

**不要**尝试 `modetest` 之类的显示测试工具（本机大概率没有 weston/modetest，且会抢 DRM master 导致 UI 黑屏）；如必须验证，先在测试机确认。

### 3.4 RGA（/dev/rga）

- 节点：`/dev/rga`，char 10,124，权限 `crw-rw---- root root`（【实测】，动态 misc minor）。
- 用途：Rockchip 2D 加速（缩放/旋转/格式转换），对应 `/sys/class/misc/rga`。
- 用户态一般通过 librga 调用，不直接 open；普通开发者无需碰它，但要知道它是“旋转/缩放”能力的底层。

### 3.5 V4L2（/dev/video0..35）

- 36 个节点全部存在（【实测】），但多数是 rkaiq ISP 的虚节点。`rkaiq_3A_server` 进程常驻（ps 实测 PID 477），配合 `/tmp/.rkaiq_3A`、`/tmp/aiq0.lock / aiq1.lock`。
- 实际取帧链路【推断】：Camera 传感器 → rkaiq ISP（/dev/videoN）→ CaptureFrame（/usr/bin/CaptureFrame）→ 共享内存 → miniapp/hal-camera。
- `hal-ccamera` 字符串里用到的具体节点：`/dev/video0`、`/dev/video%d`、`/dev/video22`、`/dev/video29`、`/dev/dri/card0`（说明 22/29 可能是预览/回写节点）。
- 只读探查：

```
ls -l /dev/video* | head -40
cat /sys/class/video4linux/video0/name     # 若存在，只读
ls /sys/class/video4linux/                 # 只读
```

### 3.6 音频节点与声卡拓扑

- `/proc/asound/cards`（【实测】）：
  - card0 = `rockchipaw883xx`，驱动 `rockchip-aw883x - rockchip-aw883xx`（外放智能功放 AW883x）
  - card1 = `rockchippdmrk81`，驱动 `rockchip_pdm-rk - rockchip,pdm-rk817codec-adc`（PDM 麦克风 + RK817 codec ADC）
- `/proc/asound/pcm`（【实测】）：`00-00 dailink-multicodecs aw883xx-aif ... playback 1 : capture 1`；`01-00 ff830000.pdm-rk817-hifi ... capture 1`。
- 采集节点：card0 也有 capture（可能用于回采/回声消除参考），真正录音走 `pcmC1D0c`。
- 详见第 5 节。

### 3.7 共享内存：/dev/shm、System V shm、/userdata/shm

#### 3.7.1 /dev/shm（POSIX 命名共享内存/信号量，【实测】）

| 名称 | 大小 | 推测用途 |
| --- | --- | --- |
| `cam_ctrlmsg_camera_ctrlmsg` | 48 B | 相机控制消息（miniapp ↔ CaptureFrame）【推断】 |
| `sem.AudioOutputSemMutex/Read/Write` | 32 B | SoundPlayer 音频输出环形缓冲的互斥/读写信号量【推断】 |
| `sem.IsPlaying` | 32 B | 播放状态信号量（谁在播报）【推断】 |
| `sem.Miniapp2SoundRecordSemRead/Write` | 32 B | miniapp ↔ SoundRecord 录音通道信号量【推断】 |

#### 3.7.2 System V 共享内存（`ipcs -m` 实测）

| 键 | shmid | 权限 | 字节数 | nattch | 推测归属 |
| --- | --- | --- | --- | --- | --- |
| `0x434f4352` | 0 | 640 | 18587680 | 2 | CaptureFrame/Camera 帧缓冲（最大段）【推断】 |
| `0x010b4680` | 1 | 644 | 33816 | 2 | 某进程配置/状态【推断】 |
| `0x74747474` | 2 | 640 | 80 | 1 | 小结构控制块【推断】 |
| `0x010c042d` | 3 | 644 | 16416 | 2 | 音频/录音参数块【推断】 |
| `0x010c042e` | 4 | 644 | 16416 | 2 | 音频/录音参数块【推断】 |
| `0x4373654d` | 5 | 640 | 4096 | 1 | 单页状态块【推断】 |
| `0x434f4944` | 6 | 640 | 1161760 | 1 | 约 1.1 MB 缓冲（音频 PCM 或日志）【推断】 |

只读查看：

```
ipcs -m
ls -l /dev/shm
ls -l /userdata/shm
```

#### 3.7.3 /userdata/shm（SoundRecord ↔ miniapp 通道，【实测】）

- `/userdata/shm/Miniapp2SoundRecord`（0 字节）
- `/userdata/shm/SoundRecord2Miniapp`（0 字节）

它们不是普通数据文件，而是 SoundRecord 中 `YShmSync` 类用来 mmap 的“共享内存锚点文件”（名字来自 SoundRecord 字符串，【实测】字符串 + 文件存在）；采样时长度为 0 属正常。

### 3.8 背光、触摸、电源、杂项节点

| 路径 | 实测值/内容 | 说明 |
| --- | --- | --- |
| `/sys/class/backlight/backlight/brightness` | 185 | 当前背光值 0–255 |
| `/sys/class/backlight/backlight/max_brightness` | 255 | 上限 |
| `/sys/class/backlight/backlight/actual_brightness` | 185 | 实际值 |
| `/sys/class/backlight/backlight/bl_power` | 0 | 0=亮，非 0=灭（FB blank 语义） |
| `/sys/sitronix_ts_attrs/` | 11 个 4096 字节文件 | 触摸控制器调试/升级接口，见下 |
| `/sys/class/power_supply/ac/online` | 0 | 充电器是否插入 |
| `/sys/class/power_supply/battery/capacity` | 94 | 电量 % |
| `/sys/class/power_supply/battery/voltage_now` | 4375000 | µV |
| `/sys/class/power_supply/battery/status` | Charging | 充电状态 |
| `/sys/kernel/rk817_cur/charge_cur` | — | 充电电流档位；`runGsorChger` 会写 6 或 1 |
| `/sys/class/drm/card0-DSI-1/status` | connected | 面板连接 |
| `/sys/class/net/` | lo, wlan0 | 无 bt0（BT 走 UART/HCI） |
| `/sys/class/misc/` | aw_smartpa, cpu_dma_latency, hw_random, loop-control, mali0, mcu_bridge, mir3da, mtp_usb, ndt, rfkill, rga, uinput, vendor_storage, watchdog | 杂项设备 |

#### /sys/sitronix_ts_attrs/ 细节（【实测】）

```
stcmdio  stdrivercmd  stfwinfo  sticinfo  stmodeswitch  stmt
stproximity  strequestfw  stselftest  stswu  stupgrade
```

- 每个文件 4096 字节；`sticinfo`、`stswu` 为只读（`r--r--r--`），其余 `rw-rw-r--`。
- `cat stfwinfo` 输出 `fwinfo fail` + `mesage = `（空消息）【实测】。
- 相关触摸挂起节点（反编译 `libydhal_devices.c` 字符串）：
  - `/sys/devices/platform/ff220000.spi/spi_master/spi0/spi0.0/sitronix_ts_spi.0/ts_suspend`
  - `/sys/devices/platform/4190000.spi1/spi_master/spi1/spi1.0/sitronix_ts_spi.0/ts_suspend`
- **危险：不要执行** 任何写 `/sys/sitronix_ts_attrs/*` 的操作（strequestfw/stupgrade 会触发固件更新，刷坏触摸只能返修）。

#### /dev/bes2600（WiFi/BT 组合芯片，【实测】节点 + 【推断】用途）

- `/dev/bes2600`：char 246,0，`crw-rw-rw- root root`；`/proc/devices` 显示 `246 bes2600_chrdev`。
- 相关文件：`/data/cfg/bes2600_dpd.bin`（16384 字节，`-r--------`，DPD 校准表）、`bes2600_dpd_golden.bin`、`bes2600_dpd_time`、`bes2600_factory.txt`（600 字节，见下）。
- `bes2600_factory.txt` 实测内容（节选）：`##head magic:0xba80 version:0x2 crc:0x1385c8b3`；`iQ_offset:0x0 freq_cal:0x8c freq_cal_flags:0x1`；2.4G/5G 各信道发射功率（2.4G `0x1625`、5G `0x15bf/0x14ae/0x1400`）；`##bt bdr_div:0x5 bdr_power:0xf edr_div:0x5 edr_power:0x12`。
- **危险：不要执行** `echo ... > /dev/bes2600`、任何 ioctl 测试程序、`dd if=/dev/bes2600`：该字符设备是 BES2600 的固件下载/工厂校准通道，误写会改 WiFi/BT 射频状态甚至让芯片进入下载模式，需要重启/重新烧校准。

### 3.9 节点只读巡检合集（可直接复制到设备 shell）

```
ls -l /dev/dri /dev/snd /dev/input /dev/shm
ls -l /dev/input/by-path/
cat /proc/bus/input/devices
cat /proc/asound/cards
cat /proc/asound/pcm
cat /sys/class/backlight/backlight/brightness
cat /sys/class/backlight/backlight/max_brightness
cat /sys/class/backlight/backlight/bl_power
cat /sys/class/power_supply/ac/online
cat /sys/class/power_supply/battery/capacity
cat /sys/class/drm/card0-DSI-1/status
ipcs -m
ls -l /dev/shm
ls -l /userdata/shm
```

---

## 4. 屏幕 / 背光状态机（重点）

X7 Pro 的“屏幕状态”由三层配置/三个程序联合决定：**sys_config.conf 的 bright_time**、**input-event-daemon.conf 的 [Idle] 段**、**input-event-daemon + input-event-handle**。理解这条链路，才能解释为什么“亮屏 180 秒后自动熄屏、780 秒后深度休眠”。

### 4.1 三个配置层

| 层 | 位置 | 作用 |
| --- | --- | --- |
| 用户配置 | `/data/cfg/sys_config.conf` 的 `bright_time=180`（【实测】本机值） | 用户视角的“自动熄屏时间（秒）” |
| 守护配置 | `/data/cfg/input-event-daemon.conf` 的 `[Idle]` 段（773 字节，【实测】） | 具体每个时间点执行什么脚本/命令 |
| 转换程序 | `/usr/bin/input-event-handle init/set`（本地副本 `_re/scripts_x7/_usr_bin_input-event-handle`） | 把用户值 N 换算成 [Idle] 三行并改写文件、给 daemon 发 SIGUSR1 |

### 4.2 [Idle] 三段超时（实测配置原文）

```
[Idle]
150s = hal-screen down
180s = len_onoff.sh off; hal-screen off; freq_adj low
780s = system_sleep_wakeup
reset = hal-screen reset; system_post_wakeup
```

含义：

| 时间 | 动作 | 效果 |
| --- | --- | --- |
| 150s | `hal-screen down` | 亮度先降一档（省电，但仍可见） |
| 180s | `len_onoff.sh off` + `hal-screen off` + `freq_adj low` | 关屏/停触摸/LED，CPU 降频 |
| 780s | `system_sleep_wakeup` | 深度休眠（挂起） |
| 有输入时（reset） | `hal-screen reset` + `system_post_wakeup` | 恢复亮屏、恢复外设/频率 |

**关键换算（证据：_re/scripts_x7/_usr_bin_input-event-handle 逐行）**：当用户设置 `bright_time = N` 时，

- 降亮度时间 = `N - 30`
- 关屏时间 = `N`
- 深度休眠时间 = `N + 600`（Y07/Y20 平台为 `N + 3`）

本机 `bright_time=180` → 150 / 180 / 780，与实测配置**完全一致** ✅。这条链路是“改一个 sys_config 值，三个超时一起变”。

### 4.3 屏幕状态机的输入源与 /tmp/.screen_state（exlisten）

`input-event-daemon.conf` 的 `[Global]` 段（【实测】）：

```
[Global]
listen = /dev/input/by-path/led_control
listen = /dev/input/by-path/sitronix_ts_spi
listen = /dev/input/by-path/gpio-keys
listen = /dev/input/by-path/fake-keys
exlisten = /tmp/.screen_state
inputlisten = /dev/input/by-path/lcd_gamma
```

- `listen`：这些输入设备上的**任意事件**都会重置空闲计时（触摸、按键、假按键、LED 事件）。
- `exlisten = /tmp/.screen_state`：**外部状态文件**。daemon 监听该文件的修改事件，读取内容并按状态机处理。
- `inputlisten = /dev/input/by-path/lcd_gamma`：gamma/显示相关输入（背光变化回调）。

`/tmp/.screen_state`（【实测】内容样例）：

```
screen_on=1
```

- 值为 1 表示“屏幕亮着”，0 表示“灭”。lead 实测两种值都出现过（m00153）。
- 它由 `runGsorChger`（充电亮屏调流脚本）读写：若文件不存在则写入 `screen_on=1`；然后依据该值 + 充电器插入状态设置充电电流（见下）。
- **危险：不要执行** `echo screen_on=0 > /tmp/.screen_state` 或 `echo > /tmp/.screen_state`：这会直接触发 daemon 的 exlisten 状态机（可能立即熄屏/亮屏），并让 `runGsorChger` 改写 `/sys/kernel/rk817_cur/charge_cur` 充电电流。**只读观察用 `cat /tmp/.screen_state` 即可。**

### 4.4 充电电流联动（runGsorChger，实测脚本）

本地副本 `_re/scripts_device/runGsorChger`（500 字节）逻辑：

1. 读 `/sys/class/power_supply/ac/online` 判断是否充电。
2. 读 `/tmp/.screen_state`：
   - `screen_state=0`（灭屏）且充电 → `echo 6 > /sys/kernel/rk817_cur/charge_cur`（大电流快充）
   - `screen_state=1`（亮屏）且充电 → `echo 1 > /sys/kernel/rk817_cur/charge_cur`（小电流，控制发热）
3. 若 `/tmp/.screen_state` 不存在 → `echo "screen_on=1" > /tmp/.screen_state`。

这也解释了为什么不能随便改 `/tmp/.screen_state`：它同时是“充电电流档位”的输入。

### 4.5 shell 版屏幕开关：screen_onoff / len_onoff / runLcdEsd

| 脚本 | 关键逻辑（本地副本，【实测】逐行） |
| --- | --- |
| `/usr/bin/screen_onoff` | `switch` 子命令调 `screen_switch on/off` 并 `send_event screen_off release/press`；用 `/tmp/screen_status` 记状态；灭屏前把当前亮度存 `/tmp/brightness`，再把背光写 5；亮屏恢复。若 `/tmp/audio_key_active` 存在（正在放音）则不动屏幕 |
| `/usr/bin/len_onoff.sh` | 屏幕/触摸/LED 电源切换（[Idle] 180s 调用），具体内容未完整展开 |
| `/usr/bin/runLcdEsd` | 只有一行逻辑：`hal-screen off; sleep 1; hal-screen on`（ESD 静电复位后强制重初始化） |
| `/usr/bin/input-event-handle` | 见 4.2；另外会写 `/data/cfg/sys_config.conf` 并 `sync` |

### 4.6 屏幕状态图（文字版）

```
        任何输入事件(触摸/按键/假键/LED) 或 exlisten 重置
                 |
                 v
   +--------------------------+   150s 无输入   +----------------+
   |  SCREEN_ON（亮）          | -------------> | 亮度降一档(down) |
   +--------------------------+                +----------------+
                 |                                      |
                 | 180s 无输入                           | 有输入 -> reset
                 v                                      v
   +--------------------------+   reset 事件   +----------------+
   | SCREEN_OFF（灭）           | <------------ | hal-screen reset |
   | bl_power 非 0 / 背光很低    |               +----------------+
   +--------------------------+
                 | 780s 无输入
                 v
   +--------------------------+
   | 深度休眠 system_sleep_wakeup |
   +--------------------------+
```

注意：`hal-screen state` 里的 `screen_state` 是 HAL 内部电源状态（0=ON，1=OFF），与 `/tmp/.screen_state` 的 `screen_on=1/0` 是**两套不同编码**，不要混用。

### 4.7 屏幕相关只读观察命令

```
hal-screen state
hal-screen get
hal-screen bright_time
cat /sys/class/backlight/backlight/brightness
cat /sys/class/backlight/backlight/bl_power
cat /tmp/.screen_state
grep bright_time /data/cfg/sys_config.conf
grep -A6 "Idle" /data/cfg/input-event-daemon.conf
ls -l /tmp/.screen_state /tmp/screen_status /tmp/brightness 2>/dev/null
```

### 4.8 屏幕相关危险操作

| 命令 | 后果 |
| --- | --- |
| `hal-screen off / on / switch / reset / keep / down / restore` | 立刻改变用户屏幕状态，打断使用；`set` 还会持久化亮度配置 |
| `echo ... > /tmp/.screen_state` | 触发 exlisten 状态机 + 充电电流切换 |
| `echo N > /sys/class/backlight/backlight/brightness` | 绕过 HAL，亮度记录与实际不一致（下次 get 读到旧百分比） |
| `echo 1 > /sys/class/backlight/backlight/bl_power` | 直接黑屏，且 HAL 状态未知 |
| `echo 1/6 > /sys/kernel/rk817_cur/charge_cur` | 改充电电流（有发热/安全影响） |
| `devmem 0x0a088900 32 0x0000F001` 等（libydhal 内 DSI/PWM 寄存器写） | 花屏/黑屏/无法恢复，需重启 |
| `hal-screen set 0` | 亮度归零，用户以为死机 |

---

## 5. 音频子系统

### 5.1 声卡拓扑

```
card0 rockchipaw883xx (rockchip-aw883x)   —— 外放智能功放 AW883x
  /dev/snd/controlC0   /dev/snd/pcmC0D0p（播放）  /dev/snd/pcmC0D0c（采集/回采）
card1 rockchippdmrk81 (rockchip_pdm-rk817codec-adc) —— PDM 数字麦克风 + RK817 ADC
  /dev/snd/controlC1   /dev/snd/pcmC1D0c（录音）
```

证据：`/proc/asound/cards`、`/proc/asound/pcm`、【实测】。

### 5.2 amixer 控件清单（card0，`amixer -c 0 controls` 实测 55 个 numid 的关键子集）

| numid | 控件名 | 当前值 | 说明 |
| --- | --- | --- | --- |
| 45 | `aw883xx_fadein_us` | — | 功放淡入时间 |
| 46 | `aw883xx_fadeout_us` | — | 功放淡出时间 |
| 47 | `Headphone Switch` | on | 耳机开关 |
| 48 | `Speaker Switch` | on | 外放开关 |
| 51 | `aw_dev_0_prof` | — | 功放 profile |
| 52 | `aw_dev_0_switch` | — | 功放 0 使能 |
| 53 | `aw_dev_0_monitor_switch` | — | 功放监控开关 |
| 54 | `aw_dev_0_rx_volume` | — | 功放 RX 音量 |
| 55 | `Master Playback Volume` | 0 [0%] [-46.08dB] | 主音量 0–255；当前 0 对应 `spk_volume=0`【推断】 |
| 43/44 | `PCM Read/Write Wait Time MS` | — | PCM 读写等待 |
| — | `Master/Slave Mode Select` | Master | I2S 主从 |
| — | `Frame Edge` | Dual Edge | I2S 时序 |
| — | `Receive/Transmit PATH0-3`、`SDI0-3 Loopback` | — | TDM/I2S 路由矩阵 |

只读查看（安全）：

```
amixer -c 0 controls
amixer -c 0 scontents
amixer -c 0 cget numid=55
```

### 5.3 amixer 控件清单（card1，全部 4 个 numid）

| numid | 控件名 | 枚举值 | 当前 |
| --- | --- | --- | --- |
| 1 | `Playback Path` | OFF / RCV / SPK / HP / HP_NO_MIC / BT / SPK_HP / RING_SPK / RING_HP / RING_HP_NO_MIC / RING_SPK_HP | Item0 = OFF |
| 2 | `Capture MIC Path` | MIC OFF / Main Mic / Hands Free Mic / BT Sco Mic | Item0 = MIC OFF（录完音可能残留【推断】） |
| 3 | `PDM Start Delay Ms` | 整数 | — |
| 4 | `PDM Filter Delay Ms` | 整数 | — |

**已知重要 bug（实测脚本注释 + 修复动作）**：`runSoundRecord` 中针对 RK3562_Y02-1_V0 有专门一行：

```
amixer -c 1 cset numid=2 0     # 复位 Capture MIC Path = MIC OFF
```

注释指向内部文档 `PCM-zero-bug-repro.md / fix-DF.md`：SoundRecord 异常退出后 `Main Mic` 路径会“卡死”（表现为 PCM 全 0 无声），所以每次启动 SoundRecord 前强制复位。**危险：不要执行** 自行 `amixer -c 1 cset numid=2 ...` 切麦克风路径，这正是要规避的坑。

### 5.4 音量配置映射

- `/data/cfg/sys_config.conf`（【实测】）：`spk_volume=0; ahs_volume=89; dhs_volume=89; bt_volume=89`。
  - `spk_volume`：外放音量（当前 0，与 card0 `Master Playback Volume` = 0 一致【推断】）
  - `ahs_volume`：模拟耳机（3.5mm/Type-C）音量
  - `dhs_volume`：数字耳机（USB/Type-C 数字）音量
  - `bt_volume`：蓝牙耳机音量
- 反编译 `libydhal_devices.c` 中音量处理：`amixer_find_numid_by_name_needle(..., "Playback Volume")` 后按名称含 `Speaker`/`Headphone` 匹配；配置键 `speaker_vol_ctl_numid / analog_type_c_hs_vol_ctl_numid / analog_3_5_mm_hs_vol_ctl_numid`（行 8688–8710）。这些键来自 HAL 音频配置 json（`/usr/configs/hal_audio_config.json`，【推断】路径，未在探测中确认存在）。
- `defconfig.conf` 里另有默认值（`spk_volume=89` 等，本地副本 `_re/configs/defconfig.conf`），本机 `/data/cfg/defconfig.conf` 不存在（【实测】cat 报错），说明实际以 `sys_config.conf` 为准。

### 5.5 SoundPlayer（外放播放服务）

- 进程：`/oem/YoudaoDictPen/output/SoundPlayer`（ps PID 574），由 `guardian_run runSoundPlayer start` 守护（【实测】ps）。
- 大小 399440 字节，动态链接 `libydubus_sender.so / libydubus_center.so`（【实测】本地副本 dynsym）。
- ydubus 方法名（字符串实测，前面都有 ````@ ubus call <方法>=...` 日志）：

| 方法 | 参数/含义（从日志串推断） |
| --- | --- |
| `playTts` | from file=、action=；TTS 播放主入口（内部线程 `PlayTtsThread`） |
| `playFile` | action=uuid |
| `playStreamTts` | request=（流式 TTS） |
| `playOnlineAudio` | strUuid= |
| `playMedia` | strUuid= |
| `playAudioDataFromMemory` | 内存音频数据 |
| `setPlayTTSParam` | 设置 TTS 参数 |
| `switchTtsAutoPronType` | 切换自动发音类型 |
| `setPlaySpeed` | action=strUuid=，播放倍速 |
| `getDuration` | action（查询时长） |
| `headSetStatusChanged` | action（耳机插拔通知） |
| `netWorkChanged` | action（网络变化通知） |
| `stop` / `quickStop` | 停止播放 |

- 支持的 TTS 语言串：`JP / KO / CN-pi / VI / EN`；内部源码路径 `.../soundplayer/yttsplayer/YTTSPlayer.cpp`、`mediaplayer/YMediaPlayer.cpp`、`streamtts/YStreamTtsAudioPlayer.cpp`、`httpstream/YCacheSource.cpp`。
- 运行期文件：`/tmp/mp3playing`（播放中标记）、`/tmp/headSetStatus`（与 input_subsytem_monitor 共享）、`/tmp/up_audio_output_thread_priority`、`/data/cfg/soundplayer.cfg`、`/userdisk/player/tts_out.pcm`、`/userdisk/player_audio/player_audio.pcm`、`/userdisk/SoundPlayer/mtpTmp`、配置 `/oem/YoudaoDictPen/output/configs/zlog_soundplayer.conf` 与 `configs/soundeffect/se_speaker_mode.conf`（外放音效模型）。
- 日志：`/data/applog/SoundPlayer.log`（`runSoundPlayer` 重定向）。

### 5.6 SoundRecord（录音/ASR 服务）

- 进程：`SoundRecord`（ps PID 927），由 `guardian_run runSoundRecord start` 守护（【实测】）。
- 大小 424016 字节。
- 关键方法/流程（字符串实测）：`startRecord / stopRecord / recordFileSaved / notifySoundRecordHadStarted / processIpcMsg / onSoundRecordControlChanged / writeShm`；内部类 `YSoundRecordPrivate` 含 `startSpeech / startSpeechAsrTrans / startFollow / wordScore / badwordsSent`；源码路径 `.../soundrecord/{YSoundRecord.cpp, speech/YSpeechAsr*.cpp, follow/YFollow.cpp, poem/YPoemRecite.cpp}`。
- 与 miniapp 的通道：`/userdata/shm/SoundRecord2Miniapp`、`/userdata/shm/Miniapp2SoundRecord` + `/dev/shm/sem.Miniapp2SoundRecordSem*`。
- 测试/生产 URL 覆盖：`/tmp/SOUNDRECORD_TEST_URL`、`/tmp/SOUNDRECORD_PROD_URL`（调试用）。
- 启动脚本还会做：`Almond_V0 → ALSA_LIB_ADD_GAIN=3`；`RK3562_Olive_V0 → 增益 1 + DMIC`；`RK3562_Y02-1_V0 → 复位 Capture MIC Path`（见 5.3）。

### 5.7 音频只读命令合集

```
cat /proc/asound/cards
cat /proc/asound/pcm
amixer -c 0 controls
amixer -c 0 scontents
amixer -c 1 controls
amixer -c 0 cget numid=55
amixer -c 1 cget numid=2
ls -l /dev/shm
ls -l /userdata/shm
cat /tmp/headSetStatus 2>/dev/null
cat /tmp/mp3playing 2>/dev/null
ps -w | grep -E "SoundPlayer|SoundRecord|bluealsa"
```

### 5.8 音频危险操作

| 命令 | 后果 |
| --- | --- |
| `amixer -c 0 cset numid=55 N` | 直接改外放音量，绕过 HAL 的音量持久化 |
| `amixer -c 1 cset numid=2 ...` | 切麦克风路径，可能复现 PCM 全 0 卡死 bug |
| `amixer -c 1 cset numid=1 ...` | 切耳机/外放路由，可能把声音送到不存在的通路 |
| `echo > /dev/snd/pcmC0D0p` / 直接用 aplay 抢设备 | 与 SoundPlayer 抢占 ALSA 设备，播放卡顿/失败；设备是唯一前台，用户会听到 |
| `kill -9 SoundPlayer / SoundRecord` | 正在播放/录音时中断；guardian_run 会重拉，但可能触发录音通道异常 |
| 写 `/tmp/SOUNDRECORD_TEST_URL` 等 | 把线上请求指向测试服 |

---

## 6. ubus / dbus 总线

### 6.1 X7 Pro 上有“两条总线”

| 总线 | 守护进程 | 库 | 谁在用 | 暴露了什么 |
| --- | --- | --- | --- | --- |
| 系统 ubus | `ubusd`（ps PID 157，由 `guardian_run ubusd` PID 153 守护） | `libubus.so / libubox.so / libblobmsg_json.so` | hal-wifi/hal-bt/hal-lte、ueventmon、dbus/bluealsa 生态 | **只有 4 个** `uevent.*.status` 对象（【实测】`ubus list`） |
| 私有 ydubus | `libydubus_center.so`（中心）+ `libydubus_sender.so`（发送端） | 同上两个 so | **所有 hal-***、miniapp、SoundPlayer/SoundRecord、input-event-daemon | 32 个 `yd_*` topic（6.4 词表） |

**关键事实**：`ubus list` 里看不到 `yd_screen_mgr.screen.status`、`yd_dal_common.soundplayer.control` 这些，说明屏幕/音频的“总线”不是标准 ubusd 注册的（【实测】+【推断】）。它的 socket 路径、报文格式未完全解析，列入第 10 章未解问题。

### 6.2 系统 ubus 的 4 个对象（`ubus list -v` 逐字实测）

```
uevent.digital_audio_device.status    58aa15f7
uevent.input_subsystem.status         2963f2a3
uevent.mtp.status                     33c66851
uevent.power_supply.status            9d9f0047
```

- 4 个对象都只有一个 `get` 方法（`ubus list -v` 输出 `"get": {}`）。
- 实测调用：

```
ubus call uevent.power_supply.status get              # {"charge":"true","capacity":true}
ubus call uevent.digital_audio_device.status get      # Command failed: Method not found
ubus call uevent.input_subsystem.status get           # Command failed: Method not found
ubus call uevent.mtp.status get                       # Command failed: Method not found
```

- `power_supply` 的返回 `{"charge":"true","capacity":true}` 语义未确认：可能表示“本次上报中包含 charge / capacity 字段”，而非电源状态本身（【推断】，见未解问题）。
- 4 个对象名的含义（由 ueventmon 的配置文件反推，【推断】）：
  - `digital_audio_device.status`：数字音频设备（USB/Type-C 数字耳机、BT 耳机）插拔
  - `input_subsystem.status`：输入子系统（Type-C 耳机检测、ADC 按键等）
  - `mtp.status`：MTP/USB 配置变化
  - `power_supply.status`：充电器/电池变化
- 本地配置 `_re/configs/uevent_config.json`（6630 B）按 pcba 给出两个 udev 路径键：`digital_headset_udev_path`、`bluetooth_headset_udev_path`；本机 RK3562_Y02-1_V0 的取值与 Melon/Olive 相同：
  - 数字耳机：`/usb1/1-1/1-1:1.0/sound/card2`
  - 蓝牙耳机：`/devices/platform/ff670000.serial/tty/ttyS1/hci0/hci0`

### 6.3 uevent 事件名与 payload 结构

- 事件名就是 4 个对象名（`uevent.<子系统>.status`），“payload”由 ueventmon 把内核 uevent 的 `ACTION/DEVPATH/SUBSYSTEM/...` 重新打包成 JSON blobmsg 后作为 `get` 的返回（【推断】，依据：`ubus list -v` 只有 get 方法、ueventmon 是唯一注册者）。
- 例如插拔 Type-C 耳机时，本机 `input_subsystem.status` 会被刷新；但实测 `get` 返回 `Method not found`，说明这 3 个对象**没有注册 get 回调**（只有 power_supply 注册了）。订阅推送只能靠 `ubus subscribe`（推送方式未验证，【推断】）。
- 相关本地配置 `_re/configs/input_subsytem_monitor_config.json`（6517 B，注意文件名拼写 subsytem）关键键：
  - `analog_type_c_headset_event_node`：本机 = `/dev/input/by-path/Typec_Headphone`
  - `analog_3_5_mm_headset_event_node`：本机为空（无 3.5mm 耳机检测？）
  - `adc_key_polling_interval / adc_key_sysfs_poll_path`：仅 CV1826 平台有值（本机空）

### 6.4 私有 ydubus 的 32 个 topic（逐字，来自每个 hal-* 二进制的共享 .rodata）

```
eq_drc_process.output.control
yd_bt_mgr.bt_device.list
yd_bt_mgr.bt_device.event
yd_bt_mgr.bt_device.status
yd_bt_mgr.bt_device.control
yd_net_mgr.network.control
yd_net_mgr.network.status
yd_net_mgr.network.list
yd_sender_event.test
yd_ota_mgr.control
yd_ota_mgr.status
yd_ota_dl.control
yd_dal_common.soundrecord.control
yd_dal_common.soundrecord.status
yd_dal_common.soundplayer.control
yd_dal_common.soundplayer.status
yd_screen_mgr.screen.status
yd_gsensor_mgr.gsensor_device.status
yd_capture_frame.status
yd_lps_mgr.control
yd_lps_mgr.notify
yd_lps_mgr.status
yd_alarm.rtc.status
yd_dal_common.control
yd_dal_common.status
yd_lte_mgr.control
yd_lte_mgr.status
yd_quectel_mgr.control
yd_quectel_mgr.status
yd_quectel_mgr.notify
yd_camera_3a.control
yd_camera_3a.status
```

命名规律：`<模块>.<对象>.<control|status|list|event|notify>`。控制指令走 `*.control`，状态上报走 `*.status`。这就是“不写 JS 也能控制系统能力”的底层通道；`hal-screen` 等工具本质是这条通道的命令行封装（【推断】，依据：hal-* 都链接 libydubus_sender/center 且 cmd 回调返回码即工具退出码）。

### 6.5 dbus 与 socket 路径

| 路径 | 类型 | 归属/用途 | 证据 |
| --- | --- | --- | --- |
| `/run/ubus/` | 目录 | ubusd 的 socket 目录（socket 文件通常为 `ubus.sock`） | 【实测】目录存在；文件名【推断】 |
| `/run/dbus/system_bus_socket` | unix socket | dbus system bus（bluealsa/bluetoothd 可能用） | 【实测】`srwxrwxrwx` |
| `/tmp/dbus/machine-id` | 文件 | dbus machine-id | 【实测】 |
| `/run/miniapp-dbg.socket` | unix socket | miniapp JS 调试/命令通道（`miniapp_cli` 用） | 【实测】 |
| `/tmp/UNIX.domain0`、`/tmp/UNIX.domain1` | unix socket（root:root） | **归属未知**，可能是 ydubus center 或 SoundPlayer/SoundRecord 的私有通道 | 【实测】+【推断，未解】 |
| `/var/run` | symlink → `../run` | 兼容路径 | 【实测】 |
| `/run/wpa_supplicant/`、`/run/dhcpcd/`、`/run/network/`、`/run/sdp/` | 目录 | WiFi/网络/蓝牙 | 【实测】 |
| `/run/messagebus.pid`、`syslogd.pid`、`klogd.pid`、`dnsmasq.pid` | 文件 | 对应守护进程 pid | 【实测】 |

只读查看：

```
ubus list
ubus list -v
ubus call uevent.power_supply.status get
ls -l /run /run/ubus /run/dbus /tmp/UNIX.domain0 /tmp/UNIX.domain1
cat /proc/net/unix
ps -w | grep -E "ubusd|messagebus|dbus|bluealsa"
```

注：`ubus call` 的 `get` 是只读方法，安全；**不要**对 `*.control` 类对象乱发命令（本机的 4 个对象没有 control 方法，写操作只存在于私有 ydubus，且我们没有它的 CLI）。

---

## 7. 守护进程体系

### 7.1 进程树（`ps -w` 实测，节选）

| PID | 进程 | 由谁拉起 | 备注 |
| --- | --- | --- | --- |
| 153 | `guardian_run ubusd` | init | ubusd 的守护壳 |
| 157 | `ubusd` | guardian_run | 系统 ubus 守护 |
| 197 | `guardian_run runCapFrame` | S50/S22 | → 203 `sh runCapFrame` → 374 `/usr/bin/CaptureFrame` |
| 213 | `guardian_run runDictPen` | S50 | → 997 `sh runDictPen` → 1011 `/usr/bin/miniapp`（**主 UI**） |
| 477 | `rkaiq_3A_server` | 独立 | 相机 3A 服务（+ logger 子进程） |
| 546 | `guardian_run runSysconfigMgr` | S50 | → 575 `/usr/bin/sysconfig-manager MFB1400010602289 OVERHEAD_Y02-1_SKU_CHN_PLUS` |
| 547 | `guardian_run runSoundPlayer start` | S50 | → 574 `/oem/YoudaoDictPen/output/SoundPlayer` |
| 609 | `guardian_run runWpas` | S50 | → 697 `wpa_supplicant -Dnl80211 -iwlan0 -c/userdata/cfg/wpa_supplicant.conf` |
| 611 | `guardian_run runWifiMgr` | S50 | → 776 `wifi-manager 1` |
| 874 | `guardian_run runSoundRecord start` | S22 | → 927 `SoundRecord` |
| 1190 | `guardian_run run_uevent_monitor` | S50 | → 1206 `ueventmon`（注册 4 个 ubus 对象） |
| 1199 | `guardian_run run_input_event_monitor` | S50 | → 1221 `input_subsytem_monitor` |
| 1210/1223/1232/1251 | `guardian_run runBluez / runBlueAlsa / runBtMgr / runOtaMgr` | S50 | 分别拉起 bluetoothd / bluealsa / bt-manager / ota_mgr |
| 1538 | `input-event-daemon -v` | S99input-event-daemon | 屏幕/超时状态机 |
| 1618 | `bluealsa_orig --profile=a2dp-source --profile=hfp-ag --a2dp-volume --sbc-quality=2` | guardian_run | 蓝牙音频 |
| 1705 | `bluetoothd -C -n -d -E` | guardian_run | 蓝牙协议栈 |
| 1722 | `bt-manager 0` | guardian_run | 蓝牙管理 |
| 2626/2641 | `adbd / mtp-server` | init | USB 调试/MTP |

### 7.2 guardian_run 的工作方式（本地副本 strings 实测）

`/usr/bin/guardian_run` 的 .rodata 只有 5 条字符串：

```
This is daemon for spawning, please re run:
        %s cmd args
fork new thread error!
[%s] will start!
Child pid = %ld exit code=%d.
Success for waitting for child to exit, then spawn [%s]!
```

dynsym 有 `fork / wait / execvp / sigaction / sleep`。语义：

1. 解析出要跑的命令行，打印 `[<cmd>] will start!`；
2. `fork` 子进程并 `execvp` 目标程序；
3. 父进程 `wait` 子进程退出，打印 `Child pid = ... exit code=...`；
4. **无条件重新 spawn**（“Success for waitting for child to exit, then spawn [<cmd>]!”），形成无限守护。

推论（重要）：
- **kill 单个服务进程没用**：guardian_run 会在其退出后立刻重拉。
- 要真正停止，必须像 `S50launcher stop` 那样先 `echo > /tmp/guard_list`（让 guardian_run 读到的列表变空）再 kill guardian_run 本身，最后 killall 子进程（【实测】脚本内容）。
- 所有子进程日志都被 `run*` 脚本重定向到 `/data/applog/*.log`。

### 7.3 /etc/init.d/S50launcher 启动/停止顺序（本地副本逐行实测）

`guardian_run_service()` 辅助函数（91 行脚本内的核心）：

```
guardian_run_service() {
    if [ -f "$1" ]; then
        /usr/bin/guardian_run $service_name &
        sleep 0.01
    fi
}
```

**start 顺序**（逐条）：

1. `rm -rf /data/applog/ota.log`
2. `run_uevent_monitor`（→ ueventmon）
3. `run_input_event_monitor`（→ input_subsytem_monitor）
4. `#runWpas`（**注释掉**，wpa_supplicant 实际由 S41dhcpcd/其他路径拉起）
5. `runBluez`（→ bluetoothd）
6. `runBlueAlsa`（→ bluealsa_orig）
7. `#runWifiMgr`（**注释掉**）
8. `runBtMgr`（→ bt-manager）
9. `runOtaMgr`（→ ota_mgr）
10. `/usr/bin/en_swap.sh`（启用 swap）

**stop 顺序**：

```
wpa_cli -i wlan0 disconnect
echo > /tmp/guard_list          # 清空守护列表
kill_services guardian_run      # 停 guardian_run 主进程
killall sysconfig-manager
sleep 0.1
killall CaptureFrame wifi-manager bt-manager wpa_supplicant bluetoothd bluealsa ota_mgr ueventmon input_subsytem_monitor
sleep 0.1
# 再逐个 kill_services；bt_init.sh stop
killall -9 adbd mtp-server
sync
```

### 7.4 其它相关 init 脚本（实测列表）

```
S01DisableDebugUart  S01systeminit  S10async_commit.sh  S20blocklink  S20urandom
S21mountall.sh  S22-app-launcher  S22syslogd  S23klogd  S23sysctl
S40load_modules  S41dhcpcd  S49ntp  S50launcher  S51meta_check  S80dnsmasq
S99-auto-reboot  S99_run_test_scripts  S99collect_panic  S99crond
S99input-event-daemon  ninfod.sh  rcK  rcS
```

- **S22-app-launcher**：start = `freq_adj high` + `/usr/bin/guardian_run /usr/bin/runSoundRecord start &`；stop = killall guardian_run/SoundPlayer/SoundRecord/CaptureFrame。→ 说明 **SoundRecord 比 S50launcher 更早启动**（S22 < S50）。
- **S99input-event-daemon**（140 行，本地副本）：按 `get_pcba_version` 选择 `/etc/input-event-daemon_<board>.conf` 复制到 `/data/cfg/input-event-daemon.conf`；为 gsensor 建软链 `/dev/input/by-path/platform-gsensor_wakeup-event` ← `/proc/bus/input/devices` 里 gsensor_wakeup 的 Handlers；`mount --bind /data/cfg/input-event-daemon.conf /etc/input-event-daemon.conf`；跑 `/usr/bin/input-event-handle init`；RK3562 各 board 启动 `/usr/bin/runGsorChger`（充电亮屏调流），其它 board `touch /tmp/.screen_state`；最后 `input-event-daemon -v`。
- **S01DisableDebugUart**：与第 9 章“危险：devmem 0xff080018 32 0x110000 永久关闭调试串口”的因果相关（脚本名直译即“禁用调试串口”）。

### 7.5 /usr/bin/runDictPen 的崩溃计数与重启（本地副本 81 行逐行实测）

环境准备：

```
APP_PATH=/oem/YoudaoDictPen/output
LD_LIBRARY_PATH 追加 $APP_PATH/libs、/etc/miniapp/jsapis、/etc/miniapp/messageknife
mkdir -p /userdata/applog /userdisk/corefile
```

core dump 配置：若 `/data/cfg/debug.cfg` 里 `save_core=1`，则 `ulimit -c 10485760` 且 core_pattern = `/userdisk/corefile/core-%e-%p-%t`。

启动前自检：

1. `dmesg` 里若出现 `EXT4-fs error` → **直接 reboot**（文件系统损坏保护）。
2. `/usr/bin/switchPartition`（切换 A/B 分区？【推断】）。
3. `echo before miniapp > /dev/kmsg`（打启动标记）。
4. `/usr/bin/miniapp > /userdata/applog/DictPen_日期.log 2>&1` 启动主 UI。

**崩溃计数逻辑**（关键）：

```
/tmp/app_crash_time    # 上次崩溃时间戳
/tmp/app_crash_count   # 连续崩溃次数
```

- 每次 miniapp 退出后读 `app_crash_time`：如果上次崩溃距现在 **< 15 秒**，则 `app_crash_count + 1`；否则清零。
- 计数达到 **2** 时：`dmesg -c`（清内核环缓冲，避免日志被冲爆）。
- 计数 **> 5** 且当前 slot `!= _r`（不在 recovery 槽）：
  - 若 dmesg 有 EXT4 错误 → `rm -rf /userdata/miniapp/*`（清用户态缓存）
  - `/usr/bin/update_engine --misc=clear` 然后 **reboot**（尝试 OTA/recovery 自愈）

**危险：不要执行** `update_engine --misc=clear`、`rm -rf /userdata/miniapp/*`、以及伪造 `/tmp/app_crash_count`：前者会触发系统分区/OTA 状态清理甚至重启，后者会让崩溃计数进入“连续崩溃→自愈重启”分支。

### 7.6 与 miniapp 通信的调试 socket（坑）

- socket：`/run/miniapp-dbg.socket`（【实测】）。
- `miniapp_cli` 用它发调试命令，如 `miniapp_cli start <appid> <page>`（page **不带** `--` 前缀）。
- **已知坑**：miniapp 被杀后 socket 文件可能残留为“孤儿 inode”，此时 `miniapp_cli` 会**假成功退出 0**（命令其实没送到）。正确做法是确认 `ps` 里有 miniapp 且 socket 可连；若 orphan，需等 `guardian_run` 重拉 miniapp（或按团队约定重启进程，**但本次任务禁止操作设备**）。
- 只读验证：

```
ls -l /run/miniapp-dbg.socket
ps -w | grep miniapp
cat /tmp/MiniappCreateFinishFlag 2>/dev/null
cat /tmp/SecondaryStartupFlag /tmp/SecondaryStartupReady 2>/dev/null
```

### 7.7 常用 run* 启动脚本（本地副本 _re/scripts_device）

| 脚本 | 作用 |
| --- | --- |
| `runUbusd` | `killall -9 ubusd; ubusd` |
| `run_uevent_monitor` | 先 killall 旧 ueventmon、删日志、重启并 >> `/data/applog/ueventmon.log` |
| `run_input_event_monitor` | 同上，重启 `input_subsytem_monitor` |
| `runSoundPlayer` | 配 core dump、设 `LD_LIBRARY_PATH`、killall -9 旧进程、按平台设 `ALSA_LIB_IS_DMIC`、启动 SoundPlayer 并重定向日志 |
| `runSoundRecord` | 按平台设增益/DMIC、**Y02-1 复位 Capture MIC Path**、启动 SoundRecord |
| `runSysconfigMgr` | vendor_storage 读 `VENDOR_SN_ID / VENODR_RESERVE_ID_14` 得 sn/sku，再 `sysconfig-manager "$sn" "$sku"` |
| `runCapFrame` | 按 pcba 选 CaptureFrame 参数（Y02-1 为 else 分支 mode=""），异常退出时 `len_onoff.sh off` + 关 IR |
| `runGsorChger` | 充电+亮屏状态调 `/sys/kernel/rk817_cur/charge_cur` |
| `runLcdEsd` | `hal-screen off; sleep 1; hal-screen on` |

### 7.8 不要 kill 的清单（只读观察即可）

- `miniapp`（唯一前台 UI，用户正在用）
- `guardian_run` 及其所有子进程（无意义的 kill，会被重拉；且可能打断录音/播放）
- `input-event-daemon`（屏幕状态机会失联）
- `ubusd / dbus / bluealsa / bluetoothd / wpa_supplicant`（网络/蓝牙）
- `rkaiq_3A_server / CaptureFrame`（相机）
- `sysconfig-manager / ota_mgr / mtp-server / adbd`

---

## 8. 原生能力速查表（不写 JS 直接控制系统）

约定：**“查询”列命令全部只读安全**；“动作”列命令会改变设备状态，**必须在测试机或用户明确授权时执行**，本任务一律不执行。

| 想做的事 | 查询（安全） | 动作（危险，勿在本机执行） | 底层节点 |
| --- | --- | --- | --- |
| 看屏幕亮/灭 | `hal-screen state` | `hal-screen on/off/switch/reset` | `/sys/class/backlight/backlight/bl_power` |
| 看当前亮度 | `hal-screen get`、`cat /sys/class/backlight/backlight/brightness` | `hal-screen set 50` | 同上 + `brightness` |
| 看自动熄屏时间 | `hal-screen bright_time`、`grep bright_time /data/cfg/sys_config.conf` | `hal-screen bright_time 300` | 改 [Idle] 三行需 `input-event-handle set` |
| 临时降亮度省电 | — | `hal-screen down` / `hal-screen restore` | HAL 内部记忆值 |
| 保持亮屏 30 秒 | — | `hal-screen keep` | HAL 内部计时 |
| 看触摸是否工作 | `timeout 3 od -An -tx1 -w24 /dev/input/event4` | —（注入触摸需 uinput，不建议） | `/dev/input/by-path/sitronix_ts_spi` |
| 读电量/电压 | `cat /sys/class/power_supply/battery/capacity`、`…/voltage_now` | — | `/sys/class/power_supply/` |
| 看是否在充电 | `cat /sys/class/power_supply/ac/online`、`…/battery/status` | —（改充电电流要写 `rk817_cur/charge_cur`，危险） | `/sys/kernel/rk817_cur/charge_cur` |
| 读电池 HAL 汇总 | `hal-battery` | — | libydhal 电量接口 |
| 看充电底座状态 | `hal-pedestal get` | `hal-pedestal test`（会触发底座压测） | gpio-keys 里的 pedestal 码 |
| 读三轴重力 | `hal-gsensor angle`、`hal-gsensor thd` | `hal-gsensor report 1/0`、`hal-gsensor wakeup 1/0`、`hal-gsensor continuous_orient` | `/dev/input/event6/7` |
| 读姿态 | 观察 `/dev/input/by-path/gsensor_orient` | — | event7 |
| 震动/马达 | — | `hal-motor start` / `hal-motor stop`（长驻，Ctrl+C 退出） | motor HAL |
| 放 TTS/音频 | `ps -w | grep SoundPlayer`、`ls /tmp/mp3playing` | `hal-audio -g` 查音量 | SoundPlayer 的 ydubus 方法（playTts 等） |
| 查/调音量 | `amixer -c 0 cget numid=55`、`hal-audio -g` | `amixer -c 0 cset numid=55 N`（绕过 HAL）、`hal-audio -s N` | card0 numid=55 |
| 查麦克风路径 | `amixer -c 1 cget numid=2` | `amixer -c 1 cset numid=2 ...`（**危险，会复现 PCM 全 0 bug**） | card1 numid=2 |
| 拍照/抓帧 | `ps -w | grep CaptureFrame`、`ls -l /tmp/image/` | `hal-ccamera -h`（会驱动相机） | CaptureFrame + /dev/video* |
| 看摄像头 3A | `ls /tmp/aiq0.lock /tmp/.rkaiq_3A` | — | rkaiq_3A_server |
| 读按键 | `timeout 3 od -An -tx1 -w24 /dev/input/event3` | 注入按键：`send_event camera press` / `send_event screen_off press` 等（**会触发真实业务**） | `/dev/input/by-path/fake-keys`（event8） |
| 看耳机插拔 | `cat /tmp/headSetStatus`、`ls -l /dev/input/by-path/Typec_Headphone` | — | event9 / uevent |
| 看 WiFi 状态 | `hal-wifi state psk ssid_str`、`ip addr show wlan0`、`ubus list` | `hal-wifi open/close/scan/connect`（**会断网**） | wlan0 / /dev/bes2600 |
| 看蓝牙状态 | `hal-bt state bt`、`hal-bt state ble` | `hal-bt open/close/scan/connect` | hci0 |
| 看 LTE/Quectel | `hal-lte get_csq_info`、`hal-quectel get_signal_strength` | 仅测试机可做 | /dev/ttyUSB* |
| 读 SN/SKU | `hal-storage`、`cat /data/cfg/sys_config.conf` | `hal-storage` 只读；写 SN 走 vendor_storage（**危险**） | system_info.bin / vendor_storage |
| 读 PCBA 版本 | `hal-base get_pcba_version` | — | libydhal |
| 读平台版本号 | `hal-base get_platform_version` | — | libydhal |
| 读 RTC/闹钟 | `hal-rtc get_alarm`、`hal-rtc get_avatime` | `hal-rtc set_alarm/set_sleep/request_sleep`（**会休眠/闹钟**） | rtc |
| 触发休眠/唤醒 | `hal-rtc get_alarm`（仅查） | `system_sleep_wakeup`、`hal-rtc request_sleep`（**危险**） | rtc + PMIC |
| 看守护列表 | `cat /tmp/guard_list`（若存在） | — | guardian_run |
| 看启动日志 | `tail /data/applog/*.log` | — | /data/applog |
| 看内核日志 | `dmesg | tail` | `dmesg -c`（清缓冲，危险） | /dev/kmsg |

### 8.1 相机（hal-ccamera）命令形态

`hal-ccamera` 是唯一带完整 getopt 的 hal 工具（【实测】字符串）：

```
Usage: %s [OPTION]... [FILE/Value]...
  -h, --help
  -c, --camera=#        camera id
  -i, --picture=#       picture path
  -w, --width_set=#     width
  -h, --height_set=#    height（原文如此，help 与 height 短选项撞名，实际 optstring 为 uciw:h:f:t:l:p:d:r:）
  -f, --format_set=#    pixel format
  -l, --log_level_set=# log level
  -r, --rotate_set=#    rotation
  -u, --info
  -d, --device=#        /dev/video0 等
```

实测字符串里出现的默认路径：`/tmp/image.jpg`、`/tmp/image.jpeg`、`/dev/video0`、`/dev/video22`、`/dev/video29`、`/dev/dri/card0`；触摸节点 `/dev/input/by-path/jadard-touchscreen`、`/dev/input/by-path/hyn_ts`、`/dev/input/event0`（用于对焦/预览交互【推断】）；闪光灯 `echo 1 > /sys/class/gpio/gpio43/value`（**危险：会亮闪光灯/改 GPIO**）。**不要在本机执行拍照命令**，它会和 CaptureFrame 抢相机。

---

## 9. 危险命令黑名单（“危险：不要执行”）

以下命令**任何一条都不要在用户真机上执行**；需要验证请换测试机或先取得用户明确书面授权。

| 危险命令/操作 | 后果 | 证据 |
| --- | --- | --- |
| `devmem 0xff080018 32 0x110000` | 永久关闭调试串口（下次启动无串口日志，且可能无法恢复） | 团队已知事实（S0/WORKSPACE_NOTES 级） |
| `devmem 0x0a088900 32 0x0000F001` 等 | DSI/PWM 寄存器直写，花屏/黑屏 | libydhal_devices 内 devmem 字符串 |
| `echo 0 > /sys/class/backlight/backlight/brightness` | 屏幕全黑，用户以为死机 | 实测节点可写 |
| `echo 1 > …/backlight/bl_power` | 直接灭屏，HAL 状态不一致 | 同上 |
| `echo … > /tmp/.screen_state` | 触发 exlisten 屏幕状态机 + 改充电电流 | input-event-daemon.conf |
| `echo 6 > /sys/kernel/rk817_cur/charge_cur` | 改充电电流，发热/安全风险 | runGsorChger |
| `hal-screen off / set / reset / keep` | 立刻改变用户屏幕 | 2.x 节 |
| 写 `/dev/bes2600`、`dd if=/dev/bes2600` | 改 WiFi/BT 射频/进下载模式 | 3.8 节 |
| 写 `/sys/sitronix_ts_attrs/*`（尤其 strequestfw/stupgrade） | 触摸固件升级，刷坏返修 | 3.8 节 |
| `amixer -c 0 cset …` / `amixer -c 1 cset …` | 绕过 HAL 音量/路由，复现 PCM 全 0 bug | 5.3/5.8 节 |
| `aplay / arecord` 抢设备 | 播放/录音卡顿失败 | 5.8 节 |
| `kill -9 miniapp` / `killall miniapp` | 唯一前台 UI 消失，用户正在用 | 7.8 节 |
| `killall SoundPlayer/SoundRecord/input-event-daemon` | 打断播放/录音/屏幕状态机 | 7.8 节 |
| `reboot`、`poweroff`、`update_engine --misc=clear` | 重启/清 OTA 状态 | runDictPen |
| `rm -rf /userdata/miniapp/*` | 清用户态缓存，可能丢数据 | runDictPen |
| `vendor_storage -w …` | 改 SN/SKU 等出厂信息 | runSysconfigMgr 只读用 |
| `mount -o rw,remount /` | 根分区 erofs 只读，写根会失败/损坏 | WORKSPACE_NOTES |
| `echo > /tmp/guard_list` | 清守护列表，导致服务不再被重拉 | S50launcher stop |
| 修改 `/data/cfg/sys_config.conf` 后不 sync | 掉电丢配置；错误值影响亮度/音量/超时 | 4.1 节 |

---

## 10. 未解问题

1. **私有 ydubus 的总线实现**：`libydubus_center.so / libydubus_sender.so` 的 socket 路径、消息帧格式、topic 注册/订阅协议未解析（只知道 `YUbusSender::sendMessage(int, char*)` 这一符号）。这决定能否纯 C 直接调用屏幕/音频。
2. **/tmp/UNIX.domain0、/tmp/UNIX.domain1 的归属**：两个 root:root unix socket 是谁的（ydubus？SoundPlayer？MTP？）未确认。
3. **System V 共享内存 7 段的精确归属**：目前只有 nattch 数与大小可推（最大段 18.5 MB 推测是相机帧缓冲），键的 ASCII 语义（“CORC/CseM/COID”）未证实。
4. **uevent 4 对象的 payload 字段语义**：`{"charge":"true","capacity":true}` 是“变更字段掩码”还是状态值？其余 3 个对象只有推送无 get，如何订阅未验证。
5. **hal-audio 其余选项** `-D/-t/-r/-c/-p/-m/-v/-l` 的实际行为：目前只从 getopt 串与 usage 推断，未上机实测（禁止执行动作类命令）。
6. **hal-key 的 action 取值**：只知打印 `id=%d,action=%d.`，action 0/1/2 具体含义（press/release/long？）未确认。
7. **hal-camera 的触发键与 CaptureFrame 共享内存协议**：只知道“等 key 事件→抓帧→存 /tmp/image/*.raw”，键 id 与帧格式未解析。
8. **hal-pedestal** 除 `OFF` 之外的返回值、以及 pedestal_code 87/249 的平台差异细节。
9. **hal-storage 读的 system_info.bin 结构体布局**（400 字节）与各字段偏移未展开。
10. **本机 platform_version 是否真为 0x20**：map2brightness 用 0x20 公式能反推出 185，但没有直接读到 platform_version 的节点/属性值。
11. **/dev/video0..35 的精确功能分配**（ISP main/self/stats、RAW、回写）未用 `v4l2-ctl --list-devices` 验证（本机可能无该工具）。
12. **SoundPlayer/SoundRecord 与 miniapp 的 IPC 报文**：只知道方法名和 /userdata/shm 锚点文件，具体结构体未解析。
13. **私有 ydubus 与系统 ubusd 的关系**：`libydubus_center.so` 里有一条 “Register digital_audio_device status's events receiver to ubusd” 字符串，暗示 ydubus 可能最终把事件桥接到 ubusd；但 `ubus list` 看不到 yd_* 对象，桥接方式未知。
14. **hal-press 的产测流程**：AW8680x 压力传感器步骤（factoryModel/readStaticData/noiseTest/calibration）只在字符串层面解析，未敢运行。
15. **aw883x 音效配置** `soundeffect/se_speaker_mode.conf` 与 `audiogain` 的格式与调参方法未展开（属音频调优专题）。

---

## 附录 A：hal-* 用法字符串索引（可直接搜的“帮助文本”）

| 工具 | 用法/子命令（字符串原文摘要） |
| --- | --- |
| hal-screen | set/get/on/off/switch/state/down/restore/reset/keep/bright_time |
| hal-key | usage: %s [key_id]（键位 0:power 1:home 2:head 3:play 4:back 5:forward 6:volume_up 7:volume_down） |
| hal-audio | -h/-l/-D/-t/-r/-c/-b/-p/-g/-s/-m/-v；-g, --volume_get；-s, --volume_set=# |
| hal-gsensor | wakeup [1/0]、report [1/0]、thd、thd x y z、angle、continuous_orient |
| hal-motor | start、stop |
| hal-pedestal | get、test |
| hal-base | get_pcba_version、get_platform_version、get_usb_status、save_sys_cfg、load_sys_cfg、safe_powerdown [delay]、set_mtp_readonly [1/2]、set_system_time [time] |
| hal-rtc | rtc_sup、request_sleep、get_alarm、set_alarm 0/1 uuid duration、clear_alarm、set_sleep、get_avatime、request_wakeup |
| hal-battery | （无参数，直接输出 capacity/voltage_now/charger_insert/health） |
| hal-led | （无参数，读 /etc/hal_led_config.json 控制 IR/白灯 GPIO） |
| hal-storage | （无参数，打印 mac/sn/CMEI/sku/version 等） |
| hal-log | （无参数，读 /usr/configs/zlog_hal_log_test.conf 打日志测试） |
| hal-bt | open/close <bt|ble>、scan <on|off>、connect/disconn/remove [name address]、state <bt|ble|color|battery>、write <battery|text> data |
| hal-wifi | open/close/scan/state、connect [ssid] [psk]、connect_hidden [ssid] [psk]、remove [ssid] |
| hal-lte | get_imei_info/get_iccid_info/get_revision_info/get_csq_info/get_sleep_mode/set_sleep_mode/entry_airplane_mode/exit_airplane_mode/get_online_mode/lte_set_lte_open/lte_set_lte_close/lte_get_plmn_info/lte_get_airplane_mode |
| hal-quectel | get_sim_state/get_oper_name/get_signal_strength/get_network_type/get_device_id/enter_sim_pin/enter_sim_puk/set_data_flow/get_data_flow/get_net_use/set_power_off/get_cnum_id |
| hal-camera | （无 usage，按键触发抓拍事件循环） |
| hal-ccamera | 完整 getopt：help/camera/picture/info/device/width_set/height_set/format_set/log_level_set/rotate_set |
| hal-press | AW8680x 压力传感器产测（步骤状态机，PCBA 白名单校验） |

## 附录 B：本地静态分析方法与 _re 产物

### B.1 二进制字符串提取（ELF 节区感知）

```
python C:\Users\Administrator\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe ^
  _re\tools\halstrings.py _re\strings_hal _re\bin\hal-screen _re\bin\hal-key
```

`halstrings.py` 是自写的 32/64 位 LE ELF 解析器：解析 section header，对 `.rodata/.data/.dynstr` 按 vaddr 输出 ≥3 可打印字符的串，再附全文件 ≥5 字符串（FILE 前缀）。比裸 `strings` 更能区分“代码里真的用到”的字符串。

### B.2 Ghidra headless 反编译

```
ghidra_12.1.4_PUBLIC\support\analyzeHeadless.bat <proj_dir> <proj_name> ^
  -import _re\bin\hal-screen -postScript ... -scriptPath sdk\tools
```

已有反编译产物（`_re\ghidra_out\`）：`hal-screen.c`、`hal-key.c`、`input-event-daemon.c`、`input_subsytem_monitor.c`、`libydhal_devices.c`、`miniapp_cli.c`、`send_event.c`。

### B.3 只读采集脚本（安全，可重复跑）

```
adb shell "ls -l /dev/input/by-path/; cat /proc/bus/input/devices" > _re\probe_input.txt 2>&1
adb shell "amixer -c 0 controls; amixer -c 1 controls" > _re\probe_amixer.txt 2>&1
adb shell "ubus list -v; ubus call uevent.power_supply.status get" > _re\probe_ubus.txt 2>&1
adb shell "ipcs -m; ls -l /dev/shm /userdata/shm" > _re\probe_shm.txt 2>&1
adb shell "ps -w" > _re\probe_ps.txt 2>&1
```

### B.4 _re 目录主要产物

| 路径 | 内容 |
| --- | --- |
| `_re/bin/` | 19 个 hal-* + hal-lte/hal-quectel/hal-ccamera/ota_hal_test/runDictPen + guardian_run/eventer/send_event/screen_onoff/input-event-daemon/input-event-handle/input_subsytem_monitor/miniapp/miniapp_cli/SoundPlayer/SoundRecord |
| `_re/lib/` | libydhal_devices.so、libydhal_base.so、libydhal_comm.so、libydubus_center.so、libydubus_sender.so 等 |
| `_re/strings_hal/`、`_re/strings_new/` | 各二进制的节区字符串输出与过滤结果 |
| `_re/ghidra_out/` | Ghidra 反编译 C 代码 |
| `_re/configs/` | defconfig.conf、hal_led_config.json、hal_pedestal_config.json、input_subsytem_monitor_config.json、uevent_config.json |
| `_re/scripts_x7/`、`_re/scripts_device/` | init 脚本与 /usr/bin/run* 脚本副本 |
| `_re/tools/` | halstrings.py、filt_strings.py 等分析脚本 |

---

（本文档所有“动作类”命令均未在本机执行；只读命令均已在 X7 Pro 真机实测或基于本地副本静态分析，证据见各节标注。）
