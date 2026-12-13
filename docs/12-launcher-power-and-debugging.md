# 12 · 桌面接管（HOME）、电源/关机链路与调试抓屏

> 本篇是 2026-11-30 的补充：来自一个真实第三方应用的完整开发周期（壁纸锁屏 / 密码锁 / 开机自启 / 防越狱），
> 所有结论都在真机（X7 Pro，serial `MFB1400010602289`，固件 otaVersion 4.34.0）上反复验证过。
> 它修正了 03/07/08 里的三处旧结论，并补上"如何让自己的 app 变成系统桌面""固件什么时候关机/休眠""怎么真正抓到屏幕"。

---

## 0. TL;DR

1. **系统桌面不是特殊二进制，就是 `packages.json` 里 `category == "HOME"` 的那个 app**。改这一个字段就能换桌面；改动跨重启存活，但**升级/重装你自己的包会把 category 重置**。
2. HOME 应用缺失或加载失败时，引擎**只显示黑屏，不会进入恢复模式**（实测）。真正让设备"变砖"的是 `runDictPen` 的崩溃计数，不是 HOME。
3. `kill -9 $(pidof miniapp)` 在 15s 内出现 **6 次**就会 `update_engine --misc=clear; reboot` → 厂商恢复页。任何"应用内自杀重启"的设计都必须避免。
4. 开机第一屏（有道 logo）在 **uptime 1.75s** 画完；HOME 应用在 **4.13s** 被 `launchHomeApp()` 拉起；唯一可用的第三方钩子 `S99_run_test_scripts` 约 **5.7s** 才执行。
5. 空闲/关机链路里，Y02-1 **没有** idle 关机项：660s 是 `system_sleep_wakeup`（挂起），不是关机。`idle_poweroff_time` 只有 Y07/RV1126_Y20 分支会读。
6. `/usr/bin/system_power_off` 与 `/usr/bin/system_sleep_wakeup` 都是 **sh 脚本**，都把 `/tmp/mp3playing` 当"正在忙"标志 → 可以用 `mount --bind` 包一层拦掉脚本级关机。
7. 抓屏正确姿势是 `ffmpeg -f kmsgrab ... -vf hwdownload,format=bgra`（**本机可用**，08 里"不可用"的旧结论已被推翻）；`miniapp_cli capture` 抓的是应用自己的缓冲，**不含合成**，排查"整体变暗/滤镜"一类问题时一定会误判。
8. 我们自己 app 的 `console.error` 会被转发进 `/userdata/applog/DictPen_*.log`（带完整栈），`console.log` **不会**。

---

## 1. 已安装数据库：`packages.json`

### 1.1 唯一真源

| 项 | 值 |
|---|---|
| 路径 | `/userdata/miniapp/data/mini_app/pkg/packages.json` |
| 大小 | 约 56~61 KB（引擎每次启动会**重写成紧凑 JSON**，字段顺序固定） |
| 备份 | 同目录 `packages.json.pstore-bak`（引擎自己维护，**不要依赖它精确回滚**） |
| 权限 | root 可读写（`/userdata` 是 ext4 rw） |

文件顶层是 `{"packages":[...]}`（`device-reference/configs/packages.json` 副本可对照）。条目字段顺序固定为：

```json
{"appid":"8080222437664451","b":false,"category":"HOME","flag":3,
 "icon":"app_icon.png","installPath":"/userdata/miniapp/data/mini_app/pkg/8080222437664451/a/",
 "name":"词典笔桌面","packageDir":"8080222437664451",
 "props":{...},"version":"2.34.0"}
```

- `b`:false = 当前生效槽是 `a/`；true = `b/`（A/B 双槽，见 docs/02 §5）。
- `category`:分类字符串。普通三方 app 是 `""`；系统预置有 `HOME` / `SETTING` / `TOP_PANEL` / `SCANTRANS` 等 39 种。
- `flag`:系统位。厂商桌面 `3`，普通 app `16384`（0x4000）。`flag & 系统位` 时 `uninstall` 会被拒。
- `installPath`:活动槽目录。**两种前缀都见过**：`/userdata/miniapp/data/mini_app/pkg/<appid>/<a|b>/` 与 `/userdisk/secondary/miniapp/data/mini_app/pkg/<appid>/<a|b>/` —— 这是两个**不同**的目录（不是软链），说明 PMS 存在多根/迁移行为。做备份、删除、统计时一律以 JSON 里的实际路径为准，不要凭前缀猜。

### 1.2 引擎对这些字段的处理【实测】

