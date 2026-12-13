# X7 Pro 开机动画 / 开机 logo / 入场动画 全链路逆向

> 设备：有道词典笔 X7 Pro（RK3562，aarch64，Linux 5.10.160，A/B 分区 + BusyBox init）
> 固件基线：当前槽位 system_b（root=/dev/mmcblk0p11，erofs 只读）
> 文档状态：v2.1（2026-12-12 补真机 bind mount / reload 实测）—— 原生层、像素格式、启动时序、JS 入场动画、可逆改法、制作工具全部闭环
> 结论标注：【实测】= 真机命令输出或二进制直接证据；【推断】= 由证据合理外推，需后续验证

配套交付物（格式/脚本本地验证；`sdk/tools/x7_boot_assets.sh` 的 bind mount 与 `reload` 已于 2026-12-12 真机执行，见 docs/14）：

| 文件 | 规模 | 说明 |
|------|------|------|
| `docs/06-boot-animation.md` | 本文件 | 全链路逆向文档 |
| `docs/scripts/install-boot-animation.sh` | 221 行 / 9.6 KB | 早期 bind mount 草稿；真机验证请用 `sdk/tools/x7_boot_assets.sh`（install/reload/uninstall/status） |
| `tools/make_boot_frames.py` | 288 行 / 10.8 KB | PNG/MP4 → 936×288 pitch BGRA 帧；`--check` / `--preview` 已用设备原始帧往返实测通过 |
| `sdk/tools/make_boot_bmp.py` | 约 3 KB | 横屏 936×280 图 → 936×288 竖屏 BGRA 裸 buffer；BGRA 通道序已用三份原始文件逐字节往返验证（docs/14 §3） |

必须回答的六个问题：

1. `libfalcon.so` 中 `greenui::DRMNativeWindow::showBootLogoAnimation` 与 `parseBootLogoAnimationInfo` 的逻辑；
2. 三个 logo（动画帧 / startup logo / OTA logo）的关系与优先级、OTA flag 位置；
3. 启动时序 `bootStrap → PrimaryStartup::initial/startup → launchHomeApp → 桌面 JS BootAnimation` 的衔接；
4. 可逆替换方案（mount --bind 为主，禁止改只读分区）；
5. 帧制作工具 `tools/make_boot_frames.py` 的格式依据与帧数限制；
6. JS 入场动画组件的协作方式与"只改 JS 层"的可行性评估。

---

## 0. 结论速览

| # | 结论 | 证据 |
|---|------|------|
| 1 | 开机动画帧数 **22 不是硬编码**：`parseBootLogoAnimationInfo()` 用 `opendir("/etc/miniapp/resources/boot_animation")` + `readdir()` 统计 `d_type==DT_REG` 的普通文件数，设备上恰好 22 个（`0.bmp`…`21.bmp`） | `_re/lib/libfalcon.so` 0x686220 反汇编 `_re/_annot_parseBootLogoAnimationInfo.asm`；设备 `ls -la /etc/miniapp/resources/boot_animation`【实测】 |
| 2 | 每帧延时**默认 100 ms**，可被 `getConfig("vue")["boot_animation_frame_delay"]` 覆盖；X7 的 `/etc/miniapp/resources/cfg.json` **没有 "vue" 节**，故实际 100 ms | 0x686220 中对 `JQuick::getConfig("vue")` 判 `type()==5` 后取 `int_value()`；设备 `cat /etc/miniapp/resources/cfg.json` 全文【实测】 |
| 3 | 帧路径模板 **`/etc/miniapp/resources/boot_animation/%d.bmp`**，`%d` 从 0 递增；文件**没有 BMP 头**，是 framebuffer 原始字节 dump | 字符串 0x879650（44 字节）；0x2c9c50 中 `snprintf(buf,256,pattern,i)`；`xxd` 前 16 字节即像素【实测】 |
| 4 | 每帧 **1078272 字节 = 936 行 × 288 像素/行 × 4 字节**。屏幕是 **280×936 竖屏**，288 是**行 pitch（280 可见 + 8 列 64B 对齐填充）**，不是"936×288 分辨率" | `cat /sys/kernel/debug/dri/0/summary`：mode `280x936p60`、`pitch: 1152`、`AR24 little-endian`【实测】 |
| 5 | 像素字节序 **B,G,R,A（BGRA）**，即小端 `DRM_FORMAT_ARGB8888` / fourcc `AR24`；A 通道恒 255 | 全部 22 帧 offset3 恒 255、offset0/1/2 变化（`_re/bmp_inspect.py`）；`drmModeAddFB2(..., "AR24", ...)` @0x2c7ab0 |
| 6 | 三个 logo 优先级：`/userdata/cfg/ota_finish` 存在 → **OTA logo 优先且只显示一次（显示前删 flag）**；否则 `device_provisioned && /tmp/.MCU_status` 存在 → **22 帧动画线程**；否则 → 静态 **startup logo** | `_re/_annot_create_part1.asm` 0x2cb244/0x2cb250/0x2cb31c/0x2cba80；设备两 flag 均不存在【实测】 |
| 7 | 动画线程由 `NativeWindow::create` 内 `std::thread(showBootLogoAnimation,...).detach()` 启动；每帧 `memcpy(fb->pixels, buf, 1078272)` + `drmModeSetCrtc` 重设同一 fb + `nanosleep(delay)` | GOT 0xa4e3b8 唯一加载点 0x2cbdec；`_annot_showBootLogoAnimation.asm` |
| 8 | `NativeWindow::bootComplete()` 打印 kmsg `[test_start_up_time] bootComplete`，置 `_stopAnimation=true` + `notify_all` 结束动画线程，再 `requestRender()` | 0x6857f0 反汇编 `_re/_annot_bootComplete.asm` |
| 9 | 真机启动时序：**常规开机** show logo `1.749s` → initial `2.305s` → startup `2.320s` → preload finish `4.010s` → home start `4.013s` → bootComplete `4.131s`（uptime 绝对值）；**首次/guide 开机** 则 preload 段长达 `5221ms`，合计 **≈7.04 s**。两个数都是实测，差异在预置包是否需全量安装校验【推断】 | `dmesg | grep -a test_start_up_time`【实测】见 §5 |
| 10 | JS 入场动画不是原生 22 帧：桌面 app 的 `BootAnimation` 组件用 `<image-frame interval="40" loopCount="1">` 播放 `assets/images/y02/bootAnimation/` 下 **94 个 PNG**（`0000.png` + `000.png`…`092.png`），mounted 后 **500 ms** 才 `$emit("entrancesAnimationReady")` | `_re/pkg/home/a/BootAnimation-fe1724f7.js.bin` qjs 反汇编（`_re/dis/BootAnimation.disasm.txt`） |
| 11 | `$am.nativeWindowBootComplete()` 在 X7 上实际是**空函数**（`ret`），`OccPreviewPage` 调它不产生效果 | 符号 `_ZN6falcon5JSAms24nativeWindowBootCompleteER22JQFunctionCallbackInfo` @0x2e9c90 仅 4 字节 `ret` |
| 12 | 根分区 erofs 只读，但 `/userdata`、`/userdisk` 可写，系统已有多处 `mount --bind` 先例 → 可完全可逆替换 | `/proc/mounts`【实测】见 §7.1 |

---

## 1. 取证环境与方法

### 1.1 设备基线【实测】

| 项 | 值 |
|----|----|
| 设备 | 有道词典笔 X7 Pro |
| SoC / 内核 | Rockchip RK3562，aarch64，Linux 5.10.160 |
| adb serial | `MFB1400010602289` |
| 权限 | `adb shell` 即 uid=0（已 root） |
| 根文件系统 | `/dev/mmcblk0p11` → `/`，erofs，ro（cmdline `androidboot.slot_suffix=_b`） |
| 可写分区 | `/dev/mmcblk0p12` → `/userdata`（ext4 rw）、`/dev/mmcblk0p13` → `/userdisk`（ext4 rw） |
| 显示 | MIPI-DSI（DSI-1）+ DRM，**没有 `/dev/fb0`** |
| 面板/模式 | 280×936 竖屏，60 Hz，`bus_format RGB888_1X24` |
| init | BusyBox init（`/etc/inittab` → `::sysinit:/etc/init.d/rcS`） |
| UI 运行时 | falcon（miniapp + QuickJS 风格运行时） |

分区表 `ls -l /dev/block/by-name`【实测】：

| 名字 | 分区号 | 说明 |
|------|--------|------|
| uboot_a / uboot_b | p1 / p2 | bootloader |
| trust_a / trust_b | p3 / p4 | ATF |
| misc | p5 | misc 分区（无 `/dev/misc` 节点，走 `/dev/block/by-name/misc`） |
| meta | p6 | 元数据 |
| boot_a / boot_b | p7 / p8 | kernel + dtb |
| recovery | p9 | recovery |
| system_a / system_b | p10 / p11 | rootfs（erofs ro），当前 system_b |
| userdata | p12 | `/userdata` ext4 rw |
| userdisk | p13 | `/userdisk` ext4 rw |

### 1.2 本地证据库（本仓库内）

