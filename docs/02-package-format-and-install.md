# 02 · X7 Pro MiniApp 包格式、manifest 规范与安装/启动/卸载

> 设备：有道词典笔 X7 Pro（Rockchip RK3562 / aarch64 / Linux 5.10.160 / Buildroot / glibc 2.36 / 无 SELinux），
> 设备序列号 MFB1400010602289，adb shell 即 uid=0。
> 本文所有结论都尽量标注【实测】或【推断】；【实测】= 在真机上执行并记录输出，【推断】= 仅静态证据/文档推理，未经真机验证。
> 证据来源：设备路径（如 `/userdisk/...`）、本地副本（如 `_re/dis/verifyAmrContent.dis.txt`）、或可直接复制的命令。
>
> 相关文档：`docs/01-system-overview.md`（系统总览）、`docs/08-toolchain-and-workflow.md`（工具链/开发流）、
> `docs/09-island-and-floating-window.md`（漂浮窗）。本文写作过程中设备进入了"多代理共用、禁止变更设备状态"阶段，
> 部分破坏性实验（错误 cert、纯 .js 包安装）只有静态证据，已在对应小节明确标【推断】并给出可复现实验步骤。

---

## 0. 速查（TL;DR）

| 问题 | 结论 |
|---|---|
| `.amr` 是什么 | 一个**普通 ZIP 包**（deflate），根目录必须有 `manifest.json`，其余是 JS 字节码/图片/资源/可选 .so；无外层封装、无签名文件【实测】 |
| JS 用什么格式 | QuickJS 2020-07-05 字节码 `*.js.bin`（首字节 `0x01` = BC_VERSION）；入口文件名硬编码为 `app.js` → 包内 `app.js.bin`【实测+静态】 |
| 有没有签名 | 没有。只有 `manifest.json.cert` 的 {size, md5} 完整性表，**不是签名**，可被任意伪造；`cert` 为空表或缺失时 PMS 直接跳过校验【实测+静态】 |
| 安装命令 | `adb shell "miniapp_cli install /userdata/tmp_x7/xxx.amr"` → `{"appid":"<id>","ret":0}`【实测】 |
| 装到哪 | `/userdisk/secondary/miniapp/data/mini_app/pkg/<appid>/<a或b>/`，数据目录 `<appid>/data/`；已安装数据库是 `/userdata/miniapp/data/mini_app/pkg/packages.json`【实测】 |
| 启动命令 | `adb shell "miniapp_cli start <appid> <page>"` —— **page 千万不要带 `--`**！`--index` 会被拼成 `--index.js.bin` 而报错【实测】 |
| 卸载命令 | `adb shell "miniapp_cli uninstall <appid>"` → 删目录 + 从 packages.json 删除；系统 app 会被拒绝【实测+静态】 |
| 最小可行包 | 4 个文件：`manifest.json` + `app.js.bin` + `index.js.bin` + `app_icon.png`（cert 可为 `{}`） |
| 最大陷阱 | 调试 socket 挂掉时 `miniapp_cli` 所有命令**退出码仍为 0**，只打印 `Error connect`——脚本会误判成功 |

---

## 1. 分析环境与证据约定

### 1.1 设备侧环境

| 项 | 值 | 证据 |
|---|---|---|
| 型号/SoC | 有道词典笔 X7 Pro / Rockchip RK3562 | `WORKSPACE_NOTES.md` |
| 内核 | Linux 5.10.160 aarch64 | `adb shell "uname -a"` |
| 可写分区 | `/userdata` = `/dev/mmcblk0p12`（247M）；`/userdisk` = `/dev/mmcblk0p13`（51G） | `adb shell "df -h"`【实测】 |
| root | `adb shell` 直接是 uid=0 | 【实测】 |
| 主 UI 进程 | `/usr/bin/miniapp`（6032B 薄壳，DT_NEEDED `libfalcon.so`，唯一业务符号 `falcon_entry`） | `adb shell "ls -l /usr/bin/miniapp"`；`_re/bin/miniapp` |
| 框架库 | `/usr/lib/libfalcon.so`（10,752,208B，含 QuickJS + greenui/Skia + JSAms + PMS） | 本地副本 `_re/lib/libfalcon.so` |
| 桌面 app | 包 8080222437664451，Category=HOME，版本 2.34.0 / meta.otaVersion 4.34.0，82MB | `/etc/miniapp/resources/local_packages.json`；`_re/amr/8080222437664451.amr` |

### 1.2 本地工具链/副本（相对工作区根目录）

- `_re/amr/`：3 个系统包样本（home/settings/toppanel）+ 解包出的 manifest。
- `_re/amr/manifests/{home,settings,toppanel}.manifest.json`：三个样本的 manifest 副本。
- `_re/packages_dev_before.json` / `_re/packages_dev_after_install1.json`：安装测试前后的 packages.json 快照。
- `_re/dis/verifyAmrContent.dis.txt`、`executeInstallPackage.dis.txt`、`install_system_app.dis.txt`、`install_preset_apps.dis.txt`：关键函数反汇编（UTF-16LE 编码；aarch64，地址 = libfalcon.so 文件偏移 = 虚拟地址）。
- `_re/dis/bl_xrefs.txt`（198,456 行）、`_re/dis/plt_stubs.json`（7037 个 PLT stub 映射）：交叉引用与 PLT 符号表。
- `_re/strings/libfalcon_so.strings.txt`、`_re/strings/miniapp_cli.strings.txt`：字符串表（格式 `<hex offset> <text>`）。
- `_re/decomp/home/*.js`：桌面 app 反编译产物（反编译器对三元/短路表达式不可靠，关键语义已用反汇编核对）。
- `sdk/`：SDK 与 hello/island 模板（`sdk/templates/hello/`、`sdk/x7sdk/`、`sdk/tools/qjsc.exe`）。

### 1.3 反汇编/取证命令（可复制）

```powershell
# 反汇编 libfalcon.so 某个函数（符号表来自 _re/strings/libfalcon_so.syms.txt）
python _tools\disasm_falcon.py fn verifyAmrContent 0x63a080 1388

# 在 1.98 亿条 bl/b 记录里找某个 PLT stub 的调用点
python _tools\plt_xref.py            # 生成 _re/dis/plt_stubs.json
Select-String -Path _re\dis\bl_xrefs.txt -Pattern "^0x286aa0"   # verifyAmrContent 的 stub
```

---

## 2. .amr 容器格式（实测）

### 2.1 三个样本的结构统计【实测】

用 `python -m zipfile -l xxx.amr` 或下面的脚本检查（脚本见 §2.5）：

| 字段 | 桌面 8080222437664451 | 设置 8080272425914438 | 下拉面板 8080222501178405 |
|---|---|---|---|
| 文件大小 | 82,481,506 B | 10,330,315 B | 5,719,827 B |
| ZIP 条目数 | 1195 | 502 | 298 |
| 解压后总大小 | 84,029,207 B | 13,625,644 B | 6,205,075 B |
| 压缩方式 | 全部 `compress_type=8`（deflate） | 同左 | 同左 |
| 顶层 JS | 70 个 `*.js.bin` | 164 个 `*.js.bin`（另有 `services/` 1 个） | 10 个 `*.js.bin` |
| 图片资源 | `images/` 222 + `assets/` 899（png/gif） | `images/` 212 + `assets/` 122 | `images/` 89 + `assets/` 198 |
| 原生库 | `libs/arm64-y02_1/*.so` ×2 | `libs/arm64-y02_1/*.so` ×2 | 无 |
| `manifest.json` | 在 ZIP 根，1193 条 cert | 根，500 条 cert | 根，297 条 cert |
| 签名文件 `.sig` / `.SF` / `.rsa` / `.pem` / `META-INF` | **无** | **无** | **无** |
| 补丁文件（patch/diff/增量） | **无** | **无** | **无** |
| ZIP comment / 目录条目 / extra field | 空 / 无 / 空 | 同左 | 同左 |

条目元数据规律（三个包一致）：`create_system=3`（Unix）、`external_attr=0o100644`、无 ZIP 目录条目（只有文件条目）、
时间戳是构建时间（桌面 `2026-06-02 20:41:44`、设置 `20:47:32`、下拉面板 `20:49:38`）。也就是说
**官方 .amr 是"用普通 zip 工具打出来的平坦文件列表"**，没有额外的容器头、没有对齐、没有加密。

### 2.2 内部布局约定（从三个包归纳）

```text
<app>.amr (ZIP)
├── manifest.json                  # 必须在根；唯一非 cert 覆盖的"元数据文件"
├── app.js.bin                     # 应用入口（硬编码名字，不是 manifest 字段）
├── index.js.bin、index/…          # 页面模块（page 参数对应文件名，见 §6.6）
├── images/ assets/ …              # 图片/JSON 资源（相对路径引用）
├── libs/arm64-y02_1/*.so          # 可选：原生库；安装时被重命名 + 打 RPATH（见 §5.2）
└── services/                      # 可选：后台 service 模块（设置/录音服务有）
```

几个要点：

1. **入口文件名是硬编码的 `app.js`**，不是 manifest 字段。证据：`_re/strings/libfalcon_so.strings.txt`
   0x8808c0 `"/app.js"`、0x880cb1 `FalconStack::startAppInternal load app.js`、0x880ce0 `app.js`。
   真实包与 hello 模板都同时提供 `app.js.bin`，启动日志里可看到 `FalconApp::start` → `startAppInternal load app.js` 序列。
2. **页面模块名来自 `miniapp_cli start <appid> <page>` 的 page 参数**（不带 `--`），loader 会拼出
   `<appRoot>/<page>.js.bin`，找不到再尝试 `<page>.js`（见 §5.3 日志逐字）。
3. `libs/` 的平台子目录名是 `arm64-y02_1` —— `y02_1` 是 X7 Pro 的产品线标识，与 `/usr/bin/miniapp` 的
   RPATH `/build/hardware/workspace/Y02-1_Package/app/yd-miniapp/out/target/product/y02_1-release/usr/lib` 一致【实测】。
4. 三个包都**不含** `main`/`versionCode`/`window`/`isSystem`/`Signature` 等字段（见 §3.1）。

### 2.3 有没有"签名文件/补丁文件"？

【实测】对三个包做条目名正则扫描（`sig|signature|cert|META-INF|\.SF|\.RSA|\.DSA|\.pem|patch|diff|delta`），
除 `manifest.json` 内嵌的 `cert` 表外没有任何命中（唯一"cert"字样是业务图片 `net_certificate.png`）。
ZIP comment 为空、无 extra field —— 因此**没有 ZIP 层签名，也没有补丁/增量结构**。

PMS 是"解压整包 → 用 manifest.cert 校验列出文件 → 重命名安装"的模式（§4、§5.2），
不存在"对旧包打 patch"的机制；OTA 升级走另一套 update_engine/分区机制，不在 miniapp 包层面【推断】。
libfalcon 里的 mbedtls 只用于 TLS/HTTPS【推断：符号为 mbedtls_* 且无包签名相关字符串】。

### 2.4 包内"哪些文件进 cert"的官方规律【实测】

