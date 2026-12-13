# 08 · 工具链与工作流（从写代码到上机验证）

> 本文讲清楚三件事：**怎么编译 JS → 字节码**、**怎么打成 .amr**、**怎么装到 X7 Pro 上看效果 + 怎么回滚**。
> 所有命令都在真机跑通过。Python 用工作区自带的：`C:\Users\Administrator\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe`。

---

## 1. 目录结构

```
System/
├─ adb.exe                     工作区自带的 adb（优先用这个）
├─ sdk/
│  ├─ x7sdk/                   我们写的 Python SDK
│  │  ├─ config.py             adb 封装、路径常量
│  │  ├─ qjs.py                .js → .js.bin（调 qjsc）
│  │  ├─ amr.py                .amr 打包/解包/cert
│  │  ├─ deploy.py             安装、启动、截图、日志、唤醒屏幕
│  │  └─ cli.py                命令行入口（python -m x7sdk.cli ...）
│  ├─ tools/
│  │  ├─ qjsc.exe              我们编译出来的 QuickJS 2020-07-05 编译器（Windows）
│  │  ├─ qjs_dumper.py         Atom 表 dump
│  │  ├─ qjs_disasm.py         QuickJS 字节码反汇编
│  │  ├─ falcon_qjs_decompiler.py  字节码 → 可读 JS（不稳定，见 §5）
│  │  ├─ qjs_opcodes.py / qjs_atoms.py  反编译器的数据表（必需，同目录）
│  │  ├─ build_amr.py          参考实现（S7Pro 版）
│  │  └─ fb2png.py s7pro_touch.py ...  辅助脚本
│  ├─ templates/
│  │  ├─ hello/                最小可运行 app（计数器）
│  │  └─ island/               灵动岛浮层 demo（appid 8099000000000002）
│  └─ README.md
├─ docs/                       本套文档
└─ _out/                       构建产物与截图
```

---

## 2. 编译：.js → .js.bin

### 2.1 为什么需要专门的编译器

设备的 JS 引擎是 **QuickJS 2020-07-05**（manifest 里写死 `"quickjs": {"version":"20200705","bigNum":false}`），
页面模块由 `JS_ReadObject()` 直接反序列化字节码 —— **不是源码**。
所以 `.js` 必须预编译成 `.js.bin`（QuickJS bytecode），运行时不会帮你编译。

### 2.2 qjsc 是怎么来的

官方 QuickJS 源码（`https://bellard.org/quickjs/quickjs-2020-07-05.tar.xz`，750872 字节）用 zig 交叉编译：

```bat
:: _tools\build_qjsc.bat
zig cc -O1 -w -DCONFIG_VERSION=\"2020-07-05\" -o qjsc.exe ^
  quickjs.c libregexp.c libunicode.c cutils.c libbf.c qjsc.c -lm
```

- zig 用 pip 装：`pip install --target _tools\pyzig ziglang`（0.17.1），二进制在 `_tools\pyzig\ziglang\zig.exe`。
- 必须加 `-DCONFIG_VERSION`，否则 `quickjs.c:6141` 报 `expected ')'`。
- **不要加 `CONFIG_BIGNUM`**：设备引擎不带 bignum，加了会产出不兼容的字节码。
- `-M module[,cname]` 只影响"生成 C 代码"时注册外部模块，**不影响字节码内容**，可以不写。

### 2.3 SDK 里的封装

```python
from x7sdk import qjs
qjs.compile_js("templates/hello/index.js", "templates/hello/index.js.bin", module=True)
```

内部执行 `qjsc -c -m -o tmp.c index.js`，再用正则从生成的 C 文件里取出字节数组写到 `.js.bin`，
并校验首字节是 `0x01`（字节码版本号）。

> 字节码头格式（官方 `quickjs.c:34113-34119`）：
> `01`（BC_VERSION）+ leb128(atom 数) + 每个 atom 的 leb128((len<<1)|isWide) + 字节码。
> 用十六进制看 `01 41 10 "index.js"` 就是：version=1, atoms=65, 第一个 atom 长 8 "index.js"。

### 2.4 ESM 还是 CJS

必须是 **ESM**（`import`/`export`），因为框架用 `import('./'+name+'.js')` + `__loadModuleDefault` 装载页面。
`qjsc` 要加 `-m`（module 模式）。

---

## 3. 打包：.amr

### 3.1 结构

`.amr` 就是普通 zip：

