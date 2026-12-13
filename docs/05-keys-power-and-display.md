# 05 · X7 Pro 按键、电源键、Home 键、休眠唤醒与屏幕状态机

> 设备：有道词典笔 X7 Pro（RK3562 / aarch64 / Linux 5.10.160 / Buildroot / 无 SELinux）
> 取证方式：**只读设备**。全部结论来自 adb 读 /proc、/sys、/dev、/userdata 日志与本地静态反编译（Ghidra、strings、QuickJS 反编译）。
> 标注约定：**【实测】**= 在真机或真机日志/文件上直接观察到；**【推断】**= 由静态证据推出、尚未做真机因果实验。
> 全部相对路径以工作区 C:\Users\Administrator\Desktop\System 为根。adb 命令用工作区根目录的 .adb.exe（已 root）。

---

## 0. TL;DR（先看这 10 条）

1. X7 Pro 有 10 个 input 设备（event0..event9）。真正和按键相关的只有 5 个：rk805-pwrkey（KEY_POWER=116，event0）、gpio-keys（KEY_HOME=102，event3）、led_control（KEY_OPEN=134，event2，头部按键）、fake-keys（KEY 0xF9=249，event8，HAL 内部注入用）、lcd_gamma（KEY_F12=88，event1，ESD 恢复用）。【实测】
2. /userdata/cfg/input-event-daemon.conf 里 [Keys] 的 POWER 三行全部是注释；input-event-daemon 的 fd 证据显示它根本没有打开 event0，所以电源键不是它处理的。【实测】
3. 电源键 event0 由 /usr/bin/miniapp 进程直接独占读取（PID 1011 fd -> /dev/input/event0），翻译器 YKeyEventTranslator 位于 /oem/YoudaoDictPen/output/libs/libyddal_business_core.so，日志 tag [YKeyEventTranslator] key=Power。【实测】
4. 灭屏/亮屏的 HAL 是 libydhal_devices.so 里的 screen module：on/off/down/restore/reset/switch/keep 都改 /sys/class/backlight/backlight/brightness，并广播 yd_screen_mgr.screen.status（ydubus 事件 0x78，JSON 含 screen_state）。【实测+反编译】
5. /tmp/.screen_state 的唯一写入者是 /usr/bin/sysconfig-manager：它订阅 yd_screen_mgr.screen.status，收到后执行 echo screen_on=0/1 > /tmp/.screen_state；随后 input-event-daemon 的 [Extend]（inotify）触发 /usr/bin/runGsorChger 调充电电流。整条链闭环。【实测+反编译】
6. [Idle] 的 150s/180s/780s 不是硬编码：由 /userdata/cfg/sys_config.conf 的 bright_time=180 经 /usr/bin/input-event-handle init/set 生成：down=bright_time-30、off=bright_time、sleep=bright_time+600。【实测+脚本】
7. Home 键（KEY_HOME=102）按一下：miniapp 翻译为 homeButtonPress/Release/Click -> JS 里 homeButtonClick -> 把桌面 app 8080222437664451 顶到前台（日志 topAppId 切换）。input-event-daemon 同时也监听 gpio-keys，但只把该事件当作用户活动来重置 idle 计时（[Idle] reset = hal-screen reset; system_post_wakeup）。【实测】
8. 开发者要模拟灵动岛所需的输入源，优先订阅 4 个 ubus 事件对象（uevent.power_supply.status、uevent.input_subsystem.status、uevent.mtp.status、uevent.digital_audio_device.status）+ 3 个 /tmp 文件（.screen_state、system_status、headSetStatus）；miniapp 侧用 jsapi 的 buttonEvent / brightness / headSetInfo / gsensor 模块。【实测+反编译】
9. 设备自带 /usr/bin/event 可模拟按键：event <keyCode> <value>，默认写 /dev/input/event3；实测 event 255 1 / event 255 0 成功打印 [KEY_EVENT] NOTE，注入未映射码前后屏幕/前台无任何变化，可安全用于链路验证。【实测】
10. 长按电源键关机：按键 → 桌面 JS powerButtonLongPress → gotoPowerOff → 关机页（滑动来关机）→ globalManager.powerOff() → JSGlobalProxy::powerOff → YSystemInfoModule::powerOff → HAL system（libydhal_devices：power_off/set_power_off）。【实测日志+jsapi/JS 反编译；最后一跳 HAL 调 shell 的方式待核】

---

## 1. 证据与环境基线

| 项 | 值 | 证据 |
|---|---|---|
| 内核 | Linux 5.10.160 aarch64 | /proc/version |
| 板型 | RK3562_Y02-1_V0，sku OVERHEAD_Y02-1_SKU_CHN_PLUS | /proc/device-tree/model、/data/cfg/sys_config.conf |
| 屏幕 | 936x280 MIPI-DSI，无 fb/X11/Wayland 服务（miniapp 自绘） | /sys/class/graphics/fb0、进程表 |
| 背光 | /sys/class/backlight/backlight，max_brightness=255 | 【实测】读文件 |
| HAL 平台版本 | 0x20（32），由 map2brightness 公式反推 | libydhal_devices.so FUN_0010e664 |
| 初始化 | /etc/init.d/S99input-event-daemon -> input-event-daemon -v | S99 脚本 L107 |
| 桌面 app | miniapp 包 8080222437664451，昵称桌面，version 2.34.0 | _re/applog/current.log L319-326 |

复现环境：

    cd C:\Users\Administrator\Desktop\System
    .\adb.exe shell "id; cat /proc/device-tree/model"

---

## 2. 输入设备拓扑（/dev/input/by-path 与 KEY 码）

### 2.1 by-path 链接与 event 号（【实测】ls -l /dev/input/by-path）

| by-path 名称 | event | 设备名 | 说明 |
|---|---|---|---|
| rk805-pwrkey | event0 | rk805 pwrkey | 电源键，KEY_POWER=116 |
| lcd_gamma | event1 | lcd_gamma | 屏 ESD/伽马检测，KEY_F12=88（inputlisten） |
| led_control | event2 | led_control | 头部按键，KEY_OPEN=134 |
| gpio-keys | event3 | gpio-keys | Home 键，KEY_HOME=102 |
| sitronix_ts_spi | event4 | sitronix_ts_spi | 触摸屏（BTN_TOUCH/ABS） |
| gsensor_wakeup | event5 | gsensor_wakeup | 唤醒传感器，KEY_WAKEUP=143 |
| platform-gsensor_wakeup-event | event5 | （同一设备的软链，S99 L93 创建） | - |
| gsensor_xyz | event6 | gsensor_xyz | 加速度 ABS |
| gsensor_orient | event7 | gsensor_orient | 方向 ABS |
| fake-keys | event8 | fake-keys | HAL 内部注入虚拟键，EV_KEY code=0xF9(249) |
| Typec_Headphone | event9 | Typec_Headphone | Type-C 耳机检测，SW_HEADPHONE_INSERT=4 |

### 2.2 /proc/bus/input/devices（【实测】关键字段）

    I: Bus=0018 Vendor=0000 Product=0000 Version=0000
    N: Name="rk805 pwrkey"
    H: Handlers=kbd event0 dmcfreq
    B: EV=3
    B: KEY=10000000000000 0

    N: Name="gpio-keys"
    H: Handlers=kbd event3 dmcfreq
    B: EV=3
    B: KEY=4000000000 0

    N: Name="fake-keys"
    H: Handlers=kbd event8 dmcfreq
    B: EV=3
    B: KEY=200000000000000 0 0 0

    N: Name="Typec_Headphone"
    H: Handlers=event9
    B: EV=21
    B: SW=4

### 2.3 键码解码（B: KEY= 是十六进制位图，低位字在前）

- rk805 pwrkey：KEY=10000000000000 0 -> 第一个字 0，第二个字 bit(116-64=52)=0x10000000000000 -> KEY_POWER=116。
- gpio-keys：KEY=4000000000 0 -> 第一个字 bit(102-64=38)=0x4000000000 -> KEY_HOME=102。
- fake-keys：KEY=200000000000000 0 0 0 -> 第一个字 bit(249-192=57)=0x200000000000000 -> KEY_249（即 0xF9，HAL 自定义码，非标准键）。
- led_control：KEY=40 0 0 -> 第一个字 bit(134-128=6)=0x40 -> KEY_OPEN=134（头部按键）。
- lcd_gamma：KEY=1000000 0 -> 第一个字 bit(88-64=24) -> KEY_F12=88。
- gsensor_wakeup：KEY=8000 0 0 -> bit(143-128=15)=0x8000 -> KEY_WAKEUP=143。
- Typec_Headphone：SW=4 -> SW_HEADPHONE_INSERT=4（EV_SW）。