| 路径 | 内容 |
|------|------|
| `_re/lib/libfalcon.so` | 12 MB 设备原版库（含开机 logo 全部逻辑） |
| `_re/bmps/f00..f21.bmp` | 设备拉取的 22 帧原始文件（每帧 1078272 B） |
| `_re/bmps/startup.bmp`、`_re/bmps/ota.bmp` | 两个静态 logo 原始文件 |
| `_re/bmps/*_p.png`、`_re/bmps/montage.png` | 正确渲染（936×288 布局 → 280×936 可见） |
| `_re/_annot_showBootLogoAnimation.asm` | 动画线程函数（带符号/字符串注释反汇编） |
| `_re/_annot_parseBootLogoAnimationInfo.asm` | 帧数/路径/延时解析函数 |
| `_re/_annot_create_part1.asm` / `_annot_create_part2.asm` | `NativeWindow::create`（logo 决策树 + 线程启动） |
| `_re/_annot_bootComplete.asm` | `NativeWindow::bootComplete` |
| `_re/_annot_bootStrap.asm` | `falcon::bootStrap` |
| `_re/_annot_ps_initial.asm` / `_annot_ps_startup.asm` / `_annot_launchHomeApp.asm` | `PrimaryStartup::initial/startup/launchHomeApp` |
| `_re/_annot_windowBootComplete.asm` | `falcon::windowBootComplete` |
| `_re/_annot_fbcreate.asm` | `DRMFramebuffer` 创建（DUMB+mmap+AddFB2） |
| `_re/dis/BootAnimation.disasm.txt` | 桌面 `BootAnimation` 组件 QuickJS 反汇编 |
| `_re/bmp_inspect.py`、`_re/bmp_portrait.py` | 帧格式/像素统计脚本 |
| `_re/annot3.py`、`_re/pltmap.py`、`_re/gotref.py`、`_re/rd.py` | 反汇编辅助工具（见 §10.3） |

### 1.3 只读红线与命令约定

- **任何操作不得改动设备文件**：不删除、不覆盖、不 chmod、不写 `/userdata` 或系统分区。本文所有结论来自只读命令（`ls`/`cat`/`dmesg`/`xxd`/`dd` 读取）与 `adb pull`。
- 若验证 bind 挂载，只在 `/userdata/tmp_x7/` 下自建目录，先记录挂载表，随时 `umount` 回滚。
- PowerShell 调用 adb 的**正确写法**（已踩坑）：

```powershell
# 正确：必须有 & 和 .\，否则静默无输出
& '.\adb.exe' shell 'ls -la /etc/miniapp/resources/boot_animation'

# 正确：抑制 stderr 噪音
& '.\adb.exe' shell 'dmesg | grep -a test_start_up_time' 2>$null

# 错误（静默无输出，不要用）
.adb.exe shell "ls /etc"
```

- **不要**在设备上执行大范围 `grep -rl /etc /userdata /userdisk`：I/O 慢会卡 2 分钟以上（已踩坑）。

### 1.4 关键结论的复现命令【实测】

```bash
# 动画帧数（=目录内普通文件数，22）
adb shell 'ls -la /etc/miniapp/resources/boot_animation'
adb shell 'ls /etc/miniapp/resources/boot_animation | wc -l'

# 每帧字节数（全部 1078272）
adb shell 'ls -l /etc/miniapp/resources/boot_animation/*.bmp'

# 无 BMP 头（前 16 字节即像素）
adb shell 'xxd -l 16 /etc/miniapp/resources/boot_animation/0.bmp'

# 拉帧到本地
adb pull /etc/miniapp/resources/boot_animation/0.bmp _re/bmps/f00.bmp
adb pull /etc/miniapp/resources/youdao_startup_logo.bmp _re/bmps/startup.bmp
adb pull /etc/miniapp/resources/youdao_ota_logo.bmp _re/bmps/ota.bmp

# 像素格式统计（BGR/A 通道）
python _re/bmp_inspect.py

# 屏幕真实模式 / pitch / fourcc
adb shell 'cat /sys/kernel/debug/dri/0/summary'

# 启动时序标记
adb shell 'dmesg | grep -a test_start_up_time'
```

---

## 2. 显示基线（纠正"936×288"的说法）

### 2.1 DRM 实测【实测】

```bash
$ adb shell 'cat /sys/kernel/debug/dri/0/summary'
Video Port0: ACTIVE
    Connector: DSI-1
        bus_format[100a]: RGB888_1X24
    Display mode: 280x936p60
        clk[30000] real_clk[29700] type[48] flag[a]; H: 280 340 342 422; V: 936 1166 1168 1182
    Esmart0-win0: ACTIVE
        format: AR24 little-endian (0x34325241) SDR[0] color_space[0] glb_alpha[0xff]
        rotate: xmirror: 0 ymirror: 0 rotate_90: 0 rotate_270: 0
        zpos: 3
        src: pos[0, 0] rect[280 x 936]; dst: pos[0, 0] rect[280 x 936]
        buf[0]: addr: 0x0000000000108000 pitch: 1152 offset: 0
```

要点：

1. **显示模式 280×936**（宽 280、高 936），竖屏；`/sys/class/drm/card0-DSI-1/modes` 同样输出 `280x936`。
2. **无硬件旋转**（rotate_90/270 = 0）。
3. `pitch: 1152` 字节 = **288 像素 × 4 字节**；280×4=1120，按 64 字节对齐 → 1152（多出 32 字节 = 8 像素/行 padding）。
4. framebuffer 总大小 = pitch × height = 1152 × 936 = **1078272 字节** = 一个帧文件大小。
5. `AR24 little-endian` = `DRM_FORMAT_ARGB8888`（fourcc `0x34325241`），小端内存序 **B,G,R,A**。
6. `/dev/fb0` 不存在，`/sys/class/graphics/` 为空 → 常见"改 /dev/fb0"教程在 X7 上无效。

### 2.2 "936×288" 的来历

`1078272 = 936 × 288 × 4` 中的 288 是**一行占多少像素（含 padding）**，936 是**行数**：

```text
文件字节 = 行 pitch(像素) × 行数 × 4
        = 288            × 936  × 4
        = 1078272 字节
```

**不是**"宽 936、高 288 的横屏图"。当横屏图画会旋转 90° 且错位。正确解读（与 `_re/bmps/montage.png` 一致）：

```text
第 0 行    : [ x=0..279 可见像素 | x=280..287 padding(黑) ]
第 1 行    : [ x=0..279 可见像素 | x=280..287 padding(黑) ]
...
第 935 行  : [ x=0..279 可见像素 | x=280..287 padding(黑) ]
```

### 2.3 与 cfg.json 的 "936×280" 不矛盾

`/etc/miniapp/resources/cfg.json` 里 `"screen":{"width":936,"height":280,...,"direction":270}` 是 **JS/逻辑层坐标系**（横屏 936×280 + 旋转 270°），由 greenui 合成时旋转后送 DRM。DRM 物理层是 280×936。改原生 logo 必须按 **DRM 物理层**（280 可见 + 8 填充列 = 288 像素/行、936 行）。


## 3. 原生层：greenui 开机 logo / 开机动画

### 3.1 符号地图（`_re/lib/libfalcon.so`，vaddr == 文件偏移）

| 符号 | 地址 | 大小 | 说明 |
|------|------|------|------|
| `greenui::DRMNativeWindow::showBootLogoAnimation` | 0x2c9c50 | 3204 | 动画线程主体（static 成员，见 3.1.1） |
| `greenui::NativeWindow::parseBootLogoAnimationInfo` | 0x686220 | 948 | 扫目录得帧数/拼模板/读延时 |
| `greenui::NativeWindow::create` | 0x2ca8e0 | 0x1ed4 | 建窗口 + 选 logo + 启动动画线程 |
| `greenui::DRMFramebuffer`（create） | 0x2c7ab0 | — | DUMB → mmap → AddFB2(AR24) |
| `greenui::NativeWindow::bootComplete` | 0x6857f0 | 0x104 | 结束动画、kmsg、requestRender |
| `greenui::NativeWindow::_stopAnimation` | GOT 0xa4f3e8 | — | `std::atomic<bool>` 全局停止标志 |
| `greenui::NativeWindow::m_bootMutex` | GOT 0xa4bd08 | — | pthread mutex |
| `greenui::NativeWindow::m_bootCVE` | GOT 0xa4d348 | — | `std::condition_variable` |
| `falcon::bootStrap(bool)` | 0x2e6110 | 0x898 | 启动入口：initial → startup |
| `falcon::PrimaryStartup::initial()` | 0x2f3bc0 | 0xce4 | preset app 校验/安装 |
| `falcon::PrimaryStartup::startup()` | 0x2f5610 | 0xd08 | 选 preload/home/guide/ocr 页面启动 |
| `falcon::PrimaryStartup::launchHomeApp()` | 0x2f1900 | 0x55c | 启动桌面 app 首页 |
| `falcon::PrimaryStartup::launchPreloadApp()` | 0x2f48b0 | 0xb6c | 启动 preload 页 |
| `falcon::windowBootComplete()` | 0x2e69b0 | 0x418 | JS 可绑定的"启动完成"入口 |
| `falcon::JSAms::nativeWindowBootComplete` | 0x2e9c90 | 4 | **空函数 ret**（§3.7.2） |

#### 3.1.1 容易搞错的签名

Itanium ABI 名称里的 `PS0_` 不是"第二个 crtc 参数"，而是**名称替换 `S0_ = greenui::DRMNativeWindow`**（`S_ = greenui`）。真实签名（static 成员）：