| 包 | 文件数（除 manifest） | cert 条数 | 未进 cert 的文件 |
|---|---|---|---|
| 桌面 | 1194 | 1193 | `app_icon.png`（仅此一个） |
| 设置 | 501 | 500 | `app_icon.png`（仅此一个） |
| 下拉面板 | 297 | 297 | 无（该包 manifest 无 icon 键，包内也无 `app_icon.png`） |

→ 规律：**cert = 包内除 `manifest.json` 与 `app_icon.png` 之外的全部文件**，且三个包的 cert 每个条目 size+md5 全部真实匹配，
cert 里没有多余项（不存在的路径也没有）。桌面包 `props.supports...` 等差异不影响这个规律。

### 2.5 复现：30 行 zipfile 分析脚本

```python
import zipfile, sys, hashlib, json
p = sys.argv[1]
z = zipfile.ZipFile(p)
infos = z.infolist()
print("entries", len(infos), "comment", len(z.comment))
ext = {}
for i in infos:
    e = ("." + i.filename.rsplit(".", 1)[-1]) if "." in i.filename else "(noext)"
    ext[e] = ext.get(e, 0) + 1
print("ext", sorted(ext.items(), key=lambda x: -x[1])[:10])
print("compress types", sorted({i.compress_type for i in infos}))
print("dir entries", [i.filename for i in infos if i.filename.endswith("/")][:3])
mf = json.loads(z.read("manifest.json"))
print("manifest keys", list(mf.keys()))
print("appid", mf.get("appid"), "version", mf.get("version"), "cert", len(mf.get("cert") or {}))
# 校验 cert
bad = []
for name, d in (mf.get("cert") or {}).items():
    data = z.read(name)
    if len(data) != d["size"] or hashlib.md5(data).hexdigest() != d["md5"]:
        bad.append(name)
print("cert mismatches", bad[:5], "count", len(bad))
```

实际输出（节选自本机执行）：

```text
entries 1195 comment 0
ext [('.png', 1119), ('.bin', 70), ('.gif', 3), ('.so', 2), ('.json', 1)]
manifest keys ['appName', 'version', 'appid', 'icon', 'quickjs', 'meta', 'props', 'cert']
cert mismatches [] count 0
```

---

## 3. manifest.json 完整 schema

### 3.1 顶层字段总表

以三个样本 + `packages.json` 的 47 条记录 + 反汇编交叉验证得出（"必填"依据 PMS 校验代码与常见实践）：

| 字段 | 类型 | 必填 | 含义 | 证据 |
|---|---|---|---|---|
| `appName` | string | ✅（空会怎样未实测） | 显示名，写入 packages.json 的 `name` | 三个样本；`executeInstallPackage` 读 `appName`（0x64044c） |
| `version` | string | ✅ | 语义化版本（实测均为 `2.34.0`），写入 packages.json | 样本；`[PMS]appid(%s) or version(%s) invalid.`（0x8ab0b0 附近） |
| `appid` | string（16 位数字） | ✅ | 唯一 ID；安装目录名、packages.json 主键 | 样本；目录 `pkg/<appid>/`；`executeInstallPackage` 读 `appid`（0x64040c） |
| `icon` | string | ❌（下拉面板没有） | 图标相对路径（通常 `app_icon.png`）；缺省时 packages.json 的 `icon` 为空字符串 `""` | 三样本；下拉面板无 icon 且安装后 icon 为 `""` |
| `quickjs` | object | ✅（推断） | `{"version":"20200705","bigNum":false}` —— 字节码引擎版本 | 三样本；`WORKSPACE_NOTES.md:17` |
| `meta` | object | 推荐 | 目前只见到 `{"otaVersion":"4.34.0"}` | 三样本；`meta` 读取点未在 PMS 反汇编中单独定位【推断：OTA/preset 版本比对用】 |
| `props` | object | 推荐 | 行为/桌面/清理/预载等属性，见 §3.4 | 三样本；`executeInstallPackage` 读 `props`（0x64048c） |
| `cert` | object | ✅（但可为空 `{}`） | 文件完整性表 `{path:{size,md5}}`，见 §4 | 三样本；`verifyAmrContent` |
| `Category` | string | ❌ | 可选覆盖分类；预置包的 Category 实际来自 local_packages.json | 【推断】`executeInstallPackage` 读 "Category"（0x64058c），三个样本 manifest 无此键；packages.json 有条目 category=SETTING 等 |
| `Invisible` | bool | ❌ | 可选：安装后不可见（FLAG_INVISIBLE） | 【推断】PMS 读该键（0x640690 引用字符串 `Invisible`，0x8ab0d0）；三个样本无此键 |

**明确不存在的顶层字段**（别照抄网上 S7 Pro 文档）：`main`、`versionCode`、`window`、`isSystem`、`Signature`、
`permissions`、`minSdk`。X7 Pro 的 PMS 只认上表这些键（`executeInstallPackage` 反汇编里读取的字符串键全部在上面列完）。

### 3.2 quickjs 子对象

```json
"quickjs": { "version": "20200705", "bigNum": false }
```

- `version` = QuickJS 引擎版本，设备框架使用 QuickJS **2020-07-05**；字节码 BC_VERSION=1。
- `bigNum` = 是否启用 BigInt/BigFloat 支持；样本全 false，说明官方不使用大数。
- 该字段在 PMS 安装时并不用于"版本匹配/拒绝"（安装流程反汇编未见对 quickjs 的校验），它更像约定字段【推断】。

### 3.3 meta 子对象

```json
"meta": { "otaVersion": "4.34.0" }
```

- 三个官方包全部是 `4.34.0`，与 `/etc/miniapp/resources/local_packages.json` 顶层 `version` 完全一致。
- 【推断】用于"系统 OTA 版本"判断：PrimaryStartup 的 preset 升级逻辑会比较 `local_packages.json` 的 version 与
  已安装记录（`preset_app_installed` 标记、`[PrimaryStartup]presetVersion(%s)` 日志），
  从而决定预置 app 是否需要重装/同步。
- 第三方开发者填当前固件 OTA 号即可（hello 模板填 `4.34.0`）。

### 3.4 props 全部键（47 条 packages.json + 8 个官方包交叉统计）

共观察到 **30 个键**（不同 app 用其中一部分）。"出现包"列给出实际样本。

| 键 | 类型 | 含义解释 | 证据 |
|---|---|---|---|
| `addDesktop` | object | 是否在桌面显示图标，按平台键区分（见 §3.5）；X7 Pro 读 `y02_1_platform` | 三样本；`_re/decomp/home/indexPage-b6434364.js:5717-5747` |
| `Icons` | object | 主题名→图标路径映射，桌面图标优先用它 | 设置包；`indexPage…js` getDesktopAppIcon |
| `AppTitle` | object | 主题名→桌面显示标题覆盖；缺省用包名/appName | 查词翻译（theme-y05 → "网易有道词典"）；`indexPage…js` |
| `supportUnInstall` | bool | 是否允许用户在设置里卸载该 app | 三样本（false）；probe 包 true |
| `supportCleanUp` | bool | 是否参与清理（缓存/日志/空间清理） | 设置包 true；播放器 true |
| `cleanUpThreshold` | int | 清理阈值（MB？实测播放器 200） | 播放器 200 |
| `extraCleanupDirectories` | string[] | 清理时额外删除的目录（绝对路径） | 设置包 `["/userdisk/corefile"]` |
| `extraCleanupFiles` | string[] | 清理时额外删除的文件 | 设置包 `["/userdisk/applog.tar","/userdisk/applog.tar.gz"]` |
| `page_rotation` | object | 页面方向：`{"index":"inherit","nav":"inherit"}` 等 | 下拉面板 |
| `page_rotation_sku` | object | 按 SKU 的方向覆盖（推断） | packages.json 一条 |
| `Preload` | bool | 开机是否预载（PrimaryStartup::launchPreloadApp） | 查词翻译 true |
| `ExcludePreloadSKU` | string[] | 预载排除的 SKU 列表（X7=y02_1 时看该数组是否含 y02_1…实际用产品名 hermes 等） | 查词翻译 |
| `Bootup` | string[] | 开机要拉起的 service 名（ServiceStartup 消费） | 查词翻译 `["lookup"]`；`[ServiceStartup]Try to start bootup service(%s, %s)` |
| `forbidGoHomeButtonClickBack` | bool | 禁止 Home/返回键回桌面 | 播放器 true |
| `forbidGoHomeBySwipe` | bool | 禁止上滑回桌面 | packages.json |
| `enableCorrectionFeature` | bool | 纠错相关开关（业务） | packages.json |
| `keyboard_backend` | string | 键盘后端选择（业务） | packages.json |
| `development_no_sandbox` | bool | 开发用：跳过沙箱（推断） | Chromium 条目 |
| `browser_diagnostics` 等 13 个 `browser_*` | 各种 | Chromium 引擎调参（诊断抓取、GPU 模式、输入开关、测试 URL、WebGL 同步实验、SKU 等），与普通 miniapp 无关 | Chromium 8001237796221269 条目 |
| `Invisible` | bool | 顶层键，安装后不可见（PMS 转 FLAG_INVISIBLE） | 见 §3.1【推断】 |

注：`props` 会被 PMS **原样**存进 `packages.json`（不裁剪、不解析），所以新键不会导致安装失败；未知键等于无害【实测：probe 包的 addDesktop 子键被原样保存】。

### 3.5 addDesktop：32 个平台键与"主题→平台键"映射

官方包/系统 packages.json 里出现的 `addDesktop` 键（全部带 `_platform` 后缀）：

```text
almond apollo cherry coco d2 d3 exam hermes hermes_plus kiwi mango melon olive orange
p6 peach pear pineapple plum popcorn x3s y02 y02_1 y03 y05 y06 y07 y08 y09 y09p y11 y24
```

**X7 Pro 对应 `y02_1_platform`**。证据链：
1. 设备 `/usr/bin/miniapp` 的 RPATH 含 `y02_1-release`；
2. `libfalcon.so` 字符串 `0x87c258 "y02_1"` 紧邻 `Preload`/`ExcludePreloadSKU`；
3. 桌面 app 反编译 `_re/decomp/home/indexPage-b6434364.js:5717-5747` 的主题→平台键映射表：
   `theme-y02-1 → y02_1_platform`；同表还有 `theme-exam→exam_platform、theme-almond→almond_platform、
   theme-x3s→x3s_platform、theme-coco→coco_platform、theme-hermes→hermes_platform、
   theme-hermes-plus→hermes_plus_platform、theme-apollo→apollo_platform、theme-plum→plum_platform、
   theme-melon→melon_platform、theme-olive→olive_platform、theme-popcorn→popcorn_platform、
   theme-y03→y03_platform、theme-y07→y07_platform、theme-pear→pear_platform、
   theme-pineapple→pineapple_platform、theme-peach→peach_platform、theme-y09→y09_platform、
   theme-y09p→y09p_platform、theme-y11→y11_platform、theme-y08→y08_platform、theme-y06→y06_platform、
   theme-y05→y05_platform`。
4. 同一函数逻辑：`show = !!props.addDesktop[platformKey]`；对 y07 主题还会读
   `props.addDesktop[platformKey + "_support_sku"]`；图标来自 `props.Icons[themeName]`，标题来自
   `props.AppTitle[themeName]` 否则用 appName。

