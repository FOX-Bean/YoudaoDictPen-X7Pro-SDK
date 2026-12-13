# CHANGELOG

## 2026-12-13 · 修订一（新增 docs/16：显示栈与 Linux 桌面可行性）

> 触发：ADB 已恢复、系统状态正常；用户问为什么定制 Linux 只能显示厂商桌面、是否必须用 miniapp、为什么不能像 Ubuntu 那样有 /home 和桌面。要求重要发现写入 SDK。

### 新增

- docs/16-display-stack-and-desktop-feasibility.md
  - 实测 DSI-1 物理 280×936@60.14 Hz，UI 由 direction=270 转成 936×280；/dev/fb0 与 /proc/fb 均不存在，显示走 DRM/KMS。
  - miniapp 是唯一持有 /dev/dri/card0 的进程，同时持有 event0/2/3/4；/usr/bin/miniapp 仅 6032 B，实际 UI 在 /usr/lib/libfalcon.so（10.75 MB）。
  - 系统有 libdrm、libEGL/GLES、libmali、libwayland-*、modetest；没有 Xorg/Weston/cage、没有 libX11/Qt/GTK/SDL、没有包管理器，也没有 Wayland socket。
  - / 为只读 erofs（p10），/userdata（p12）与 /userdisk（p13）为 ext4；/home 不存在、/root 为空；Buildroot 2021.11，无 systemd。
  - 1 GB RAM、4×Cortex-A53、Mali-G52；给出 miniapp、原生 DRM/KMS、Wayland 合成器、chroot Ubuntu、X11、fbdev 六条路线的可行性/代价。
  - 结论：不是必须用 miniapp，但不用 miniapp 就要接管 DRM/输入并替换厂商 UI；“Ubuntu 桌面”在这块 936×280/1 GB 设备上不现实；/home 只是目录约定。

### 未做

- 只读探测：未停 miniapp、未改 rootfs/启动脚本、未重启、未接管 DRM、未编译/运行任何桌面或 compositor。

## 2026-12-12 · 修订四（ADB 自启 Python 工具，真机重启验证）

> 触发：用户重启验证 S99 钩子生效，要求把启用/恢复做成两个无注释的 Python 工具。

### 新增

- `sdk/tools/x7_adb_autostart_enable.py`
  - Windows 本机运行，自动查找 `System\adb.exe` 与唯一在线设备；也可 `--adb` / `--serial`。
  - 拉取 `/userdisk/skip_re/skip_login.sh`，只在第一个 `while true; do` 前插入 `# x7-adb-autostart` 块；找不到循环则拒绝追加。
  - 备份为 `.bak.adbautostart.<时间戳>`，`sh -n` 后原子替换；幂等。
  - 默认只写下一次开机；`--now` 才在当前会话启用。
- `sdk/tools/x7_adb_autostart_restore.py`
  - 按标记精确删到对应 `fi`，备份为 `.bak.restore.<时间戳>`。
  - 默认同时从 `/tmp/.usb_config` 移除 `usb_adb_en` 并重启 gadget，当前 ADB 会断开、回到 MTP 默认；`--keep-current` 只删持久化。
  - 支持 `--dry-run`，不写设备。

### 验证与状态

- 用户已在 2026-12-12 重启验证：S99 钩子生效，ADB 开机后自动出现。
- 两个 Python 工具已通过 `py_compile` 与插入/删除逻辑单测；当前设备 ADB 不在线，未做端到端执行。
- `docs/15` §0/§1.3/§1.4 同步更新“已真机重启验证”，并补充 Python 工具用法；README 的 tools 索引同步。

## 2026-12-12 · 修订三（docs/15：ADB 自启边界 + A/B 首帧方案）

> 触发：用户纠正“重启后 ADB 是手动开的”，并指出 S99 赶不上首帧 logo；要求给出安全方法。

### 新增

