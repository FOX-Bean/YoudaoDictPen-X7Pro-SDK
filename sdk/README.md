# X7 Pro Falcon MiniApp SDK

有道词典笔 **X7 Pro**（Rockchip RK3562 / aarch64 / Linux 5.10.160 / Buildroot）的第三方小程序开发套件。
本 SDK 全部结论来自真机逆向与实测，不依赖任何官方未公开文档。

```
sdk/
├── x7sdk/                  Python 包（构建 / 安装 / 启动 / 截图 / 反编译）
│   ├── config.py           adb 定位、shell/pull/push 封装
│   ├── qjs.py              .js -> .js.bin 编译（qjsc 2020-07-05）+ 反编译/反汇编/结构 dump
│   ├── amr.py              .amr 打包/解包（zip + manifest cert 表）
│   ├── deploy.py           真机安装/启动/截图/日志/屏幕唤醒/调试通道自愈
│   └── cli.py              命令行入口
├── tools/                  qjsc.exe + qjs_dumper.py + qjs_disasm.py + falcon_qjs_decompiler.py ...
│   ├── x7_adb_autostart_enable.py / x7_adb_autostart_restore.py  Windows 本机：启用/恢复 ADB 开机自启
│   ├── enable_adb_on_boot.sh  可选：设备端 shell 版 ADB 自启（改 skip_login.sh，带备份）
│   ├── x7_scan_off.sh / x7_scan_grab.pl   EVIOCGRAB 真关/恢复笔头扫描
│   ├── x7_boot_assets.sh      开机 logo/动画 bind mount + reload 重放
│   └── make_boot_bmp.py       横屏 936×280 → 936×288 BGRA 裸 buffer
└── templates/
    ├── hello/              最小可运行模板（已验证可在真机渲染）
    ├── island/             灵动岛浮层（已验证）
    └── sysinfo/            设备信息探针：SN/API/电源键实测（已验证）
```

## 0. 环境

* adb 在仓库根目录（`..\adb.exe`），设备已 root，`adb shell` 即 uid 0。
* Python 3.10+（无需第三方依赖）。
* Windows / Linux / macOS 均可，只要 adb 能在 PATH 或仓库根。

```bash
cd sdk
python -m x7sdk.cli toolchain      # 自检 qjsc 与反编译脚本是否就位
```

## 1. 五分钟跑起来

```bash
cd sdk

# 1) 构建：把 templates/hello 里的每个 .js 编成 .js.bin，再打成 .amr
python -m x7sdk.cli build templates/hello -o ../_out/hello.amr

# 2) 安装（会自动 push 到 /userdata/tmp_x7 再 miniapp_cli install）
python -m x7sdk.cli install ../_out/hello.amr

# 3) 启动（x7sdk 这层用 --page；底层 miniapp_cli 才是位置参数）
python -m x7sdk.cli start 8099000000000001 --page index

# 4) 截图（会先 hal-screen on 唤醒屏幕，否则抓到全黑图）
python -m x7sdk.cli shot ../_out/hello.png
```

正常的话你会看到一张 936x280 的深色界面（产物可存到 `../_out/`）。

## 2. 一个包必须有什么

```
hello/
├── manifest.json     包元数据（appid / version / quickjs 版本 / props）
├── app.js            全局入口：class App extends $falcon.App
├── index.js          页面入口：class Page extends $falcon.Page
└── app_icon.png      图标（桌面/应用列表用）
```

构建后会变成 `manifest.json + app.js.bin + index.js.bin + app_icon.png`（原 `.js` 不进包）。

### manifest.json 关键字段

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

* `appid`：任意 16 位十进制即可（不要和系统包冲突；系统包见 `../docs/02-package-format-and-install.md`）。
* `quickjs.version` 必须是 `20200705`，与设备 QuickJS 引擎一致，否则字节码反序列化失败。
* `props.addDesktop.<platform>_platform`：是否允许在桌面生成图标；X7 Pro 的 platform 名是 **`y02_1`**（原生库目录 `libs/arm64-y02_1/`）。
* `cert`：`.amr` 内的文件校验表。**实测空表也能安装并运行**（`{"appid":...,"ret":0}`），构建工具默认会生成正确的表。