对照 /usr/configs/hal_key_config.json 的 Y02-1 节（L282-289）：

    "RK3562_Y02-1_V0": {
        "power_key_id": "rk805-pwrkey",  "power_key_code": 116,
        "home_key_id":  "adc-keys",      "home_key_code":  102,
        "head_key_id":  "led_control",   "head_key_code":  134,
        ...
    }

注意：配置里 home_key_id 写的是 adc-keys，但本机没有 adc-keys 设备（by-path 无该链接），gpio-keys 才是真正上报 KEY_HOME=102 的设备。【实测+推断】这意味着 hal_key_config.json 对 home 的 id 字段在本机是过时/占位值，HAL 实际按 code=102 匹配（hal-key 1 实测打印 home_key_id val is adc-keys 但 check 逻辑未真正读到设备）。

### 2.4 取证工具说明（为什么没有 getevent 输出）

本机 Buildroot 镜像里**没有 getevent**（`which getevent` 无输出），但有：

- /bin/evtest：存在，可读任意 /dev/input/eventN（只读，不改变设备）；
- /usr/bin/hal-press：实测 strings 表明它是**压感笔压力传感器工厂测试工具**（/proc/cs_press/*、aw8680x i2c、fw_calibration_factor、test/calibration 子命令），与按键无关，不要用它测按键；
- /proc/bus/input/devices + /sys/class/input/inputN/capabilities：本次主要证据来源，可离线解码 B: KEY= 位图（见 2.3）；
- /usr/bin/hal-key：按键自检工具（见 6.3），它以“等物理按键”方式验证，不产生注入。

可复制取证命令：

    .\adb.exe shell "cat /proc/bus/input/devices"
    .\adb.exe shell "ls -l /dev/input/by-path/"
    .\adb.exe shell "cat /sys/class/input/input0/capabilities/key"
    .\adb.exe shell "evtest /dev/input/event0"        # 只读；Ctrl-C 退出

---

## 3. /userdata/cfg/input-event-daemon.conf 逐行解释

文件 773 字节，/data/cfg/input-event-daemon.conf 与 /etc/input-event-daemon.conf 是 mount --bind 同一 inode（S99 L95）。完整 34 行：

    1  #
    2  # /etc/input-event-daemon.conf
    3  #
    4
    5  [Global]
    6  listen = /dev/input/by-path/led_control
    7  listen = /dev/input/by-path/sitronix_ts_spi
    8  listen = /dev/input/by-path/gpio-keys
    9  listen = /dev/input/by-path/fake-keys
    10 exlisten = /tmp/.screen_state
    11 inputlisten = /dev/input/by-path/lcd_gamma
    12
    13 [Keys]
    14 #POWER        =  screen_onoff switch
    15 #POWER         = screen_onoff switch
    16 #POWER        = screen_onoff switch
    17 #MUTE         = amixer -q set Master mute
    18 #FN+VOLUMEUP  = factory_reset_cfg
    19 #CTRL+ALT+ESC = beep
    20
    21 [Switches]
    22 RADIO:0 = ifconfig wlan0 down
    23
    24 [Idle]
    25 150s = hal-screen down
    26 180s = len_onoff.sh off; hal-screen off; freq_adj low
    27 780s = system_sleep_wakeup
    28 reset = hal-screen reset; system_post_wakeup
    29
    30 [Extend]
    31 gsensor = /usr/bin/runGsorChger
    32
    33 [InputSh]
    34 lcdesd = /usr/bin/runLcdEsd

### 3.0 逐行注释（行号与上面完整清单一致）

| 行 | 内容 | 解释 |
|---|---|---|
| 1-3 | # 注释头 | 只说明文件用途；# 开头整行被忽略 |
| 4 | 空行 | 分隔 |
| 5 | [Global] | 全局段：定义监听源（listen/exlisten/inputlisten） |
| 6 | listen = /dev/input/by-path/led_control | 输入设备 #1（头部/霍尔按键板，event2，上报 KEY_OPEN=134）；daemon 打开它并读 EV_KEY |
| 7 | listen = /dev/input/by-path/sitronix_ts_spi | 输入设备 #2：触摸屏（event4）；daemon 用它做“有触摸即重置 idle” |
| 8 | listen = /dev/input/by-path/gpio-keys | 输入设备 #3：物理 Home 键（event3，KEY_HOME=102） |
| 9 | listen = /dev/input/by-path/fake-keys | 输入设备 #4：虚拟按键（event8，KEY_249=0xF9）；HAL 点屏/keep 时注入它来重置 idle |
| 10 | exlisten = /tmp/.screen_state | 外部文件监听：inotify IN_MODIFY；文件被改写即执行 [Extend] 中同名项 |
| 11 | inputlisten = /dev/input/by-path/lcd_gamma | 屏幕 gamma/ESD 设备（event1，KEY_F12=88）；daemon 独立线程读它，value==0 时执行 [InputSh] |
| 12 | 空行 | |
| 13 | [Keys] | 按键映射段：KEY 名（可 A+B 组合）= shell 命令 |
| 14-16 | #POWER = screen_onoff switch ×3 | 全被注释 ⇒ daemon 不处理电源键；三行空白不同是 manifest 遗留。实际电源键由 miniapp 独占（4.1） |
| 17 | #MUTE = amixer -q set Master mute | 注释：静音键（本机无此物理键） |
| 18 | #FN+VOLUMEUP = factory_reset_cfg | 注释：组合键恢复出厂 |
| 19 | #CTRL+ALT+ESC = beep | 注释：调试组合键 |
| 20 | 空行 | |
| 21 | [Switches] | 开关（EV_SW）映射段：NAME:value = 命令 |
| 22 | RADIO:0 = ifconfig wlan0 down | SW_RADIO 变 0 时关 wlan0；本机无 SW_RADIO 设备，属未触发项 |
| 23 | 空行 | |
| 24 | [Idle] | 空闲计时段：N秒 或 reset = 命令；由 select 超时累计 |
| 25 | 150s = hal-screen down | 无事件 150s → 亮度降到 5（dim，不关背光） |
| 26 | 180s = len_onoff.sh off; hal-screen off; freq_adj low | 180s → 关 LED、关背光/屏幕、CPU 降频（bright_time=180 时由 input-event-handle 生成） |
| 27 | 780s = system_sleep_wakeup | 780s（=180+600）→ 进入 mem 休眠，见 7.3 |
| 28 | reset = hal-screen reset; system_post_wakeup | 每批输入事件后立即执行的管理动作（有事件就重置 idle 并确保屏幕亮）；不是计时项 |
| 29 | 空行 | |
| 30 | [Extend] | 扩展文件变化段：路径名 = 命令，配合 exlisten |
| 31 | gsensor = /usr/bin/runGsorChger | /tmp/.screen_state 变化 → 按亮/灭屏调整充电电流（灭屏 6A/亮屏 1A） |
| 32 | 空行 | |
| 33 | [InputSh] | 输入监听段：设备名 = 命令，配合 inputlisten |
| 34 | lcdesd = /usr/bin/runLcdEsd | lcd_gamma 上报 F12（屏幕 ESD 异常）→ hal-screen off; sleep 1; hal-screen on 做 ESD 恢复 |

### 3.1 段与关键字语义（由反编译 _re/ghidra_out/input-event-daemon.c 证实）

| 段/键 | 语义 | 反编译证据 |
|---|---|---|
| [Global] listen | 每行增加一个输入设备监听器，上限 32，超出报 Listener limit exceeded!；打开 /dev/input 设备 O_RDONLY 加入 select 集合 | FUN_001060a4（配置解析）、FUN_0010699c（初始化 open/select） |
| [Global] exlisten | 每行增加一个外部文件监听器，上限 32，报 exListener limit exceeded!；用 inotify_init + inotify_add_watch(path, IN_MODIFY) 监视，文件被写即触发对应 [Extend] 命令 | FUN_0010699c 里 inotify_init/inotify_add_watch（mask=2） |
| [Global] inputlisten | 每行增加一个输入监听器，上限 32；独立线程读 24 字节 input_event，只匹配 code==0x58(KEY_F12) 且 value==0 时执行 [InputSh] 命令 | 线程 2 分派逻辑 |
| [Keys] | KEY 组合键：A+B 用 + 连接，上限 4 键；key 名由内核键名表转；执行 sh -c 命令 | FUN_00104e3c 执行 fork + sh -c cmd |
| [Switches] | 开关事件：NAME:value = cmd，NAME 用 SW 名表，value 是 atoi；如 RADIO:0 | FUN_0010507c EV_SW 分支 |
| [Idle] | 空闲定时器。时间项（如 150s）在 select 超时累计到该秒数时执行一次；reset 项在有输入事件后、且 idle 计时已非 0 时执行，用来重置空闲状态 | FUN_00104f70（bsearch 时间项 + 执行） |
| [Extend] | exlisten 文件变化时执行：按路径找到监听器，再执行对应命令（X7：/tmp/.screen_state 变化 -> runGsorChger） | 线程 3 分派 inotify_event |
| [InputSh] | inputlisten 设备事件匹配时执行（X7：lcd_gamma 上报 KEY_F12 -> runLcdEsd） | 线程 2 |

### 3.2 守护进程实际行为

- 启动：S99 L107 执行 input-event-daemon -v（-v 前台 verbose；daemon(1,verbose) 在非 -v 时才真正 daemon 化）。【实测】ps 显示 PID 1538，cmdline input-event-daemon -v。
- 打开的 fd（【实测】ls -l /proc/1538/fd）：
  - fd3 -> /dev/input/event2（led_control）
  - fd4 -> /dev/input/event4（sitronix_ts_spi）
  - fd5 -> /dev/input/event3（gpio-keys）
  - fd6 -> /dev/input/event8（fake-keys）
  - fd7 -> /dev/input/event1（lcd_gamma，inputlisten）
  - fd8 -> anon_inode:inotify（/tmp/.screen_state）
  - 没有 event0（电源键）。
- idle 计时算法（反编译 FUN_0010507c）：
  1. select 超时累加 lVar27，达到 150/180/780 秒整点时 bsearch [Idle] 并执行命令；
  2. 任何输入事件处理完后，如果累计计时 != 0，执行 [Idle] 的 reset 项；
  3. 如果本批事件全部来自 led_control 且 hall_down 文件首字节为 0，跳过 reset（避免头部按键误唤醒）。
- 配置重载：kill -SIGUSR1 <pid> 会让它 puts(reload input config)，释放 [Idle] 表，重新解析 /etc/input-event-daemon.conf 并重置 idle 计时（反编译 L1703；system_power_off L174-176 也用它）。
- 命令行选项（反编译 L882 getopt mlc:vDhV）：-m/--monitor、-l/--list、-c/--config、-v/--verbose、-D/--no-daemon、-h/--help、-V/--version。

复现命令（只读）：

    .\adb.exe shell "cat -n /userdata/cfg/input-event-daemon.conf"
    .\adb.exe shell "ls -l /proc/$(pidof input-event-daemon)/fd"

### 3.3 为什么 [Idle] 是 150/180/780 而不是配置文件的默认 30/60/600

- /etc/input-event-daemon_Y02-1.conf 出厂默认是 30s/60s/600s（本地 _re/scripts_x7/_etc_input-event-daemon_Y02-1.conf）；
- /data/cfg/sys_config.conf 里 bright_time=180；S99 L96 调 /usr/bin/input-event-handle init，init 读 bright_time 并把三行改成 down=bright_time-30=150、off=bright_time=180、sleep=bright_time+600=780，写回配置后 kill -SIGUSR1 让 daemon 重载。【实测+脚本反读】
- 因此改息屏时间只需要改 sys_config bright_time 再跑 input-event-handle set（或 hal-screen bright_time 走 HAL），不要直接手改 conf（会被 init 覆盖）。

---

## 4. 物理按键行为与调用链

### 4.1 电源键（rk805-pwrkey / event0 / KEY_POWER=116）

证据链（全部实测）：

1. 内核 IRQ：dmesg 中成对出现 --YYS-- pwrkey_fall_irq / --YYS-- pwrkey_rise_irq（42.6s、132.6s、198.7s、206.9s、688.7s、689.8s、883.9s、888.1s），紧随其后是 dw-mipi-dsi-rockchip ... final DSI-Link bandwidth（即点亮屏幕的 DSI enable），说明按电源键最终导致亮屏。
2. input-event-daemon 不处理：配置 [Keys] POWER 三行注释；fd 表无 event0（见 3.2）。
3. miniapp 独占 read event0（【实测】/proc/1011/fd -> /dev/input/event0，且遍历 /proc/*/fd 只有 1011 持有）。
4. 翻译器在 /oem/YoudaoDictPen/output/libs/libyddal_business_core.so（strings 命中 YKeyEventTranslator；【实测】）。
5. 日志证据 _re/applog/current.log：
   - 19:43:05.702 [YKeyEventTranslator] [onKeyPress] key=Power（L1647）
   - 19:43:05.702 [notifyKeyPress] key=Power（L1649）
   - 19:43:06.025 [notifyKeyRelease] key=Power（L1659）
   - 19:43:06.759 [operator()] key=Power ... click（L1700/1702）
   - 同期 19:43:06.412 YCapture [onScreenStatusChanged] upload=test=onScreenStatusChanged=1，YParentControlPrivate 屏幕熄灭（灭屏）
   - 19:43:48.811 再按 Power，19:43:49.331 onScreenStatusChanged=0、屏幕点亮01（亮屏）
   => 电源键是开关屏 toggle：灭 -> 按 -> 亮；亮 -> 按 -> 灭（与 Android 电源键一致，但灭屏不是休眠，只是关背光）。