设备当前主题名可从 `_re/decomp/home/app.js:10-37` 的 theme 列表看到（theme-y02-1 在列）【实测】。
**结论**：第三方/自制包若想在 X7 Pro 桌面出现图标，写 `props.addDesktop.y02_1_platform = true`；
但注意 hello 模板里是 `false`，仍能通过 start 启动（addDesktop 只影响桌面入口，不影响安装/启动）。

### 3.6 cert 表格式

```json
"cert": {
  "app.js.bin": { "size": 1288, "md5": "1953b4972467845d3902a53036f587cc" },
  "pages/index.js.bin": { "size": 656, "md5": "..." }
}
```

- key：包内相对路径（**正斜杠 `/`**，无前导 `./`），大小写敏感。
- `size`：字节数；`md5`：32 位小写 hex（官方包实测全小写、与 hashlib.md5().hexdigest() 一致）。
- 官方规律：除 `manifest.json` 与 `app_icon.png` 外全部文件都列（§2.4）。
- **空表 `{}` 合法**，见 §4。

### 3.7 三份清单的关系：系统包 vs 第三方包 vs 已安装包

这是最容易混淆的地方。设备上共有 **4 个含义不同的清单**：

#### A. `/etc/miniapp/resources/local_packages.json` —— 主预置清单（PrimaryStartup 用）

【实测】568B，version `4.34.0`，2 条：

```json
{"version":"4.34.0","PackageList":[
 {"id":"8080222437664451","Name":"词典笔桌面","Category":"HOME","SystemApp":true,"Important":true,"Path":"resources/presetpkgs/8080222437664451.amr"},
 {"id":"8080252464522508","Name":"查词翻译","Category":"SCANTRANS","SystemApp":true,"Important":true,"Path":"resources/presetpkgs/8080252464522508.amr"}]}
```

- 消费方：`PrimaryStartup::install_system_app`（libfalcon.so 0x2f2920，字符串 0x87bfa8 起）。
- 缺失时打 `[PrimaryStartup]local_packages.json doesn't exist, please config.` 并继续（不崩）。
- PMS 数据库为空时（`[PrimaryStartup]PMS is empty, install.`）会把这些包解压安装到**主根** `/userdata/miniapp/...`。
- 只有 2 个包：桌面（HOME）与查词翻译（SCANTRANS），都是"开机就必须可用"的关键 app。

#### B. `/oem/secondary/etc/miniapp/resources/local_packages.json` —— 副分区预置清单（SecondaryStartup 用）

【实测】9120B，version 4.34.0，**39 条，全部 `SystemApp:true`**（本地副本 `_re/amr/local_secondary.json` 待确认，设备路径为准）。
Category 覆盖：GUIDE、SETTING、TOP_PANEL、IM_PANEL_DICT、USER_CENTER、APPSTORE、PARENTCONTROL、
MEDIAPLAYER、VIDEOPLAYER、RECORD_SERVICES、LISTENING、SPELL、REPEAT_AFTER、TEXT_MEMORY、WORD_BOOK、
HISTORY、ESSAY_CHECKER、TEXTBOOK、RECITER、TRANSLATOR、CHINESEBOOK、CLOUDDISK、Hi_Echo、LITTLE_P、
StudyGroup、AI_CAMERA、TRANSLATIONASSISTANT、PHOTO_ALBUM、MATHBOOK、NEWTEXTBOOK、PHOTOGRAPH_READING、
CHINESE_ARTICLE、DICTATION、CLASSNOTE、youdao_openear 等（39 条全表以设备文件为准）。
- 消费方：`SecondaryStartup::install_preset_apps`（0x2f78a0，字符串 0x87c4e8 起）：`/oem/secondary/etc/miniapp/resources/local_packages.json`。
- 安装目标：**副根** `/userdisk/secondary/miniapp/data/mini_app/pkg/`。
- 依赖"二级分区已挂载"：`/tmp/SecondaryStartupFlag`、`/tmp/SecondaryStartupReady`、ubus 消息 `SecondaryStartup`【实测：设备 /tmp 下存在这些标志文件】。
- 版本比较：读 `secondary_version`、`[SecondaryStartup]presetVersion(%s)`、`[SecondaryStartup]Sync before/after update preset.`。

#### C. `/etc/miniapp/resources/local_packages_thirdparty.json` —— "第三方预置"清单（消费者未定位）

【实测】2119B，version `0.0.3`，8 条，全部 SystemApp:true：桌面 HOME(Important=true)、设置 SETTING(false)、
下拉面板 TOP_PANEL(true)、播放器 MEDIAPLAYER(false)、播放器-测试 MEDIAPLAYER-TEST(false)、
查词翻译 SCANTRANS(true)、有道输入法 Youdao_IM(true)、录音服务 RECORD_SERVICE(true)。
- libfalcon.so 字符串里**没有** `local_packages_thirdparty` 文件名（已 grep，只有 local_packages.json）。
- 【推断】它是 X7 Pro 自己的"次级/三方来源预置清单"，可能由二级分区启动流程或 OTA 定制脚本消费；
  结构与 A/B 完全相同（version + PackageList[id/Name/Category/SystemApp/Important/Path]），可作为理解清单格式的参考。

#### D. `/userdata/miniapp/data/mini_app/pkg/packages.json` —— 已安装数据库（唯一运行态清单）

【实测】55901B（安装测试前），47 条，结构 `{"packages":[...]}`，每条：

```json
{"appid":"8080222437664451","b":false,"category":"HOME","flag":3,"icon":"app_icon.png",
 "installPath":"/userdata/miniapp/data/mini_app/pkg/8080222437664451/a/",
 "name":"桌面","packageDir":"/userdata/miniapp/data/mini_app/pkg/8080222437664451/",
 "props":{...原样 manifest.props...},"version":"2.34.0"}
```

| 字段 | 含义 | 证据 |
|---|---|---|
| `appid` | 主键 | 同上 |
| `b` | 槽位标志：false=目录 `/a/`，true=目录 `/b/`（多数预置 app 在 b） | installPath 与 b 对应关系实测 |
| `category` | 分类；来自预置清单 Category（PMS 也可由 manifest.Category 覆盖） | 设置条 SETTING、下拉面板 TOP_PANEL |
| `flag` | 位标志：实测值 0 / 3 / 16384；3 = FLAG_SYSTEM_APP(0x1) \| FLAG_INVISIBLE(0x2)【推断】；0x4000(16384) 由 executeInstallPackage 对 CLI 安装（我们的 probe/Chromium）置位，具体位名未知【推断】 | strings 0x8ab8a8 FLAG_SYSTEM_APP、0x8ab8b8 FLAG_INVISIBLE；executeInstallPackage 0x640628 判 bit14 |
| `icon` | manifest.icon；可为空字符串（实测下拉面板包 icon 为空串） | 下拉面板条目 |
| `installPath` | 活动槽目录（带尾斜杠） | 实测 |
| `packageDir` | 包根目录 | 实测 |
| `name` | manifest.appName | 实测 |
| `props` | manifest.props 原样 | 实测 |
| `version` | manifest.version | 实测 |

- 只有这一份 packages.json 是"已安装"的权威来源（主根），副根下没有 packages.json；
  `/userdata/miniapp/data/mini_app/pkg/packages.json.pstore-bak` 是 serialize 备份（57681B，时间更早）【实测】。
- 安装/卸载/升级都会重写它；写入函数在 PMS（`install package (%s) success.` 之后落盘）。

> **2026-11-30 补充（重要）**：`category` 是**运行时权威**，不是展示字段。引擎 `PrimaryStartup::launchHomeApp()` 只找 `category == "HOME"` 的那一条来当系统桌面；改这一条就能换桌面（跨重启存活，升级/重装会重置）。manifest 里的 `Category` 并不可靠，别指望它。完整做法、安全边界与回滚命令见 **docs/12 §2**。

#### 三者/四者的关系（一句话版）

```text
local_packages.json (2 个, PrimaryStartup) ─┐
local_packages_thirdparty.json (8 个, ?)  ─┼─► 开机"应该装什么"  ──► PMS 解包+校验 ──► packages.json = "实际装了什么"
/oem/secondary/.../local_packages.json (39, SecondaryStartup) ─┘                     （追加/更新/删除条目）
商店/Studio/miniapp_cli install 的第三方包 ──────────────────────────────────────────┘
```

- **系统包**：出现在 A/B/C 任一预置清单且 `SystemApp:true` 的包 → 开机由 startup 自动安装；装成后 packages.json 条目
  `flag` 含系统位（实测预置 app flag=3）、`category` 非空、删除会被拒（"not allowed to remove system app"）。
- **第三方包**：不在预置清单、通过 download/商店/Studio/`miniapp_cli install` 安装的包 → 默认装到副根 `/a|b/`，
  `category` 空、`flag=0x4000`（实测 probe 与 Chromium），可被 uninstall 删除。
- **已安装包**：packages.json 里有条目即已安装，无论来源。系统包=已安装+系统位；第三方=已安装+无系统位。
- `SystemApp` **不是 manifest 字段**，它只出现在预置清单里；PMS 从清单条目读取该字段并置系统位，manifest 里写它不会被读取【推断；实测：probe 包 manifest 未写该字段也能正常安装】。

---

## 4. cert 校验是否强制？（逆向 + 实测）

### 4.1 静态：`IotPackageManager::verifyAmrContent` 完整逻辑

符号：`_ZN6JQuick17IotPackageManager16verifyAmrContentERKNSt7__cxx1112basic_stringIcSt11char_traitsIcESaIcEEERKNS_4JsonE`
（`_re/strings/libfalcon_so.syms.txt`：`.dynsym 0x63a080 size 1388`；反汇编 `_re/dis/verifyAmrContent.dis.txt`）。
签名理解为 `bool verifyAmrContent(const std::string& amrPath, const Json& manifestJson)`（第二参数是 manifest 对象）。

逐分支还原（地址为 libfalcon.so 偏移）：

| 地址 | 行为 |
|---|---|
| 0x63a0c0 | 从第二参数 Json 取成员 `cert`（.rodata 0x8aaad8 = `cert`） |
| 0x63a0f8 | `cbz x0, 0x63a35c` —— cert 不存在 / 为 null 时跳转 |
| 0x63a148 | 非 null 时比较迭代器 begin/end（空对象 `{}`）`b.eq 0x63a40c` |
| 0x63a35c→0x63a40c | 缺失/null 分支：`mov w21,#1` → 0x63a320 收尾 → **return true** |
| 0x63a40c | 空表/全部通过分支：w21=1 → return true |
| 循环体 | 对 cert 每个 key=相对路径：拼完整路径 → 0x280ce0/0x283070 判断存在性；不存在打印 `[PMS]%s not exist`（0x8aaae0）→ **return false** |
| size 比较 | 用字面量 `size`（0x6973 'si' + movk 0x657a 'ze' 构造）取声明值，与真实文件大小比较；不等打印 `[PMS]%s size = %d, not equal describe size %d`（0x8aaaf8）→ return false |
| md5 比较 | 用字面量 `md5`（.rodata 0x8ab028）取声明值，与文件 md5 hex 比较；不等打印 `[PMS]%s md5 = %s, not equal describe md5 %s`（0x8aab30）→ return false |
| 全部通过 | 0x63a40c w21=1 → **return true** |