```cpp
// 真实签名（static 成员）
static void greenui::DRMNativeWindow::showBootLogoAnimation(
    int fd,                          // w0：drm fd
    _drmModeCrtc* crtc,              // x1
    greenui::DRMNativeWindow* window,// x2 ← 不是 crtc2
    _drmModeConnector* connector,    // x3
    _drmModeModeInfo mode,           // x4..（结构体按值传，0x44 字节）
    greenui::DRMFramebuffer* fb);    // x5

// 证据 1：线程 invoker 的函数指针类型
_ZNSt6thread11_State_implINS_8_InvokerISt5tupleIJPFviP12_drmModeCrtc
  PN7greenui15DRMNativeWindowEP17_drmModeConnector16_drmModeModeInfo
  PNS5_14DRMFramebufferEEiS4_S7_S9_SA_SC_EEEEE6_M_runEv
// 证据 2：函数体不用 this 成员，x2 当 window 用（取 window+0x140 的 fb id）
```

### 3.2 调用点：`greenui::NativeWindow::create~

`showBootLogoAnimation` 是导出符号，必须走 GOT。`.rela.dyn` 中 GOT 槽 = **0xa4e3b8**（`R_AARCH64_GLOB_DAT`），全库唯一加载点：

```text
_re/_annot_create_part2.asm（0x2cbda8–0x2cbe40）
0x2cbdec:  ldr  x3, [x3, #0x3b8]     ; x3 = &showBootLogoAnimation（GOT 0xa4e3b8）
           ... 构造 std::thread::_State_impl（0x80 字节）
           bl   _ZNSt6thread15_M_start_threadE...
           bl   _ZNSt6thread6detachEv
0x2cbe3c:  ... 若仍 joinable → _ZSt9terminatev
```

线程参数（`_State_impl` 布局，`_re/_annot_create_part2.asm` 行 60–190）：

| 偏移 | 内容 |
|------|------|
| +0x00 | vtable（`[0xa4b580]+0x10`） |
| +0x08 | `DRMFramebuffer* fb`（= [sp+0xf0]） |
| +0x10 | `drmModeModeInfo` 拷贝（0x44 字节） |
| +0x58 | `connector` |
| +0x60 | `window`（this） |
| +0x68 | `crtc` |
| +0x70 | `fd`（drm fd） |
| +0x78 | 函数指针 |

### 3.3 `parseBootLogoAnimationInfo(int& frameCount, std::string& pattern, int& delayMs)~

反汇编：`_re/_annot_parseBootLogoAnimationInfo.asm`（0x686220，948 B，237 条指令）。

1. 构造目录串 `"/etc/miniapp/resources/boot_animation"`（37 字符，.rodata 0x8ae428）；
2. `opendir(dir)`；失败 → 打 `"Error opening directory: "`（0x8ae450）+ `"logo to not exist %s"`（0x879798）返回；
3. `readdir` 循环：`dirent->d_type == 8`（`DT_REG`）时 `++(*frameCount)` → **22 = 目录普通文件数**；子目录/符号链接不计；
4. 打印 `"frameCount: %d\n"`（0x8ae470）；
5. `closedir`；
6. `std::string::_M_replace` 把 `pattern` 设为 **`"/etc/miniapp/resources/boot_animation/%d.bmp"`**（44 字节，0x879650）；
7. `getConfig("vue")`（3 字符由 0x87cb78 处 `ldrh/ldrb` 拼出）；若返回 JSON 为 object（`type()==5`），取 `["boot_animation_frame_delay"]` 的 `int_value()`，**若 >0 写入 delayMs**。

`delayMs` 初值由调用者置 100。等价伪代码：

```cpp
int frameCount = 0;              // 目录文件数填充
std::string pattern;             // "/etc/miniapp/resources/boot_animation/%d.bmp"
int delayMs = 100;               // 默认 100ms
parseBootLogoAnimationInfo(frameCount, pattern, delayMs);
// cfg.json 有 "vue":{"boot_animation_frame_delay":N} 且 N>0 时覆盖
```

**【实测】X7 的 cfg.json 没有 `vue` 键** → `getConfig("vue")` 非 object → delay 保持 **100 ms**。

### 3.4 `showBootLogoAnimation` 主体

反汇编：`_re/_annot_showBootLogoAnimation.asm`（0x2c9c50，3204 B，801 条指令）：

```cpp
static void DRMNativeWindow::showBootLogoAnimation(fd, crtc, window, connector, mode, fb) {
    std::string pattern = "/etc/miniapp/resources/boot_animation/%d.bmp";
    int frameCount = 0;
    int delayMs = 100;
    parseBootLogoAnimationInfo(frameCount, pattern, delayMs);

    YLog(8, "start thread boot animation");           // 0x879680
    if (frameCount <= 0) goto finished;

    for (int i = 0; i < frameCount; i++) {
        // 1) 每帧开头检查停止标志（ldarb，release/acquire）
        if (NativeWindow::_stopAnimation.load()) {     // 0xa4f3e8
            YLog(?, "Animation interrupted");          // 0x8796a0
            goto track_and_finish;                     // 0x2ca528
        }

        // 2) 拼路径 /etc/miniapp/resources/boot_animation/<i>.bmp
        snprintf(buf, 256, pattern.c_str(), i);        // 0x275790

        // 3) 读整帧（锁外）
        std::ifstream in(buf, std::ios::binary);
        in.seekg(0, std::ios::end);
        size = in.tellg();
        void* data = operator new(size);
        in.read((char*)data, size);
        if (failed) YLog(?, "thread read file %s failed!"); // 0x879750 + "logo to not exist %s"

        // 4) 等可显示时机 + 写显存
        lock(NativeWindow::m_bootMutex);               // 0xa4bd08
        NativeWindow::m_bootCVE.wait(lock, []{         // 0xa4d348
            return !NativeWindow::_stopAnimation.load();
        });
        if (_stopAnimation.load()) {                   // 等待期间被 bootComplete 打断
            YLog(?, "Animation interrupted");
            unlock; goto track_and_finish;
        }
        memcpy(fb->pixels, data, size);                // fb+0x18 = mmap 像素指针
        drmModeSetCrtc(fd, crtc->crtc_id,              // 0x283f20
                       *(u32*)(window+0x140),          // 当前 framebuffer id
                       0, 0, connector, 1, &mode);
        unlock;

        // 5) 帧间延时 = delayMs（默认 100ms）
        timespec ts;
        ts.tv_sec  = delayMs / 1000;
        ts.tv_nsec = (delayMs % 1000) * 1000000;       // imm 0xf4240
        while (nanosleep(&ts, &ts) == -1 && errno == EINTR) ; // 0x283d80
    }

finished:
    BootTimeTrack::Instance()->track(...);
    system("echo \"[test_start_up_time] logo ani finished\" > /dev/kmsg"); // 0x8796d8
}
```

关键设计点（写替换方案必须知道）：

1. **每帧不新建 framebuffer**：往同一个 boot fb 的 mmap 内存 `memcpy`，再 `drmModeSetCrtc` 重设同一 fb → 软件刷新。
2. **memcpy 长度 = 文件长度**，无尺寸校验 → 帧文件必须精确 1078272 B；大了会越界写（危险），小了会留旧像素。
3. 文件内容是 **framebuffer 原始内存布局**，不是 BMP（无 14B 文件头/40B 信息头）→ 普通图片查看器会花屏；`_re/bmp_portrait.py` 按 936×288×4 手工 reshape 才能看。
4. 延时用 `nanosleep`，**固定 10 fps（100 ms）**，不随刷新率变化。
5. 停止由 `_stopAnimation` + condition_variable 控制，唯一正常停止来源是 `bootComplete()`。

### 3.5 `greenui::DRMFramebuffer` 创建（像素格式最终证据）

反汇编：`_re/_annot_fbcreate.asm`（0x2c7ab0）。签名：

```cpp
// this 在 x4
int create(int fd /*w0*/, int width /*w1*/, int height /*w2*/, int bpp /*w3*/, DRMFramebuffer* this /*x4*/)
```

流程：

1. `drmIoctl(fd, 0xc02064b2 /*DRM_IOCTL_MODE_CREATE_DUMB*/, &dumb)`，`dumb={height,width,bpp}`；
2. `drmIoctl(fd, 0xc01064b3 /*DRM_IOCTL_MODE_MAP_DUMB*/, &map)`；
3. `mmap64(NULL, dumb.size, PROT_READ|PROT_WRITE, MAP_SHARED, fd, map.offset)`；
4. `drmModeAddFB2(fd, width, height, format, handles, pitches, offsets, &fb_id, 0)`，其中 `format = (bpp==0x10) ? "RG16"(0x36314752) : "AR24"(0x34325241)`，`pitches[0]=dumb.pitch`；
5. 填 `DRMFramebuffer`：

| 偏移 | 字段 | 说明 |
|------|------|------|
| +0x00 | size (u32) | dumb 大小 |
| +0x04 | handle | DUMB handle |
| +0x08 | fb_id | drmModeAddFB2 返回的 fb id |
| +0x0c | pitch | 行 pitch（本机 1152） |
| +0x10 | width | 280 |
| +0x14 | height | 936 |
| +0x18 | pixels | mmap 的 CPU 指针 ← 动画 memcpy 目标 |

由 `format="AR24"`、`pitch=1152`、`280×936` 可确认：显存 = 936 行 × 1152 B；每像素 4 B，小端 **B,G,R,A**；与帧文件逐字节统计（A 恒 255、B/G/R 变化）一致。

### 3.6 三个 logo 的关系与优先级（`NativeWindow::create` 决策树）