调用链（综合）：

    rk805-pwrkey IRQ
      -> evdev /dev/input/event0 (KEY_POWER 116)
      -> miniapp (libyddal_business_core.so: YKeyEventTranslator)
         -> jsapi buttonEvent: JSButtonEventModuleProxy::onPowerButtonPress/Relese/LongPress/Click
            -> 桌面 JS: indexPage-b6434364.js L7200 powerButtonLongPress -> gotoPowerOff(!0)
                        indexPage-b6434364.js L7206 powerButtonPress  -> stopAlwaysScreenOn()
      -> 亮/灭屏由 HAL screen module 完成（见 5 节）：libydhal_devices.so 写 backlight，并广播
         yd_screen_mgr.screen.status -> sysconfig-manager -> /tmp/.screen_state -> runGsorChger

【推断】miniapp 内屏幕未亮时按电源键先亮屏的具体调用点是 libfalcon/libyddal 的原生 KeyChannel（libfalcon strings 有 WindowManager::dispatchKeyEvent Screen is not on.），JS 层只收到 press/click 通知；待真机断点/日志进一步确认。

#### 4.1.1 电源键短按到底是谁在灭屏/亮屏（关键）

日志显示电源键是 miniapp 进程内直接调 HAL 完成开关屏，而不是 shell 脚本：

- 19:43:05.702 按下 Power，0.7s 后（19:43:06.412）同时出现 YCapture [onScreenStatusChanged]=1 与 YParentControlPrivate 屏幕熄灭；
- 紧接日志插入 3 行裸 HAL 打印 "screen_state:0 sys_br:80 bl_br:185 map2brightness:185"（_re/applog/current.log L1666-1668；该打印来自 libydhal_devices 的 yd_hal_get_screen_state，见 5.2），说明 miniapp 进程内执行了 HAL 屏幕状态查询/切换；
- 19:43:49.331 再按 Power，日志插入 "screen_state:4 sys_br:80 bl_br:0 map2brightness:185"（L1729-1731）并出现 屏幕点亮01 ⇒ 电源短按 = 屏幕 toggle（灭→亮），不是固定关屏。

【推断】toggle 由 /oem/YoudaoDictPen/output/libs/libyddal_business_core.so 的 YButtonEventModulePrivate 的 press/release 处理对完成（同 so 内有 YBrightnessModulePrivate::screenOnOff(int) 符号），JS buttonEvent 只是通知。日志时序支持这一点：19:43:05.702 按下、06.025 松开、06.412 才出现屏幕熄灭，06.455 才打印 JS onPowerButtonRelese；19:43:48.810 再按、49.331 屏幕点亮，49.332 才打印 JS onPowerButtonPress —— 灭屏发生在松手后，亮屏时 HAL 状态变化甚至早于 JS press 回调。因此不要把 JS 回调当成“触发屏幕开关”的开关，它只是旁听。libfalcon 的 WindowManager::dispatchKeyEvent 在屏幕灭时打印 "Screen is not on." 并丢弃普通按键，只有 Power/Home 走唤醒分支。

#### 4.1.2 YKeyEventTranslator 与 YButtonEventModule 内部机制

/oem/YoudaoDictPen/output/libs/libyddal_business_core.so（本地 _re/lib/，strings _re/strings_x7/libyddal_business_core.strings.txt）符号证实按键翻译层：

- YKeyEventTranslator ctor 重载 (int, std::string, bool[, bool, int, int])、onKeyPress、onKeyRelease；
- YKeyEventTranslatorPrivate::notifyKeyPress/notifyKeyRelease/notifyKeyLongPress/notifyKeyClick/notifyKeyDoubleClick、injectKeyEvent(JQuick::KeyAction, JKKeyCode, int) → 调 JQuick::injectKeyEvent 把键注入 QuickJS；
- YButtonEventModulePrivate::onPowerButtonPress/Relese/LongPress/Click、onHomeButtonPress/Relese/LongPress/Click；
- YOCRManager::onPowerButtonPress/onHomeButtonPress（OCR 预览页独立处理）；
- current.log 中可见的日志格式串：

    YKeyEventTranslator [onKeyPress] key=Power / [notifyKeyPress] key=Power ... emit onKeyPress=pressNum=0
    YKeyEventTranslator [onKeyRelease] key=Power ... emit onKeyRelease=0
    YKeyEventTranslator [operator()] click timer triggered / emit onKeyClick
    JSButtonEventModuleProxy::onPowerButtonPress / onPowerButtonRelese / onHomeButtonPress
    YButtonEventModulePrivate::onPowerButtonPress return / onHomeButtonRelese() ScreenStateOnHomeButtonPress=..., currentScreenState=...