**两个关键结论**：

1. **cert 缺失或空对象 `{}` 时校验直接返回 true**（跳过）——不是"校验失败"，是"不校验"。
2. **只遍历 cert 里列出的文件**：cert 没列的文件不会进循环，因此不会被校验。不存在"全量清单校验"。

### 4.2 调用点：只被 executeInstallPackage 调用

`_re/dis/bl_xrefs.txt` 中 verifyAmrContent 的 PLT stub `0x286aa0` 的引用唯一：

```text
0x286aa0	bl	0x6405d8	_ZN6JQuick17IotPackageManager21executeInstallPackageE...+0x648
```

即安装入口 `executeInstallPackage`（0x63ff90，size 3700/0xdd4；反汇编 `_re/dis/executeInstallPackage.dis.txt`）
在解析完 manifest 后调用 `verifyAmrContent(amrPath, manifestJson)`；失败分支
`tst w0,#0xff; b.eq 0x640790` → 打印 `[PMS]md5 check failed.`（0x8ab0a0）并中止安装。
（注意：错误日志名是 "md5 check failed"，无论是缺文件/size 不对还是 md5 不对，最终都汇到这一条【推断：0x640790 是 diff 后的统一错误出口】。）

### 4.3 实测：空 cert 包能装、能跑【实测·lead 真机验证】

证据 1——我的自制探针包 `probe_emptycert.amr`（manifest `cert:{}`，4 个文件）：

```text
adb shell "miniapp_cli install /userdata/tmp_x7/pkg_install/probe_emptycert.amr"
install:
{"appid": "8000000000000001", "ret": 0}
```

安装成功且落盘 `/userdisk/secondary/miniapp/data/mini_app/pkg/8000000000000001/a/`。

证据 2——SDK hello 包（模板 `sdk/templates/hello`，lead 打包产物 `_out/hello.amr`；manifest 336B、`cert:{}`）：

```text
adb shell "miniapp_cli install /userdata/tmp_x7/hello.amr"  → {"appid":"8099000000000001","ret":0}
adb shell "miniapp_cli start 8099000000000001 index"         → ret 0
adb shell "miniapp_cli capture /tmp/x.png"                   → 936x280 PNG，界面完整（lead 截图 `_out/hello_ok.png` 27900B；若已被清理可用 §7.4 重新 shot）
```

→ **"cert 为空跳过校验"在 X7 Pro 上成立**（与 S7 Pro 文档 falcon_packaging_manifest_signature_and_pms_manual.md 的记载一致）。

### 4.4 cert 的"半强制"语义（给开发者的准确描述）

【推断，基于 §4.1 静态逻辑；下列破坏性实验因设备冻结未执行】

| 包内情况 | 预期结果 | 依据 |
|---|---|---|
| cert 缺失 / `{}` | 安装成功（跳过校验） | §4.1 分支 + §4.3 实测 |
| cert 列出 A，A 的 md5 错 | 安装失败，日志 "md5 check failed" | 0x63a2b4 分支 |
| cert 列出 A，A 的 size 错 | 安装失败 | 0x63a4d4 分支 |
| cert 列出 A，包内没有 A | 安装失败，"%s not exist" | 0x63a4bc 分支 |
| cert 只列 A，B 未列 | B 不校验，安装成功 | 循环只处理 cert 的 key（§4.1 反汇编）【推断】；空 cert 的 hello 包真机安装成功【实测·lead】 |
| 伪造 cert 为 `{}` | 绕过全部校验 | 同上 |

因此 cert **不是安全机制，只是完整性/防损坏机制**（对官方包是"安装前确认包未在传输中损坏"）；
它无法证明来源（无签名、无证书链），对恶意包完全透明。真正的风险边界在下载/OTA 层（`DL_REASON_ABORT_MD5_MISMATCH` 只校验下载文件 md5）【推断】。

### 4.5 安装期其它校验（错误码表）

libfalcon.so 0x8ab7b0 起的错误码/枚举字符串：

```text
SUCCESS
INS_ERROR_FILE_NOT_EXIST
INS_ERROR_FAILED_INVALID_AMR
RM_ERROR_NOT_EXIST
RM_ERROR_NOT_ALLOWED
FLAG_SYSTEM_APP
FLAG_INVISIBLE
```

`executeInstallPackage` 中可见的失败路径与日志：
- `[PMS]empty filepath.` / `[PMS]file not exist.`（安装路径为空/不存在）
- `[PMS]unzip amr failed.`（ZIP 损坏或不是 zip）
- `[PMS]parse manifest.json failed.`（zip 根无 manifest 或 JSON 非法）
- `[PMS]appid(%s) or version(%s) invalid.`（appid/version 缺失或空）
- `[PMS]installPath is empty.`（槽位路径解析失败）
- `[PMS]md5 check failed.`（cert 校验失败）
- `[PMS]processArchLibs failed.`（libs 处理失败）

miniapp_cli 返回的 `ret` 与这些错误码对应关系未逐一实测【推断：ret=0 成功，负数失败；CLI 只打印 JSON】。

---

## 5. 安装 / 启动 / 卸载全流程（实测）

### 5.1 miniapp_cli 的工作协议

`/usr/bin/miniapp_cli`（18320B）是一个**本地调试客户端**：连接 AF_UNIX 流套接字 `/var/run/miniapp-dbg.socket`，
发送 HTTP/1.1 请求（`GET /<cmd> HTTP/1.1` / `POST /<cmd>`，Host=127.0.0.1，body 为 JSON），读取 JSON 响应。
证据：`_re/strings/miniapp_cli.strings.txt`（`/var/run/miniapp-dbg.socket`、`GET /%s HTTP/1.1`、`Host:%s`、`Error connect` 等）。

命令面（`adb shell "miniapp_cli"` 无参打印 Usage【实测】）：

```text
install {amrPath}         uninstall {appid}         start {appId} --{page}   ← -- 仅为占位，实测不能带
startService {appId} {service}                     debugApp {appid}
debugService {appid}      capture {path}           captureFB {path}
injectKey {keyCode}       setRenderConfig {key} {value}
memoryApp {appid}         trimImageCache           memoryUsage / memoryUsageGC / dumpMemory
beginMonkey / stopMonkey
```

> 注：设备无参运行打印的原文是 `start {appId} --{page}`，`--` 只是占位符；实测**不能**带 `--`（§5.3 反面教材）。

设备端处理类：`PkgUploadViews`（install/uninstall/start/startService 在 0x1bad39/0x1bad5f/0x1bad87/0x1badab）、
`DbgCmdViews::setDebugApp/setDebugService`（0x1babe8/0x1bac10）。服务器注册在 `libfalcon.so` 的 Server 模块。

> ⚠ **假成功陷阱【实测】**：调试 socket 变成孤儿 inode 时，`miniapp_cli install ...` 只打印 `Error connect` 与
> `install failed.`，但**退出码仍是 0**。脚本若只看 `$?` 会误判成功。检测方法：`miniapp_cli memoryUsage`
> 输出是否是合法 JSON；或安装后检查 packages.json 是否真出现该 appid。
> 修复：`kill -9 $(pidof miniapp)` 让 guardian 重启（注意 runDictPen 有崩溃计数，15s 内连挂 6 次会触发
> `update_engine --misc=clear` + reboot，所以**不要连杀**，间隔 15s 以上）。见 `docs/08-toolchain-and-workflow.md`。

### 5.2 install 实测全过程

命令与输出【实测】：

```text
adb push _re/testpkg/out/probe_emptycert.amr /userdata/tmp_x7/pkg_install/
adb shell "miniapp_cli install /userdata/tmp_x7/pkg_install/probe_emptycert.amr"
install:
{"appid": "8000000000000001", "ret": 0}
```

PMS 内部步骤（由反汇编 + 日志 + 落盘结果拼出）：

| 步骤 | 行为 | 证据 |
|---|---|---|
| 1 | 校验入参路径非空/存在 | `[PMS]empty filepath.` / `[PMS]file not exist.` |
| 2 | 解压到临时根 `/tmp/mini_app/pkg/` | 0x640010 字符串 `/tmp/mini_app/pkg/`；`[PMS]%sinstall package (%s) begin. rootDir=%s` |
| 3 | 读/解析 ZIP 根 `manifest.json` | 0x640140/0x64019c `[PMS]parse manifest.json failed.` |
| 4 | 取 appid/appName/props/icon/Category/Invisible 构造 PackageInfo | 0x64040c/0x64044c/0x64048c/0x640520/0x64058c/0x640690 |
| 5 | appid/version 合法性 | 0x640574 `[PMS]appid(%s) or version(%s) invalid.` |
| 6 | **cert 校验**（§4） | 0x6405d8 call verifyAmrContent |
| 7 | 校验 installPath 槽位（a/b） | 0x640760 `[PMS]installPath is empty.`；独立函数 `verifyPackageInstallPath` 0x154b8c |
| 8 | 处理 `libs/`：重命名平台子目录、chrpath 改 RPATH | 字符串 `libs/`、`processArchLibs`、`[PMS]processArchLibs rename archLibs to libs failed`；符号 `chrpathSoFiles` 0x63d710、`patchelf_rpath_deps` 0x6508a0、日志 `patchelf(%s) failed %d` |
| 9 | `rename(tmp, final)`，失败则 CopyDir 兜底 | 0x640a94 `[PMS]rename(%s, %s) failed, try CopyDir.` |
| 10 | 写 packages.json、日志成功 | 0x6409f4 `[PMS]install package (%s) success.` |

**落盘位置与双根结构【实测】**：

```text
/userdata 主根（/dev/mmcblk0p12, 247M）:
  /userdata/miniapp/data/mini_app/
    ├── pkg/packages.json               ← 唯一已安装数据库（47 条）
    ├── pkg/packages.json.pstore-bak
    └── pkg/<2 个预置 app>: 8080222437664451/ 8080252464522508/   （各有 a|b/ + data/）

副根（/dev/mmcblk0p13, 51G）:
  /userdisk/secondary/miniapp/data/mini_app/pkg/
    ├── <39 个 /oem secondary 预置 app>/      （多为 b/ 槽）
    └── 第三方/商店/CLI 安装的 app（含我们的 8000000000000001 → a/）
```

我们 probe 包实际解压结果：

```text
/userdisk/secondary/miniapp/data/mini_app/pkg/8000000000000001/
├── a/
│   ├── manifest.json        362 B
│   ├── app.js.bin           943 B
│   ├── app_icon.png          69 B（1x1 PNG）
│   └── pages/index.js.bin   656 B
└── data/                    （空目录，运行时数据目录，自动创建）
```

安装日志（新 miniapp 进程日志 `/userdata/applog/DictPen_20261127_193913.log`）中出现一行无害 ERROR：

```text
11-27 19:40:27.634058 ERROR 1011:547691818240 [ERROR]
  /userdisk/secondary/miniapp/data/mini_app/pkg/8000000000000001/a/libs/ is not a directory or not exist!
```

→ 包内没有 `libs/` 时 `processArchLibs/chrpathSoFiles` 会报一行 ERROR，但**不影响 ret=0 与运行**【实测：安装成功且之后能 start】。