- `docs/15-safe-persistence-ab-slots.md`
  - ADB 自启：S99 钩子插在 skip_login.sh 的 while 之前，只改 /userdisk，安全可回退；明确它不能改首帧。
  - 首帧 logo：/etc/miniapp/resources 在 rootfs（erofs ro），S99 太晚；/etc/fstab、/oem/secondary、env.json 都没有可用的早期覆盖点。
  - A/B 真机布局：system_a=p10 当前、system_b=p11 非活动、misc=p5；update_engine --misc=display 的 priority/tries/successful 实测值。
  - 唯一相对可逆方案：只改非活动 system_b，重打包 erofs 后用 update_engine --misc=other 切槽；A 槽不动，tries 回退。
  - 明确风险：设备无 mkfs.erofs/dump.erofs、切槽元数据、无串口时仍需 Maskrom 兜底；不是绝对安全。

### 状态与未做

- 已安装 S99 ADB 钩子（备份 `/userdisk/skip_re/skip_login.sh.bak.20261212203433`，`sh -n` 通过），但**未重启**验证。
- 未切槽、未写 system_b；未验证 update_engine --misc=other 的实际切槽行为（只读 display/help）。

## 2026-12-12 · 修订二（回退错误推断：重启仍必失 ADB）

> 触发：用户于 20:09:51 真实重启设备，发现开机 logo 仍是原版；并纠正：重启后 ADB 确实不在，是用户随后在**设置里手动打开**的。

### 更正

| 位置 | 错误结论（本修订曾短暂写入） | 恢复/更正 |
|---|---|---|
| `docs/13` §4 | “重启后 ADB 自动恢复；miniapp 开机调 `setAdbEnable`” | 错。20:10:14 的 `SystemInfo.setAdbEnable` 是用户在设置里手动开 ADB 触发的，不是开机自动调用。重启后 `/tmp/.usb_config` 为空，只枚举 MTP+WinUSB，ADB 必失 |
| `docs/13` §4.3 | “自启钩子降级为非必需” | 恢复：不依赖手动设置的话，钩子仍是开机自动恢复 ADB 的可靠手段 |
| `docs/14` §0/§4.5/§7 | “reboot 后 ADB 会自动恢复” | 恢复为“reboot = ADB 失联”；看 logo 用 reload，不要为看 logo 重启 |
| `docs/README.md` / 根 README / sdk/README | 索引改成“自动恢复” | 恢复为“ADB 重启失联与恢复” |

### 保留的有效实测

- 2026-12-12 20:09:51 真重启后，第一屏仍是原版“有道 youdao”：`x7_boot_assets.sh` 的 bind mount 只对本次开机有效，重启即恢复 erofs 原文件。
- 20:10:14.643 `/tmp/.usb_config` 出现 `usb_adb_en`，与用户手动打开 ADB 的日志同秒；这证明 `setAdbEnable` 只写 tmpfs，不跨重启。

### 未做

- 未把开机 logo 做持久化；bind mount 重启即失效。
- 未在“不手动开 ADB”的情况下验证 `enable_adb_on_boot.sh`（脚本仍只在本地 mock 验证）。

## 2026-12-12 · 修订一（新增 docs/14；笔头扫描/扫描灯/开机动画/开机流程）

> 触发：需要关掉笔头扫描、控制扫描灯、替换开机 logo/动画，并弄清开机时各程序干什么；要求全部真机验证。

### 新增

- `docs/14-pen-scan-led-boot-and-startup.md`
  - 笔头扫描链路：`/dev/input/event2`（led_control）→ key 134 → `CaptureFrame` → 抓帧/点灯/OCR
  - 四个官方开关为何无效：`raise_pen_scan_en`、`setLiftScanConfig`、`disableCapAndOcr`、`setIsOpenScan`
  - EVIOCGRAB 真禁用方案（脚本、adb 用法、验证方法、限制、app 内 `execShell` 不可靠）
  - 扫描灯 GPIO43=白光 / GPIO44=IR 实测映射；`len_onoff.sh` 变量名反了；`hal-led` 只是产测
  - 开机图格式：936×288×4 BGRA、936×280 逻辑屏 + 底部 8 行 padding、`make_boot_bmp.py`
  - `x7_boot_assets.sh` install/reload/uninstall；kill miniapp 会完整重放 logo（无需重启、ADB 不断）
  - 持久化边界：bind 只本次开机有效，S99 太晚，install+reload 会二次开机，彻底无感需改 rootfs
  - 开机流程：inittab → rcS → S01/S22/S50/S99 逐脚本职责与开机后进程表
