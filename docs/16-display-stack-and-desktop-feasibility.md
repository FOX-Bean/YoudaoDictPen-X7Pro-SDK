# 16 · 显示栈与 Linux 桌面可行性

> 实测日期：2026-12-13（Asia/Singapore）
> 设备：X7 Pro，serial MFB1400010602289，otaVersion 4.34.0，adb shell 为 root
> 目标：回答“为什么只能看到厂商桌面”“是不是必须用 miniapp 才能显示”“为什么不像 Ubuntu 那样有 /home 和桌面”。

---

## 0. 先说结论

1. **不是“Linux 不能显示桌面”，而是这台设备的系统镜像根本没有装桌面。** 它是 Buildroot 2021.11 的单应用设备：/ 是只读 erofs，没有 /home、没有 apt/dpkg、没有 systemd，也没有 Xorg/Wayland 合成器/桌面 shell。
2. **厂商桌面本身就是一个 miniapp。** /usr/bin/miniapp 加载 /usr/lib/libfalcon.so，直接持有 /dev/dri/card0 和触摸/按键输入，自己把画面画到 DSI 屏上。它不是“Linux 桌面 + 一个全屏应用”，而是“一个应用就是整个桌面”。
3. **不是必须用 miniapp 才能显示。** 你可以写原生 ARM64 Linux 程序，用 DRM/KMS（libdrm）或 EGL/GBM 直接接管屏幕；也可以移植一个轻量 Wayland 合成器。但这些方案都会**替换掉厂商 UI**，不是“在厂商桌面里开个窗口”。
4. **“Ubuntu 那种桌面”不适合这台机器。** 1 GB RAM、4×Cortex-A53、936×280 的窄屏、只读 rootfs、无包管理、无 systemd；GNOME/Ubuntu 桌面不论是从体积、内存还是屏幕比例都不现实。轻量 kiosk/Weston 可以评估，但不是开箱即用。
5. **/home 只是目录约定，不是桌面的原因。** 即使通过 overlay 造出 /home，也不会自动出现桌面；桌面需要显示服务器、合成器、shell、应用生态和可写系统。

---

## 1. 真机证据（本次采集）

### 1.1 屏幕与 DRM

    # /sys/class/drm/card0-DSI-1/status
    connected

    # /sys/class/drm/card0-DSI-1/modes
    280x936

    # /sys/class/drm/card0-DSI-1/enabled
    enabled

modetest -M rockchip -c 的 connector 信息：

    id  encoder  status     name    size (mm)  modes  encoders
    124 123      connected  DSI-1   0x0        1      123
      modes:
      #0 280x936 60.14 280 340 342 422 936 1166 1168 1182 30000 flags: nhsync, nvsync

屏幕物理模式是 **280×936 竖屏、60.14 Hz**；系统 UI 是 **936×280 横屏**，由 direction=270 旋转而来。/etc/miniapp/resources/cfg.json 里仍是：

    "screen": { "width": 936, "height": 280, "direction": 270, "tp_direction": 270, "fps_max": 60 }

注意：cfg.json 的 device.fb 写的是 /dev/fb0，但本机 **没有 /dev/fb0，也没有 /proc/fb**；实际显示走 DRM，不要按传统 framebuffer 教程写代码。

### 1.2 谁在控制屏幕和输入