| 行为 | 观察 |
|---|---|
| 引擎启动时重写整个文件 | 60,978 B → 56,912 B（去空格紧凑化），条目内容不变 |
| 保留外部改的 `category` | 改完后重启引擎，改动仍在（这是"桌面接管能跨重启"的根据） |
| **升级/重装 app 会重置 category** | 用 `miniapp_cli install` 覆盖安装后，自己那条回到 `""`、`flag=16384` |
| 删除条目 = 卸载 | `miniapp_cli uninstall` 会删目录 + 删条目；手删条目不会删目录（残留） |

---

## 2. 把自己的 app 变成系统桌面（HOME 接管）

### 2.1 原理

```
miniapp 启动
  └─ falcon::PrimaryStartup::launchHomeApp()     ← dmesg: [test_start_up_time] startup==home==start (4.13s)
       └─ 查 packages.json 里 category == "HOME" 的 appid
            └─ FalconStack::startApp(homeAppid, "index")
```

引擎不认"桌面二进制"，只认分类。桌面 app 自己也是普通 miniapp（`8080222437664451`，82 MB，category=HOME、flag=3）。

### 2.2 操作（幂等脚本，改前必须备份）

```sh
DB=/userdata/miniapp/data/mini_app/pkg/packages.json
cp $DB $DB.hbak.$(date +%s)          # 一次性手工备份
# 用 python 改 JSON 更安全（保持其它条目不变）
python - <<'PY'
import json
p='/userdata/miniapp/data/mini_app/pkg/packages.json'
d=json.load(open(p))
for e in d:
    if e['appid']=='8006668956771111': e['category']='HOME'
    elif e['appid']=='8080222437664451': e['category']='X7VENDOR'
json.dump(d,open(p,'w'),ensure_ascii=False,separators=(',',':'))
PY
```

> 设备上没有 python。实际做法是 `adb pull` → 本机改 → `adb push`（工程里是把这段逻辑写成一条 `cat > $DB.tmp << "EOF" ... mv` 的 shell）。

### 2.3 效果【实测】

- 开机 4.1s 引擎直接拉起你的 app，**不需要** S99 钩子、不需要 root 之外的任何权限；
- Home 键（`falcon::launchHome(appid)`）落点变成你的 app → 这才是"拦 Home 键"的正确落点，原生层没有 `disableHome` 接口；
- 你的 app 在解锁/退出后只是 `paused`，不会 `destroyed`（引擎对 HOME 有特殊保护，见 docs/04 生命周期），所以再唤醒是**热恢复**，不冷启动。

### 2.4 安全边界（这里是踩过坑的地方）

| 情况 | 结果【实测】 |
|---|---|
| HOME appid 指向**未安装**的包 | 引擎照常启动，`memoryApp` 里出现空壳 `App(8006...)`，屏幕**纯黑**，adb 与引擎都活着，无恢复模式 |
| HOME app 的 JS 抛异常 / 不写心跳 | 同上：黑屏，不砖 |
| 15s 内 `kill -9 miniapp` ≥6 次 | `runDictPen` 崩溃计数 >5 → `update_engine --misc=clear; reboot` → **厂商"系统异常"恢复页** → 若每次开机都自杀，就变成启动循环 |
| 拔电 / 长按电源键 | 正常关机，与接管无关 |

结论：**砖的从来不是"改 category"，而是"应用内 kill miniapp"**。

### 2.5 抗砖设计（推荐照抄）

1. **从不自杀**：不写 `kill -9 $(pidof miniapp)`。改 `packages.json` 之后让用户手动重启一次，或等下次开机生效。
2. **页面心跳**：JS 每次 `onShow`/`mounted` 时 `date +%s > $DIR/ready`。
3. **shell 侧判定**：`boot()` 记 `boot_epoch`，启动后最多等 40s 检查 `ready > boot_epoch`；没等到说明"这个 HOME 渲染不出来"。
4. **自动交还厂商桌面**：连续 2 次失败就把 `packages.json` 里 `category` 翻转回去（`sed` 就地改，失败再退回 `.hbak` 快照），写 `$DIR/nohome`，然后 `miniapp_cli start 8080222437664451 index`。
5. **不要把接管做成"立即生效"**：装机后第一次开机在引擎启动窗口（4.0~4.5s）内改库风险最高；建议延后到本次开机稳定 45s 之后再写。

---

## 3. 启动时序与可用的注入点

### 3.1 dmesg 标记（`grep test_start_up_time`）