**packages.json 的更新（实测 diff）**：

- 安装前：`md5 b4c2a89039e521ca8b3e5ca713b9d3a5`，55901B（47 条）
- 安装后：`md5 b7bfcc216147a3094709f830dbc87472`，56684B（48 条）
- 新增条目原文（从 `_re/packages_dev_after_install1.json` 摘取，仅过滤我们的 appid）：

```json
{"appid":"8000000000000001","b":false,"category":"","flag":16384,"icon":"app_icon.png",
 "installPath":"/userdisk/secondary/miniapp/data/mini_app/pkg/8000000000000001/a/",
 "name":"x7probe","packageDir":"/userdisk/secondary/miniapp/data/mini_app/pkg/8000000000000001/",
 "props":{"addDesktop":{"coco_platform":true,"y02_1_platform":true},"supportUnInstall":true},"version":"1.0.0"}
```

注意：`cert`/`quickjs`/`meta` **不落盘**；`props` 原样保留；`category` 为空（manifest 未指定）；
`flag=16384`（0x4000，第三方安装标记，见 §3.7 D）。

**A/B 双槽【实测 + 推断】**：
- `a` / `b` 两个槽位，packages.json 用 `b` 布尔值记录活动槽；预置 app 大多在 `b/`（实测 8080272425914438 为 b/）。
- 我们的 CLI 安装一直落 `a/`（b=false）。
- 【推断】A/B 是给 OTA/静默升级做原子切换与回滚用的（B 槽写新版本、校验后切 b 标志），与 miniapp 层 `uninstall/install` 无关；
  重装同一 appid 是否换槽未实测（我们的测试都是先 uninstall 再 install，结果总在 a/）。

### 5.3 start 实测：入口、page 参数与加载链

命令【实测】（注意 page 不带 `--`）：

```text
adb shell "miniapp_cli start 8000000000000001 index"
start:
{"ret": 0}
```

日志（`/userdata/applog/DictPen_20261127_193913.log` 同窗口）关键行：

```text
FalconApp::start start...
FalconApp::start createApp
FalconStack::startAppInternal load app.js
FalconApp::start init bridge
FalconApp::start resume onStart
FalconApp::start finish
AppLifecycle->appCreated:*app=[app.getId()=8. app.getAppName()=8000000000000001. app.getNickName()=x7probe. app.getVersion()=1.0.0. ]
PageLifecycle->onNewOptions:_app->getNickName()=x7probe. _pageName=index.
PageLifecycle->onStart:_app->getNickName()=x7probe. _pageName=index.
AppLifecycle->appResumed:*app=[... getId()=8 ...]
```

**page 参数规则（重要，实测反例）**：Usage 写 `start {appId} --{page}`，但 `--` 只是占位符/前缀提示。
若真的传 `--index`，日志会变成：

```text
fpath(/userdisk/secondary/miniapp/data/mini_app/pkg/8000000000000001/a//pages/--index.js.bin) stat failed, errno 2.
fpath(/userdisk/secondary/miniapp/data/mini_app/pkg/8000000000000001/a//pages/--index.js) stat failed, errno 2.
read jsfm file failed: /userdisk/.../pages/--index.js
ReferenceError: could not load module filename 'pages/--index.js'
TypeError: not a function at _performAppLifeCycle (jsfm-nvue.js:4798)
```

→ 正确写法：`miniapp_cli start <appid> <page>`，其中 `<page>` 是**页面模块相对路径，不带扩展名**。
从日志可看出 loader 的查找顺序：先 `<page>.js.bin`，再 `<page>.js`（源码回退，见 §8）。

页面模块路径拼接规律（由日志还原）：
1. 先按 app 根拼 `<installPath>/<page>.js.bin`（我们传 `index` 时，实际先找 `.../a//pages/--index.js.bin`，
   说明框架会把 page 名再拼到某默认目录下；真实官方 app 的 page 命名见各自 app.js 的 `meta.pages` 映射）。
2. 再拼 `<page>.js`。
3. 再尝试框架目录 `/etc/miniapp/resources/framework/js_modules/<page>.js(/.bin)` 作为 fallback。

**生命周期日志**（可用于确认 app 是否真的跑起来）：
`AppLifecycle->appCreated` → `PageLifecycle->onNewOptions` → `PageLifecycle->onStart` → `AppLifecycle->appResumed`；
切后台是 `AppLifecycle->appPaused` / `PageLifecycle->onStop` / `onHide`；卸载时 `appDestroyed`。
app 实例 id 单调递增（每次 start 新建，观察到 5,6,7,8…）【实测】。

**截图**：
- `miniapp_cli capture /tmp/x.png` → `{"ret":0}`，PNG 936x280【实测】。
- 屏幕休眠时抓到的是**全黑 1747 字节** PNG；先 `hal-screen on` + `hal-screen set 80` + `hal-screen keep` 再抓【实测】。
- `captureFB` 在同样参数下返回 `{"ret":-1}`（失败），语义未定位【实测：不可用/参数不同】。

### 5.4 uninstall 实测

```text
adb shell "miniapp_cli uninstall 8000000000000001"
uninstall:
{"appid": "8000000000000001", "ret": 0}
```

结果【实测】：
- `/userdisk/secondary/miniapp/data/mini_app/pkg/8000000000000001/` 被整体删除（`ls` 报 No such file）。
- packages.json 中该 appid 条目消失（`grep -c 8000000000000001` = 0），md5 从 `b7bfcc…` 变为 `a1b467f57fe977151724a53905255931`。
- 日志：`[APP_UPD] Package(8000000000000001) removed from pms`、`pm name=x7probe type=removed iconVisible=true`。
- 重新 install 同一包后，packages.json md5 回到确定值（同 appid+内容 ⇒ 序列化结果稳定）【实测】。

#### 5.4.1 卸载会触发什么事件

正常卸载一个第三方包时，链路是：

1. `miniapp_cli uninstall <appid>` → 调试 socket `/var/run/miniapp-dbg.socket` → `PkgUploadViews` → `JQuick::IotPackageManager::removePackage`。
2. PMS 删除该 app 的 packageDir（含活动槽 `a/`/`b/` 和 `data/`），从 `packages.json` 移除条目，打印 `[APP_UPD] Package(%s) removed from pms`。
3. `pm` 模块广播 `package` 事件，payload 形如 `{type:"removed", info:<PackageInfo>}`。桌面 `indexPage` 的 `pm.on("package", ...)` 收到后删除卡片；日志会打印 `pm name=<name> type=removed iconVisible=...`。同时 AppStoreManager 会调 `reportAppList()` 上报已安装列表。
4. 如果被卸载的 app 正在运行，框架会销毁它的实例：日志出现 `AppLifecycle->appDestroyed` 与 `PageLifecycle->onDestroy`；页面注册了 `onUnload` 时会走页面卸载流程（卸载运行中 app 的 JS 回调顺序未单独实测）。
5. 从桌面编辑页删除时，UI 层另有本地事件：`DeleteAppDialog` 调用 `pm.removePackage(appid, cb)`；成功后 `$falcon.trigger("removeAppResult", {result:"success"})` 并 `$emit`；编辑页 `onRemoveAppResult` 移除卡片并 `$falcon.trigger("editAppRemoveAppid", {cardId})`；退出编辑时再触发 `cardsSortFinished`。

**没有 `onUninstall` 这种 per-app 回调。** 被卸载的 app 自己收不到事件；其他 app 要观察卸载，只能用 `pm.on("package", cb)`，并判断 `payload.type === "removed"`。

系统 app 删除会被拒绝：`[PMS]remove package(%s) failed, not allowed to remove system app.`（0x8aacxx 字符串）
+ 错误码 `RM_ERROR_NOT_ALLOWED`。判断依据就是 packages.json 的 flag 系统位（§3.7）。因此厂商桌面
+`8080222437664451`（category=HOME、flag=3）不能通过 `miniapp_cli uninstall` 卸载，也不会产生 `type=removed`
+事件；不要手改 packages.json 绕过，启动时 PrimaryStartup 还会按预置清单处理。

**不要把“卸载包”和“删除 miniapp 运行时”混为一谈。** `/usr/bin/miniapp` 是 Falcon 运行时本体，不是
packages.json 里的包；它在只读 erofs 上，不能 `miniapp_cli uninstall`。删除/停止它等于停掉整个 UI，
`runDictPen` 和 `guardian_run` 会反复拉起，连续失败还可能触发崩溃计数重启。

### 5.5 debugApp / startService（行为说明；【推断】标注）

**debugApp**：`miniapp_cli debugApp <appid>` → HTTP 路由 → `DbgCmdViews::setDebugApp(HttpCtx&)`（libfalcon.so 0x1babe8）
→ 全局 `debug_getDebugApp()`（0x1bb7c7）记录"当前被调试的 app"；同时 libfalcon 内含 WebSocket 服务器
（`WSServer<Server,…>`、`onWSMsg`、`js_takeHeapSnapshot`、`start_jquick_debugger`、`start_devtools_debug`、
`start_cmd_server_debug`）。【推断】debugApp 的作用是让 QuickJS 调试器/DevTools 把断点/堆快照等命令定向到该 app
的 JS 上下文（配合 `dumpMemory` 可 dump QuickJS 内存到 `/tmp/httpdump.snapshot`）。具体端口/客户端协议未实测。
测试方法：`adb shell "miniapp_cli debugApp <appid>"` 看返回 JSON；`.adb.exe shell "netstat -ltnp"` 找 websocket 端口。

**startService**：`miniapp_cli startService <appId> <service>` → `PkgUploadViews::startService`（0x1badab）
→ `falcon::ServiceStack::startService/startServiceUri`（0x001c19c7/0x0014efae）→ `ServiceAppImpl::doStartService`。
参数规则来自字符串 `arg0 must be falcon://{appid}/{serviceName} or {serviceName}`（0x8a7f60 附近）：
- service 可以是 `falcon://<appid>/<serviceName>` 全 URI，或裸 `<serviceName>`（默认取当前 app）。
- 包内 service 模块位于 `services/<name>.js(.bin)`（设置包有 `services/` 目录，录音服务 8001670668055425 有 `services/record-service.js.bin`）。
- 开机自动拉起的 service 来自 manifest `props.Bootup`（如查词翻译 `["lookup"]`），由
  `[ServiceStartup]Try to start bootup service(%s, %s)` 执行（libfalcon SecondaryStartup/ServiceStartup 侧）。
【推断】startService 本身不创建 UI，只建立 ServiceApp/ServiceBase 连接（`ServiceBase::AttachApp`、`onConnected/onMessage/onDisconnected`），
下发 `sendCommand`。测试方法：`adb shell "miniapp_cli startService <appid> <service>"` + 观察日志 `ServiceBase::performLifecycle`、`ServiceAppImpl::ServiceAppImpl(%s)`。

### 5.6 安装失败的常见原因排查表