反汇编：`_re/_annot_create_part1.asm`（0x2ca8e0 起）：

```cpp
NativeWindow::create():
  ① 读 getConfig("device")、getConfig("screen")
  ② 建 boot framebuffer（280×936×32，AR24）           // 0x2caf60
  ③ system("echo \"[test_start_up_time] show logo start\" > /dev/kmsg") // 0x2cb104
  ④ YLog(8, "check ota logo flag")                     // 0x2cb1d8（串 0x879aa8）
  ⑤ if (FileUtil::FileExists("/userdata/cfg/ota_finish")) goto OTA 分支  // 0x2cb244
  ⑥ device_provisioned = SharedPreferences("__PRESET__").getBool("device_provisioned", false)
      // 0x2cb250；"__PRESET__" 0x879b28，"device_provisioned" 0x879b38
  ⑦ if (device_provisioned && FileUtil::FileExists("/tmp/.MCU_status"))   // 0x2cb31c/0x2cb324
         goto START_ANIMATION_THREAD;                  // 0x2cbda8
  ⑧ 静态 logo：读 <logoPath>，memcpy 到 boot fb，drmModeSetCrtc
  ⑨ 建第二个 fb（dbuffer=true 时）
  ⑩ setSize()、malloc 显示 buffer、BootTimeTrack、返回 window

OTA 分支（0x2cba80）：
  YLog(8, "show ota logo start")                       // 0x879ae0
  logoPath = "/etc/miniapp/resources/youdao_ota_logo.bmp"   // 0x879af8（42 B）
  FileUtil::DeleteFile("/userdata/cfg/ota_finish")      // 0x2cbab0 ← 显示前先删 flag
  goto ⑥（用 OTA logo 代替 startup logo 走同一套静态显示代码）

START_ANIMATION_THREAD（0x2cbda8）：
  new std::thread(showBootLogoAnimation, fd, crtc, window, connector, mode, fb).detach()
  // 跳过静态 logo，直接进入共同尾部
```

| 优先级 | 文件（设备路径） | 大小 | 触发条件 | 持续时间 | 证据 |
|--------|------------------|------|----------|----------|------|
| 1（最高） | `/etc/miniapp/resources/youdao_ota_logo.bmp` | 1078272 B | `/userdata/cfg/ota_finish` 存在 | 一帧静态，**只显示一次**（显示前删 flag），之后交棒动画/静态 logo | 0x2cb244 → 0x2cba80 → 0x2cbab0 |
| 2 | `/etc/miniapp/resources/boot_animation/0.bmp … 21.bmp` | 22×1078272 B | 无 ota_finish **且** `device_provisioned==true` **且** `/tmp/.MCU_status` 存在 | 22 帧 × 100 ms ≈ 2.2 s，最后一帧保持到 `bootComplete` | 0x2cb324 → 0x2cbda8；`_annot_showBootLogoAnimation.asm` |
| 3 | `/etc/miniapp/resources/youdao_startup_logo.bmp` | 1078272 B | 无 ota_finish，且（未 provisioned 或 无 /tmp/.MCU_status） | 静态一帧，保持到 home app 绘制 | 0x2cb1d0 路径串、0x2cb6cc `drmModeSetCrtc` |

**实测当前设备状态**：

- `/userdata/cfg/ota_finish` **不存在**（`ls /userdata/cfg` 无此项）→ 不显示 OTA logo；
- `/tmp/.MCU_status` **不存在**（`No such file or directory`）→ 动画线程不启动；
- 因此当前设备重启 miniapp 栈会显示**静态 startup logo**，dmesg 无 `logo ani finished`（与 §5 实测一致）。

> 为什么工程机上"看不到动画"：以上三条是并列 flag 条件。`/tmp` 是 tmpfs，`/tmp/.MCU_status` 由与 MCU 通信的守护进程创建；`device_provisioned` 来自 `__PRESET__` SharedPreferences（出厂/首次配网流程写入）。【推断】量产机首发时 MCU 进程先就绪 → 动画播放；反复重启 miniapp 栈的工程机可能缺少该 flag。要稳定复现动画，需在 falcon 启动前创建 `/tmp/.MCU_status`（写 tmpfs 不落盘、可逆），属后续验证项。

### 3.7 结束时机：`bootComplete` 与 `windowBootComplete`

#### 3.7.1 `NativeWindow::bootComplete()`（0x6857f0，0x104 字节）

```cpp
void NativeWindow::bootComplete() {
    system("echo \"[test_start_up_time] bootComplete\" > /dev/kmsg"); // 0x8ae380
    pthread_mutex_lock(&NativeWindow::m_bootMutex);                    // 0xa4bd08
    if (this->m_bootCompleted /* this+0x14 */) { unlock; return; }
    NativeWindow::_stopAnimation = true;              // 0xa4f3e8，stlrb(release)
    NativeWindow::m_bootCVE.notify_all();             // 0xa4d348
    YLog(0x10, "NativeWindow: bootComplete _stopAnimation: %d\n",     // 0x8ae3b8
         (int)(bool)_stopAnimation);
    this->m_bootCompleted = true;                     // strb [this+0x14]
    this->requestRender();                            // vtable[+0x48]
    pthread_mutex_unlock(&NativeWindow::m_bootMutex);
}
```

结论：`bootComplete` 是动画线程**唯一正常停止开关**：结束 22 帧循环并触发一次重绘，把控制权交还上层 UI。

#### 3.7.2 `falcon::windowBootComplete()` 与 JS 绑定

`falcon::windowBootComplete()`（0x2e69b0，0x418 B）**不直接调用** `NativeWindow::bootComplete`，而是：

1. 构造名字 `"windowBootComplete"`（0x87aea0）；
2. `JQuick::bind<void(*)()>(falcon::windowBootComplete)`（PLT 0x272dc0）→ 生成 JS 可调用的 `JQuick::Function`；
3. 创建 JQuick 线程任务对象（mutex/condition），`jquick_thread_create(fn, arg)`（0x2894e0）投递执行；
4. 失败 `YLog_print(8, ...)`。

即 `windowBootComplete` 是"绑定给 JS 的注册动作"，真正"完成启动"的闭包跑在 JQuick 线程（函数指针在 0x2e5f40 附近）。

另一个易误解 API：`falcon::JSAms::nativeWindowBootComplete(JQFunctionCallbackInfo&)`（@0x2e9c90，`.dynsym` 大小 4）反汇编只有一条 `ret`：

```text
0x2e9c90:  ret
0x2e9c94:  nop
0x2e9c98:  nop
0x2e9c9c:  nop
```

即桌面 app 里 `OccPreviewPage.js` 的 `$am.nativeWindowBootComplete()` 在 X7 上是**空操作**（兼容旧机型的遗留 API）。真正结束原生 logo 的是 home 页面 mounted 后的 `closeBootLogo()`（见 §9.2）；其 JSAPI 实现在 `_re/lib/libjsapi_export_core.so`（`JSGlobalProxy::closeBootLogo` / `JSystemInfoProxy::closeBootLogo`）与 `_re/lib/libyddal_business_core.so`（`YDALAPI::YSystemInfoModule::closeBootLogo`），最终经 HAL 回调到 `NativeWindow::bootComplete`（【推断】最后一跳无直接 BL 证据，需运行时 hook 验证；可确定的是 kmsg 时序：`bootComplete` 出现在 `home==finish` 后 14 ms）。

---

## 4. 帧文件格式规范（制作工具必须严格遵守）

### 4.1 物理布局

| 属性 | 值 | 证据 |
|------|----|------|
| 文件数 | 22（`0.bmp` … `21.bmp`） | `ls -la /etc/miniapp/resources/boot_animation`【实测】 |
| 每文件大小 | 1078272 B | `ls -l` 全部一致【实测】 |
| 文件头 | **无**（无 `BM`、无 BITMAPINFOHEADER） | `xxd -l 16` 直接像素【实测】 |
| 行数（height） | 936 | DRM mode `280x936p60`【实测】 |
| 行 pitch（像素） | 288（=1152 B） | DRM summary `pitch: 1152`【实测】 |
| 每行可见像素 | 280 | DRM src rect 280×936【实测】 |
| 每行 padding | 8 像素（32 B，右侧） | 1078272 − 280×936×4 = 32×936【实测】 |
| 像素格式 | 4 B/px，`AR24` 小端 = **B,G,R,A** | `drmModeAddFB2(..., "AR24", ...)` @0x2c7ab0；A 恒 255【实测】 |
| 行序 | 从上到下（屏幕顶行在文件开头） | bbox 统计：文字出现在 y≈399..935（画面下半部）【实测】 |
| 列序 | 从左到右（x=0 在行首） | bbox x0..279【实测】 |

校验：

```text
1078272 = 936 × 288 × 4
1078272 = 936 × 1152
280 × 936 × 4 = 1048320（可见区）
1078272 − 1048320 = 29952 = 936 × 32（右侧 padding）
```

### 4.2 为什么是 BGRA 而不是 RGBA

对全部 22 帧 + startup + ota，按 `(936, 288, 4)` reshape 后逐通道统计（`_re/bmp_inspect.py`）：

| 字节偏移 | 若 RGBA | 若 BGRA | 实测 |
|----------|---------|---------|------|
| byte 0 | R | B | 值 0..255 变化（frac255=0） |
| byte 1 | G | G | 变化 |
| byte 2 | B | R | 变化 |
| byte 3 | A | A | **恒 255（unique=1）** |

