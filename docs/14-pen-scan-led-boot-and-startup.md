# X7 Pro 笔头扫描 / 扫描灯 / 开机 logo 动画 / 开机流程 实战手册

> 设备：有道词典笔 X7 Pro（YDPX7-6，RK3562，aarch64，Linux 5.10.160，Buildroot 2021.11）
> 固件基线：otaVersion 4.34.0（2026-06-02），当前根分区 erofs 只读
> 文档状态：v1（2026-12-12）—— 全部结论均有真机命令/日志/二进制证据；未重启、未改系统分区
> 结论标注：【实测】= 真机输出；【推断】= 由证据外推，仍需验证

本文回答四件事：

1. 笔头扫描到底怎么触发，为什么官方 JS/配置开关都关不掉，怎样真正禁用；
2. 扫描时那颗 LED 怎么手动控制（白光 / IR 两颗）；
3. 开机“有道 youdao”logo 和 22 帧开机动画是什么格式，怎样替换、怎样立即预览；
4. 开机时 init 到底按什么顺序起了哪些程序，S01/S22/S50/S99 各干什么。

开机动画的底层逆向（DRM、libfalcon 函数、OTA 优先级、JS 入场动画）见 [06-boot-animation.md](06-boot-animation.md)；本文只讲“拿到设备后怎么用”。

---

## 0. 一页结论

| 问题 | 结论 |
|------|------|
| 笔头扫描的触发事件 | led_control 输入设备（/dev/input/event2）上报 EV_KEY，code=134；CaptureFrame 监听该事件后开摄像头抓帧、点扫描灯、通知 OCR【实测】 |
| 官方配置 raise_pen_scan_en | **无效**。只被 sysconfig-manager 持久化，CaptureFrame/驱动都不读它【实测】 |
| global.setLiftScanConfig(0) | **无效**。Y02-1 的 adapter 实现是 mov w0,#1; ret，永远返回 1【实测+反汇编】 |
| global.disableCapAndOcr(...) | **不能阻止抓帧/扫描页**。只把 appid/page 记进 OCRManager 的 map，不通知 CaptureFrame【实测+反汇编】 |
| global.setIsOpenScan(false) | **不能阻止抓帧/扫描页**。只改 OCR 运行时标志【实测】 |
| 真正可用的关扫描方案 | 对 /dev/input/event2 做 EVIOCGRAB，让 CaptureFrame 收不到 134。脚本 sdk/tools/x7_scan_off.sh start / stop / status，可逆、无需重启【实测】 |
| 扫描灯控制 | /usr/bin/len_onoff.sh on / off / on IR / off IR；Y02-1 上 GPIO43=白光、GPIO44=IR，脚本变量名是反的【实测】 |
| 开机图格式 | 无文件头裸 framebuffer，1,078,272 B = 936×288×4，内存序 B,G,R,A，A 恒 255；逻辑屏 936×280，旋转后底部 8 行是黑 padding【实测】 |
| 替换开机图 | make_boot_bmp.py 生成 → x7_boot_assets.sh install bind mount → reload 杀 miniapp 重放 logo（ADB 不断）【实测】 |
| 开机图持久化 | bind mount 只本次开机有效；S99 钩子对第一次 logo 太晚，install+reload 会“二次开机”；彻底无感只能改/重刷 rootfs【实测+推断】 |
| 重启后的 ADB | **重启必失**：`/tmp/.usb_config` 是 tmpfs，重启后只剩 MTP+WinUSB，`adbd` 不启动。需在设置里手动打开 ADB，或先装 `enable_adb_on_boot.sh`（详见 docs/13 §4）【实测】 |

---

## 1. 笔头扫描：完整链路

### 1.1 事件从哪来、谁在读

设备上的输入设备（/proc/bus/input/devices）【实测】：

| event | 名字 | 用途 |
|-------|------|------|
| event0 | rk805 pwrkey | 电源键 |
| event1 | lcd_gamma | 屏幕 gamma |
| **event2** | **led_control** | **笔头扫描触发（key 134）** |
| event3 | gpio-keys | 侧键等 |
| event4 | sitronix_ts_spi | 触摸屏 |
| event5–7 | gsensor | 重力/方向 |
| event8 | fake-keys | 虚拟按键 |
| event9 | Typec_Headphone | 耳机检测 |