| 现象 | 可能原因 | 检查 |
|---|---|---|
| 只打印 `Error connect` / `install failed.` 但 exit 0 | 调试 socket 死了 | `miniapp_cli memoryUsage`；必要时 kill -9 miniapp 等 20s |
| install 返回 appid 但 ret≠0 | manifest 非法 / appid 或 version 空 / cert 不匹配 / 空间不足 | 看 miniapp 日志 `[PMS]` 行 |
| 装成功后 start 黑屏 | 页面契约错：default export 必须是 `class extends $falcon.Page` 且 `onLoad` 里 `setRootComponent(组件)`；裸组件对象 → 黑屏无报错 | `docs/08`、§7 |
| 页面正常但样式全丢 | render 里用 `staticClass` + 组件 style 类名映射表不生效，必须内联 `style:{...}` | `miniapp_cli memoryApp` 看 `size(style)=0` |
| 日志一行 `libs/ is not a directory` | 包内无 libs，无害 | 忽略 |
| 未出现在桌面 | `props.addDesktop.y02_1_platform` 为 false / 没装桌面刷新 | 改 manifest 或直接 start |
| 卸载被拒 | 系统 app（flag 系统位） | 预置清单里移除后由 startup 处理 |

---

## 6. 系统 app 的拉起机制

### 6.1 启动时序（日志实测 + 字符串顺序）

一次完整开机中，miniapp 主进程的日志顺序（`/userdata/applog/DictPen_20261127_185825.log`）【实测】：

```text
[StartupTracing] falcon_entry!!!!!!!!!!!!!!          # 第 0 行
... AppLifecycle->appCreated: appId=1 appName=8080252464522508（查词翻译/SCANTRANS）
... AppLifecycle->appCreated: appId=2 appName=8080222437664451（桌面/HOME）
... AppLifecycle->appCreated: appId=3 appName=8080222501178405（下拉菜单/TOP_PANEL）
... AppLifecycle->appCreated: appId=4 appName=8080272425914438（设置/SETTING）
... AppLifecycle->appCreated: appId=5 appName=8080282263329158（个人中心/USER_CENTER）
... [SecondaryStartup]need second apps install:(0)
... SecondaryStartup=== _isValidSecondaryStartup is 1
... JSGlobalProxy::onSecondaryStartupStatusChange SecondaryStartupReady
... [PMS]import Apps Install start/finish check !!!
```

结合 `libfalcon.so` 启动日志字符串（0x87b7e9–0x87c2e1，按代码地址顺序）与反汇编，可还原 PrimaryStartup 的流程：

```text
falcon_entry
 └─ PrimaryStartup::initial()（0x2f3bc0）
     ├─ launchHomeApp()              "launchHomeApp start..." → "[test_start_up_time] startup==home==start"
     ├─ launchOcrPreviewApp()        "launchOcrPreviewApp start..."（Category=OCRPREVIEW）
     ├─ launchGuideApp()             "launchGuideApp start..."（Category=GUIDE，首次开机/验证引导）
     ├─ install_system_app()         "install_system_app start..."（0x2f2920）
     │   ├─ 读 /etc/miniapp/resources/local_packages.json
     │   ├─ PMS 为空 → 全装；否则按 presetVersion / preset_app_installed 决定
     │   ├─ SystemApp/ForceUninstall 决策 → 卸载不再预置的 app
     │   ├─ 逐个 bootStrap->installApp()，批量间 hal-screen keep
     │   └─ sync PMS / sync filesystem → "System app installation completed"
     ├─ 读 /etc/miniapp/resources/local_packages.json 后再次 sync
     ├─ launchPreloadApp()           "launchPreloadApp start..."（props.Preload + ExcludePreloadSKU + SKU y02_1）
     └─ startup()                    "startup start..." → "startup check GUIDE" → "startup check HOME" → "startup finish..."
```

之后是 SecondaryStartup（0x2f78a0 起）：
```text
SecondaryStartup::initial(bool)（等二级分区挂载：ubus 消息 "SecondaryStartup"、/tmp/SecondaryStartupFlag）
 └─ install_preset_apps()（读 /oem/secondary/etc/miniapp/resources/local_packages.json，39 条）
     ├─ 版本比较 secondary_version；"Sync before/after update preset."
     ├─ 安装/更新到 /userdisk/secondary/miniapp/data/mini_app/pkg/
     ├─ TOP_PANEL："[SecondaryStartup/SettingPanel]No top panel app..." / initSettingPanel appId(%s)
     ├─ IM_PANEL："No IM panel app in local_packages.json, im not support."
     └─ ServiceStartup："[ServiceStartup]Try to start bootup service(%s, %s)"
```

### 6.2 PrimaryStartup::install_system_app（0x2f2920，size 4768）

字符串（设备 libfalcon.so 偏移）按代码顺序：

```text
install_system_app start...
system app installation process
PackageList                                   (0x87bb48)
[PrimaryStartup]Starting installation of %d system apps
[PrimaryStartup]Refreshing screen keep for app batch %d/%d
SystemApp / ForceUninstall                    (0x87bc40 / 0x87bc50)
[PrimaryStartup]Do not trigger uninstall when not preset app. appId(%s)
[PrimaryStartup]Starting uninstall preset app. appId(%s)
[PrimaryStartup]bootStrap uninstallApp failed...
[PrimaryStartup]App uninstalled successfully: %s
[PrimaryStartup]Installing app[%d/%d]: %s
[PrimaryStartup]bootStrap installApp failed. appId(%s) path(%s) ret:%d
[PrimaryStartup]App installed successfully: %s
[PrimaryStartup]Syncing package manager...
[PrimaryStartup]Syncing filesystem...
[PrimaryStartup]System app installation completed: %d apps processed
[PrimaryStartup]initial
/etc/miniapp/resources/local_packages.json     (0x87bfa8)
preset_app_installed                           (0x87c060)
[PrimaryStartup]PMS is empty, install.         (0x87bbxx)
no-version / [PrimaryStartup]presetVersion(%s) / [PrimaryStartup]local_packages.json(%s)
Sync before update preset. / Sync after update preset.
```

行为要点：
1. 读主预置清单（2 个包）；PMS 空 ⇒ 全装；否则比较 `presetVersion`/`preset_app_installed`，只对变化/新包安装。
2. 对"不再预置"的 app：只有当其 `SystemApp` 为真时才卸载（`ForceUninstall` 是清单里的强制卸载标记）；
   第三方 app 不会被误删（日志 "Do not trigger uninstall when not preset app"）。
3. 安装通过 `bootStrap->installApp()`（内部就是 PMS executeInstallPackage 的同一条路径）；主预置 app 装到主根 `/userdata/miniapp/...`，副分区预置由 SecondaryStartup 装到 `/userdisk/secondary/...`（§5.2 双根结构）。
4. 批量安装过程中调 hal-screen keep 防息屏；结束后 sync PMS 与文件系统。

### 6.3 各 launch* 函数

| 函数 | 地址/size | 作用 | 证据 |
|---|---|---|---|
| `PrimaryStartup::launchHomeApp` | 0x2f1900 / 1372 | 启动 Category=HOME 的 app（桌面） | 字符串 `launchHomeApp start/finish`、`[test_start_up_time] startup==home==start` |
| `PrimaryStartup::launchGuideApp` | 0x2f23c0 | 启动 GUIDE（首次开机验证引导 8080282888534774） | 字符串 `launchGuideApp start...`、`startup check GUIDE`、Category 列表 |
| `PrimaryStartup::launchOcrPreviewApp` | 0x2f1e60 | 启动 OCRPREVIEW | `launchOcrPreviewApp start...` |
| `PrimaryStartup::launchPreloadApp` | 0x2f48b0 / 2924 | 按 props.Preload 预载 app（排除 ExcludePreloadSKU 命中的 SKU） | `launchPreloadApp start/finish`、`Preload`/`ExcludePreloadSKU`/`y02_1` 字符串相邻 |
| `launchHomeApp` 内的 home 检查 | — | `startup check HOME` | 日志 |

### 6.4 Category → 启动时机映射（结合清单与实测日志）

`packages.json` / 两份预置清单里出现的 Category（去重后 40+ 个）。对开发者最重要的：

| Category | 含义/app | 启动方式与时机 | 证据 |
|---|---|---|---|
| `HOME` | 桌面（8080222437664451） | PrimaryStartup::launchHomeApp **最早启动**，之后 install_system_app 期间保持前台 | 日志 appId=2；字符串顺序 |
| `GUIDE` | 验证引导（8080282888534774） | launchGuideApp（桌面之后、装系统 app 之前）；首次开机才显示 | 字符串顺序 + startup check GUIDE |
| `OCRPREVIEW` | 取词预览 | launchOcrPreviewApp | 字符串 |
| `SCANTRANS` | 查词翻译（8080252464522508） | 启动日志里**最先** appCreated（appId=1），因为桌面依赖它做翻译；由桌面/预载逻辑拉起【推断】 | 日志实测 |
| `TOP_PANEL` | 下拉菜单（8080222501178405） | appId=3 在开机时创建；SecondaryStartup 的 SettingPanel/TopPanel 逻辑消费 | 日志 + 字符串 `[SecondaryStartup/SettingPanel]No top panel app…` |
| `SETTING` | 设置（8080272425914438） | appId=4 创建；by `getPackageByCategory("SETTING")` 按需拉起/预载【推断】 | 日志 + `getPackageIdByCategory` 符号 |
| `USER_CENTER` | 个人中心（8080282263329158） | appId=5 创建 | 日志 |
| `MEDIAPLAYER` | 播放器（8001650599023931） | 播放时按需拉起（Category 查表） | packages.json，无开机日志【推断】 |
| `RECORD_SERVICE` / `RECORD_SERVICES` | 录音服务（8001670668055425） | 作为 ServiceApp/后台 service，开机由 ServiceStartup 按 Bootup 拉起（录音服务有 services/record-service.js.bin） | 字符串 `[ServiceStartup]`；包内容 |
| `Youdao_IM` / `IM_PANEL_DICT` | 有道输入法 | SecondaryStartup IM_PANEL 逻辑；输入时拉起 | 字符串 `IM_PANEL` |
| `APPSTORE` / `USER_CENTER` / 其他 39 个 | 商店/学习类等 | 由桌面按 category 查询后按需 launchApp | 【推断】JS 侧 getPackagesByCategory |

**关键事实**：libfalcon 里只硬编码了少数 Category 字符串（GUIDE/HOME/TOP_PANEL/OCRPREVIEW/Preload 等）；
SETTING/SCANTRANS/MEDIAPLAYER/RECORD_SERVICE 等**没有**在原生字符串里出现 ⇒ 这些分类主要由 **JS 侧框架/桌面**
通过 JSAPI `getPackagesByCategory / getPackageInfo / launchApp` 消费【推断，证据：jsapi 符号与桌面 pm.js 日志
"pm name=… type=installed"】。所以"Category 什么时候拉起"是"桌面 app 的 JS 决定 + 原生只保证 HOME/GUIDE/TOP_PANEL/预载/service"。

### 6.5 page 参数规则（完整）

1. CLI：`miniapp_cli start <appid> <page>`，page 不带 `--`（§5.3 实测）。
2. page 对应 app 根下的模块文件：`<page>.js.bin`（或源码 `<page>.js`）。
3. 页面内的 page 名由 app.js 的 `App.meta.pages` 映射（hello：`{index:'index.js'}`；官方桌面有 70 个页面模块，
   命名如 `indexPage-<hash>.js.bin`、`BasePage-<hash>.js.bin`，由 app.js 的 bundle 映射表指向）。