byte 3 恒 255 只说明 **alpha 在第 4 字节**，它本身不能区分 B/R 顺序（B,G,R,A 与 R,G,B,A 的 A 都在第 4 字节）。真正判据有两条：① 按 RGBA 解释时 `0.bmp` 渲染成橙色涡流，按 BGRA 解释才是蓝色，与 §4.3 的画面描述和真机设计一致；② DRM 使用 `AR24`（小端 `ARGB8888` = 内存 B,G,R,A）。故内存序为 **B,G,R,A**。

> 2026-12-12 补：`sdk/tools/make_boot_bmp.py` 已按 BGRA 输出，并用 startup logo、`0.bmp`、OTA logo 三份原始文件做“解码→936×280→重编码”逐字节往返，SHA256 全部相同。

### 4.3 内容与画面描述【实测】

正确 reshape 渲染后（`_re/bmps/*_p.png`、`_re/bmps/montage.png`）：

- **动画帧**：黑色背景 + 屏幕底部蓝色发光涡流；白色/浅灰 `Youdao`/`有道` 字母从底部旋转飘落并逐渐成型。22 帧亮度单调增加（RGB 均值 f00=15.32 → f21=25.02），相邻帧平均绝对差 2.4–5.3 → 连续动画而非重复帧。
- **startup logo**（`youdao_startup_logo.bmp`）：纯黑底 + 中央竖排白色 `有道 youdao` 字样（bbox x115..173、y319..617）。
- **ota logo**（`youdao_ota_logo.bmp`）：彩色图案（bbox x97..186、y363..571），渲染图见 `_re/bmps/ota_p.png`。

逐帧非黑 bbox（`(936,288,4)`，阈值 g>16）：

| 帧 | x 范围 | y 范围 | 非黑像素 |
|----|--------|--------|----------|
| f00 | 0..279 | 448..935 | 56890 |
| f10 | 0..279 | 451..935 | 74660 |
| f21 | 0..279 | 399..935 | 80841 |
| startup | 115..173 | 319..617 | — |
| ota | 97..186 | 363..571 | — |

右侧 padding 列 x=280..287 非黑比例 ≈0（f21 仅 0.0005）→ padding 必须纯黑（`00 00 00 ff`）。

### 4.4 本地查看/校验命令

```bash
# 1) 拉一帧
adb pull /etc/miniapp/resources/boot_animation/0.bmp _re/bmps/f00.bmp

# 2) 校验大小
python -c "import os;print(os.path.getsize(r'_re/bmps/f00.bmp'))"   # 1078272

# 3) 手工渲染成 PNG（不依赖 BMP 解码器）
python _re/bmp_portrait.py       # 输出 _re/bmps/f00_p.png 等

# 4) hexdump 看首行（B G R A 重复）
adb shell 'xxd -l 64 /etc/miniapp/resources/boot_animation/0.bmp'
```

---

## 5. 启动时序（真机实测）

### 5.1 kmsg 标记表

```bash
$ adb shell 'dmesg | grep -a test_start_up_time'
[ 2451.402935] [test_start_up_time] show logo start
[ 2452.751363] [test_start_up_time] primaryStartup->initial
[ 2452.796975] [test_start_up_time] primaryStartup->startup
[ 2452.808082] [test_start_up_time] startup==preload==start
[ 2458.027368] [test_start_up_time] startup==preload==finish
[ 2458.039203] [test_start_up_time] startup==home==start
[ 2458.433633] [test_start_up_time] startup==home==finish
[ 2458.447475] [test_start_up_time] bootComplete
```

标记来自 `system("echo \"[test_start_up_time] ...\" > /dev/kmsg")`，全部由 **libfalcon.so** 打出（不是 shell），因此是准确的进程内时序点：

| 标记 | 产生位置 | 证据 |
|------|----------|------|
| `show logo start` | `greenui::NativeWindow::create()` 建完 fb 后 | 0x2cb104；字符串 0x879a28 |
| `primaryStartup->initial` | `falcon::bootStrap()` 调 `PrimaryStartup::initial()` 前 | 0x2e62c8（`_re/_annot_bootStrap.asm:109-111`） |
| `primaryStartup->startup` | `bootStrap` 在 `initial`/`SecondaryStartup::initial` 之后、`startup()` 之前 | 0x2e665c（`_re/_annot_bootStrap.asm:338-340`） |
| `startup==preload==start/finish` | `PrimaryStartup::startup` → `launchPreloadApp()` 前后 | `_re/_annot_ps_startup.asm` 0x2f5bc0 附近 |
| `startup==home==start/finish` | `PrimaryStartup::launchHomeApp()` 首尾 | `_re/_annot_launchHomeApp.asm:108-109`、`161-162` |
| `bootComplete` | `greenui::NativeWindow::bootComplete()` | 0x68580c；字符串 0x8ae380 |

### 5.2 差值分析

| 区段 | 耗时 | 说明 |
|------|------|------|
| `show logo start` → `primaryStartup->initial` | **1348 ms** | 窗口/DRM 初始化 + logo 显示（本次静态 logo） |
| `initial` → `startup` | **46 ms** | preset app 校验/安装（`initial()`） |
| `startup` → `preload finish` | **5221 ms** | **最大头**：preload 页面（预加载/首屏资源准备） |
| `preload finish` → `home start` | **12 ms** | 切换桌面 app |
| `home start` → `home finish` | **394 ms** | `FalconStack::startApp(homeAppId, "index", params, time)` + 首帧渲染 |
| `home finish` → `bootComplete` | **14 ms** | 桌面 JS mounted → closeBootLogo → 原生 bootComplete |
| **合计** | **≈7035 ms** | show logo → bootComplete |

备注：本次是 **miniapp 栈重启**（dmesg 首行 `[ 2450.879634] before miniapp`，uptime 已 2450s），不是内核冷启动；完整冷启动还要加 uboot/kernel 时间。缓冲被清过（`before miniapp` 之前 kmsg 丢失），因此 `show logo start` 之前的时间无法从这份 dmesg 取得。

### 5.3 完整链路（原生 → 运行库 → JS）

```text
uboot/kernel
  └─ /etc/inittab → /etc/init.d/rcS
       └─ /etc/init.d/S50launcher            # 启动 hal services（runOtaMgr 等）
       └─ ...                                # 其它 S 脚本
            └─ (启动 falcon / miniapp 进程；dmesg "before miniapp")
                 │
                 ├─ libfalcon: falcon::bootStrap(bool)
                 │    ├─ BootTimeTrack::Instance()->track("...bootStrap...")
                 │    ├─ new falcon::PrimaryStartup()
                 │    ├─ system("echo [test_start_up_time] primaryStartup->initial > /dev/kmsg")
                 │    ├─ PrimaryStartup::initial()
                 │    │    ├─ 读 /etc/miniapp/resources/local_packages.json
                 │    │    ├─ preset_app_installed / device_provisioned（__PRESET__）
                 │    │    └─ install_system_app(GUIDE / OCRPREVIEW / ...)
                 │    ├─ (secondary_section_initialed → SecondaryStartup::initial(bool))
                 │    ├─ system("echo [test_start_up_time] primaryStartup->startup > /dev/kmsg")
                 │    └─ PrimaryStartup::startup()
                 │         ├─ device_provisioned = SharedPreferences("__PRESET__").getBool("device_provisioned")
                 │         ├─ launchPreloadApp()      # preload 5221ms
                 │         ├─ launchHomeApp()
                 │         │    ├─ kmsg "startup==home==start"
                 │         │    ├─ FalconStack::startApp(homeAppId, "index", params, now)
                 │         │    └─ kmsg "startup==home==finish"（≈394ms 后）
                 │         ├─ (launchGuideApp / launchOcrPreviewApp 等)
                 │         └─ Handler::postDelayed(...)
                 │
                 └─ NativeWindow::create()（窗口创建）
                      ├─ kmsg "show logo start"
                      ├─ 决策：ota_finish? → OTA logo（一次性）
                      │        else provisioned && /tmp/.MCU_status? → 动画线程
                      │        else → youdao_startup_logo.bmp（静态）
                      └─ 动画线程: 22 × (读帧 + memcpy + SetCrtc + nanosleep 100ms)
                           ↘ 等 bootComplete: _stopAnimation=true + notify_all

JS 层（home app，页面 index）:
  indexPage.created()
    ├─ createBootAnimation(): components.BootAnimation = BootAnimation
    └─ 根据 supportBootAnimationTheme 决定 isEntrancesAnimationReady 初值
  indexPage.mounted()
    ├─ $nextTick → globalManager.closeBootLogo()   ← 触发原生 bootComplete
    └─ ...
  <BootAnimation v-if="isStartBootEntranceAnimation">   ← index-e11cf169.js:5089
    └─ mounted(): 500ms 后 $emit("entrancesAnimationReady")
         └─ indexPage.entrancesAnimationReady(): isEntrancesAnimationReady = true
              └─ 开始竖排指示器/入场动效
```

### 5.4 `windowBootComplete` / `bootComplete` 什么时候触发

- **`bootComplete`（原生）**：home app 首帧渲染后的 `closeBootLogo()` 触发（kmsg 证据：`home==finish` 后 14 ms）。第一次调用有效（`m_bootCompleted` 保护，重复调用直接返回）。
- **`windowBootComplete`（JS 绑定）**：JQuick 注册给 JS 的"启动完成"任务函数，内部走 JQuick 线程；与 `closeBootLogo()` 是两条路径（用于 app 级"窗口启动完成"通知，触发点见 §9.2 与附录 C）。
- **`nativeWindowBootComplete`（JSAms）**：空函数（`ret`），调用无副作用。