⇒ 机制：evdev(KEY_POWER/KEY_HOME) → YKeyEventTranslator 状态机（pressNum 计数/长按/双击定时器）→ JQuick 注入 JS 键事件 → libfalcon 分发到桌面 JS 的 buttonEvent 回调；同时 native button module 先处理屏幕/电源语义，再发 JS 通知。

Home 键在屏幕灭时按下：YButtonEventModulePrivate 记录 ScreenStateOnHomeButtonPress，松开时不产生 click（只唤醒），因此不会误触发“回到桌面”——与日志中屏幕灭后再按 Home 先亮屏、再按才出现 home_index===this.homeButtonClick 一致。【实测日志+符号；门控逻辑为推断】

长按判定阈值约 **600ms**：同一翻译器处理 Head 键实测 `17:06:15.386578 onKeyPress` → `17:06:16.003646 long press timer triggered`（617ms）；Power 共用同一状态机，未单独注入长按。松手后 click 定时器约 **300ms** 触发（`11:53:52.740984` release → `11:53:53.043881` click）。长按后进入关机页的 3 秒自动关机时序见 docs/13 §2.4。

#### 4.1.3 miniapp 侧订阅电源键（真机实测，app 开发直接用）

`ButtonEvent` 的 default export 是类，事件对象挂在**实例**上：

```js
import buttonEvent from "buttonEvent";
const be = new buttonEvent.ButtonEvent();

be.powerButtonPress.on(() => console.error("[app] power press"));
be.powerButtonRelese.on(() => console.error("[app] power release"));
be.powerButtonClick.on(() => console.error("[app] power click"));
be.powerButtonLongPress.on(() => console.error("[app] power long press"));
```

**注册时机是坑**：在页面 `onLoad` 里、`setRootComponent` 之前注册 `.on` 实测**不触发**；把注册放进根组件的 `created()` 后正常。桌面 app 也是在自己的 `created`/初始化完成后才 `.on`（indexPage-b6434364.js L7140-7141、L7200-7205）。

真机注入与日志（2026-12-07）：

```powershell
.\adb.exe shell "send_event rk8xx_pwrkey press; sleep 1; send_event rk8xx_pwrkey release"
```

```
20:26:25.947 ERROR ... [probe-key] powerButtonPress fired
20:26:26.750 ERROR ... [probe-key] powerButtonClick fired
```

同时系统侧打印 `[YButtonEventModule][onPowerButtonClick]`，说明 native 先做屏幕 toggle，再回调 JS。**短按必然切屏，app 无法阻止**；长按会走 `powerButtonLongPress -> gotoPowerOff`，调试时不要注入。

### 4.2 Home 键（gpio-keys / event3 / KEY_HOME=102）

- 设备：gpio-keys，event3，KEY_HOME=102（2.2/2.3 节）。
- 双读者：input-event-daemon（fd5=event3）与 miniapp（/proc/1011/fd -> event3 也在）。【实测】
- daemon 侧：配置里没有 [Keys] HOME，所以不会执行任何命令；只有当 idle 计时非 0（屏幕已 dim/off）时，事件处理完执行 [Idle] reset = hal-screen reset; system_post_wakeup，即按 Home 键会点亮屏幕。亮屏状态下按 Home，daemon 什么都不做（reset 只在计时非 0 时执行）。
- miniapp 侧日志（_re/applog/current.log L1900-1933）：
  - 19:43:53.773 [YKeyEventTranslator] [onKeyPress] key=Home -> JSButtonEventModuleProxy::onHomeButtonPress ×3
  - 19:43:54.010 notifyKeyRelease -> onHomeButtonRelese -> click -> YButtonEventModule onHomeButtonClick
  - 19:43:54.316 YLogManagerModule writeErrorLog "HaasUI===log: home_index===this.homeButtonRelease / this.homeButtonClick"
  - 19:44:05.858 home-index===topAppId===from 8000000000000001 change to 8080222437664451=isTopChange=true
  => Home 键把桌面 app（8080222437664451）切到前台。
- JS 处理函数（_re/decomp/home/indexPage-b6434364.js）：
  - L7099 this.homeButtonClick = function(e){ ... getScreenState(); $falcon.trigger("stopSoundRecord"); te.stopAlwaysScreenOn(); this.ensureScreenOn(); $falcon.navTo(...); te.setCurrentAppId(t.Home); closeAllApps() }
  - L7140 .on(homeButtonClick)；L7188 homeButtonDoubleClick；L7223 onBottomSwipeBackEvent 也调 homeButtonClick。
  - L6561 console.warn("home-index===topAppId===from "+te.getLastAppId()+" change to "+arg_0+"=isTopChange="+arg_1)

### 4.3 头部按键（led_control / event2 / KEY_OPEN=134）

- hal_key_config.json Y02-1：head_key_id=led_control，head_key_code=134（L282-289）。【实测配置】
- input-event-daemon 监听 event2，但 [Keys] 无 OPEN 条目；用途主要是头部按下作为用户活动、以及 hall_down 判断（见 3.2）。
- miniapp jsapi 有 getHallDownState、isHeadButtonPressed（libjsapi_export_core.so 的 YButtonEventModule，见 8 节）。

### 4.4 触摸（sitronix_ts_spi / event4）

- EV=b，含 BTN_TOUCH/ABS_MT；miniapp 与 daemon 都监听。
- 触摸事件同样触发 daemon 的 idle reset（点屏）。

### 4.5 fake-keys（event8 / KEY 0xF9）

- 虚拟设备，无物理来源；HAL 的 yd_hal_fake_keys_event(code=0xF9, value) 打开 /dev/input/by-path/fake-keys 并 write input_event（libydhal_devices.so FUN_00110df0，字符串 /dev/input/by-path/fake-keys）。
- 调用者：yd_hal_screen_on / keep 里 FUN_00110f28 先注入 0xF9 press 再 release，目的是让 input-event-daemon 收到事件、重置 idle 计时（防止刚点屏又被 idle 灭屏）。【反编译】
- 该键码在 Linux 输入键名表中是 KEY_249（保留码），没有语义，只听不执行命令（配置里没有对应 [Keys] 项）。

### 4.6 耳机插拔（Typec_Headphone / event9 / SW_HEADPHONE_INSERT）

- EV_SW，SW=4；由 /usr/bin/input_subsytem_monitor 持有/监听（【实测】/proc/1221/fd -> event9）。
- ADC 按键：本机 Y02-1 在 /usr/configs/input_subsytem_monitor_config.json L143-147 中 adc_key_polling_interval 与 adc_key_sysfs_poll_path 均为空串，只有 analog_type_c_headset_event_node=/dev/input/by-path/Typec_Headphone ⇒ X7 Pro 不做 ADC 按键轮询；hal_key_config.json 里 home_key_id="adc-keys" 是从未生效的占位值，实际 Home 走 gpio-keys 102（见 4.2）。【实测配置】

### 4.7 用 /bin/event 模拟按键（【实测成功】）

/usr/bin/event（本地副本 _re/bin/event，14464B；strings _re/strings_x7/event.strings.txt）是工厂按键注入工具，关键字符串：

- 0x1561 "Usage: %s [key_code] <value>"
- 0x1548 默认设备 "/dev/input/event3"；0x1348 "event%d"；0x13d8 "No event device specified, scanning all of %s/%s*"
- 0x1350 "Select the device event number [0-%d]:"（不带参数时交互选择设备）
- 0x1421 非 root 警告；0x1471 "Failed to open event device %s"
- 0x14b1 "Failed to simulate key event, key code=%d, value=%d"；0x1509 "Failed to sync simulate key event"
- 0x15a1 "Default key_code for cherry is %d"；0x15e0 "Simulate key event: key code=%d, value=%d"

2026-11-27 20:15:26 实测（lead 授权的一次无害注入，未映射键码 255，未改任何文件）：

    注入前：/tmp/.screen_state = screen_on=0，backlight/brightness = 0
    执行：  .\adb.exe shell "event 255 1; event 255 0"
    输出：  [KEY_EVENT] NOTE: Simulate key event: key code=255, value=1
            [KEY_EVENT] NOTE: Simulate key event: key code=255, value=0
    注入后：/tmp/.screen_state = screen_on=0，backlight/brightness = 0（与注入前相同）