| 时间 | 标记 | 含义 |
|---|---|---|
| 1.748567 | `show logo start` | 第一屏（`youdao_startup_logo.bmp`）已经画到 DRM fb 上 |
| 2.305141 | `primaryStartup->initial` | FalconStack 初始化 |
| 2.319719 | `primaryStartup->startup` | 安装/校验预置 app |
| 2.322572 | `startup==preload==start` | 预置包加载开始 |
| 4.010108 | `startup==preload==finish` | 预置包加载结束 |
| 4.013112 | `startup==home==start` | **launchHomeApp() 开始** |
| 4.127301 | `startup==home==finish` | 桌面已启动 |
| 4.130741 | `bootComplete` | 引擎认为开机完成 |
| ~5.7 | （无标记） | `/etc/init.d/S99_run_test_scripts` 执行 `/userdisk/skip_re/skip_login.sh` |

推论：**任何"持久钩子"（S99）都晚于开机第一屏 4 秒**。想让第一屏就是自己的画面，只能离线改 erofs（docs/06 §7）。

### 3.2 可用的持久注入点（按可靠性排序）

| 位置 | 机制 | 备注 |
|---|---|---|
| `/userdisk/skip_re/skip_login.sh` | `S99_run_test_scripts` 直接执行它 | **出厂就存在**（解锁/adb 认证脚本），只能**追加**带标记的块，绝不能覆盖 |
| `packages.json` 的 `category` | 引擎启动时读 | 最早期（4.1s），不需要钩子；改错只黑屏不砖 |
| `/var/spool/cron/crontabs/root` | crond（S99crond） | 分钟级，可做看门狗；`/etc/crontab` 不存在 |
| `/etc/input-event-daemon.conf` | ❌ **无效** | S99input-event-daemon 每次开机从 `/etc/input-event-daemon_<model>.conf` 覆盖 `/data/cfg/` 那份再 bind，改它必丢 |

> `/data` 是 `/userdata` 的符号链接（`ls -ld /data` → `/data -> userdata`），所以 `/data/cfg/x` 与 `/userdata/cfg/x` 是同一个文件。

---

## 4. 空闲、休眠与关机链路

### 4.1 三层结构

```
sys_config.conf: bright_time (秒)
  └─ /usr/bin/input-event-handle init/set   （每次开机由 S99input-event-daemon 调用）
       └─ 重写 /data/cfg/input-event-daemon.conf 的 [Idle]
            down  = bright_time - 30
            off   = bright_time
            sleep = bright_time + 600
          kill -SIGUSR1 input-event-daemon      ← 官方"重载配置 + 重置 idle"通道
```

出厂 `bright_time=60` → `30s / 60s / 660s`；把 `bright_time` 调到 180 就是 docs/05 里记的 `150 / 180 / 780`。

### 4.2 `/usr/bin/system_sleep_wakeup`（sh 脚本，[Idle] sleep 触发）

先做 5 项检查，任一为真就**不睡**、并进入 60s 复查的守护循环：

| 检查 | 判据 |
|---|---|
| OTA | `/data/cfg/ota_shm_data` 第 9 字节 |
| 播放 | `/tmp/mp3playing` |
| 下载 | `/tmp/miniapp_downloading` |
| 通话 | `/tmp/in_call` |
| USB/充电 | `/sys/class/power_supply/{charger,battery}` 的 online |

Y02-1 分支：尝试 5 次 `echo +10800 > /sys/class/rtc/rtc0/wakealarm`（3 小时后 RTC 唤醒）→ `dev_suspend` → `system_sleep`。
**结论：插着 USB 时设备永远不会 suspend**（这就是"调试时它一直不睡"的原因，不是 bug）。

### 4.3 `/usr/bin/system_power_off`（sh 脚本）

同样的三项检查（OTA / mp3 / USB 充电）：

- 全空 → `echo `date`: Poweroff >> /userdata/syslog/poweroff.log; poweroff`；
- 有一项忙 → 每 60s 复查，清空后 `kill -SIGUSR1 <input-event-daemon>` 重置 idle 再退出（**延迟关机**的既有机制）。

⇒ `/tmp/mp3playing` 是固件公认的"正在忙"标志。第三方应用想阻止空闲关机，最轻的做法是在需要忙的时候 `touch /tmp/mp3playing`（并记住自己创建、退出时只删自己那份）。

### 4.4 固件到底会不会"空闲关机"？

【实测，X7 Pro / Y02-1】