---


## 6. OTA logo flag 与 misc / ota_shm_data

### 6.1 flag 文件：`/userdata/cfg/ota_finish`

- 类型：普通文件（存在即真）；
- 写入者：OTA 升级流程（`runOtaMgr` / update 引擎一侧，写完新槽位、重启前创建）；
- 读取者：`greenui::NativeWindow::create`（`FileUtil::FileExists`，0x2cb244）；
- 生命周期：**显示 OTA logo 之前立即 `DeleteFile`**（0x2cbab0）→ "OTA 后第一屏只显示一次"；
- 实测：当前设备 `/userdata/cfg/` 下没有该文件 → 不进入 OTA 分支。

### 6.2 `/userdata/cfg/ota_shm_data`（8192 B）

- 实测 8192 字节，前 256 字节全 0；
- 【推断】OTA 状态共享内存快照（misc 信息镜像），供 `runOtaMgr`/UI 读取，**不是** logo flag；
- 若要伪造 OTA 首屏，正确做法是 `touch /userdata/cfg/ota_finish`，而不是改 `ota_shm_data`。

### 6.3 misc 分区（p5）

- 设备节点：`/dev/block/by-name/misc`（无 `/dev/misc`）；
- 【推断】保存 bootloader/OTA 控制信息（`bootloader_message`），`update_engine --misc=...` 会使用；与 logo flag 无关（flag 在 `/userdata` 明文文件）。
- 只读验证命令（不写）：

```bash
adb shell 'dd if=/dev/block/by-name/misc bs=4096 count=2 2>/dev/null | xxd | head -20'
adb shell 'ls -l /usr/bin/update_engine* /usr/bin/runOtaMgr 2>/dev/null'
```

---

## 7. 修改方案（可逆，重点）

### 7.1 前提约束（实测）

```bash
$ adb shell 'cat /proc/mounts' | grep -E ' / | /userdata | /userdisk '
/dev/mmcblk0p11 / erofs ro,relatime,... 0 0
/dev/mmcblk0p12 /userdata ext4 rw,... 0 0
/dev/mmcblk0p13 /userdisk ext4 rw,... 0 0
```

| 约束 | 含义 |
|------|------|
| `/` 是 erofs **ro** | 不能直接改 `/etc/miniapp/resources/boot_animation/*` |
| `/userdata`、`/userdisk` 可写 | 新帧文件放这里 |
| 已有 bind mount 先例 | `/etc/asound.conf`、`/etc/hosts`、`/etc/input-event-daemon.conf`、`/usr/bin/bluealsa` 都是单文件 bind 挂载【实测】→ 内核支持，系统启动脚本里有现成模板 |
| init 顺序 | `/etc/init.d/rcS` 按文件名顺序执行 `for i in /etc/init.d/S??*`；实测列表：S01DisableDebugUart S01systeminit S10async_commit.sh S20blocklink S20urandom S21mountall.sh S22-app-launcher S22syslogd S23klogd S23sysctl S40load_modules S41dhcpcd S49ntp S50launcher S51meta_check S80dnsmasq S99-auto-reboot S99_run_test_scripts S99collect_panic S99crond S99input-event-daemon【实测】 |
| 现有用户可写钩子 | `/etc/init.d/S99_run_test_scripts` 会执行 `/userdisk/skip_re/skip_login.sh`（**rootfs 只读，但脚本在可写分区**）→ 不修改系统分区即可注入的先例 |
| S50launcher 不启动 falcon | `/etc/init.d/S50launcher` 只启动 hal services（`guardian_run_service`：run_uevent_monitor / run_input_event_monitor / runBluez / runBlueAlsa / runBtMgr / runOtaMgr）、删除 `/data/applog/ota.log`、执行 `en_swap.sh`【实测】→ falcon 由别的组件（guardian/respawn）拉起，这决定 bind 钩子位置（§7.6） |

`S99_run_test_scripts` 全文（实测，221 行脚本里引用的关键片段）：

```sh
#! /bin/sh
[ -f /userdisk/skip_re/skip_login.sh ] || exit 0
start() {
	printf "Starting test script: skip_login.sh "
    /userdisk/skip_re/skip_login.sh &
	echo "done"
}
stop() {
	printf "Stopping test script: skip_login.sh "
	killall skip_login.sh
	echo "done"
}
restart() { stop; start; }
case "$1" in
  start) start ;;
  stop) stop ;;
  restart|reload) restart ;;
  *) echo "Usage: $0 {start|stop|reload|restart}"; exit 1 ;;
esac
exit $?
```

### 7.2 方案 A（推荐）：`mount --bind` 覆盖

原理：在 falcon 进程读取 logo 文件之前，把 `/userdata/tmp_x7/boot_animation` 目录 bind 到 `/etc/miniapp/resources/boot_animation`（或单文件 bind 到 `0.bmp` / `youdao_startup_logo.bmp`）。挂载点覆盖，**只读分区一个字节都不改**，`umount` 立即还原。

#### A.1 目录级 bind（替换整组帧）

```bash
# 1) 建可写工作目录（不碰系统）
adb shell 'mkdir -p /userdata/tmp_x7/boot_animation'

# 2) 推入新帧（文件名必须 0.bmp..N-1.bmp，大小必须 1078272）
adb push out_frames/0.bmp  /userdata/tmp_x7/boot_animation/0.bmp
adb push out_frames/1.bmp  /userdata/tmp_x7/boot_animation/1.bmp
# ...

# 3) 校验帧数与大小
adb shell 'ls /userdata/tmp_x7/boot_animation | wc -l'
adb shell 'ls -l /userdata/tmp_x7/boot_animation | head'

# 4) bind 覆盖（不删原文件）
adb shell 'mount --bind /userdata/tmp_x7/boot_animation /etc/miniapp/resources/boot_animation'

# 5) 验证
adb shell 'mount | grep boot_animation'   # 应出现 bind 记录
adb shell 'ls /etc/miniapp/resources/boot_animation | wc -l'

# 6) 回滚（重启后自动失效；手动执行）
adb shell 'umount /etc/miniapp/resources/boot_animation'
```

**生效时机问题（关键）**：动画在 falcon 进程的 `NativeWindow::create()` 里读取（kmsg `show logo start`，启动早期）。bind 必须在 **falcon 启动之前** 完成：

1. **临时验证（adbd 在线）**：bind 后重启 miniapp 栈（不重启系统），或重启设备后通过 adb 二次 bind 再重启栈；用于确认效果（脚本提供 `test` 子命令）。
2. **持久化（脚本目标）**：需要一个开机早期执行的用户可写钩子。候选：
   - `/etc/init.d/S99_run_test_scripts` → `/userdisk/skip_re/skip_login.sh`（**官方注入点，脚本在可写分区**）——若 S99 早于 falcon 启动则把 bind 命令加进去即可持久生效；若 falcon 在 S50launcher 阶段启动则太晚，需要更早的钩子（待验证，见 §7.6）。
   - 其余 `S??` 脚本均在只读分区，无法新增；若系统有读取可写路径的启动配置（如 `/etc/guardian/*.conf`），可优先检查（待验证）。
3. **单文件 bind**（只换某几张或静态 logo）：

```bash
adb shell 'mount --bind /userdata/tmp_x7/0.bmp /etc/miniapp/resources/boot_animation/0.bmp'
adb shell 'mount --bind /userdata/tmp_x7/startup.bmp /etc/miniapp/resources/youdao_startup_logo.bmp'
adb shell 'umount /etc/miniapp/resources/boot_animation/0.bmp'
```

#### A.2 帧数扩展/缩减（是否只能 22 帧？）

**可以改。帧数 = 目录内普通文件数**：

- `0.bmp..21.bmp` → 22 帧（默认）；
- `0.bmp..29.bmp` → 30 帧（动画时长 30×100ms = 3.0s，若 bootComplete 更早则被截断）；
- 只放 1 个 `0.bmp` → 1 帧（等同静态图，但走动画线程）；
- **风险**：目录里混入非数字文件名（`.DS_Store`、`readme.txt` 等）会让 `frameCount` +1，而循环拼不出对应 `%d.bmp` → 该帧读取失败（打印 `thread read file %s failed!`）。新目录必须**只**含 `0..N-1.bmp` 且数量 = N。
- 实际显示时长 ≈ min(帧数×100ms, 到 bootComplete 的时间)。实测（uptime 绝对值）：show logo 1.749s → bootComplete 4.131s，即 **show logo 之后约 2.38s** 就 bootComplete；22 帧（2.2s）刚好放完、几乎没有余量。想放更长的动画必须先把 home 启动拖慢，不可取。
- 容易混淆的另一个 5.7s：那是 /etc/init.d/S99_run_test_scripts（唯一可用的第三方钩子）开始执行的时刻，**晚于第一屏约 4 秒**，所以 S99 里的 bind mount 只对「下一次开机」生效。完整时序表见 docs/12 §3.1。

### 7.3 方案 B：只做"OTA 后第一屏"

不动动画目录，只替换 OTA logo 触发：