结论：注入通道可用，退出码 0；255 未映射到任何已配置键，屏幕/前台无变化。注意 PowerShell 会把双引号内的 $? 在本地展开（当时输出 RC1=True），要取远端退出码必须用单引号或写脚本。

【推断】不指定设备时按 strings 的默认路径写 /dev/input/event3（gpio-keys）；因此用 event 注入 KEY_POWER(116) 不一定能命中 miniapp 监听的 event0(rk805 pwrkey)。**已验证的替代**是 `send_event rk8xx_pwrkey press/release`：它按名字后缀匹配到 event0，2026-12-07 实测能触发 miniapp 的 powerButtonPress/powerButtonClick（见 4.1.3）。

---

## 5. 屏幕状态机（背光/息屏/唤醒）

### 5.1 状态文件

| 文件 | 写入者 | 含义 | 证据 |
|---|---|---|---|
| /tmp/.screen_state | /usr/bin/sysconfig-manager | screen_on=1 亮，screen_on=0 灭 | 反编译 FUN_00102b10 |
| /tmp/system_status | HAL screen on / system_sleep_wakeup | 普通为 0；休眠前写 suspend_mem | libydhal_devices 反编译；_bin_system_sleep_wakeup L201 |
| /tmp/sys_post_wakeup | system_post_wakeup 脚本 | 1=正在执行唤醒收尾 | _bin_system_post_wakeup L299-309 |
| /tmp/wait_for_sleep_flag | system_sleep_wakeup 脚本 | 1=已 echo mem 等待唤醒 | _bin_system_sleep_wakeup 尾段 |
| /tmp/screen_status | /bin/screen_onoff | switch_off/off 旧式状态 | _bin_screen_onoff L28-57 |
| /tmp/brightness | /bin/screen_onoff | dim 前保存的背光值 | _bin_screen_onoff L22/L33 |
| /tmp/.weston_drm.conf | /bin/screen_switch_drmmode | compositor:state:on/off（本机无 weston，不产生） | _bin_screen_switch_drmmode |

### 5.2 hal-screen（/usr/bin/hal-screen）

用法（【实测】/usr/bin/hal-screen 无参数）：

    Usage:
      hal-screen set [0-100]  : set screen brightness value
      hal-screen get          : get screen brightness
      hal-screen on           : set screen power on
      hal-screen off          : set screen power off
      hal-screen switch       : set screen power switch
      hal-screen state        : get screen power state
      hal-screen down         : set screen brightness down
      hal-screen restore      : set screen brightness restore
      hal-screen reset        : reset screen state on
      hal-screen keep         : keep screen on 30s
      hal-screen bright_time [time] : set/get bright_time

实现（_re/ghidra_out/hal-screen.c）：main 用前缀 strncmp 命中命令表，然后调 libydhal_devices.so 的 yd_hal_screen_module vtable：

| 子命令 | vtable 偏移 | 实际 HAL 函数 |
|---|---|---|
| keep | [0] | FUN_00110f28（点屏 + fake key 0xF9） |
| set n | [1] | FUN_0010ea94 |
| get/state | [2]/[7] | FUN_0010e8b0 / FUN_0010ee20 |
| on | [3] | FUN_0010f278 |
| restore | [4] | FUN_0010eca4 |
| reset | [5] | yd_hal_screen_reset FUN_0010ff90 |
| switch | [6] | FUN_0011040c |

实测（【实测】probe5 序列，亮度 28/80 两种系统值下）：

    /usr/bin/hal-screen off    -> /tmp/.screen_state=screen_on=0，backlight=0，state 打印 SCREEN_OFF
    /usr/bin/hal-screen on     -> screen_on=1，backlight=185
    /usr/bin/hal-screen down   -> screen_on=0，backlight=5（dim）
    /usr/bin/hal-screen reset  -> screen_on=1，backlight=185（仅当 state 非 ON 时才动作）
    /usr/bin/hal-screen switch -> 若当前亮则灭（screen_on=0，backlight=0）
    /usr/bin/hal-screen keep   -> 点屏并注入 0xF9 fake key，screen_on=1
    /usr/bin/hal-screen set 28 -> backlight=67；set 5 -> 15
    /usr/bin/hal-screen state  -> screen_state:0 sys_br:80 bl_br:185 map2brightness:185 + get_screen_state: SCREEN_ON
    /usr/bin/hal-screen get    -> get_brightness: 80
    /usr/bin/hal-screen bright_time -> bright_time:180

### 5.3 亮度映射（why sys 80 -> backlight 185）

libydhal_devices.so FUN_0010e664 map2brightness 按 platform version 分档；本机 0x20 档公式：

    bl = ((sys_br * 90 / 100) * 250 / 100) + 5

验证：sys_br=80 -> (72*250/100)+5=185；sys_br=28 -> (25*250/100)+5=67（整数截断）；sys_br=5 -> (4*250/100)+5=15。【实测数值+公式反推】

- 背光节点：/sys/class/backlight/backlight/brightness（0..255），max_brightness=255，bl_power 表示电源状态。
- 亮屏时 HAL 还写 /sys/devices/platform/backlight/backlight/backlight/brightness（另一路径）并把 tp_suspend 置 0；灭屏写 0 并 modetest DPMS:3、tp_suspend=1。
- 本机（platform 0x20）不走 /tmp/.weston_drm.conf 路径；weston 分支只在非 Y02-1 机型生效（hal-screen 反编译分支）。

### 5.4 屏幕 HAL 事件（yd_screen_mgr.screen.status）

- 每次 on/off/down/reset/keep 改变状态后，libydhal_devices.so 构造 cJSON {"screen_state": N} 并调 ydubus_sender_send_event(0x78, json)。【反编译】
- 订阅方 /usr/bin/sysconfig-manager：ydubus_center_init(..., FUN_00102b10, 0)，strncmp topic yd_screen_mgr.screen.status（长度 0x1b=27）；取 JSON 的 screen_state；值 !=0 -> echo screen_on=0 > /tmp/.screen_state，否则 -> echo screen_on=1 > /tmp/.screen_state（反编译 sysconfig-manager.c L1702-1743）。【实测+反编译】
- 注意 HAL 的 state 语义：0=SCREEN_ON、1=SCREEN_OFF、3=dim；所以 sysconfig-manager 的 0/1 写入与 bl_power 相反，容易写错，务必以 /tmp/.screen_state 的字符串为准。
- 下游 input-event-daemon [Extend]（inotify /tmp/.screen_state）-> /usr/bin/runGsorChger：读 screen_on，0 且 AC online=1 -> echo 6 > /sys/kernel/rk817_cur/charge_cur（限制充电电流），1 -> echo 1。【实测脚本 L5-20】

### 5.5 息屏/休眠时序（[Idle]）

以 bright_time=180 为例（bright_time 来自 sys_config）【实测配置+脚本推导】：

    0s        用户最后活动
    150s      hal-screen down   -> 背光 5（dim）
    180s      len_onoff.sh off; hal-screen off; freq_adj low
              -> LED 灯灭、背光 0、CPU 降频
    780s      system_sleep_wakeup -> 真正 suspend（echo mem）
    任意输入  [Idle] reset -> hal-screen reset; system_post_wakeup（点屏 + wifi/bt 收尾）

- len_onoff.sh 控制的是 LED 灯（Y02-1：led_gpio=43、led_IR_gpio=44，export 后 direction=out，value 1/0），不是背光。别把 len 误当 screen。【实测脚本】
- 780s 的 system_sleep_wakeup 会先检查 OTA/mp3/miniapp_downloading/in_call/USB 充电，满足任一则跳过休眠；休眠流程：hal-screen off -> 关 wifi/bt（bes2600）-> echo suspend_mem > /tmp/system_status -> 写 RTC wakealarm +10800 -> echo mem > /sys/power/state。
- 唤醒后（脚本 L441-609）：
  - USB 插入唤醒：hal-screen keep（点屏并重置 idle）后 exit；
  - RTC alarm 唤醒：视为到期自动关机，保存 wifi/bt 状态后 /usr/bin/safepowerdown 0；
  - 其它（按键唤醒）：判定为 suspend interrupt，递归 system_sleep 重新休眠（不会点屏）。
- system_post_wakeup 脚本只恢复 wifi/bt（bes_wifi_bt_resume_on_rk3562_fast）、清 /tmp/sys_post_wakeup 与 wait_for_sleep_flag，不点屏；点屏由 input-event-daemon 的 [Idle] reset 完成。【实测脚本 L299-345/L421/L528】
- 所以按电源键唤醒在 780s 后：电源键 IRQ 先唤醒内核，system_sleep_wakeup 判断非 RTC/USB -> 重新 suspend；真正点屏仍然依赖 miniapp 的电源键处理 + HAL screen on（【推断】，需要真机验证 780s 后按电源键的完整日志）。

### 5.6 其它屏幕相关脚本