/dev/input/by-path/led_control -> /dev/input/event2。

/usr/bin/CaptureFrame 启动日志（/userdata/applog/Capframe_*.log）【实测】：

~~~
CaptureFrame.c:747: capture_frame  CaptureFrame capture ev=/dev/input/by-path/led_control, key=134
CaptureFrame.c:218: capture button press
CaptureFrame.c:229: capture button release
~~~

即：**笔头按下 → event2 上报 key 134 → CaptureFrame 收到 press → 开摄像头抓帧 → 点灯 → 把帧交给 OCR**。release 后停止本次抓帧。

注入一次 camera press 后屏幕会进入“规范扫描”：

![规范扫描页](../artifacts/scan-page.png)

> 压力传感器本身是 AW8680X（I2C 0-005c，/proc/cs_press/*），但扫描触发并不走一个独立的“压力 input 设备”，而是汇到 led_control 的 key 134。具体是驱动还是 CaptureFrame 之前的某个 daemon 做的转换，本文没有继续下钻；对“禁用扫描”而言，抓住 event2 的 134 就够了。

### 1.2 为什么四个软件开关都关不掉

#### ① raise_pen_scan_en（sys_config）

~~~
sys_config raise_pen_scan_en        # 读，输出 1/0
sys_config raise_pen_scan_en 0      # 写，约 3 秒后落盘
grep raise_pen /userdata/cfg/sys_config.conf
~~~

【实测】改成 0 并确认落盘后，注入一次笔头事件，CaptureFrame 日志仍然出现 capture button press，屏幕照样进“规范扫描”。说明这个键只是被 sysconfig-manager 持久化，**没有消费者**（CaptureFrame 二进制里没有这个字符串，adapter 的 get/set 也是空实现）。

#### ② global.setLiftScanConfig(0)

~~~js
import global from "global";
const g = new global.Global();
g.setLiftScanConfig(0);   // 返回 undefined，看起来成功
g.getLiftScanConfig();    // 永远 1
~~~

反汇编（libyddal_adapter_core.so）【实测】：

~~~
YSystemInfoAdapterPrivate::setRaisePenScan(const int&)  ; 0x4eaf8
    mov w0, #1
    ret
YSystemInfoAdapterPrivate::getRaisePenScan()            ; 0x4eb00
    mov w0, #1
    ret
~~~

Y02-1 上这条链路是**空操作**：写不进去，读永远 1。不要把它当开关。

#### ③ global.disableCapAndOcr(appId, pageName, true)

这个 API 有真实校验：

~~~
TypeError: setOcrStatus=jsapi=disableCapAndOcr appid should be currentAppid
~~~

必须先让目标 appid 成为 currentAppId：

~~~js
g.setCurrentAppId("你的appid", true);
g.disableCapAndOcr("你的appid", "index", true);  // undefined，无异常
~~~

【实测】即使调用成功，注入笔头事件后仍会进“规范扫描”，CaptureFrame 仍抓帧。反汇编 YOCRManager::setCapAndOcrDisable（0x14ed9c）只是把 appid/page 存进 this+0x70/0x90 的 map、把 this+0x40 设为 !isDisable 并打日志，**没有通知 CaptureFrame**。它只影响 OCR 结果要不要回给某个 app，不控制硬件扫描。

#### ④ global.setIsOpenScan(false)

【实测】返回 undefined，但注入后仍进扫描页。反汇编 YOCRManager::setIsOpenScan（0x14e390）只写 [this+0x38]+0xf0 并调用一个回调，属于 OCR 运行时门控，不是压力传感器/摄像头开关。

> 结论：**在 Y02-1 这一版固件上，没有可用的官方 JS/配置开关能关掉笔头扫描。** 要关只能在输入层或进程层做。

### 1.3 真正可用：EVIOCGRAB event2

#### 原理

Linux input 核心支持 EVIOCGRAB：一个 fd 抓住某个 event 设备后，其他 fd 就收不到该设备的事件。对 /dev/input/event2 抓住后：

- CaptureFrame 仍然 open 着 event2，但 read() 永远等不到 key 134；
- 它就不会开摄像头、不会点灯、不会进扫描页；
- 松手（关闭 fd / 进程退出）后立即恢复，不需要重启。

ioctl 值：EVIOCGRAB = 0x40044590（_IOW('E', 0x90, int)）。

#### 脚本

仓库内：

- sdk/tools/x7_scan_grab.pl —— 设备端 Perl，打开 event2、ioctl、sleep；收到 SIGTERM/SIGINT 退出。
- sdk/tools/x7_scan_off.sh —— start / stop / status [event-device]，管理 PID/日志。

部署：

~~~sh
adb push sdk/tools/x7_scan_grab.pl sdk/tools/x7_scan_off.sh /userdata/tmp_x7/
adb shell "chmod 755 /userdata/tmp_x7/x7_scan_off.sh"
~~~

使用：

~~~sh
adb shell "sh /userdata/tmp_x7/x7_scan_off.sh start"    # scan disabled (pid ...)
adb shell "sh /userdata/tmp_x7/x7_scan_off.sh status"   # scan disabled / scan enabled
adb shell "sh /userdata/tmp_x7/x7_scan_off.sh stop"     # scan enabled
~~~

脚本用 nohup setsid 启动，**adb 会话退出后守护仍存活**；PID 在 /tmp/x7_scan_grab.pid，日志在 /tmp/x7_scan_grab.log。

#### 验证方法（不需要真的用笔）

send_event camera 会向 led_control 注入一次与笔头等价的 press/release：

~~~sh
adb shell "send_event camera press; sleep 1; send_event camera release"
~~~

- 未 grab：Capframe 日志新增 capture button press/release，屏幕进“规范扫描”；
- 已 grab：日志**没有**新的 press/release，屏幕不动；
- stop 后再注入：日志立即恢复。

【实测】2026-12-12 18:53：grab 期间注入无 press；stop 后注入，18:53:07 日志恢复 capture button release / Scan interval=498.759524s。

#### 限制与风险

- 需要 root（本机 adb shell 默认 uid=0）。
- 是**全局**关闭：所有 app、桌面、OCR 都收不到笔头事件，直到 stop。
- 不关摄像头电源，也不阻止其他方式启动扫描（例如 app 主动调 startScan）；它只屏蔽“笔头按下”这一路。
- CaptureFrame 进程仍在跑、仍占着摄像头；如果要彻底释放摄像头，需要另做进程层方案（见 1.4）。
- 本文观察到的 event2 业务键只有 134；grab 它不会影响电源键/触摸/idle 逻辑。

### 1.4 app 内能不能自己关？

**不能依赖 global.execShell 启动常驻守护。**【实测】

- execShell("/bin/sh -c 'sleep 300 &'") 返回 true，子进程短暂存活，只是因为继承了 stdout 管道、execShell 被卡住；
- execShell("nohup setsid ... &")、execShell("x7_scan_off.sh start") 都返回 true，但 execShell 一返回，后台进程/进程组就被清理，脚本日志里刚打印 grabbed /dev/input/event2，18ms 后 PID 已不存在；
- 强行 kill miniapp 会让它被 guardian_run 拉起，ADB 会短暂 no devices 后恢复，但不是可靠方案。

可行路径：

| 场景 | 做法 |
|------|------|
| 调试/临时 | adb 执行 x7_scan_off.sh start |
| 开机默认关闭 | 把 start 加进 /userdisk/skip_re/skip_login.sh 的 while true; do **之前**（S99 在开机后执行，扫描是之后才用，来得及） |
| app 运行期间动态关 | 需要系统服务/native 权限，或让 app 自己是系统 app 并常驻一个 native 进程；纯 JS 层做不到 |
| 只想不让 OCR 回结果 | disableCapAndOcr 可以试，但它不阻止抓帧/亮灯/进扫描页 |

> 注：把命令写进 skip_login.sh 时不要放在最后的 while true; do touch ...; sleep 3; done 后面，那段是死循环，后面的命令永远不会执行。

---

## 2. 扫描灯（白光 / IR）

### 2.1 硬件

- 设备树节点 /sys/firmware/devicetree/base/led_control：compatible="led_control"，含 ir-gpio、white-gpio、left_gpio。
- 驱动同时注册 input 设备 led_control（event2）。
- HAL 配置 /usr/configs/hal_led_config.json 中 RK3562_Y02-1_V0：ir_gpio_number="43"、white_gpio_number="44"。
- /sys/kernel/debug/gpio 实测：hal-led 运行时 gpio-43/44 被申请为 output。

### 2.2 现成脚本 /usr/bin/len_onoff.sh

用法：

~~~sh
len_onoff.sh on        # 白光开
len_onoff.sh off       # 白光关
len_onoff.sh on IR     # IR 开
len_onoff.sh off IR    # IR 关
~~~

Y02-1 走 RK3562_Y02-1_V0 分支，脚本里：

~~~sh
led_gpio=43        # 实际是白光
led_IR_gpio=44     # 实际是 IR
~~~

**变量名是反的**，但行为已实测：

| 命令 | GPIO43（白光） | GPIO44（IR） |
|------|----------------|--------------|
| on | 1 | 不变 |
| off | 0 | 不变 |
| on IR | 不变 | 1 |
| off IR | 不变 | 0 |

注意它们是**独立**的：on 不会自动关 IR，on IR 也不会自动关白光。要全灭执行：

~~~sh
/usr/bin/len_onoff.sh off
/usr/bin/len_onoff.sh off IR
~~~

脚本会自动 export 43/44 并设 direction=out，不需要手动操作 sysfs。

### 2.3 直接写 sysfs（等价）

~~~sh
[ -d /sys/class/gpio/gpio43 ] || echo 43 > /sys/class/gpio/export
[ -d /sys/class/gpio/gpio44 ] || echo 44 > /sys/class/gpio/export
echo out > /sys/class/gpio/gpio43/direction
echo out > /sys/class/gpio/gpio44/direction
echo 1 > /sys/class/gpio/gpio43/value   # 白光开
echo 0 > /sys/class/gpio/gpio43/value   # 白光关
echo 1 > /sys/class/gpio/gpio44/value   # IR 开
echo 0 > /sys/class/gpio/gpio44/value   # IR 关
~~~

### 2.4 谁在控制扫描灯

- CaptureFrame 在收到 key 134、开始抓帧时点灯；抓帧结束/退出时关灯。
- /usr/bin/runCapFrame 在 CaptureFrame 退出或崩溃后执行兜底：len_onoff.sh off 与 len_onoff.sh off IR。
- /usr/bin/hal-led **不是** on/off CLI：它是 LED 产测程序（与压力传感器 AW8680X 无关），忽略命令行参数，内部固定按 IR 5s → 白光 5s → 全灭 5s 循环，仅用于产线检查。不要拿它当开关。

---

## 3. 开机 logo / 开机动画替换

> 底层逆向、22 帧清单、libfalcon 调用链、OTA 优先级、JS 入场动画见 [06-boot-animation.md](06-boot-animation.md)。本节是“拿到新图后怎么生成、怎么装、怎么立即看”。

### 3.1 资源位置

~~~
/etc/miniapp/resources/
├── youdao_startup_logo.bmp     # 日常开机第一屏“有道 youdao”
├── youdao_ota_logo.bmp         # OTA 升级后的第一屏
└── boot_animation/
    ├── 0.bmp .. 21.bmp         # 22 帧开机动画
~~~

每个文件都是 **1,078,272 字节**（= 936 × 288 × 4），无 BMP 文件头；用图片查看器/WPS 打开会报“损坏”，这是正常的。

### 3.2 像素格式（已闭环）

| 项 | 值 |
|----|----|
| 逻辑屏幕 | 936 × 280 |
| 文件 buffer | 936 × 288 × 4（高 288，比屏幕多 8 行） |
| 内存布局 | 把文件按 reshape(936, 288, 4) 读，得到 288×936 的竖屏图；顺时针旋转 90°（PIL rotate(270)）后得到 936×288 横屏图 |
| 可见区域 | 旋转后 y=0..279；y=280..287 全黑，是底部 8 行 padding |
| 通道序 | **B, G, R, A**（alpha 恒 255） |
| 字节序依据 | DRM AR24（小端 ARGB8888 = 内存 B,G,R,A）+ 颜色对照：按 RGBA 解 0.bmp 是橙色涡流，按 BGRA 解才是文档/真机的蓝色涡流 |

![RGBA 与 BGRA 解码对比](../artifacts/boot-bgra-compare.png)

生成横屏图后要：

1. 缩放到 936×280（contain/cover/stretch 任选）；
2. 贴到 936×288 的黑底顶部（底部补 8 行黑）；
3. 逆时针旋转 90°（PIL rotate(90)）得到 288×936；
4. 按 B,G,R,A 顺序裸写 1,078,272 字节。

### 3.3 工具 sdk/tools/make_boot_bmp.py

~~~sh
# 单张：生成 youdao_startup_logo.bmp
python sdk/tools/make_boot_bmp.py logo.png -o out/youdao_startup_logo.bmp

# 一组帧：按文件名排序输出 0.bmp..N.bmp
python sdk/tools/make_boot_bmp.py frames/ -o out/boot_animation/

# 可选参数
#   --fit contain|cover|stretch   默认 contain（完整显示，留黑边）
#   --bg RRGGBB                   默认 000000
~~~

往返验证【实测】：把设备原始 youdao_startup_logo.bmp、0.bmp、youdao_ota_logo.bmp 按 BGRA 解码、裁 936×280、再用本工具重编码，三份文件均 1,078,272 B 且 SHA256 与原文件**逐字节相同**：

| 文件 | SHA256 |
|------|--------|
| youdao_startup_logo.bmp | 92237778d020cf93de45e1abb94834fe2fe179e04d27f247c9219bbe1b737165 |
| 0.bmp | 5D359B7D0ADBDCC76C9367C01823BADDCA031A9D1A13D7FD856471262265486B |
| youdao_ota_logo.bmp | 35b57a2b49fbba64dbc9fece9f07ef33b876c191ab4e78baea36c38485058181 |

> 往返只证明几何/字节布局；颜色正确性由 3.2 的 BGRA 证据保证。

### 3.4 安装 / 立即预览 / 卸载

设备端脚本 sdk/tools/x7_boot_assets.sh：

~~~sh
# 1. 把生成好的文件按下面的结构放到设备
#    /userdata/tmp_x7/boot_assets/
#      youdao_startup_logo.bmp
#      youdao_ota_logo.bmp        （可选）
#      boot_animation/0.bmp ...   （可选）
adb push out/boot_assets /userdata/tmp_x7/

# 2. bind mount（只挂存在的同名文件；幂等）
adb shell "sh /userdata/tmp_x7/x7_boot_assets.sh install /userdata/tmp_x7/boot_assets"

# 3. 立即重放，不用重启（会杀掉 miniapp，当前 app 状态丢失，数秒后回桌面）
adb shell "sh /userdata/tmp_x7/x7_boot_assets.sh reload"

# 4. 看当前挂了什么
adb shell "sh /userdata/tmp_x7/x7_boot_assets.sh status"

# 5. 回滚
adb shell "sh /userdata/tmp_x7/x7_boot_assets.sh uninstall"
adb shell "sh /userdata/tmp_x7/x7_boot_assets.sh reload"
~~~

**关键实测（2026-12-12）**：kill -9 miniapp 后 guardian_run 会立即重启它，重启过程**完整重放开机 logo/动画**，dmesg 出现：

~~~
[test_start_up_time] show logo start
[test_start_up_time] primaryStartup->initial
[test_start_up_time] primaryStartup->startup
[test_start_up_time] startup==home==start
[test_start_up_time] startup==home==finish
[test_start_up_time] bootComplete
~~~

所以 **不需要重启整机**，就能让设备重放 logo；bind mount 与重放链路已实测。由于 boot 阶段无法截图，替换图是否按预期显示需要人眼确认。代价是 miniapp 被重启、当前前台 app 回桌面。

> 2026-12-12 20:09:51 用户真实整机重启后，开机第一屏仍是原版“有道 youdao”：bind mount 只对本次开机有效，重启后 erofs 原文件重新可见。这不是替换失败，是持久化边界（见 3.5）。同一次重启也确认了 ADB 会消失，需手动打开或装钩子。

> 不能在 boot logo 阶段用 miniapp_cli captureFB 截图：那时 miniapp 的 socket 还没起来，全部 Error connect。视觉确认只能看屏幕或外接采集。

### 3.5 持久化边界（重要）

- mount --bind 只对**本次开机**有效，重启自动消失。
- S01systeminit 在开机约 1.7s 就显示 logo；S99_run_test_scripts 要等 S01 完成（约 5.7s）才执行 skip_login.sh。**S99 里挂载对本次开机的第一屏已经太晚。**
- 折中：在 skip_login.sh 的 while true; do 之前执行 install + reload。效果是：开机先播原 logo/动画，S99 后再完整重放一次新 logo，然后回桌面。功能可用，但用户会看到“闪两次”。
- 彻底无感：修改/重刷 rootfs（erofs 只读，/dev/mmcblk0p10 on /），或做 overlay。相对可逆的 A/B 方案（只改非活动 system_b + update_engine 切槽）见 [15-safe-persistence-ab-slots.md](15-safe-persistence-ab-slots.md)；仍不是无风险。
- OTA 升级可能覆盖/替换这些资源；升级后要重新检查。

### 3.6 相关旧工具

- docs/scripts/install-boot-animation.sh：早期 bind mount 草稿，未真机执行；真机请用 x7_boot_assets.sh。
- tools/make_boot_frames.py：从 PNG/MP4 生成 936×288 pitch BGRA 帧，功能与本节的 make_boot_bmp.py 重叠；前者是“整屏 936×288 输入”，后者是“横屏 936×280 输入 + 自动补 padding”，按你的素材选一个即可。

---

## 4. 开机流程：init 到底起了什么

### 4.1 总链路

~~~
内核 → /sbin/init（BusyBox）
  → /etc/inittab
      ::sysinit:/etc/init.d/rcS
      ::respawn:-/bin/login
      ::shutdown:/etc/init.d/rcK
  → rcS 按文件名顺序执行 /etc/init.d/S*
      S01systeminit      挂载、模块、网络、音频、启动摄像头抓帧、启动 miniapp（阻塞等它 ready）
      S22-app-launcher   CPU 提频、启动录音服务
      S50launcher        uevent/input 监控、蓝牙、OTA、swap
      S99input-event-daemon  按键/Idle 守护
      S99_run_test_scripts   后台执行 /userdisk/skip_re/skip_login.sh（第三方钩子）
      S99-auto-reboot        仅产测脚本存在时才跑
~~~

### 4.2 S01systeminit（最关键）

start 里按顺序做：

1. insmod dw9714.ko、gc08a8.ko（摄像头马达/传感器）；
2. echo stop > /sys/class/misc/watchdog/control（开机阶段先停看门狗）；
3. /sbin/ifup -a、mdev；
4. 挂 /userdata；若 lost+found 有内容，先清 /userdata/miniapp；
5. 启动 guardian_run ubusd；
6. /usr/bin/S40network start；
7. audio_params_init_on_y02（等 sysconfig-manager、alsactl restore、hal-audio）；
8. capture_frame_start（runCapFrame + load_3A_server）；
9. application_init_with_fb：
   - guardian_run /usr/bin/runDictPen &（拉起 miniapp）；
   - wait_miniapp_finish：等 /tmp/MiniappCreateFinishFlag 内容为 Finish（最长约 900s）；
   - guardian_run /usr/bin/runSysconfigMgr &；
   - guardian_run /usr/bin/runSoundPlayer start &；
10. i2c 0x20 的 0xec/0x0d 修正；
11. runDbus start、guardian_run runWpas、guardian_run runWifiMgr。

这就是为什么**替换开机图必须在 S01 之前生效**，而 S99 太晚。

### 4.3 其余脚本

| 脚本 | 作用 |
|------|------|
| S22-app-launcher | freq_adj high；guardian_run /usr/bin/runSoundRecord start & |
| S50launcher | run_uevent_monitor、run_input_event_monitor、runBluez、runBlueAlsa、runBtMgr、runOtaMgr；执行 en_swap.sh |
| S99input-event-daemon | 按 pcba 复制对应 /etc/input-event-daemon_*.conf 到 /data/cfg/input-event-daemon.conf；Y02-1 读 saradc 判断 dvt2；input-event-handle init；runGsorChger；input-event-daemon -v |
| S99_run_test_scripts | 后台执行 /userdisk/skip_re/skip_login.sh（ADB 自启/扫描禁用/开机图 install 的钩子都在这里） |
| S99-auto-reboot | 仅当 /userdata/rockchip-test/power_lost_test.sh 或 auto_reboot.sh 存在时才跑产测 |

### 4.4 开机后的进程（实测）

~~~
init
guardian_run ubusd
runCapFrame → CaptureFrame
runDictPen → miniapp
runSysconfigMgr → sysconfig-manager
runSoundPlayer
runWpas
runWifiMgr → wifi-manager
runSoundRecord
input_subsytem_monitor
input-event-daemon
ota_mgr
bt-manager
mtp-server
adbd
~~~

### 4.5 与电源键/休眠的关系

- 电源键短按是“屏幕 toggle”，由 native 层处理；app 只能旁听（见 docs/05 §4.1）。
- 长按约 600ms → 桌面 gotoPowerOff → 关机页 3s 后 powerOff。
- 真正 suspend 是 idle 的 system_sleep_wakeup（sleep=bright_time+600；当前 bright_time=600 → 1200s，echo mem > /sys/power/state），不是短按。
- **不要为了看开机 logo 去 reboot**：重启后 ADB 消失，需在设置里手动打开或提前装钩子。用本文 3.4 的 reload。

---

## 5. 验证记录（2026-12-12）

| 时间 | 操作 | 结果 |
|------|------|------|
| 18:34 | sys_config raise_pen_scan_en 0 + 注入 camera | 仍 capture button press，配置无效 |
| 18:37 | disableCapAndOcr 正确 appid 后注入 | 仍进“规范扫描” |
| 18:39 | setIsOpenScan(false) 后注入 | 仍进“规范扫描” |
| 18:42 | grab_event2.pl 抓 event2 + 注入 | Capframe 无新 press；kill 后恢复 |
| 18:44 | x7_scan_off.sh start + 注入 | 无 press；stop 后 18:44:47 恢复 |
| 18:53 | 新 adb 会话 status | 守护仍存活（nohup setsid 生效） |
| 18:54 | x7_boot_assets.sh install 22 帧 + reload | miniapp 2927 → 3477；dmesg 重放 logo 到 bootComplete |
| 18:54 | uninstall + reload | 22 个挂载全部移除，回到原图；探针 app 可正常启动/截图 |
| 19:05 | 清理设备测试文件并复查 | raise_pen_scan_en=1；scan enabled；no boot asset bind mounts；GPIO43/44 均为 0；探针截图 SHA256 与 artifacts/sysinfo.png 相同 |

设备收尾状态（19:05）：raise_pen_scan_en=1；x7_scan_off.sh status = scan enabled；LED 全灭；boot 测试挂载已卸载；/userdata/tmp_x7 只保留 3 个脚本；ADB 在线；收尾时未重启。

2026-12-12 20:09:51 用户执行了一次真实整机重启：重启后 ADB 不在；20:10:14 用户在**设置里手动打开 ADB**，`/tmp/.usb_config` 于 20:10:14.643 出现 `usb_adb_en`，同一秒日志的 `SystemInfo.setAdbEnable` 就是这次手动操作，不是开机自动调用。开机 logo 恢复为原版（bind mount 未持久化）。

---

## 6. 交付文件

| 文件 | 说明 |
|------|------|
| sdk/tools/x7_scan_grab.pl | EVIOCGRAB 守护（Perl，设备自带 5.32.1） |
| sdk/tools/x7_scan_off.sh | 扫描开关：start/stop/status |
| sdk/tools/x7_boot_assets.sh | 开机图 bind mount：install/reload/uninstall/status |
| sdk/tools/make_boot_bmp.py | 936×280 横屏图 → 936×288 BGRA 裸 buffer |
| sdk/tools/enable_adb_on_boot.sh | 把 ADB 自启写进 skip_login.sh（重启前先装） |
| docs/06-boot-animation.md | 开机动画底层逆向（DRM/libfalcon/OTA/JS） |
| docs/14-pen-scan-led-boot-and-startup.md | 本文 |

---

## 7. 风险提示

1. **reboot = ADB 失联**：设备重启后 USB gadget 只枚举 MTP+WinUSB，ADB 不会自动出现。必须先装 enable_adb_on_boot.sh，或确认能在设置里手动打开，并有 MTP/串口/拆机等后路，再考虑重启。
2. EVIOCGRAB 是全局屏蔽笔头；忘记 stop 会让整机扫描失效。脚本有 status，收尾要检查。
3. reload 会 kill miniapp，未保存的 app 状态会丢；不要在产品演示/用户使用时调用。
4. bind mount 是可逆的，但**只对本次开机有效**；不要把它当成永久刷机。
5. 改 rootfs/OTA 包风险更高，本文未做，也不建议在没有恢复手段时做。

---

*本文所有设备写操作均为可逆的运行时操作（bind mount / EVIOCGRAB / kill miniapp），未修改 erofs 系统分区，未重启。*