```bash
# ota logo 文件本身在只读分区，需配合单文件 bind：
adb push my_ota_logo.bmp /userdata/tmp_x7/ota_logo.bmp
adb shell 'mount --bind /userdata/tmp_x7/ota_logo.bmp /etc/miniapp/resources/youdao_ota_logo.bmp'
adb shell 'touch /userdata/cfg/ota_finish'      # 让 create() 走 OTA 分支
# 显示一次后系统自己删除 ota_finish；文件 bind 保持到 umount
adb shell 'umount /etc/miniapp/resources/youdao_ota_logo.bmp'
```

优点：改动面最小；缺点：只影响"OTA 后第一屏"，不能替换日常动画。

### 7.4 方案 C：直接改只读分区（**不做**）

- 需要 remount rw / 重打包 erofs / 刷 system 分区：破坏 OTA 一致性/签名校验、变砖风险高、不可逆；
- X7 是 A/B 分区（system_a/system_b + `androidboot.slot_suffix=_b`），直接改当前槽位可能导致下次 OTA 失败；
- 本文档与脚本**不提供**任何写系统分区操作。

### 7.5 配套脚本：`docs/scripts/install-boot-animation.sh`

脚本已落盘（221 行，`bash -n` 语法检查通过；**未在真机执行过**，第一次用请先跑 `check` 子命令做只读体检）。职责：

1. 前置检查：`adb devices`、`adb shell id` 为 root、`mount` 确认 rootfs 是 erofs ro（若是 rw 直接中止）；
2. 记录现场：`cat /proc/mounts > /userdata/tmp_x7/mounts.before`（只记录，不动系统文件）；
3. 上传：把本地帧目录推到 `/userdata/tmp_x7/boot_animation/`，逐帧校验大小 = 1078272、命名连续、无多余文件；
4. 挂载：`mount --bind`；验证 `mount` 记录与设备侧帧数；
5. 可选：`--mcu-status` 创建 `/tmp/.MCU_status`（tmpfs，可逆）以触发 22 帧动画线程；`--startup-logo` / `--ota-logo` 做单文件 bind；
6. 回滚（`uninstall`）：遍历三个挂载点 `umount` + 删除 `/userdata/tmp_x7`（只删自己建的目录）。

> 脚本只操作 `/userdata/tmp_x7/` 前缀与内核挂载表，**不写任何系统文件**，掉电/重启自动复原。

### 7.6 待验证项（需要真机执行，脚本预留命令）

1. falcon/miniapp 进程的**确切启动者与时间点**（决定 bind 钩子位置）：`ps -ef` 父进程、`grep -r "before miniapp" /etc /usr/bin /oem`；
2. `/tmp/.MCU_status` 的创建者（决定能否稳定复现 22 帧动画）：`grep -r MCU_status /etc /usr/bin /oem`；
3. `S99_run_test_scripts` 与 falcon 启动的先后：对比 kmsg `before miniapp` 与 `show logo start` 间隔、S99 脚本日志；
4. bind 覆盖后 `readdir` 是否仍返回 DT_REG（ext4/tmpfs 均返回 DT_REG，预期成立，需实测；帧数 >22 的行为也要实测）；
5. `cfg.json` 被 bind 覆盖后 `getConfig("vue").boot_animation_frame_delay` 是否生效（预期生效，需实测）。

---

## 8. 帧制作工具：`tools/make_boot_frames.py`

（脚本本体已落盘；本节是规格与用法。**本地已验证**：用设备帧转 PNG 再 `--check`、`--preview` 往返，输出 1078272 B、A 通道恒 255、B/G/R 变化，与本机设备帧一致）

### 8.1 输出规格（由 §4 反推，硬性要求）

| 项 | 值 |
|----|----|
| 每帧文件大小 | **必须恰好 1078272 字节** |
| 逻辑尺寸（可见区） | 280 × 936（竖屏） |
| 存储布局 | 936 行 × 288 px × 4 B |
| 每行 | 前 280 px = 图像，后 8 px = `00 00 00 FF` |
| 字节序 | B, G, R, A |
| 行序 | 图像第 0 行（顶部）在文件最前 |
| 文件头 | 无 |
| 文件名 | `0.bmp`, `1.bmp`, …（无前导零） |

### 8.2 输入与用法

```bash
# 1) 图片序列 -> 帧（任意尺寸输入，内部缩放到 280x936 可见区）
python tools/make_boot_frames.py --input frames/ --out _out/boot_anim/

# 2) 视频（MP4）-> 帧（需要 ffmpeg；按 --fps 抽帧，默认 10 = 100ms/帧）
python tools/make_boot_frames.py --input demo.mp4 --out _out/boot_anim/ --fps 10

# 3) 校验已有目录是否符合设备规格（可与设备帧对比）
python tools/make_boot_frames.py --check _re/bmps/
python tools/make_boot_frames.py --check /userdata/tmp_x7/boot_animation   # 先 adb pull

# 4) 把设备原始帧渲染成 PNG 预览
python tools/make_boot_frames.py --preview _re/bmps/ --out-png _out/preview/
```

### 8.3 帧数限制与建议

- **不是固定 22**（见 §7.2 A.2）：帧数 = 输出目录里 `0..N-1.bmp` 的数量；
- 原生侧无上限检查，但**总时长受 bootComplete 约束**；建议 10–40 帧（1.0–4.0 s）；
- 100 ms/帧 = 10 fps；想改延时需改 `cfg.json` 的 `"vue":{"boot_animation_frame_delay":N}`（【推断】需同时 bind 覆盖 cfg.json，当前 X7 cfg.json 无此键）；
- 每帧 1 MiB，22 帧 ≈ 22.5 MiB；放 `/userdata` 无压力，用完清理。

### 8.4 制作注意事项

1. 画面必须 **竖屏构图**（280 宽 × 936 高），最终按 DRM 物理层直接刷屏，没有旋转；
2. 顶部/底部不要放关键内容（圆角/边框可能遮挡，参考 `_re/bmps/*_p.png`）；
3. 首帧建议接近纯黑（冷启动观感平滑，原厂 f00 RGB 均值仅 15.3）；
4. 末帧建议与静态 startup logo 构图一致，避免"动画末帧 → 静态 logo → 桌面"跳变；
5. 不能用透明 PNG 的 alpha 语义（设备不做混合，A 必须写 255）。

---

## 9. JS 入场动画层（桌面 app）

### 9.1 组件结构（反汇编证据）

`_re/pkg/home/a/BootAnimation-fe1724f7.js.bin`（3990 B，118 atoms）用 `qjs_disasm.py` 反汇编，关键字节码见 `_re/dis/BootAnimation.disasm.txt`。

```js
// src/components/BootAnimation.vue（按字节码还原）
export default {
  name: "BootAnimation",
  data() {
    // 若未设置主题，兜底 globalThemeName = "theme-coco"
    return { initStartUpAnimationReady: false };
  },
  computed: {
    initAnimationSrc() {
      const t = this.globalThemeName;
      return (t === "theme-popcorn" || t === "theme-y02-1")
        ? this.popcornAnimationSrc
        : this.orangeAnimationSrc;
    },
    orangeAnimationSrc() {
      return this.createImgList(this._imagePath + "/bootAnimation", 92);
    },
    popcornAnimationSrc() {
      return this.createImgList(this._imagePath + "/bootAnimation/popcorn", 102);
    },
  },
  methods: {
    // 返回 [dir/0000.png, dir/000.png, dir/001.png, ... dir/0NN.png]
    createImgList(dir, count) {
      return [dir + "/0000.png"].concat(
        Array.from({ length: count + 1 }, (_, i) =>
          dir + "/" + String(i).padStart(3, "0") + ".png")
      );
    },
  },
  mounted() {
    console.log("mount boot animation=====" + this._imagePath);
    clearTimeout(this.delaySendBootAnimationReadyTimer);
    this.delaySendBootAnimationReadyTimer = setTimeout(() => {
      this.$emit("entrancesAnimationReady");          // 500ms 后通知父页面
      console.warn("emit start entrance animation");
      this.initStartUpAnimationReady = true;
      clearTimeout(this.delaySendBootAnimationReadyTimer);
      this.delaySendBootAnimationReadyTimer = 0;
    }, 500);
  },
  beforeDestroy() {
    this.$emit("entrancesAnimationExceptDestory");
    this.initStartUpAnimationReady = false;
    clearTimeout(this.delaySendBootAnimationReadyTimer);
    this.delaySendBootAnimationReadyTimer = 0;
  },
  render(h) {
    return h("image-frame", {
      staticClass: ["boot-anim"],
      attrs: {
        src: this.initAnimationSrc,
        autoPlay: true,
        loopCount: "1",
        interval: "40",              // 40 ms/帧！
      },
      on: {
        end: () => this.$emit("onAnimationEnd"),
        click: () => this.$emit("__ignoreClicked"),
      },
    });
  },
};
```

### 9.2 与桌面其它页面的协作