## 3. 应用与页面契约（写错就是黑屏）

```js
// app.js
class BasePage extends $falcon.Page {}
class App extends $falcon.App {
  onLaunch(o) {
    super.onLaunch(o);
    $falcon.useDefaultBasePageClass(BasePage);
  }
}
App.meta = { pages: { index: "index.js" } };
$falcon.__AppClazz = App;
$falcon.__loadModuleDefault = async function (name) {
  if (App.__pages && App.__pages[name]) return App.__pages[name];
  return (await import("./" + name + ".js")).default;
};
```

```js
// index.js  —— 注意 default export 是 Page 子类，不是组件！
class IndexPage extends $falcon.Page {
  onLoad(query) {
    super.onLoad(query);
    this.setRootComponent(HelloComponent);   // ← 唯一入口，漏了 = 全屏黑
  }
  onShow() { super.onShow(); }
  onHide() { super.onHide(); }
  onUnload() { super.onUnload(); }
}
export default IndexPage;
```

组件对象：

```js
const HelloComponent = {
  name: "HelloComponent",
  data() { return { count: 0 }; },
  methods: { tap() { this.count++; } },
  render() {
    const _vm = this, _h = _vm.$createElement, _c = _vm._self._c || _h;
    return _c("div", { style: S.page }, [
      _c("text", { style: S.title }, [_vm._v("Hello")]),
      _c("text", { style: S.btn, on: { click: _vm.tap } }, [_vm._v("+1")])
    ]);
  }
};
HelloComponent._withStripped = true;
HelloComponent._compiled = true;
HelloComponent.staticRenderFns = [];
HelloComponent._scopeId = "data-v-584d7000";
HelloComponent.themes = {};
HelloComponent.style = {};
```

### 三条硬规则

1. **样式必须内联**。`_c('text',{style:{...}})` 有效；`_c('text',{staticClass:'title'})` + 组件 `style` 类名映射表 **运行时不生效**（`miniapp_cli memoryApp` 里该节点 `size(style)=0`）。类名映射只在官方 .vue 工具链编译期被内联。
2. **只有 flex 布局**，默认 `display:flex; flex-direction:column`。
3. 标签是 Falcon 原生组件（`div / text / img / scroller / video / edittext ...`），不是 HTML 标签。

### 裸导入（`import systemInfo from "systemInfo"`）如何编译

QuickJS 2020-07-05 的 `qjsc` 把模块名当**文件名**，不会自动补 `.js`。`x7sdk.qjs.compile_js` 会：

1. 正则扫描源码里的裸导入；
2. 在临时目录为每个模块写一个**无扩展名**的空 stub（`export default {};`）；
3. 以该临时目录为 cwd 调用 `qjsc`；
4. 从生成的 C 中取**最后一个**字节码数组（主模块；stub 数组在前）。

所以 stub 不会进包，`import systemInfo/global/buttonEvent` 可以直接编译。这一步是 2026-12-07 修复的；`templates/sysinfo` 依赖它。

## 4. 命令行一览

```bash
python -m x7sdk.cli build    <dir> [-o out.amr] [--no-cert]
python -m x7sdk.cli install  <amr> [--appid X] [--page p] [--no-start]
python -m x7sdk.cli start    <appid> [--page p]
python -m x7sdk.cli uninstall <appid>
python -m x7sdk.cli shot     [out.png]
python -m x7sdk.cli screen   [state|on|keep]
python -m x7sdk.cli log      [-n 40] [-g 正则]
python -m x7sdk.cli unpack   <amr> <dir>
python -m x7sdk.cli decompile <file.js.bin|dir> [-o out]
python -m x7sdk.cli disasm   <file.js.bin>
python -m x7sdk.cli toolchain
```

## 4.1 设备维护脚本（不经过 x7sdk）