- `sdk/tools/x7_scan_grab.pl`、`sdk/tools/x7_scan_off.sh`：EVIOCGRAB 扫描开关（start/stop/status，nohup setsid）
- `sdk/tools/x7_boot_assets.sh`：开机图 bind mount + reload
- `sdk/tools/make_boot_bmp.py`：936×280 横屏图 → 936×288 BGRA 裸 buffer
- `artifacts/scan-page.png`、`artifacts/boot-bgra-compare.png`：扫描页与 RGBA/BGRA 颜色对照证据

### 修正

| 位置 | 旧结论 | 更正 |
|---|---|---|
| `docs/06` §4.2 | “若 RGBA 则 byte0 应恒 255” | byte3 恒 255 只说明 alpha 在第 4 字节，不能区分 B/R；BGRA 的判据是颜色对照（0.bmp 蓝色涡流）+ DRM AR24 |
| `docs/06` 顶部 | 所有交付物“未在真机执行写操作” | bind mount 与 reload 已于 2026-12-12 真机执行；脚本指向 `x7_boot_assets.sh` |
| `docs/README.md` / `README.md` / `sdk/README.md` | 13 篇文档 | 14 篇；补设备端脚本与新证据 |

> 本轮未重启、未执行 powerOff/reboot、未改 erofs 系统分区；收尾时 `raise_pen_scan_en` 已恢复为 1、扫描恢复、LED 全灭、开机图测试挂载全部卸载。

---

## 2026-12-07 · 修订一（新增 docs/13；systemInfo/global/buttonEvent 真机实测；修复裸导入编译）

> 触发：要开发第三方 app，必须先把"设备序列号怎么取、电源键怎么监听、关机/重启怎么调、为什么一重启 ADB 就没了"这四件事在真机上钉死。

### 新增

- `docs/13-device-info-power-and-miniapp.md`
  - SN 的 4 个来源（`sys_config.conf` / `vendor_storage` / `system_info.bin` 偏移 / USB gadget）与本机值
  - `systemInfo` 全量 getter 的实测返回值（SN/UUID/SKU/MAC/存储/公共参数…）
  - `global` 的 `powerOff/reboot/rebootRecovery` 与调用链、`system_power_off` 的忙判断
  - 电源键事件表、**必须在组件 `created()` 注册**的实测、`send_event` 注入方法
  - ADB 重启失联根因（`/tmp/.usb_config` tmpfs + 只读 `/etc/init.d/.usb_config`）、恢复与开机自启方案
  - miniapp 构建/安装/启动/日志速查与裸导入编译原理
- `sdk/templates/sysinfo/`：设备信息探针（appid `8099000000000013`），屏显 SN/API/电源键状态，完整方法表写日志
- `artifacts/sysinfo.png`、`artifacts/sysinfo.amr`：真机证据截图（SN/API 返回值/电源 API 类型）与探针安装包
- `sdk/tools/enable_adb_on_boot.sh`：可选，把 ADB 自启插到 `skip_login.sh` 的 `while` 之前（备份/幂等/语法校验）

### 修复

| 位置 | 问题 | 修复 |
|---|---|---|
| `sdk/x7sdk/qjs.py` | `import systemInfo from "systemInfo"` 这类裸导入在 `qjsc` 下报找不到模块（QuickJS 把模块名当文件名，不补 `.js`） | 编译时在临时目录生成**无扩展名**空 stub，取生成 C 的最后一个字节码数组（主模块） |
| `sdk/README.md` | 示例写成 `x7sdk.cli start <appid> index`，实际这层要 `--page index` | 更正示例与排错表 |

### 更正

