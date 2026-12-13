# device-reference · 从本机采集的原始参考文件

> 全部为**只读副本**，用于对照分析。不要直接写回设备——改系统文件请走 `mount --bind` 方案（见 docs/06、docs/02）。

## init.d/ —— 设备 `/etc/init.d/` 全量（26 个文件）

Buildroot 风格启动脚本。X7 Pro 上真正相关的几条：

| 脚本 | 作用 |
|---|---|
| `rcS` | 启动入口，按序执行 S01…S99 |
| `S50launcher` | `guardian_run_service()` 依次拉起 uevent 监控、input 监控、BlueZ/BlueALSA/BtMgr/OtaMgr，最后 `en_swap.sh`；`stop()` 会成批 kill 这些服务 |
| `S22-app-launcher` | `freq_adj high` + `guardian_run runSoundRecord start` |
| `S01systeminit` | 系统初始化（21 KB，分区/权限/节点） |
| `S21mountall.sh` | 挂载：根 erofs 只读，`/dev/mmcblk0p11→/etc/asound.conf`、`p12→/usr/bin/bluealsa 与 /etc/input-event-daemon.conf`、`p13→/etc/hosts`（单文件挂载的"配置分区"手法） |
| `S99input-event-daemon` | 拉起按键/触摸守护进程 |
| `S99_run_test_scripts` | 测试脚本后门（S7Pro 的解锁手法就挂在这，X7 上未启用） |
| `S01DisableDebugUart` | 调试串口处理（对应 devmem 关串口那条危险操作） |

## runDictPen / runCapFrame

`/usr/bin/runDictPen` 是主 UI 的启动脚本（被 guardian_run 守护）：设 `APP_PATH=/oem/YoudaoDictPen/output`、拼 `LD_LIBRARY_PATH`（含 `/etc/miniapp/jsapis`、`/etc/miniapp/messageknife`）、调 `switchPartition`、最后 `/usr/bin/miniapp` 输出到 `/userdata/applog/DictPen_<时间>.log`。

**重要**：其 54-80 行有崩溃计数——`/tmp/app_crash_time`、`/tmp/app_crash_count`，两次退出间隔 <15s 则计数 +1，当 `count > 5` 且 SLOT≠_r 时执行 `update_engine --misc=clear; reboot`。所以不要连续 kill miniapp。

## configs/

| 文件 | 来源 | 要点 |
|---|---|---|
| `cfg.json` | `/etc/miniapp/resources/cfg.json` | `screen{width:936,height:280,direction:270,tp_direction:270,dbuffer:true}`、`device{fb:"/dev/fb0",tp:"/dev/input/by-path/sitronix_ts_spi"}`、`filemanager/imageloader` 缓存大小。注意它写 fb=/dev/fb0，但 X7 实际无此节点（走 DRM）。 |
| `input-event-daemon.conf` | `/userdata/cfg/input-event-daemon.conf` | 34 行。`[Keys]` 里 POWER 三行全被注释 → daemon 不处理电源键；`[Idle]` 150s down / 180s off / 780s sleep；`[Extend]` gsensor、`[InputSh]` lcdesd。逐行解释见 docs/05。 |
| `local_packages.json` | `/etc/miniapp/resources/` | 预置 app 清单 v4.34.0：桌面包 8080222437664451（Category HOME，82 MB）+ 查词翻译 8080252464522508。 |
| `local_packages_thirdparty.json` | 同上 | 8 个系统包（桌面/设置/下拉面板/播放器×2/查词/输入法/录音服务），全部 SystemApp。 |
| `packages.json` | `/userdata/miniapp/data/mini_app/pkg/packages.json` | 已安装包全量元数据（55 KB）。安装/卸载的唯一真相源。 |

## bytecode/ —— 官方 demo 包与反汇编

`8001670668055425`（录音服务）是官方预置包里唯一带 `.so` 的**最小 demo**，是理解 app 契约的最佳样本（app.js.bin 仅 1445 B）。

| 文件 | 说明 |
|---|---|
| `demo_record.amr` | 原始包（128089 B）：app.js.bin / index.js.bin / page.js.bin / services/record-service.js.bin / libs/arm64-y02_1/*.so / manifest.json |
| `manifest.json` | 该包 manifest，可见 `addDesktop` 的 11 个平台键（注意**没有** y02_1）与 `libs/arm64-<platform>/` 目录约定 |
| `app.js.bin` / `index.js.bin` | 设备原样字节码，可直接用 SDK 的 disasm/decompile 复跑 |
| `demo_app.disasm.txt` | app.js.bin 全量反汇编（21 KB）：`useDefaultBasePageClass`、`__AppClazz`、`__loadModuleDefault` 的实现 |
| `demo_index.disasm.txt` | index.js.bin 全量反汇编（24 KB）：**`onLoad` 里 `get_super→'onLoad'→call_method` 之后紧跟 `setRootComponent`** —— 页面契约的字节码级证据 |

复跑：

```powershell
cd sdk
python -m x7sdk.cli disasm ..\device-reference\bytecode\index.js.bin
python -m x7sdk.cli decompile ..\device-reference\bytecode -o ..\_out\demo_js
```