```
manifest.json          根目录必须有
app.js.bin             入口（App 类）
index.js.bin           页面（Page 类）
app_icon.png           图标（128x128 即可）
libs/arm64-y02_1/*.so  可选，原生库（X7 Pro 的 platform = y02_1）
pages/...              可选，多页面
services/...           可选，服务
```

### 3.2 打包命令

```powershell
cd sdk
python -m x7sdk.cli build templates\hello -o ..\_out\hello.amr
# 输出：compiled 2 js -> js.bin / packed: ...\hello.amr 5601 bytes
```

`build` 做三件事：
1. 递归找所有 `.js`（跳过 `node_modules/.git/dist`），逐个编译成同名 `.js.bin`；
2. 扫目录生成 `manifest.cert`（每个文件的 md5 + size）；
3. zip 打包，**有 `.js.bin` 时排除同名 `.js`**（包里不放源码）。

> 实测：**空 cert 也能装能跑**（`"cert": {}`）。PMS 对第三方包不强制校验签名。
> 但系统预置包（`/oem/secondary/etc/miniapp/resources/presetpkgs/`）里有完整 cert 表，改这些包时要一并更新。

### 3.3 manifest.json 最小字段

```json
{
  "appName": "X7 Hello",
  "version": "1.0.0",
  "appid": "8099000000000001",
  "icon": "app_icon.png",
  "quickjs": { "version": "20200705", "bigNum": false },
  "meta": { "otaVersion": "4.34.0" },
  "props": { "supportUnInstall": true, "addDesktop": { "y02_1_platform": false } },
  "cert": {}
}
```

- `appid`：16 位数字字符串，自己造一个不与系统冲突的段（我们用 `8099...`）。
- `addDesktop.<platform>_platform`：为 `true` 才会出现在桌面图标列表（桌面 app 会读）。
  X7 Pro 的 platform 名是 `y02_1`，**但实测把 `y02_1_platform` 设为 false 时图标仍出现在桌面"应用商店/x7probe/设置/相册"那一屏**——
  说明桌面还有别的展示规则（见 docs/03）。要稳妥就设 `true`。
- `meta.otaVersion` 建议与系统一致（4.34.0），避免被 OTA 清理逻辑误判。

---

## 4. 部署与观察

```powershell
cd sdk
python -m x7sdk.cli install ..\_out\hello.amr --start   # 装 + 启动
python -m x7sdk.cli shot ..\_out\s.png                 # 截图（自动点亮屏幕）
python -m x7sdk.cli log -n 20                           # 日志尾部
python -m x7sdk.cli log -g "Lifecycle|ERROR" -n 20      # 过滤
python -m x7sdk.cli screen state                        # 屏幕状态
python -m x7sdk.cli uninstall 8099000000000001
```

### 4.1 安装落点

```
/userdisk/secondary/miniapp/data/mini_app/pkg/<appid>/a/   ← 首次安装
/userdisk/secondary/miniapp/data/mini_app/pkg/<appid>/b/   ← 重装/系统预置
```

**A/B 双槽**：装新版本进另一个槽。重装同一 app 时若不删旧目录，
包里已删除的文件仍会残留在旧槽（`miniapp_cli` 只覆盖不清理）→ 调试期建议先 `uninstall` 或直接 `rm -rf` 该 appid 目录。

### 4.2 调试通道（miniapp_cli）

`miniapp_cli` 通过 `/run/miniapp-dbg.socket` 和主进程通信。常用子命令：

| 命令 | 用途 |
|---|---|
| `miniapp_cli memoryApp` | **最有用的调试命令**：打印所有 app 的组件树 + 每个节点的 size(style)/size(data) |
| `miniapp_cli start <appid> <page>` | 启动（page 不带 `--`！帮助里的 `--{page}` 只是占位符） |
| `miniapp_cli install <amr>` / `uninstall <appid>` | 装/卸 |
| `miniapp_cli capture <png>` / `captureFB <png>` | 截屏 |
| `miniapp_cli memoryUsage` / `memoryUsageGC` / `dumpMemory` | 内存 |
| `miniapp_cli injectKey <code>` | 注入按键 |
| `miniapp_cli setRenderConfig <k> <v>` | 改渲染配置 |

⚠️ **假成功陷阱**：socket 挂了的时候，所有子命令都打印 `Error connect` + `xxx failed.`，
但 **exit code 仍然是 0**。所以脚本必须检查输出文本，不能只看退出码（`deploy.ensure_cli()` 已处理）。

修复办法：`kill -9 $(pidof miniapp)`，guardian 会自动拉起，**等 ~20s** socket 重建后恢复。
注意别连杀（>5 次触发 reboot 保护），两次之间 >15s。