4. 官方 app 的 page 命名带 hash（构建产物文件名），因此**对官方 app 用 CLI start 需要知道其内部 page 名**；
   对自制 app 建议用固定短名（`index`）。
5. 找不到 page 时的错误链（实测）：`fpath … .js.bin stat failed` → `.js stat failed` → `read jsfm file failed` →
   `ReferenceError: could not load module filename 'pages/xxx.js'`。

---

## 7. 最小可行包（开发者照抄即可）

### 7.1 目录树

```text
hello/                       # 源码目录（不直接安装）
├── manifest.json            # 必需
├── app.js                   # 源码（打包前编成 app.js.bin）
├── index.js                 # 源码（打包前编成 index.js.bin）
├── app_icon.png             # 可选（建议 128x128 PNG）
├── app.js.bin               # 编译产物（必需）
└── index.js.bin             # 编译产物（必需）

打包后 .amr 内只需要 4 个文件：
```

```text
hello.amr (ZIP)
├── manifest.json     336 B
├── app.js.bin       1288 B
├── index.js.bin     2665 B
└── app_icon.png      447 B   (128x128 PNG，可选)
```

（`sdk/templates/hello` 目录里还有 .js 源码，打包脚本默认把它们也塞进 amr——不影响运行，只是体积；
最小化时可只保留 4 个文件。**cert 里只要列实际存在的文件**，或者直接 `{}`。）

### 7.2 最小 manifest.json 模板（22 行，可直接用）

```json
{
  "appName": "X7 Hello",
  "version": "1.0.0",
  "appid": "8099000000000001",
  "icon": "app_icon.png",
  "quickjs": {
    "version": "20200705",
    "bigNum": false
  },
  "meta": {
    "otaVersion": "4.34.0"
  },
  "props": {
    "supportUnInstall": true,
    "addDesktop": {
      "y02_1_platform": false
    }
  },
  "cert": {}
}
```

规则：
- `appid` **必须是 16 位数字字符串**（官方全是 8 开头 16 位；用你自己的号段避免与系统冲突，如 8099…）。
- `version` 用 `X.Y.Z`；`icon` 指向包内真实文件；`cert` 可以 `{}`（§4）。
- `props.addDesktop.y02_1_platform=true` 才会在 X7 Pro 桌面出现图标；不影响 start。
- 不要加 `main`/`versionCode` 等字段（PMS 不认）。

### 7.3 字节级说明（hello 包，实测）

| 文件 | 大小 | md5 | 结构 |
|---|---|---|---|
| `manifest.json` | 336 B | `e5f6ebe397c9b43253e0bc9dc54e2117` | UTF-8 JSON 文本，首字节 `7b`(`{`)，无 BOM，2 空格缩进；cert 为 `{}` |
| `app.js.bin` | 1288 B | `1953b4972467845d3902a53036f587cc` | QuickJS 字节码（见下） |
| `index.js.bin` | 2665 B | `b8cc084fb9d013f7c2aae3906e257088` | QuickJS 字节码（见下） |
| `app_icon.png` | 447 B | `1a2f0ed1b5841397809a4d382a9512b0` | PNG，`89 50 4E 47 0D 0A 1A 0A` 签名，IHDR 128×128，8-bit RGBA |

**app.js.bin 的逐字节结构**（QuickJS BC 文件格式，用 `_tools/binlayout.py` + qjs_dumper 解析验证）：

```text
偏移 0        1 字节  01                    BC_VERSION = 1
偏移 1        leb128  26                    atom 表长度 = 38（0x26）
偏移 2..405   原子表  每个原子：leb128 (len<<1 | isWide) + 内容
   原子 0：80 01 → 128 → len=64、非 wide → "C:\Users\...\sdk\templates\hello\app.js"
           （qjsc 记录的是编译时传入的路径；用相对文件名编译可得到 "app.js"）
   原子 1..：BasePage / App / $falcon / Page / onLaunch / onShow / onHide / onDestroy /
             index.js / pages / styles / lessPaths / style / options / otaVersion /
             supportUnInstall / y02_1_platform / addDesktop / props / x7hello / 1.0.0 /
             version / isSingleJsBundle / __AppClazz / __loadModuleDefault / useDefaultBasePageClass …
偏移 406      1 字节  0F                    BC_TAG_MODULE=15（根对象是 ES module）
偏移 407      leb128  A2 03 → 418 → >>1=209，即用户原子 #0 = 上面的路径（模块名）
之后          序列化的模块对象：req_modules=[]、exports=[]、imports=[]、根函数字节码
              （qjs_dumper 解析：args=0 vars=4 cpool=7、字节码 262 字节、
                含 5 个子函数：BasePage 构造、App 构造、onLaunch、__loadModuleDefault 等）
总长 1288 B（序列化对象直到文件尾，无尾部附加数据）
```

**index.js.bin 的逐字节结构**：

```text
偏移 0        01                 BC_VERSION
偏移 1        62                 atom 表长度 = 98
偏移 2..904    原子表（含宽字符串，isWide=1 的原子是 UTF-16LE；含样式键 width/height/
              backgroundColor/fontSize/color/borderRadius/padding…以及 IndexPage/HelloComponent）
偏移 905      0F                 BC_TAG_MODULE
模块对象：name = 原子 #0（路径）；exports 中有一条 LOCAL 导出，导出名 = predef atom #22
          （QuickJS 预定义 `@default` 原子）→ default export = IndexPage 页面类
总长 2665 B
```

**manifest.json 内嵌的 cert**：模板里是空表 `{}`，打包脚本 `sdk/x7sdk/amr.py` 的 `build_cert()` 默认会生成
“除 manifest.json 外全部文件”的 {size, md5} 表（用 `build --no-cert` 则保持原样）。
lead 用空 cert 的 hello 包在真机 install/start/capture 全部成功【实测·lead】（§4.3）——这同时证明 cert 缺失/空表会跳过校验（§4.4）。

### 7.4 从源码到 .amr 的构建命令

方式 A：SDK（推荐）

```powershell
cd sdk
python -m x7sdk.cli build templates\hello -o ..\_out\hello.amr   # 递归 .js -> .js.bin，再 zip + cert
python -m x7sdk.cli install ..\_out\hello.amr                    # push + miniapp_cli install
python -m x7sdk.cli start                                        # start 模板 appid + index
python -m x7sdk.cli shot ..\_out\hello.png                        # 唤醒屏幕 + capture + pull
```

方式 B：手工（理解原理用）

```powershell
# 1) 编译 JS 为 QuickJS 字节码（-m 表示 ES module）
sdk\tools\qjsc.exe -m -c -o app.tmp.c app.js
#    从 app.tmp.c 中提取最后一个 const uint8_t 数组、断言首字节 0x01，写成 app.js.bin
#    （sdk/x7sdk/qjs.py:compile_js 已实现；或参考 S7pro host_tools/build_amr.py）
# 2) 生成 cert（除 manifest.json 外全部文件；也可直接置空）
# 3) zip 打包（manifest.json 放第一个条目，deflate）
python - <<'PY'
import zipfile, json, hashlib, os
files = ["manifest.json","app.js.bin","index.js.bin","app_icon.png"]
cert = {}
for f in files[1:]:
    d = open(f,'rb').read(); cert[f] = {"size": len(d), "md5": hashlib.md5(d).hexdigest()}
mf = json.load(open("manifest.json"))
mf["cert"] = cert
with zipfile.ZipFile("hello.amr","w",zipfile.ZIP_DEFLATED) as z:
    z.writestr("manifest.json", json.dumps(mf, ensure_ascii=False, indent=2))
    for f in files[1:]: z.write(f, f)
PY
```

设备侧安装/启动/截图：

```powershell
.adb.exe push ..\_out\hello.amr /userdata/tmp_x7/
.adb.exe shell "miniapp_cli install /userdata/tmp_x7/hello.amr"     # {"appid":"...","ret":0}
.adb.exe shell "miniapp_cli start 8099000000000001 index"            # page 不带 --
.adb.exe shell "hal-screen on; hal-screen set 80; hal-screen keep"   # 防黑屏
.adb.exe shell "miniapp_cli capture /tmp/x7shot.png"
.adb.exe pull /tmp/x7shot.png ..\_out\hello.png
```

### 7.5 验收 checklist

- [ ] `miniapp_cli install` 返回 ret=0，`/userdisk/secondary/miniapp/data/mini_app/pkg/<appid>/a/` 有 4 个文件。
- [ ] packages.json 出现该 appid（name/version/installPath 正确）。
- [ ] `miniapp_cli start <appid> index` 日志出现 `PageLifecycle->onStart` 与 `AppLifecycle->appResumed`。
- [ ] capture 的 PNG 不是全黑（1747B 是黑屏；先 hal-screen）。
- [ ] 卸载：`miniapp_cli uninstall <appid>` → ret=0，目录与清单条目消失。

### 7.6 自制 app 的 App/Page 契约（写错就黑屏的经验，来自实测）

- `app.js`：`class App extends $falcon.App`；`onLaunch(o){ super.onLaunch(o); $falcon.useDefaultBasePageClass(BasePage) }`；
  然后设 `App.meta = { pages:{index:'index.js'}, options:{style:{lessPaths:['styles']}}, meta:{name,version}, props }`；
  `$falcon.__AppClazz = App`；实现 `$falcon.__loadModuleDefault = async function(pageName){ … await import('./'+pageName+'.js') … }`。
- `index.js`：`class IndexPage extends $falcon.Page { onLoad(query){ super.onLoad(query); this.setRootComponent(HelloComponent) } … }`；
  **default export 必须是这个 Page 类**，不能是裸组件对象（裸对象 → 页面 onStart 正常但全屏黑）。
- Vue 组件对象需补齐 `_compiled=true / _withStripped=true / staticRenderFns=[] / _scopeId / themes / style / __file`。
- render 用 `_c/_vm.$createElement`，标签是 `div/text/img/scroller` 等 Falcon 原生组件；**样式必须内联 `style:{...}`**。
- 详见 `docs/08-toolchain-and-workflow.md` 与 `sdk/README.md`。

---

## 8. 用 .js 源码代替 .js.bin 行不行？

### 8.1 结论

**结论：不能。** 用 `.js` 源码代替 `.js.bin` 不是受支持的交付形态：官方包、SDK、构建链全部只产/只收 `.js.bin`；
即使 loader 存在源码回退分支，也未在 X7 Pro 上验证过，不能作为依赖。正确做法是：
源码 `.js` → `qjsc -m` 编译 `.js.bin` → 只把 `.js.bin` 打进 .amr（源码可选保留，但不参与运行）。【实测：官方包 0 个 .js；推断：X7 纯源码包未验证】

### 8.2 证据链

1. **官方包实测统计**：三个官方样本里 JS 文件 100% 是 `*.js.bin`（桌面 70、设置 164、下拉面板 10），
   **没有任何 `*.js` 源码文件**（zipfile 条目统计，§2.1）。
2. **字节码格式证据**：`app.js.bin` 首字节 `0x01` = QuickJS BC_VERSION，随后是 atom 表 + `BC_TAG_MODULE`（§7.3）。
   这是 QuickJS 的 `JS_WriteObject` 序列化字节码；加载时必须走 `JS_ReadObject`（而不是 `JS_Eval`）。