| 位置 | 旧结论 | 更正 |
|---|---|---|
| `docs/04` §3.6 / §6.2 | `getPlatform`、`isThirdParty`、`isLowMemoryPlatform` 属 `systemInfo` | 错。它们在 `global`；在 systemInfo 实例上调用返回 `NO_FN` |
| `docs/04` §3.5 | `systemInfo` 的类名是"推断" | 实测类名就是 `SystemInfo`，且模块 default export 是**类**，必须 `new` |
| `docs/05` §6.3 | `send_event rk8xx_pwrkey` "注入失败" | 错。它按名字后缀匹配到 event0，实测能触发 `powerButtonPress/powerButtonClick`（会切屏） |
| `docs/05` §4.1 | 只说 native 处理电源键 | 补充 app 侧 `.on` 的实测代码与注册时机（`created()`，不是 `onLoad` 早期） |

---

## 2026-11-30 · 修订一（新增 docs/12，更正两处旧结论）

> 触发：用一个真实第三方应用（壁纸锁屏 / 4 位密码 / 开机自启 / 防越狱）把"系统级集成"这条路完整走了一遍，
> 期间踩到的坑与验证出的事实必须回到 SDK，否则文档会误导后来的人。

### 新增

- `docs/12-launcher-power-and-debugging.md`
  - `packages.json` 是已安装库唯一真源；字段语义、引擎重写行为、升级会重置 `category`
  - **系统桌面 = `category == "HOME"`**：换桌面的完整做法、生效时机（`launchHomeApp` 4.13s）、Home 键落点、
    安全边界（HOME 缺失只黑屏不砖；真正变砖的是 `runDictPen` 崩溃计数）、抗砖五条（心跳 / 40s 判定 / 自动交还 / 延后接管 / 从不自杀）
  - 启动时序表（1.75s 第一屏 → 4.13s HOME → ~5.7s S99 钩子）与"可用的持久注入点"排序（并明确 `/etc/input-event-daemon.conf` 无效）
  - 空闲 / 休眠 / 关机三层链路：`bright_time` → `input-event-handle` → `[Idle]`；`system_sleep_wakeup` 与
    `system_power_off` 的忙判断（OTA / `/tmp/mp3playing` / `/tmp/miniapp_downloading` / `/tmp/in_call` / USB）；
    Y02-1 没有 idle 关机项；`mount --bind` 包一层 `system_power_off` 做"软关机"；`echo mem > /sys/power/state` 省电
  - 屏幕状态两种读法（背光节点 vs `hal-screen state`，后者 0=亮 4=灭）与边沿检测校准法
  - 调试抓屏：`miniapp_cli` 四个坑（假成功 / `start` 语法 / socket 僵死 / 会卡住）、`capture` 与 `captureFB` 的实测结论、
    **kmsgrab 正确命令**、日志转发规则（`console.error` 才有）、32 位机型限制
  - 反例清单（7 条踩过的坑）与一页命令速查

### 更正

| 位置 | 旧结论 | 更正 |
|---|---|---|
| `docs/03` §4.6 要点① | 「category 不能是 HOME/TOP_PANEL/SETTING 等系统分类」 | 错。改 `packages.json` 的 `category` 即可让自己的 app 成为 HOME，跨重启存活（manifest 里的 Category 反而不可靠） |
| `docs/08` §6 | 「`ffmpeg -f kmsgrab` 在本机不可用」 | 错。去掉 `transpose=1` 即可用（实测 `RC=0`、461,855 B PNG）；这是唯一能抓到真实扫描输出的方式 |

### 补充

- `docs/README.md`：文档表加入 11 / 12；设备事实从三条扩到四条（新增 HOME 与黑屏语义）。
- `README.md`：目录树、阅读路径、修订时间同步。

---

## 2026-11-27 · 初版

- 10 篇文档（系统总览 / 包格式 / 桌面卡片 / JSAPI / 按键电源显示 / 开机动画 / 原生 HAL / 工具链 / 灵动岛 / 开发者指南）
- 可运行 SDK：`qjsc.exe`（zig 交叉编译 QuickJS 2020-07-05）、`x7sdk`（config/qjs/amr/deploy/cli）、hello 与 island 模板
- `artifacts/`（可复现包与截图）、`device-reference/`（init.d、runDictPen、cfg、packages.json、字节码样本）