---

## 5. 反编译（读别人/系统的 app）

```powershell
# 1) 看 atom（字符串表 + 导入导出）
python sdk\tools\qjs_dumper.py _re\pkg\home\a\index.js.bin

# 2) 反汇编（最可靠，逐条 opcode）
python sdk\tools\qjs_disasm.py _re\pkg\home\a\index.js.bin > out.txt

# 3) 反编译成可读 JS（要 qjs_opcodes.py 同目录）
python sdk\tools\falcon_qjs_decompiler.py _re\pkg\home\a -o _re\decomp\home
```

**能力边界（实测）**：
- `falcon_qjs_decompiler.py` 对简单模块效果好（能还原 `import`、`$falcon.Page`、`setRootComponent`）；
- 对三元/短路表达式、`async`、`try/catch` 的还原**不可靠**（会出现 `arg_0`、`undefined`、丢函数体）；
- 对 `jsfm-nvue.js.bin`（框架核心 60KB）几乎失效，读它要直接看反汇编。

**判断依据**：反编译产物只用于"读懂结构"，任何要写进代码的语义都要用 `qjs_disasm.py` 复核。

---

## 6. 截图

```powershell
python -m x7sdk.cli shot ..\_out\s.png
```

内部：`hal-screen on` → `hal-screen set 80` → `hal-screen keep` → `miniapp_cli capture /tmp/x7cap.png` → `adb pull`。

⚠️ 坑：
- 屏幕熄灭时 `capture` 会**失败但留下上一张图**，`pull` 会静默给你一张过期截图 → 一定先点亮。
- **kmsgrab 可用**（2026-11-30 复测）：`ffmpeg -hide_banner -loglevel error -f kmsgrab -i /dev/dri/card0 -vf hwdownload,format=bgra -vframes 1 -y /tmp/ks.png`，产物 280×936 BGRA，`rotate(270, expand=True)` 得正向 936×280。早期 `capture.bat` 报 `[kmsgrab] No usable planes found` 是因为多加了 `transpose=1`，**不是 kmsgrab 不可用**。
- `miniapp_cli capture` 抓的是**应用自己的缓冲**（不含合成/系统浮层），排查「整体发暗/偏色」这类合成问题必须用 kmsgrab。详见 docs/12 §5.2。
- 截图是 936×280 BGRA → PNG，与 SDK 坐标系一致。

---

## 7. 回滚与备份

**铁律：动任何设备文件之前先 `cp`。**

```powershell
# 备份单个文件
adb shell "mkdir -p /userdata/backup_x7/20261127 && cp -a /etc/input-event-daemon.conf /userdata/backup_x7/20261127/"
# 备份整个 app 目录
adb pull /userdisk/secondary/miniapp/data/mini_app/pkg/8080222437664451 _backup/pkg_8080222437664451
# 回滚
adb push _backup/xxx /path/
```

| 改动类型 | 回滚方式 |
|---|---|
| 安装的第三方 app | `miniapp_cli uninstall <appid>` |
| 修改 `/etc/input-event-daemon.conf` | 从 `/userdata/backup_x7/` `cp` 回来，然后 `kill -USR1 $(pidof input-event-daemon)` 重载 |
| bind mount 覆盖资源（开机动画/logo） | `umount /etc/miniapp/resources/boot_animation`（或重启，mount 不持久） |
| 改了系统 app（桌面）包 | 从 `_backup` push 回 `/userdisk/secondary/miniapp/data/mini_app/pkg/<appid>/`，重启 `S50launcher` |
| 把设备搞到黑屏但 adb 还在 | `adb shell` 仍可用 → 恢复文件 → `/etc/init.d/S50launcher restart` |
| adb 也没了 | 只能靠 `S99_run_test_scripts` 的 U 盘脚本兜底（见 S7Pro 的 skip_re 方案），**不要轻易试** |

---

## 8. 一天的工作流（推荐）

```
1. 编辑 sdk/templates/<你的app>/{app.js,index.js,manifest.json}
2. python -m x7sdk.cli build templates/<app> -o ..\_out\<app>.amr
3. python -m x7sdk.cli install ..\_out\<app>.amr --start
4. python -m x7sdk.cli shot ..\_out\<app>.png     ← 看图判断渲染对不对
5. 不对 → python -m x7sdk.cli log -n 30（看 Lifecycle / ERROR）
        → adb shell miniapp_cli memoryApp（看组件树 size(style) 是否为 0）
6. 回到 1
```

全程不需要重启设备，单次循环约 10 秒。