3. **加载器行为（X7 实测日志）**：页面模块查找顺序是 `<path>.js.bin` → `<path>.js`
   （日志逐字 `fpath(...--index.js.bin) stat failed, errno 2.` 后跟 `fpath(...--index.js) stat failed`），
   说明 loader **优先吃字节码**，源码路径只是后备。
4. **S7 Pro 文档记载（X7 需实测确认）**：`S7pro\youdao-dictpen-s7pro-guide-main\docs\falcon_quickjs_module_loader_and_bytecode_protocol.md`
   描述 `evalJSModule`：先探测 `full_path+".bin"` → `JS_ReadObject(JS_READ_OBJ_BYTECODE)`；
   若 .bin 不存在 → 读文本 → `JS_Eval(str, len, mod_name, JS_EVAL_TYPE_MODULE|JS_EVAL_FLAG_COMPILE_ONLY)`。
   即存在源码 fallback，但依赖"读文本 + 完整 QuickJS 源码编译"，且模块名/沙箱路径必须符合 loader 规则。
5. **未实测项**：我构造了纯源码包 `_re/testpkg/out/probe_srcjs.amr`（只有 `app.js`/`pages/index.js`，无 .bin，cert `{}`），
   但设备后来进入"禁止变更设备状态"阶段，**没有在 X7 Pro 上安装验证**。因此"X7 上纯 .js 一定不能跑"仍属【推断】，
   而"官方/生产必须用 .js.bin"是实测事实。

### 8.3 为什么即使能跑也不要依赖源码

- 设备端 QuickJS 版本固定为 2020-07-05，源码会被设备侧即时编译，启动变慢、内存占用高。
- loader 对模块名/路径有沙箱检查（S7 文档：绝对路径必须以 app 目录为前缀；非法路径直接 ReferenceError），
  纯源码时模块名由 `JS_Eval` 的 `mod_name` 决定，行为更难预测。
- 官方工具链/OTA 校验/预置包全部围绕 .js.bin 设计；用源码等于走非支持路径。

### 8.4 若要在设备上验证（设备空闲时执行，可回滚）

```powershell
# 1) 构造纯源码包（已有 _re/testpkg/out/probe_srcjs.amr，manifest cert={}）
.adb.exe push _re\testpkg\out\probe_srcjs.amr /userdata/tmp_x7/
.adb.exe shell "miniapp_cli install /userdata/tmp_x7/probe_srcjs.amr"      # 预期 ret=0
.adb.exe shell "miniapp_cli start 8000000000000001 index"                  # 预期 ret=0
# 2) 看日志是否出现 "read jsfm file failed ... .js" 之后的模块加载成功/失败
.adb.exe shell "tail -n 200 /userdata/applog/DictPen_*.log"
# 3) 清理（只删自己的测试）
.adb.exe shell "miniapp_cli uninstall 8000000000000001"
.adb.exe shell "rm -rf /userdata/tmp_x7/pkg_install /userdata/tmp_x7/probe_srcjs.amr"
```

判定：若日志出现 `ReferenceError: could not load module filename` 或页面黑屏 ⇒ 源码不可用（保守结论成立）；
若真的渲染成功 ⇒ 说明 fallback 生效，但仍属非支持用法，不建议生产使用。

---

## 9. 命令速查卡

```powershell
# —— 只读侦察 ——
.adb.exe shell "ls -l /etc/miniapp/resources/presetpkgs /oem/secondary/etc/miniapp/resources/presetpkgs"
.adb.exe shell "cat /etc/miniapp/resources/local_packages.json"
.adb.exe shell "cat /userdata/miniapp/data/mini_app/pkg/packages.json"
.adb.exe shell "ls -l /userdisk/secondary/miniapp/data/mini_app/pkg | head"
.adb.exe pull /userdata/miniapp/data/mini_app/pkg/packages.json _re\packages_now.json

# —— 拉包/解包 ——
.adb.exe pull /oem/secondary/etc/miniapp/resources/presetpkgs/8080272425914438.amr _re\amr\
python -m zipfile -l _re\amr\8080272425914438.amr

# —— 安装/启动/截图/卸载 ——
.adb.exe push _out\hello.amr /userdata/tmp_x7/
.adb.exe shell "miniapp_cli install /userdata/tmp_x7/hello.amr"
.adb.exe shell "miniapp_cli start 8099000000000001 index"
.adb.exe shell "hal-screen on; hal-screen set 80; hal-screen keep"
.adb.exe shell "miniapp_cli capture /tmp/x7shot.png"
.adb.exe pull /tmp/x7shot.png _out\hello.png
.adb.exe shell "miniapp_cli uninstall 8099000000000001"

# —— 调试接口探活 ——
.adb.exe shell "miniapp_cli memoryUsage"          # socket 是否活着（挂掉时只打印 Error connect 且 exit 0）
.adb.exe shell "miniapp_cli memoryApp 8099000000000001"
.adb.exe shell "miniapp_cli debugApp 8099000000000001"
.adb.exe shell "miniapp_cli startService 8001670668055425 record-service"
```

---

## 10. 清理方式与设备安全红线

**红线**（本次逆向全程遵守）：不删除、不覆盖、不 chmod 设备上任何系统文件；所有写操作只发生在我们自建的
`/userdata/tmp_x7/` 目录与"安装自制 app"（这些 app 有自己的 appid，可卸载干净）。

清理残留（按需执行，只删自己创建的东西）：

```powershell
# 1) 卸载自制测试 app（会删除 /userdisk/secondary/.../pkg/<appid>/ 并从 packages.json 移除）
.adb.exe shell "miniapp_cli uninstall 8000000000000001"   # 我的探针包（若仍安装）
.adb.exe shell "miniapp_cli uninstall 8099000000000001"   # lead 的 hello 包（如仍安装）

# 2) 删除 push 到设备的测试包与目录（我自己的子目录，不动别人文件）
.adb.exe shell "rm -rf /userdata/tmp_x7/pkg_install"
.adb.exe shell "rm -f /userdata/tmp_x7/hello.amr /userdata/tmp_x7/probe_*.amr"

# 3) 本地临时产物可直接删：_re/testpkg/out/、_tools/*.py 等（不在设备上，无风险）
```

注意：`/userdata/tmp_x7/` 下可能还有其他人创建的测试文件（如 `boot/`、`hello.amr` 等），**不要 rm -rf 整个目录**，
只删除本文列出的自建文件/子目录。

---

## 11. 附录 A：证据索引

### 11.1 设备路径

| 路径 | 内容 |
|---|---|
| `/etc/miniapp/resources/local_packages.json` | 主预置清单（2 条） |
| `/etc/miniapp/resources/local_packages_thirdparty.json` | 第三方预置清单（8 条） |
| `/oem/secondary/etc/miniapp/resources/local_packages.json` | 副分区预置清单（39 条） |
| `/etc/miniapp/resources/presetpkgs/*.amr` | 主预置包（2 个） |
| `/oem/secondary/etc/miniapp/resources/presetpkgs/*.amr` | 副预置包（39 个） |
| `/userdata/miniapp/data/mini_app/pkg/packages.json` | 已安装数据库（唯一） |
| `/userdisk/secondary/miniapp/data/mini_app/pkg/<appid>/{a,b,data}/` | 实际安装目录 |
| `/etc/miniapp/resources/framework/` | $falcon 框架字节码 |
| `/var/run/miniapp-dbg.socket` | miniapp_cli 调试 socket |
| `/userdata/applog/DictPen_*.log` | miniapp 运行日志（含 PMS/FalconStack） |

### 11.2 libfalcon.so 关键符号/地址

| 符号/字符串 | 地址 | 用途 |
|---|---|---|
| `IotPackageManager::verifyAmrContent` | 0x63a080 (size 1388) | cert 校验（§4.1） |
| `IotPackageManager::executeInstallPackage` | 0x63ff90 (size 3700) | 安装主流程（§5.2） |
| 调用 verifyAmrContent 处 | 0x6405d8（PLT 0x286aa0） | cert 校验调用点 |
| `PrimaryStartup::install_system_app` | 0x2f2920 (size 4768) | 主预置安装（§6.2） |
| `PrimaryStartup::initial` | 0x2f3bc0 | 启动主流程 |
| `PrimaryStartup::launchHomeApp` | 0x2f1900 | 启动 HOME |
| `PrimaryStartup::launchGuideApp` | 0x2f23c0 | 启动 GUIDE |
| `PrimaryStartup::launchOcrPreviewApp` | 0x2f1e60 | 启动 OCRPREVIEW |
| `PrimaryStartup::launchPreloadApp` | 0x2f48b0 | 预载 app |
| `SecondaryStartup::install_preset_apps` | 0x2f78a0 | 副预置安装（§6.4） |
| `chrpathSoFiles` | 0x63d710 | libs 的 RPATH 处理 |
| `patchelf_rpath_deps` | 0x6508a0 | RPATH 依赖改写 |
| `verifyPackageInstallPath` | 0x154b8c | 安装路径槽位校验 |
| `DbgCmdViews::setDebugApp/setDebugService` | 0x1babe8 / 0x1bac10 | debug 命令（§5.5） |
| `PkgUploadViews::install/uninstall/start/startService` | 0x1bad39/… | CLI 命令路由 |
| `ServiceStack::startService` | 0x001c19c7 附近 | service 启动 |

### 11.3 本地证据文件

- `_re/dis/verifyAmrContent.dis.txt`、`_re/dis/executeInstallPackage.dis.txt`：cert/安装流程反汇编（UTF-16LE）。
- `_re/dis/install_system_app.dis.txt`、`_re/dis/install_preset_apps.dis.txt`：启动安装函数反汇编（UTF-16LE）。
- `_re/dis/plt_stubs.json`、`_re/dis/bl_xrefs.txt`：PLT/调用点。
- `_re/strings/libfalcon_so.strings.txt`：PMS 全套字符串（0x8aaad8–0x8ab7xx）。
- `_re/amr/manifests/*.manifest.json`：三个样本 manifest。
- `_re/packages_dev_before.json` / `_re/packages_dev_after_install1.json`：安装前后 packages.json 快照。
- `_re/decomp/home/indexPage-b6434364.js:5717-5747`：主题→平台键映射。
- `sdk/templates/hello/`：最小包源码/产物；`sdk/x7sdk/amr.py`、`qjs.py`、`deploy.py`：打包/部署实现。

## 12. 附录 B：本文档未完成/未实测清单（后续可补）

1. 错误 cert 变体（md5 错、size 错、缺文件、cert 只列部分）的**真机**安装结果——目前只有静态分支推断（§4.4）。
2. 纯 `.js` 源码包在 X7 上能否加载运行（§8.4 实验步骤已备好，未执行）。
3. debugApp 的具体调试协议（端口/WebSocket 消息格式）与 startService 的返回语义。
4. A/B 槽切换（重装同一版本/升级时是否换槽、b 标志何时翻转）。
5. `local_packages_thirdparty.json` 的真实消费者。
6. `executeInstallPackage` 返回的 `ret` 错误码与 libfalcon 枚举值的精确映射。