| 脚本 | 作用 | 关键行 |
|---|---|---|
| /bin/screen_onoff | 旧式屏幕开关：screen_switch on/off + send_event screen_off release/press；dim 时保存/恢复 /tmp/brightness，维护 /tmp/screen_status | _bin_screen_onoff L7-57 |
| /bin/screen_switch -> screen_switch_drmmode | 写 /tmp/.weston_drm.conf 与 tp_suspend（weston 机型用；本机可不走） | _bin_screen_switch_drmmode |
| /usr/bin/runLcdEsd | hal-screen off; sleep 1; hal-screen on（ESD 闪屏恢复），由 [InputSh] lcdesd 在 lcd_gamma 报 KEY_F12 时触发 | _bin_runLcdEsd |
| /usr/bin/runGsorChger | 根据 /tmp/.screen_state 调充电电流；文件不存在时创建 screen_on=1 | _bin_runGsorChger L5-20 |
| /usr/bin/system_power_off | 关机：OTA/mp3/USB 检查；直接 poweroff 或守护循环等待并用 SIGUSR1 重置 input-event-daemon idle | _bin_system_power_off L122-183 |
| /usr/bin/safe_powerdown | 强制安全关机：killall -9 guardian_run、fuser -m /userdata、sync；有充电则 reboot charge，否则 poweroff | _bin_safe_powerdown L25-44 |

---

## 6. Home 键与桌面拉起

### 6.1 桌面 app 是怎么起来的

- 开机：/etc/init.d/S22-app-launcher -> freq_adj high 后启动录音服务；/usr/bin/runDictPen 最终 exec /usr/bin/miniapp（S50launcher 通过 guardian_run 守护）。
- miniapp 内部由 libfalcon 的 falcon::PrimaryStartup::launchHomeApp() 启动桌面 app；libfalcon.so 字符串证据：launchHomeApp start... / launchHomeApp finish... / [PrimaryStartup]FalconStack:stack empty, try startHome / startup check HOME，且紧邻处硬编码桌面 appid 8080222437664451（libfalcon 偏移 0x8807a0 附近）。【反编译 strings】
- 日志：_re/applog/current.log L319-326 AppLifecycle->appCreated ... appName=8080222437664451 ... appNickName=桌面，随后 appResumed。
- 崩溃拉起：/tmp/app_crash_count > 5 且非 _r 分区时 update_engine --misc=clear 并 reboot（runDictPen）。

### 6.2 Home 键路径（实测）

见 4.2：KEY_HOME=102 -> gpio-keys event3 -> miniapp YKeyEventTranslator -> buttonEvent.homeButtonPress/Release/Click -> JS homeButtonClick -> te.setCurrentAppId(t.Home) + closeAllApps() + $falcon.navTo(...) -> topAppId 变为 8080222437664451。

桌面 JS 关键行（_re/decomp/home/indexPage-b6434364.js）：
- L7099-7116 homeButtonClick / writeErrorLog("home_index===this.homeButtonClick")
- L7140-7141 homeButtonPress/Release/Click 注册
- L7188 homeButtonDoubleClick（双击回桌面？实测未触发）
- L6561 topAppId 变化日志
- L6965 topAppId=this.getTopApp()；closeAllApps 通过 getPmModule().getInstalledPackages() + $falcon.closeApp 遍历关闭

### 6.3 用命令模拟按键（现状与命令）

| 方法 | 命令/实现 | 状态 |
|---|---|---|
| /usr/bin/event（设备自带工厂工具） | .\adb.exe shell "event 255 1; event 255 0"；默认写 /dev/input/event3（strings 0x1548），成功打印 [KEY_EVENT] NOTE；见 4.7 | 【实测成功】2026-11-27 20:15:26，屏幕/前台无变化 |
| miniapp 调试通道 | miniapp_cli injectKey {keyCode} → POST 127.0.0.1:5556/injectKey，body {"keycode":N}（miniapp_cli.c L415/L949-951）；start {appId} --{page} → POST /start，body {"appID":"...","page":"..."}（L1294-1300）；startService {appId} {service}（L857-859） | 【实测通信路径；未注入真实键，因会改变状态】 |
| 写 fake-keys 设备 | 向 /dev/input/event8 写 24 字节 struct input_event：type=EV_KEY(1), code=0xF9(249), value=1/0；HAL 的 yd_hal_fake_keys_event 就这么做（libydhal_devices.c FUN_00110df0，sprintf 路径 /dev/input/by-path/fake-keys） | 【反编译；未单独实测】 |
| send_event | `/usr/bin/send_event rk8xx_pwrkey press`；打印 `event suffix pwrkey match event num=0`（按“后缀”匹配，设备真实名 `rk805 pwrkey` 含空格也能命中 event0）。2026-12-07 用它成功触发 app 的 powerButtonPress/powerButtonClick，并同步触发系统 `onPowerButtonClick` | 【实测成功】 |
| hal-key | /usr/bin/hal-key 0 是按键自检工具（不是注入器）：读配置 id/code，注册回调后 pthread sleep 10 等物理按键，超时打印 check 结果；无 write/uinput 代码 | 【实测：输出 config power_key_id/val/check，未模拟】 |
| ts_uinput | 设备上有 /usr/bin/ts_uinput（触摸 uinput 注入工具，属于触摸/工厂测试），未在本主题展开 | 【实测存在】 |

hal-key 用法实测：`hal-key --help` 与不带参数一样只打印 usage 表（反编译显示 main 先 atoi(argv[1])，--help 被当成 0 之前走 usage 分支）：

    0:power   1:home   2:head
    3:play    4:back   5:forward
    6:volume_up  7:volume_down

`hal-key 0` 会打印 config power_key_id= rk805-pwrkey / power_key_code=116，随后注册回调并最多等 10s 物理按键，超时才打印 check 结果；它是自检不是注入。

已实测成功的注入命令（可复制；send_event 会真实切屏）：

    .\adb.exe shell "event 255 1; event 255 0"
    .\adb.exe shell "send_event rk8xx_pwrkey press; sleep 1; send_event rk8xx_pwrkey release"

未验证的真实键注入（会改变前台/屏幕，需 lead 授权后做）：

    .\adb.exe shell "event 116 1; event 116 0"    # KEY_POWER：默认写 event3(gpio-keys)，不一定命中 miniapp 监听的 event0
    .\adb.exe shell "miniapp_cli injectKey 4"      # keyCode 枚举未确认（libfalcon JKKeyCode）
    # （send_event 已移到上面的“已实测成功”组）

### 6.4 长按电源键关机/重启链路（【实测日志+反编译】）

桌面 JS（_re/decomp/home/indexPage-b6434364.js）：
- L7200-7205 注册 buttonEvent.powerButtonLongPress → gotoPowerOff(!0)；
- L6953-6960 gotoPowerOff(e){ powerOffingVisible=!0; showPowerOption=("theme-y07"===globalThemeName); closeAllApps(); setSupportTopPanel(!1) }；
- L736-744 关机页 mounted 后 3s 定时：tip="正在关机"；getGlobalManager().powerOff()；
- L758-771 powerOff(){ showOption=!1; tip="正在关机"; setTimeout 3s → powerOff(); logSpy("rlogs",{action:"system_shut_down_click"}) }；L772+ powerRestart(){ tip="正在重启"; reboot() }；
- L2497-2519 关机页模板：Slide "滑动来关机" finish→powerOff；"滑动来重启" finish→powerRestart。

jsapi 侧（libjsapi_export_core.so strings）：
- JSGlobalProxy::powerOff / reboot / rebootRecovery；YDALAPI::YSystemInfoModule::powerOff / reboot（strings L238-242、L4561-4563）；
- systemInfo_module_init_jsapis（L5662），源文件 .../jsapi/core/system/jsapi_systemInfo_module.cpp（L5663）。

完整链路：

    POWER 长按
      -> YKeyEventTranslator（长按定时器）
      -> buttonEvent.powerButtonLongPress
      -> gotoPowerOff -> 关机确认页（滑动来关机 / 滑动来重启）
      -> globalManager.powerOff()/reboot()
      -> JSGlobalProxy::powerOff / reboot -> YSystemInfoModule::powerOff / reboot
      -> libyddal adapter -> HAL system（libydhal_devices strings: power_off 0x31ba8、set_power_off 0x3ede、youdao_console_run；rtc 接口 yd_hal_rtc_request_sleep）
      -> 关机落点脚本 /bin/system_power_off（OTA/mp3/USB 检查见 7.1）或直接 poweroff/reboot
      【推断：最后一跳在 libydhal_devices 内的执行方式未静态确认】

对比：短按 POWER 是屏幕 toggle（4.1.1），长按 POWER 才进入关机 UI；系统级低电/超时关机走 /bin/system_power_off 与 /bin/safe_powerdown（7.1/7.2）。

---