| 环节 | 文件:行 | 行为 |
|------|---------|------|
| 注册组件 | `_re/decomp/home/indexPage-b6434364.js:6311-6316`（`createBootAnimation()`） | `this.bootAnimationComponent = "BootAnimation"` |
| 主题支持列表 | `_re/decomp/home/indexPage-b6434364.js:6041` | `supportBootAnimationTheme`（如 `theme-orange` → `theme-y02-1`） |
| 是否渲染 | `_re/decomp/home/indexPage-b6434364.js:7697-7701`（`isStartBootEntranceAnimation()`） | `supportBootAnimationTheme.includes(globalThemeName) && globalSubThemeName !== "theme-y18"` |
| 模板门控 | `_re/decomp/home/index-e11cf169.js:5089` | `e.isStartBootEntranceAnimation ? o(e.bootAnimationComponent) : e._e()` |
| 收到完成 | `_re/decomp/home/indexPage-b6434364.js:7424-7427`（`entrancesAnimationReady()`） | `this.isEntrancesAnimationReady = true` |
| 销毁补偿 | `_re/decomp/home/indexPage-b6434364.js:7483-7486`（`entrancesAnimationExceptDestory()`） | 立即置 ready |
| 首帧后关原生 logo | `_re/decomp/home/indexPage-b6434364.js:6159-6162` | `$nextTick(() => globalManager.closeBootLogo())` |
| 状态消费 | `_re/decomp/home/index-e11cf169.js:5085` | `e.isEntrancesAnimationReady.value = e.verticalIndicatorsShowing` |

JS 侧资源（`_re/pkg/home/a/assets/images/y02/bootAnimation/`）共 94 个文件：

```text
0000.png        5419 B   ← 首帧占位（createImgList 固定第一个元素）
000.png       119660 B
001.png .. 092.png        ← 共 92 个（3 位补零）
popcorn/                  ← theme-popcorn 用的另一套（102 帧）
```

`0000.png` 与 `000.png` 同时存在是**故意**的：数组第 0 元素固定 `/0000.png`，之后拼 `/%03d.png`。

### 9.3 能否"只改 JS 层"做自定义开机动画？

**结论：不能完全替代原生 22 帧动画，但可以在"原生 logo 之后、home 首帧之前"插入一段 JS 动画。**

| 维度 | 原生 22 帧动画 | JS BootAnimation（image-frame） |
|------|----------------|--------------------------------|
| 显示时间点 | falcon 进程 `NativeWindow::create()`，**最早**（`show logo start` 附近） | home app 页面创建/挂载后（`home==finish` 之后，约 show logo 后 5.7 s） |
| 帧来源 | `/etc/miniapp/resources/boot_animation/*.bmp` 原始 BGRA | `assets/images/y02/bootAnimation/*.png` |
| 帧率 | 100 ms | 40 ms |
| 帧数 | 目录文件数（22） | 94（orange）/ 104（popcorn） |
| 实现层 | libfalcon.so（C++） | home app Vue 组件（QuickJS） |
| 修改风险 | 中（bind 可逆） | 低层风险但需替换桌面 app 包（签名/安装流程），且破坏 `closeBootLogo` 时序会让原生 logo 卡住 |
| 能否完全替代 | — | **不能**：JS 跑起来之前黑屏/原生 logo 阶段无法覆盖 |

**"只改 JS"的可行做法**（不建议作为默认方案，技术上可行）：

1. 改 home app 包里 `assets/images/y02/bootAnimation/` 的 PNG 序列（换图、增减帧）→ 唯一不碰原生/挂载的定制点；
2. 改 `interval`（40ms）与 `loopCount`，或改 `mounted()` 的 500ms 延迟 → 控制入场时长与 `entrancesAnimationReady` 时机；
3. 强制主题走 `theme-popcorn` 分支可播 popcorn 套图（但是否渲染由 indexPage 的 `isStartBootEntranceAnimation()` 门控，需主题命中 `supportBootAnimationTheme`）；
4. 风险：home app 是系统 app（`/oem` 或 `/etc/miniapp` 下），替换需重新签名/安装；时序被破坏时 `_stopAnimation` 不置位，原生动画线程会一直等。**改 JS 比 bind 更危险**（影响整机 UI），建议只在有完整包替换+回滚方案时使用。

**推荐组合**：原生 22 帧（bind，方案 A）负责"最早一屏"，JS BootAnimation（换图）负责"home 首帧入场"，两者互不影响。

---

## 10. 附录

### 10.1 关键字符串表（`_re/lib/libfalcon.so` .rodata）

| 地址 | 字符串 | 用途 |
|------|--------|------|
| 0x8ae428 | `/etc/miniapp/resources/boot_animation` | 帧目录 |
| 0x8ae450 | `Error opening directory: ` | opendir 失败日志 |
| 0x8ae470 | `frameCount: %d\n\n` | 帧数日志 |
| 0x879650 | `/etc/miniapp/resources/boot_animation/%d.bmp` | 帧路径模板（44 B） |
| 0x879680 | `start thread boot animation` | 线程启动日志 |
| 0x8796a0 | `Animation interrupted` | 被打断日志 |
| 0x8796d8 | `echo "[test_start_up_time] logo ani finished" > /dev/kmsg` | 动画结束 kmsg |
| 0x879750 | `thread read file %s failed!` | 读帧失败 |
| 0x879798 | `logo to not exist %s` | logo 不存在 |
| 0x879a28 | `echo "[test_start_up_time] show logo start" > /dev/kmsg` | 时序标记 |
| 0x879a60 | `/tmp/.MCU_status` | 动画启动条件 |
| 0x879a78 | `/etc/miniapp/resources/youdao_startup_logo.bmp` | 静态 logo 路径 |
| 0x879aa8 | `check ota logo flag` | OTA 判定日志 |
| 0x879ac0 | `/userdata/cfg/ota_finish` | OTA flag |
| 0x879ae0 | `show ota logo start` | OTA 分支日志 |
| 0x879af8 | `/etc/miniapp/resources/youdao_ota_logo.bmp` | OTA logo 路径 |
| 0x879b28 | `__PRESET__` | SharedPreferences 名 |
| 0x879b38 | `device_provisioned` | 已配网标志 |
| 0x879b50 | `read file %s failed!` | 读文件失败 |
| 0x879b68 | `Show logo:%s` | 显示 logo 日志 |
| 0x879b78 | `Failed to open %s` | 打开失败 |
| 0x879b91 | `/show logo finished!` | 完成日志 |
| 0x879ba8 | `malloc buf failed.` | 内存失败 |
| 0x8ae380 | `echo "[test_start_up_time] bootComplete" > /dev/kmsg` | bootComplete kmsg |
| 0x8ae3b8 | `NativeWindow: bootComplete _stopAnimation: %d\n` | bootComplete 日志 |

### 10.2 kmsg 标记一览

| 标记 | 出处 |
|------|------|
| `show logo start` | NativeWindow::create @0x2cb104 |
| `primaryStartup->initial` | falcon::bootStrap @0x2e62c8 |
| `primaryStartup->startup` | falcon::bootStrap @0x2e665c |
| `startup==preload==start/finish` | PrimaryStartup::startup → launchPreloadApp |
| `startup==home==start/finish` | PrimaryStartup::launchHomeApp @0x2f1aac / 0x2f1b80 |
| `bootComplete` | NativeWindow::bootComplete @0x68580c |
| `logo ani finished` | showBootLogoAnimation 结尾（只有真播了动画才出现） |

一次性抓全：

```bash
adb shell 'dmesg | grep -aE "test_start_up_time|logo ani|bootComplete|show logo"'
```

### 10.3 反汇编方法（复现本文证据）

1. pyelftools 读 `.dynsym` 找符号地址（本库 vaddr == 文件偏移，因 p_vaddr 与 p_offset 相等）；
2. `.plt` 布局：0x2716e0 起 = PLT0(32 B) + 7038×16 B；`stub(reloc i) = 0x2716e0 + 16*(i+2)`（**不要**用 +16*(i+1)，会整体错一位）；
3. 生成带注释反汇编：`python _re/annot3.py <start> <end> <out.asm>`（BL 目标注释符号 + adrp/add 注释 rodata 字符串）；
4. 校验 PLT 映射：`python _re/pltmap.py`；GOT → 符号：`python _re/gotref.py`；
5. QuickJS 反汇编：`python S7pro/youdao-dictpen-s7pro-guide-main/host_tools/qjs_disasm.py <x.js.bin> > out.txt`。

### 10.4 未解问题（待真机验证）

1. falcon/miniapp 进程的启动者与时机（决定 bind 钩子位置）；
2. `/tmp/.MCU_status` 的创建者（决定能否稳定复现 22 帧动画）；
3. `closeBootLogo()` → `NativeWindow::bootComplete()` 的最后一跳（跨库回调，需运行时 hook/gdb 验证）；
4. `windowBootComplete` 闭包（0x2e5f40 附近）真正调用时机与效果；
5. `cfg.json` 被 bind 覆盖后 `getConfig("vue").boot_animation_frame_delay` 是否生效；
6. 完整冷启动（含 uboot/kernel）时序：需在 kmsg 清空之前抓取（当前 dmesg 被清过）。

### 10.5 一键只读检查清单

```bash
# 全链路只读体检
adb shell 'id; uname -a; cat /proc/cmdline'
adb shell 'ls -la /etc/miniapp/resources/boot_animation | head; ls /etc/miniapp/resources/boot_animation | wc -l'
adb shell 'ls -l /etc/miniapp/resources/youdao_startup_logo.bmp /etc/miniapp/resources/youdao_ota_logo.bmp'
adb shell 'ls -l /userdata/cfg/ota_finish /tmp/.MCU_status 2>&1'
adb shell 'cat /sys/kernel/debug/dri/0/summary'
adb shell 'cat /etc/miniapp/resources/cfg.json'
adb shell 'dmesg | grep -a test_start_up_time'
```

---

*本文档由逆向分析产出，所有取证操作均为只读。修改设备内容的唯一建议路径是 §7.2 的 bind mount（可 umount 回滚）与 §7.3 的 OTA flag。*