```bash
# 部署
adb push tools/x7_scan_grab.pl tools/x7_scan_off.sh tools/x7_boot_assets.sh /userdata/tmp_x7/

# 关/开笔头扫描（EVIOCGRAB，可逆）
adb shell "sh /userdata/tmp_x7/x7_scan_off.sh start"
adb shell "sh /userdata/tmp_x7/x7_scan_off.sh status"
adb shell "sh /userdata/tmp_x7/x7_scan_off.sh stop"

# 开机图：先生成 1,078,272 B 的 BGRA 文件，再 bind + reload
python tools/make_boot_bmp.py logo.png -o out/youdao_startup_logo.bmp
adb push out /userdata/tmp_x7/boot_assets
adb shell "sh /userdata/tmp_x7/x7_boot_assets.sh install /userdata/tmp_x7/boot_assets"
adb shell "sh /userdata/tmp_x7/x7_boot_assets.sh reload"
adb shell "sh /userdata/tmp_x7/x7_boot_assets.sh uninstall"

# ADB 开机自启（Windows 本机运行，自动找 adb；restore 默认会断开当前 ADB）
python tools/x7_adb_autostart_enable.py
python tools/x7_adb_autostart_restore.py --keep-current
```

细节、限制与实测记录见 `../docs/14-pen-scan-led-boot-and-startup.md` 与 `../docs/15-safe-persistence-ab-slots.md`。**不要用 app 的 `global.execShell` 启动这些常驻脚本**：execShell 返回后会清理后台进程。

## 5. 故障排查

| 现象 | 原因 | 处理 |
|---|---|---|
| 屏幕全黑，但日志有 `PageLifecycle->onStart` | 页面没调 `setRootComponent` | 见 §3 |
| 文字/背景不显示 | 用了 `staticClass` 而不是内联 `style` | 见 §3 硬规则 1 |
| `miniapp_cli` 全部命令 `Error connect`，退出码却是 0 | 调试 socket 成了孤儿 inode | `kill -9 $(pidof miniapp)`，等 20s；或 `deploy.ensure_cli()` |
| 截图全黑（1747 字节 PNG） | 屏幕已休眠 | `hal-screen on` + `hal-screen set 80`；`deploy.capture()` 已自动做 |
| `ReferenceError: could not load module filename '--index.js'` | `start` 页码参数写法错 | 用 `--page index`（`start <appid> --page <page>`） |
| 安装后桌面没图标 | `props.addDesktop.y02_1_platform` 为 false | 置 true，或直接 `miniapp_cli start` |
| 启动报 `libs/ is not a directory` | 包内没有 `libs/` | 无害；需要原生库时放 `libs/arm64-y02_1/*.so` |

## 6. 反编译已有包（学习官方 app 怎么写）

```bash
# 解包
python -m x7sdk.cli unpack ../device-reference/bytecode/demo_record.amr ../_out/demo_record

# 反编译整个目录（输出可读 JS，但不是 100% 精确，语义要用 disasm 核对）
python -m x7sdk.cli decompile ../_out/demo_record -o ../_out/demo_record_js

# 单文件反汇编（指令级）
python -m x7sdk.cli disasm ../_out/demo_record/index.js.bin
```

> 反编译器的已知缺陷：三元表达式 / 短路求值会被错误重建，函数体偶尔丢失。判断精确语义请以 `disasm` 为准。

## 7. 文档索引

| 文档 | 内容 |
|---|---|
| `../docs/01-system-overview.md` | 设备与系统总览、启动链路、逆向方法论 |
| `../docs/02-package-format-and-install.md` | .amr 结构、manifest schema、安装/启动/卸载全流程 |
| `../docs/03-desktop-and-card-system.md` | 桌面结构、主题、卡片、如何做"灵动岛" |
| `../docs/04-jsapi-reference.md` | QuickJS/Falcon JS API 参考 |
| `../docs/05-keys-power-and-display.md` | 按键、电源、屏幕状态机 |
| `../docs/06-boot-animation.md` | 开机动画管线与替换方法 |
| `../docs/07-native-hal-and-tools.md` | hal-* 工具、设备节点、ubus、守护进程 |
| `../docs/10-developer-guide.md` | 从零到上架：完整开发指南 |
| `../docs/13-device-info-power-and-miniapp.md` | 序列号、电源键、关机重启、ADB 重启失联与恢复 |
| `../docs/14-pen-scan-led-boot-and-startup.md` | 笔头扫描禁用、扫描灯、开机 logo/动画替换、开机流程 |
| `../docs/15-safe-persistence-ab-slots.md` | ADB 自启的安全边界、A/B rootfs 首帧替换方案与风险 |