## 7. 电源管理脚本细节（shutdown / sleep / wake）

### 7.0 相关脚本对比（别混用）

| 脚本 | 本质 | 触发者/调用条件 | 效果 |
|---|---|---|---|
| /bin/len_onoff.sh | **LED 灯**开关，不是屏幕 | input-event-daemon [Idle] 180s；S99 机器上电时 | Y02-1 写 gpio43/44 value 1/0；离屏节能时灭指示灯 |
| /bin/screen_onoff | 旧式屏幕开关封装（可保留亮度） | [Keys] 里 POWER 原本配置项（本机已注释）；其它机型 | screen_switch on/off + send_event screen_off；维护 /tmp/screen_status、/tmp/brightness |
| /bin/screen_switch → screen_switch_drmmode | 切换 compositor/tp_suspend | 被 screen_onoff 调用 | 写 /tmp/.weston_drm.conf 与 tp_suspend（本机无 weston，多数路径不生效） |
| /usr/bin/hal-screen | **当前真正在用的屏幕 HAL CLI** | [Idle] down/off/reset、miniapp native、sysconfig-manager 开机点屏、runLcdEsd | 直接改 backlight，广播 yd_screen_mgr.screen.status（见 5.2/5.4） |
| /bin/system_power_off | 正常关机 | 长按关机链（6.4）/HAL system/系统超时 | OTA/mp3/USB 检查；能关则 poweroff，否则每分钟重查并 SIGUSR1 重置 idle |
| /bin/safe_powerdown | 强制安全关机/充电重启 | system_sleep_wakeup RTC 到期（L605）等紧急场景 | kill guardian_run、fuser -m /userdata、sync；有充电 reboot charge，否则 poweroff |
| /bin/system_sleep_wakeup | 进入 mem 休眠 + 唤醒后处理 | [Idle] 780s；其它服务 | hal-screen off、关 wifi/bt、写 RTC alarm、echo mem；唤醒后 USB→点屏、RTC→safe_powerdown、其它→重新休眠 |
| /bin/system_post_wakeup | 唤醒收尾（不点屏） | [Idle] reset；system_sleep_wakeup 之后 | 恢复 wifi/bt、清 /tmp flag；点屏由 hal-screen reset 负责 |

### 7.1 system_power_off（/bin/system_power_off，183 行）

- 先防止重复实例（ps 过滤），echo "0" > /tmp/wait_for_poweroff_flag（L122）。
- check_ota_status：读 /data/cfg/ota_shm_data 第 9 字节判 OTA_download。
- check_usb_status：按板型分支；Y02-1 落在 else（USB_ONLINE 为空，即不阻止关机）。
- check_mp3_status：/tmp/mp3playing 存在则重试 3 次。
- 非 OTA/mp3/USB 时：date: Poweroff >> /userdata/syslog/poweroff.log 后 poweroff（L159-164）。
- 否则进入守护 while 每 60s 重查，条件满足后写 reset input-event-daemon idle time，kill -SIGUSR1 给 input-event-daemon 并 exit（L167-183）。这就是 OTA 期间不关机、但重置 idle 的实现。

### 7.2 safe_powerdown（/bin/safe_powerdown，45 行）

    killall -9 guardian_run
    fuser -m /userdata/ ... (杀占用 userdata 的进程)
    sync
    if ac/online==1 或 usb/online==1 -> reboot charge
    else -> poweroff

用于 RTC 到期自动关机（system_sleep_wakeup L605 /usr/bin/safepowerdown 0）与其它紧急场景。

### 7.3 system_sleep_wakeup（/bin/system_sleep_wakeup，811 行）

- 入口检查：OTA、/tmp/mp3playing、/tmp/miniapp_downloading、/tmp/in_call、USB 充电（battery/status=Charging|Full）。
- dev_suspend（L718-767）：hal-screen off（L721），按板型关 wifi/bt（Y02-1 -> bes_dev_suspend_on_cv1826：hal-bt close bt、bt_init.sh stop、echo "ifname:none cmd:BT_OFF" > /dev/bes2600、hal-wifi close、ifconfig wlan0 down、echo WIFI_OFF > /dev/bes2600）。
- system_sleep（L201-...）：echo "suspend_mem" > /tmp/system_status；echo 0 > wakealarm；Y02-1 分支重试 5 次 echo +10800 > /sys/class/rtc/rtc0/wakealarm 并写 /userdata/syslog/rtc_msg_before_sleep.log；echo mem > /sys/power/state。
- 唤醒后：USB -> hal-screen keep + exit；RTC -> safepowerdown 0；其它 -> 递归 system_sleep（suspend interrupt）。

### 7.4 system_post_wakeup（/bin/system_post_wakeup，528 行）

- 幂等：/tmp/sys_post_wakeup 已是 1 则直接 exit（L299-309）。
- Y02-1 分支：wait_for_sleep_flag=0 时 killall -9 system_sleep_wakeup + bes_wifi_bt_resume_on_rk3562_fast（echo WIFI_ON/BT_ON > /dev/bes2600、hal-wifi open、wpa_cli enable_network all、bt_init.sh start、hal-bt open bt）；清 flag。
- 由 input-event-daemon [Idle] reset 与其它进程调用。

---

## 8. 开发者指南：如何订阅这些事件（做灵动岛）

### 8.1 ubus 事件对象（【实测】ubus list -v，共 4 个，均只有 get 方法）

    'uevent.digital_audio_device.status' @58aa15f7
    'uevent.input_subsystem.status'      @2963f2a3
    'uevent.mtp.status'                  @33c66851
    'uevent.power_supply.status'         @9d9f0047

| 事件 | 发布进程 | 内容 | 证据 |
|---|---|---|---|
| uevent.input_subsystem.status | /usr/bin/input_subsytem_monitor | 输入子系统：数字/蓝牙/模拟耳机 Connected/Disconnected、ADC 按键 Press/Release（含 key_code 字段），另发扁平事件 input_subsystem.<dev_type>.<status> | 反编译 input_subsytem_monitor.c L1015/L1063/L1147/L1201/L1293/L1739/L1488 |
| uevent.power_supply.status | /usr/bin/ueventmon | 电源：AC/USB 插拔、电池容量/充电状态 | ueventmon.c FUN_001038dc L2199 uevent.%s.%s |
| uevent.mtp.status | /usr/bin/ueventmon | MTP/USB 模式切换 | 同上 |
| uevent.digital_audio_device.status | /usr/bin/ueventmon | 数字耳机（Type-C/USB audio）插拔，udev 路径来自 /usr/configs/uevent_config.json | ueventmon.c L1154 读配置 |

ueventmon 的通用广播实现（反编译 L2180-2201）：

    asprintf(&topic, "uevent.%s.%s", notice->type, notice->name);
    ubus_send_event(ctx, topic, notice->json);

input_subsytem_monitor 的命名两层（反编译 L1488/L1739）：

    ubus_send_event(ctx, "uevent.input_subsystem.status", blob);
    asprintf(&t, "input_subsystem.%s.%s", dev_type, status);

#### 8.1.1 各事件 payload 字段（反编译+二进制证据）

| 事件 | payload 字段 | 来源/说明 |
|---|---|---|
| uevent.power_supply.status | {"status":<string>, "capacity":<u32>, "temperature":<u32>} | ueventmon.c L1755-1775；status 来自 /sys/class/power_supply/battery/status，capacity 来自 .../capacity，temperature 来自 .../temp、current_now（strings 0x3bad/0x3e39/0x3e64/0x40de） |
| uevent.input_subsystem.status | {"status":<Press/Release/Connected/Disconnected>, "event_id":<1 字节>} | ueventmon.c FUN_00101fd4 L1012-1016；另发扁平事件 input_subsystem.<dev_type>.<status> |
| uevent.digital_audio_device.status | {"status":<Connected/Disconnected>, "card_id":<1 字节>} | ueventmon.c FUN_00102128 L1070-1075，调用点 L1796/L1802/L1809 |
| uevent.mtp.status | {"status":<string>} | ueventmon.c FUN_0010208c + FUN_00103a74；二进制 0x3bf3 处的 type 串就是 "mtp"（_re/tools/findbytes.py 实测：b'vent_id\x00mtp\x00digital_audio_device'） |

读当前值：ubus call <对象> get（4 个对象都只注册了 get 方法，【实测】ubus list -v 显示 "get":{}）。

注：上表字段来自对 ueventmon 二进制的反编译，尚未抓到真机事件触发瞬间的 ubus payload（设备曾被其它代理短暂占用，lead 稍后统一抓取）；字段名/类型按 blobmsg 构造代码确定，实际 JSON 还多包一层 ubus 事件 envelope。

#### 8.1.2 X7 Pro（RK3562_Y02-1_V0）的事件源配置