本次扫描 /proc/*/fd 的结果（PID 会变，下面是采样值）：

    272 /dev/dri/card0       # miniapp
    272 /dev/input/event0    # rk805 pwrkey
    272 /dev/input/event2    # led_control
    272 /dev/input/event3    # gpio-keys
    272 /dev/input/event4    # sitronix 触摸
    289 /dev/input/event2    # CaptureFrame（只读扫描灯事件）
    1591 /dev/input/event1..4,8  # input-event-daemon

/proc/272/fd/3 -> /dev/dri/card0；/proc/272/maps 里能看到：

    /usr/lib/libfalcon.so
    /usr/lib/libdrm.so.2.4.0
    /usr/lib/libwayland-client.so.0.21.0
    /dev/dri/card0   (两段 rw-s mmap)

**miniapp 是本次检查中唯一持有 /dev/dri/card0 的进程**。它同时持有电源键、触摸、gpio-keys 和扫描灯事件；所以它既是“桌面”，也是“输入分发中心”。

### 1.3 miniapp / libfalcon 是什么

    /usr/bin/miniapp        6032 B   ELF aarch64，启动器
    /usr/lib/libfalcon.so   10,752,208 B

miniapp 只是一个很小的 ELF 启动器；真正的 UI 运行时在 libfalcon.so。它把 /dev/dri/card0 映射进进程，用 DRM 直接提交画面。当前映射里**没有看到 libmali**，所以不要假设厂商 UI 一定走 Mali GPU；它可能是 CPU/2D（RGA）绘制。系统确实带了 Mali 用户态库，见下一节。

### 1.4 系统里有什么图形库

| 组件 | 状态 | 说明 |
|---|---|---|
| /dev/dri/card0 | 有 | rockchip-drm，DSI-1；当前由 miniapp 持有 |
| /dev/dri/card1 | 有 | ff300000.npu 的 DRM 节点，不是显示 |
| /dev/fb0 / /proc/fb | **没有** | 不能用 fbdev 方式画屏 |
| libdrm.so.2.4.0 | 有 | 可用 DRM/KMS |
| modetest | 有 | /bin/modetest，可查询 connector/mode |
| libfalcon.so | 有 | 厂商 UI 引擎，10.7 MB |
| libEGL.so.1 / libGLESv2.so.2 | 有 | 5.6 KB 左右，Mali 的 EGL/GLES 入口 |
| libmali.so.1.9.0 | 有 | 43.3 MB，Bifrost G52 用户态驱动 |
| libwayland-client/server/egl | 有 | 0.21.0，只有库 |
| Wayland socket | **没有** | /run、/tmp 下都没有 wayland-* |
| weston / cage / Xorg / Xwayland | **没有** | 没有合成器/显示服务器 |
| libX11 / Qt / GTK / SDL | **没有** | 没有桌面应用栈 |
| 包管理器 | **没有** | opkg/apk/dpkg 都没有 |

libmali-bifrost-g52-g13p0-wayland-gbm.so 这个文件名说明厂商 Mali 驱动带 Wayland/GBM 后端；但“有驱动库”不等于“有合成器”。要跑 Wayland 桌面，仍需要自己提供 weston/cage/labwc 等 compositor。

---

## 2. 根文件系统：为什么没有 /home

    /dev/mmcblk0p10 on /          type erofs (ro)
    /dev/mmcblk0p12 on /userdata  type ext4 (rw)
    /dev/mmcblk0p13 on /userdisk  type ext4 (rw)

实测：

    ls -la /home   -> No such file or directory
    ls -la /root   -> 空目录
    cat /etc/os-release:
      NAME=Buildroot
      VERSION_ID=2021.11
      BUILD_INFO="... rockchip_rk3562_y02-1_defconfig"

这是按 rockchip_rk3562_y02-1_defconfig 裁出来的 Buildroot 镜像：

- / 只读 erofs，不能直接 mkdir /home；
- 没有用户体系/登录管理器，/root 是空的；
- /userdata、/userdisk 是仅有的可写分区，用来放配置、日志、miniapp 数据和用户文件；
- 没有 systemd，只有 BusyBox init + /etc/init.d/S*；
- 没有 apt/dpkg，不能“apt install ubuntu-desktop”。

所以“根目录带上 home”不是改一个目录名的事；需要改 rootfs（overlay 或重打包），而且即使造出 /home，也不会带来桌面。

---

## 3. 为什么厂商桌面看起来就是厂商桌面

因为它的启动链就是“启动一个全屏 UI 运行时”：

    /etc/init.d/S01systeminit
      -> application_init_with_fb
         -> guardian_run /usr/bin/runDictPen
            -> /usr/bin/miniapp
               -> libfalcon.so
                  -> /dev/dri/card0

runDictPen 里直接执行 /usr/bin/miniapp；miniapp 再加载 libfalcon。libfalcon 负责页面、布局、字体、图片、动画、输入事件，最后把一整帧送到 DRM。桌面 app 只是 packages.json 里 category=HOME 的那个 miniapp（见 docs/03、docs/12）。

因此：

- **厂商桌面不是窗口管理器**，没有“其他 Linux 窗口”的概念；
- 所有第三方 app 都跑在同一个 miniapp 进程里，共享这个全屏 UI；
- 你看到的壁纸、卡片、状态栏，都是 miniapp 页面的一部分；
- 这也解释了为什么“装一个 Ubuntu 桌面”不能像在 PC 上那样直接装：这里没有桌面会话，只有 Falcon 页面。

---

## 4. 不用 miniapp，能不能显示？

可以，但路线不同，代价也不同：

| 路线 | 怎么做 | 能否保留厂商桌面 | 难度/限制 |
|---|---|---|---|
| **A. miniapp（推荐）** | 写 Falcon 页面，打包 .amr，装到设备 | 能 | 官方支持；只能画 Falcon UI；所有 app 共用一个进程 |
| **B. 原生 DRM/KMS 全屏程序** | C/C++ + libdrm，打开 /dev/dri/card0，drmSetMaster，自己 modeset + dumb buffer/EGL | **不能**，要停掉/接管 miniapp | 需要自己处理输入、电源、看门狗；屏幕被你的程序独占 |
| **C. Wayland 合成器 + shell** | 交叉编译 weston/cage/labwc，用 GBM/EGL 输出到 card0 | **不能**，要替换 miniapp | 系统只有 Wayland 库，没有 compositor；需要 rootfs overlay/可写目录；Mali/GBM 要调通 |
| **D. chroot Ubuntu/Debian arm64** | 把 arm64 rootfs 放 /userdata，bind /dev /proc /sys 后 chroot | 可以保留，但 chroot 里仍要自己起显示服务器 | 内核 5.10 可跑 arm64 用户态；没有 systemd/包管理；显示仍走 B/C；GNOME 不现实 |
| **E. X11** | 交叉编译 Xorg + 驱动 | 不能 | 系统没有 libX11/Xorg；Mali 的 X11 后端也未必可用；不推荐 |
| **F. fbdev** | 写 /dev/fb0 | 不能 | **本机没有 /dev/fb0**；这条路直接排除 |

### 关键区别

- **miniapp** 是“在厂商运行时里画 UI”，不需要成为 DRM master，不需要自己管输入。
- **原生 DRM/Wayland** 是“接管整块屏幕”，必须处理 DRM master 冲突。当前 miniapp 已经打开 card0；你要么先停掉它，要么让它让出 master。
- 停 miniapp 不是 kill 一下就完：guardian_run 会拉起 runDictPen；连续 kill 超过阈值还会触发 update_engine --misc=clear; reboot（docs/12 §2.4）。要正式接管，应该从 guardian_run/启动脚本层面停，而不是反复 kill。

---

## 5. 为什么“Ubuntu 桌面”不现实

| 维度 | 本机 | Ubuntu 桌面要求/现实 |
|---|---|---|
| 内存 | MemTotal: 1,015,128 kB（约 1 GB） | GNOME 启动后就接近/超过这个量级；浏览器/多任务更不够 |
| CPU | 4×Cortex-A53 | 能跑，但桌面合成、动画、浏览器会吃力 |
| GPU | Mali-G52 1 core，厂商 Bifrost 驱动 | 有 GLES，但没有 Mesa/桌面级 GL 栈；GNOME 的 Mutter 依赖复杂 |
| 屏幕 | 936×280，60.14 Hz | 大量桌面 UI 的最小宽度按 1024/1280 设计；936×280 极窄 |
| 存储/rootfs | / 只读 erofs；可写只有 /userdata、/userdisk | 没有 apt/dpkg/systemd；装桌面要改 rootfs 或 chroot |
| 启动 | BusyBox init + S* 脚本 | 不是 systemd 系统；桌面会话/登录管理器不存在 |
| 显示 | DRM/KMS，无 fb0；miniapp 占 card0 | 需要 compositor/显示服务器；还要与 miniapp 抢 DRM master |

**可以做到的“类桌面”**：

- 一个全屏 Wayland kiosk（Weston + 单个应用，或 cage）；
- 一个轻量 X11 + 极简 WM（如果愿意移植 Xorg）；
- 一个 Qt/EGLFS 或 LVGL 全屏程序；
- 一个 chroot 的 Debian/Ubuntu 基础系统 + 轻量 GUI。

**不建议的目标**：

- 在这块 936×280、1 GB 的词典笔上跑完整 Ubuntu GNOME；
- 既保留厂商 miniapp 桌面，又想让任意 Linux GUI 应用以“窗口”形式出现（没有窗口管理器/合成器协议）。

---

## 6. 如果你只是想要 /home

/home 是文件系统布局，不是桌面。当前 / 是只读 erofs，直接 mkdir /home 会失败。可行但有限的做法：

1. **overlayfs**：把 / 以 lowerdir=/、upperdir=/userdata/overlay/upper 重新挂载，之后可以创建 /home；风险是改根挂载，升级/重启要恢复。
2. **tmpfs**：启动后 mount -t tmpfs tmpfs /home（需要先有挂载点；只读根上仍要先 overlay 或 initramfs 里建目录）。
3. **bind**：在可写分区建 /userdata/home，再 bind 到 /home；同样需要挂载点存在。

这些只能让路径存在，不会让 miniapp 变成桌面，也不会让 Ubuntu 应用出现。对 app 开发来说，直接用 /userdata 或 /userdisk 更简单。

---

## 7. 如果要做原生显示，最小验证路径

> 以下是评估路径，不是在本次会话里已经执行的生产方案。操作前先备份，确保 ADB 可用。

1. **确认 DRM 可用**：modetest -M rockchip -c 能列出 DSI-1、280×936；/dev/dri/card0 存在。
2. **准备一个最小 DRM 程序**（C，libdrm）：drmOpen("rockchip", NULL) -> drmModeGetResources -> drmModeSetCrtc + dumb buffer；先画纯色/测试图。
3. **处理 master 冲突**：当前 miniapp 持有 card0。测试时先停 runDictPen/guardian_run 或让 miniapp 退出；不要反复 kill。若 drmSetMaster 返回 EBUSY，说明还有进程握着 master。
4. **输入**：miniapp 持有 event0/2/3/4；你的程序要自己 open 这些 evdev，处理 KEY_POWER、触摸、gpio-keys。不要和 input-event-daemon 抢同一事件（必要时 EVIOCGRAB）。
5. **Wayland 路线**：先交叉编译 weston 或 cage，用 --backend=drm / GBM；把可执行文件和依赖放 /userdata，设置 XDG_RUNTIME_DIR=/tmp/xdg；确认 libmali 的 GBM/EGL 能创建 surface。
6. **恢复**：umount/重启回厂商 UI；保留 ADB 自启钩子，避免失联。

风险：

- 停 miniapp 可能触发 guardian 重启或崩溃计数；
- 屏幕被接管后，电源键/触摸/亮度/休眠语义都要自己实现；
- rootfs 只读，库要放 /userdata 并设 LD_LIBRARY_PATH；
- OTA 可能覆盖 rootfs/启动脚本，所有改动要有回滚脚本；
- 936×280 的 UI 要按横屏 936×280 设计，别按 280×936 写死。

---

## 8. 复现命令（只读）

    adb shell 'cat /sys/class/drm/card0-DSI-1/status'
    adb shell 'cat /sys/class/drm/card0-DSI-1/modes'
    adb shell 'modetest -M rockchip -c'
    adb shell 'ls -l /proc/$(pidof miniapp)/fd'
    adb shell 'grep -E "libfalcon|libdrm|libwayland|card0" /proc/$(pidof miniapp)/maps'
    adb shell 'ls -l /dev/fb0 /proc/fb'
    adb shell 'ls -l /usr/lib/libX11* /usr/lib/libweston* /usr/bin/weston /usr/bin/Xorg'
    adb shell 'df -h / /userdata /userdisk'
    adb shell 'free -m'

---

## 9. 本次新增的结论清单

- [x] 屏幕是 DSI-1，物理 280×936@60.14 Hz，UI 通过 direction=270 转成 936×280。
- [x] 没有 /dev/fb0、/proc/fb；显示走 DRM/KMS。
- [x] miniapp 是唯一持有 /dev/dri/card0 的进程，同时持有 event0/2/3/4。
- [x] miniapp 是 6 KB ELF 启动器，实际 UI 在 libfalcon.so（10.7 MB）；不是 Wayland compositor，没有 Wayland socket。
- [x] 系统有 libdrm、libEGL/libGLES、libmali、libwayland-*、modetest；没有 Xorg/Weston/cage、没有 libX11/Qt/GTK/SDL、没有包管理器。
- [x] / 是只读 erofs，/home 不存在，/root 为空；Buildroot 2021.11，无 systemd。
- [x] 1 GB RAM、4 核 A53、Mali-G52；Ubuntu GNOME 不现实，轻量 kiosk/Wayland 可评估。
- [x] 不用 miniapp 也能显示，但必须接管 DRM/输入，并替换厂商 UI；这不是“在厂商桌面里开窗口”。

---

*本文只读探测，未改设备显示栈、未停 miniapp、未重启。*