- `/etc/input-event-daemon_Y02-1.conf` 的 `[Idle]` **只有三行**（down/off/sleep），没有 `system_power_off` 行；Hermes 机型的模板才有 `1800s = system_power_off;`。
- `/data/cfg/sys_config.conf` 里 `idle_poweroff_time=8` / `idle_poweroff_mode=0`，但 `system_sleep_wakeup` 只在 **Y07/RV1126_Y20** 分支读它们。
- 全盘只有 `/usr/bin/input-event-handle` 里出现 `system_power_off` 字符串（生成别的机型模板用），`miniapp`/`libfalcon.so`/`libydhal_devices.so` 里 0 命中。
- 设置 app 里的"定时开关机"后端 `alarm-service`(8001691980061853) 出厂未安装，触发不了。

但用户实测"放着约 4 小时会自动关机"，而上述脚本层找不到路径 ⇒ 该策略在**闭源二进制**里（或由 BSP 的 charger/PMIC 状态机控制）。可用的对抗手段（按侵入性递增）：

1. 每小时 `kill -USR1 $(pidof input-event-daemon)`（官方清 idle 通道）+ 亮屏 0.1s 再熄屏；
2. `mount --bind` 一个包装脚本覆盖 `/usr/bin/system_power_off`，把"关机"改成"软关机"（写标记 + 熄屏 + 挂起 1800s + `exit 0`），低电量（≤5%）放行真关机；
3. 离线改 erofs（不推荐，不可逆风险高）。

### 4.5 挂起（省电）而不是关机

```sh
echo +1800 > /sys/class/rtc/rtc0/wakealarm   # 30 分钟后 RTC 唤醒
sync
echo mem > /sys/power/state                  # /sys/power/state = "freeze mem"；mem_sleep = s2idle [deep]
```

- 挂起期间 adb 会断，属正常；唤醒后 watch 循环继续。
- 充电中不要挂起（`/sys/class/power_supply/battery/status` 为 `Charging`/`Full` 时跳过）。
- 挂起不会改变 `topAppId`，唤醒后前台还是原来的 app。

### 4.6 屏幕状态的两种读法

| 读法 | 命令 / 文件 | 成本 | 编码 |
|---|---|---|---|
| 快 | `/sys/class/backlight/backlight/brightness` | 纯 `read`，0.15s 轮询也不心疼 | 0 = 灭；>0 = 亮 |
| 权威 | `hal-screen state` | 每次起 3 个进程（timeout + hal-screen + grep） | `screen_state:0` = **亮**，`4` = **灭**（反直觉） |

两者可能短暂不一致（背光已写、状态机未更新），做边沿检测时建议：**启动时校准一次**，一致才用快路径，每 10 轮用慢路径复核；不一致自动退回慢路径。

---

## 5. 调试与抓屏（把"看不到"变成"看得到"）

### 5.1 `miniapp_cli` 的四个坑

| 坑 | 现象 | 应对 |
|---|---|---|
| **假成功** | `Error connect` / `start failed` 但 **exit 0**；连"包没安装"也返回 `{"ret": 0}` | 只认输出文本 + 用 `memoryApp` 复核 app 是否真在 |
| `start` 语法 | `start <appid> <page>`，page **不带** `--`（帮助里的 `--{page}` 是占位符） | 传 `--index` 会去找 `--index.js.bin` |
| socket 僵死 | `/run/miniapp-dbg.socket` 存在但 `ECONNREFUSED` | `kill -9 $(pidof miniapp)`（**单次**），等 ~20s 重建；两次之间 >15s |
| 命令会卡住 | `memoryApp` 卡在 socket read，永不返回 | 所有调用套 `timeout N`（设备有 `/bin/timeout`） |

### 5.2 抓屏：三种方式的区别

| 方式 | 抓到什么 | 命令 |
|---|---|---|
| `miniapp_cli capture <png>` | **应用自己的渲染缓冲**，不含合成/透明度/系统浮层 | 抓出来是 936×280，排查"为什么整体发暗"会误判 |
| `miniapp_cli captureFB <png>` | 本机返回 `{"ret":-1}` | 不可用 |
| `ffmpeg -f kmsgrab` | **真实扫描输出**（含合成） | 见下 |

```sh
# 正确写法：只 hwdownload,format=bgra，不要加 transpose
ffmpeg -hide_banner -loglevel error -f kmsgrab -i /dev/dri/card0 \
       -vf hwdownload,format=bgra -vframes 1 -y /tmp/ks.png
adb pull /tmp/ks.png
```