/usr/configs/uevent_config.json L110-113：

    "RK3562_Y02-1_V0": {
        "digital_headset_udev_path":"/usb1/1-1/1-1:1.0/sound/card2",
        "bluetooth_headset_udev_path":"/devices/platform/ff670000.serial/tty/ttyS1/hci0/hci0"
    }

/usr/configs/input_subsytem_monitor_config.json L143-147：

    "RK3562_Y02-1_V0": {
        "analog_type_c_headset_event_node":"/dev/input/by-path/Typec_Headphone",
        "adc_key_polling_interval":"",
        "adc_key_sysfs_poll_path":""
    }

⇒ 本机数字耳机事件来自 USB sound card2（uevent 监听），3.5mm/Type-C 模拟耳机来自 event9(Typec_Headphone, SW_HEADPHONE_INSERT)，ADC 按键通道未启用。

### 8.2 内部 HAL 事件（ubus 列表看不到）

- yd_screen_mgr.screen.status：libydhal_devices.so 在每次屏幕状态变化后发送（ydubus 事件 id 0x78，JSON {"screen_state":0|1|3}）。订阅方式与 sysconfig-manager 相同：ydubus_center_init(...) + 回调里 strncmp topic（sysconfig-manager.c L1691-1750 是现成范例）。【反编译】
- 其它 HAL 事件名可见于 libydhal_devices.so strings（如 yd_dal_common.soundplayer.status、yd_gsensor_mgr.gsensor_device.status、yd_lps_mgr.*、yd_bt_mgr.*、yd_net_mgr.*、yd_ota_mgr.*）。【strings 证据】

### 8.3 miniapp（JS）侧可用的 jsapi

libjsapi_export_core.so（/etc/miniapp/jsapis/，唯一文件）中的模块：

| 模块 | 关键 API | 用途 |
|---|---|---|
| buttonEvent | onPowerButtonPress / onPowerButtonRelese / onPowerButtonLongPress / onPowerButtonClick；onHomeButtonPress / Relese / LongPress / Click；bottomSwipeBackEvent；getHallDownState；isHeadButtonPressed；setButtonEventReady | 按键事件 |
| brightness | getScreenState；keepScreenOn；startAlwaysScreenOn / stopAlwaysScreenOn；startPermanentScreenOn / stopPermanentScreenOn；onScreenStatusChanged(bool)；onScreenStateChanged(int)；getCloseScreenTime/setCloseScreenTime | 屏幕状态 |
| systemInfo | freezeScreen / rotateScreen / getScreenFliped | 冻结/旋转 |
| headSetInfo | 耳机插入状态 | 耳机 |
| gsensor | 传感器 | 姿态 |

桌面 JS 用法示例（可直接抄）：
- import brightness from 'brightness'（indexPage-16ee52d0.js L4）
- const be = getButtonEventModule(); be.homeButtonClick.on(fn)（indexPage-b6434364.js L6443/L7140）
- brightnessManager.getBrightnessManager().getScreenState()（vScreenIndex-5a6bb3cc.js L12310）

### 8.4 /tmp 文件（最省事、但轮询）

| 文件 | 内容 | 变化 |
|---|---|---|
| /tmp/.screen_state | screen_on=0/1 | 每次屏幕 on/off/down/reset/switch/keep |
| /tmp/system_status | 0 / suspend_mem | 休眠前 |
| /tmp/headSetStatus | 如 0@@ | 耳机插拔（HAL 写） |
| /tmp/wait_for_sleep_flag、/tmp/sys_post_wakeup | 0/1 | 休眠/唤醒收尾 |
| /tmp/mp3playing、/tmp/in_call、/tmp/miniapp_downloading | 存在性 | 阻止休眠/关机 |

对灵动岛，推荐组合：ubus 事件（主）+ /tmp 轮询（兜底）+ jsapi（在 miniapp 内）。

### 8.5 只读调试命令（可复制）

    .\adb.exe shell "ubus list -v"
    .\adb.exe shell "ubus call uevent.power_supply.status get"
    .\adb.exe shell "eventer"                     # 订阅 uevent.* 打印 object_name/msg
    .\adb.exe shell "cat /tmp/.screen_state; cat /tmp/system_status"
    .\adb.exe shell "cat /sys/class/backlight/backlight/brightness /sys/class/backlight/backlight/max_brightness"
    .\adb.exe shell "cat -n /userdata/cfg/input-event-daemon.conf"
    .\adb.exe shell "cat -n /userdata/cfg/sys_config.conf"
    .\adb.exe shell "ls -l /proc/$(pidof input-event-daemon)/fd"
    .\adb.exe shell "dmesg | grep -E 'pwrkey|dsi|wakeup'"

---

## 9. 待确认清单（交给真机/后续实验）

1. 780s 进入 mem 休眠后按电源键的完整日志（rk805 IRQ → miniapp → 谁调 hal-screen on）。目前已知：[Idle] reset 会在事件后执行 hal-screen reset; system_post_wakeup，且电源短按由 miniapp native 处理；休眠唤醒路径待真机抓 dmesg+current.log 对齐。【推断】
2. miniapp_cli injectKey 的 keyCode 枚举（libfalcon JKKeyCode）与实测效果（Home/Power 各对应几）。实现为 POST /injectKey {"keycode":N}，但 N 的映射表未定位。【推断】
3. hal-screen keep 的 keep 30s 实现：反编译只看到 fake key 注入（yd_hal_fake_keys_event(0xF9)），30s 计时可能在 libydhal_devices 内部或 miniapp 的 startAlwaysScreenOn。【推断】
4. 长按电源键关机链路已定位到 JSGlobalProxy::powerOff → YSystemInfoModule::powerOff（6.4）；最后一跳 HAL 是执行 /bin/system_power_off 还是直接 poweroff 待核。前半段已解决。【部分实测】
5. /tmp/.weston_drm.conf 在本机（无 weston）是否完全无用：screen_switch_drmmode 会写它，但 hal-screen/sysconfig-manager 路径都不写，也未发现读它的进程。【推断无用】
6. 已解决：input_subsytem_monitor 在本机不轮询 ADC 按键（8.1.2 配置为空串），hal_key_config 的 "adc-keys" 是占位值。【实测】
7. /bin/event 不指定设备时到底写哪个 event 节点（strings 有默认 "/dev/input/event3" 与扫描 /dev/input/event* 的逻辑）；注入未映射键后屏幕未亮，尚不能区分 input-event-daemon 是否重置了 idle 计时。【推断】

---

## 10. 附录：本次用到的反编译产物

| 文件 | 说明 |
|---|---|
| _re/ghidra_out/input-event-daemon.c | 守护进程完整反编译（148 函数） |
| _re/ghidra_out/hal-screen.c | hal-screen CLI 反编译 |
| _re/ghidra_out/hal-key.c | hal-key 自检工具反编译 |
| _re/ghidra_out/send_event.c | 注入工具反编译（按钮名/匹配逻辑） |
| _re/ghidra_out/miniapp_cli.c | 调试 CLI 反编译（injectKey/start） |
| _re/ghidra_out/sysconfig-manager.c | /tmp/.screen_state 写入者 + yd_screen_mgr 订阅者 |
| _re/ghidra_out/ueventmon.c | uevent.* 事件发布者 |
| _re/ghidra_out/input_subsytem_monitor.c | 输入子系统事件发布者 |
| _re/ghidra_out/libydhal_devices.c | 屏幕/按键 HAL（map2brightness、screen on/off） |
| _re/scripts_x7/_userdata_cfg_input-event-daemon.conf | 运行时配置（34 行） |
| _re/scripts_x7/_bin_system_sleep_wakeup/_bin_system_post_wakeup/_bin_system_power_off/_bin_safe_powerdown/_bin_screen_onoff/_bin_runGsorChger/_bin_len_onoff.sh | 电源脚本本地副本 |
| _re/applog/current.log | miniapp 运行日志（2097 行，含按键/屏幕事件） |
| _re/decomp/home/*.js | 桌面 app QuickJS 反编译 |
| _re/bin/event + _re/strings_x7/event.strings.txt | 工厂按键注入工具及其字符串 |
| _re/strings_x7/ueventmon_utf8.txt | ueventmon strings（UTF-8 转码后，含 mtp/event_id/card_id） |
| _re/strings_x7/libyddal_business_core.strings.txt | 按键翻译器/YButtonEventModule/YSystemInfoModule 符号 |
| _re/tools/findbytes.py | 二进制 pattern 偏移定位脚本（确认 ueventmon 的 mtp 类型串） |

---

## 附：关机/空闲/休眠的完整链路

本篇讲的是"按键 → 屏幕状态机"这一段。**空闲计时如何变成休眠或关机、以及如何在不碰电源键的前提下干预它**（`input-event-handle` 重写 `[Idle]`、`system_sleep_wakeup` 的五项忙判断、`system_power_off` 的软关机包装、Y02-1 没有 idle 关机项）见 **docs/12 §4**。