- 产物是 **280×936（竖）BGRA**；本机 `PIL` 里 `Image.open(p).convert('RGB').rotate(270, expand=True)` 得到正向 936×280。
- 早期 `capture.bat` 里加了 `transpose=1`，会报 `[kmsgrab] No usable planes found`，**那是滤镜链的错，不是 kmsgrab 不可用**（2026-11-30 复测：`RC=0`，461,855 B PNG）。
- 快速判读画面是"亮/暗/偏色"：对像素求均值，看 `B/R` 比值（正常 0.8 左右；整体发蓝时到 1.1~1.7）。

### 5.3 日志

| 通道 | 落点 |
|---|---|
| `console.error` | `/userdata/applog/DictPen_<date>_<time>.log`，格式 `(console().error.N)` + 完整栈（**三方 app 唯一可用的 JS 调试通道**） |
| `console.log` / `warn` | 只有系统 app（如桌面）会被转发，三方 app **不转发** |
| 内核 | `dmesg`（`test_start_up_time`、DSI、pwrkey IRQ） |
| 自有脚本 | 建议写到 `/userdisk/<你的目录>/boot.log`，每行带 `up=$(cut -d' ' -f1 /proc/uptime)` 便于对齐开机时刻 |

### 5.4 32 位机型的硬限制

`libjsapi_editor.so`（本项目用来执行 shell 的原生模块）是 **ELF AArch64**（`machine=183`），只在 X7 Pro 这类 64 位机型加载。
X5 等 ARM 32 位机型必须重新交叉编译成 `arm-none-linux-gnueabihf`，并放进 `libs/arm-<platform>/`（目录名规则见 docs/02 §5.2）。设备上没有 32 位兼容层。

---

## 6. 反例清单（这些做法我踩过，别再踩）

| 做法 | 后果 |
|---|---|
| 应用内 `kill -9` 自己求"重启生效" | 命中崩溃计数 → `update_engine --misc=clear` → 恢复页/启动循环 |
| 覆盖 `/userdisk/skip_re/skip_login.sh` | 破坏厂方 adb 认证与用户自定义注入（hosts/bluealsa），且不可逆（只能靠备份） |
| 改 `/etc/input-event-daemon.conf` 想持久改空闲时间 | 每次开机被 `input-event-handle init` 覆盖 |
| 用 `hal-key` 想禁用 Home 键 | `hal-key <0|1|2>` 只是**查询**按键状态，不是开关 |
| 用 `/bin/event 102 1` 验证 Home 链路 | 注入事件不经过引擎的 `YKeyEventTranslator`，日志里看不到 `onHomeButtonClick`；只能证明"写进了 evdev" |
| 相信 `miniapp_cli start` 的 `{"ret": 0}` | 包没装也返回 0 |
| 用 `capture` 判断"屏幕上到底显示什么" | 拿到的是应用自己的缓冲，会漏掉合成层/系统浮层 |

---

## 7. 一页命令速查

```sh
# 当前 HOME 是谁
grep -o '"appid":"[0-9]*","b":[a-z]*,"category":"HOME"' \
     /userdata/miniapp/data/mini_app/pkg/packages.json

# 备份/恢复已安装库
cp /userdata/miniapp/data/mini_app/pkg/packages.json{,.hbak.$(date +%s)}

# 引擎实际在跑哪些 app（顺序=创建顺序，不是 z 序）
/usr/bin/miniapp_cli memoryApp

# 屏幕状态（0=亮 4=灭）与背光
/usr/bin/hal-screen state
cat /sys/class/backlight/backlight/brightness

# 空闲/关机脚本
cat /usr/bin/system_sleep_wakeup
cat /usr/bin/system_power_off
cat /data/cfg/input-event-daemon.conf

# 关机日志
tail -20 /userdata/syslog/poweroff.log
tail -20 /userdata/syslog/sleep.log
```

---

## 8. 对 03 / 07 / 08 的更正

| 文档 | 旧结论 | 更正 |
|---|---|---|
| 03 §4.6 要点① | "category 不能是 HOME/TOP_PANEL/SETTING 等系统分类" | **错**。改 `packages.json` 的 `category` 即可让自己的 app 成为 HOME（§2），跨重启存活；改 `manifest` 不会影响它 |
| 07 §?（hal-screen） | 只记了 `state` 的输出格式 | 补：`screen_state:0`=亮、`4`=灭；背光节点 0..255；`hal-key` 是查询不是开关 |
| 08 §6 | "capture.bat 里的 `ffmpeg -f kmsgrab` 在本机不可用" | **错**。去掉 `transpose=1` 就可用（§5.2），这是唯一能抓到"真实扫描输出"的方式 |

*最后更新：2026-11-30。*
