# 10 · 开发者指南：从 0 到第一个能上桌面的 app

> 目标读者：拿到 X7 Pro、想给它写应用的人。本文假定你已经能 `adb shell` 并以 root 身份操作（见 docs/01）。
> 配套代码：`sdk/templates/hello`（计数器，已验证）、`sdk/templates/island`（浮层，已验证）。全部命令实测跑通。

---

## 1. 五分钟跑通

```powershell
cd C:\Users\Administrator\Desktop\System\sdk
python -m x7sdk.cli build templates\hello -o ..\_out\hello.amr
python -m x7sdk.cli install ..\_out\hello.amr --start
python -m x7sdk.cli shot ..\_out\hello.png
```

预期：`_out/hello.png` 出现深色界面 + 绿色"点我 +1"按钮 + 数字 0。

如果黑屏，直接跳到 §8 排错表。

---

## 2. 一个 app 的最小构成

```
hello/
├─ manifest.json     元数据（appid/名称/图标/quickjs 版本/props）
├─ app.js            App 类（meta：页面表、样式表、服务表）
├─ index.js          页面（Page 类 + Vue 组件）
└─ app_icon.png      128x128 PNG
```

打包后：

```
manifest.json
app.js.bin       ← app.js 编译产物
index.js.bin     ← index.js 编译产物
app_icon.png
```

---

## 3. app.js：App 类

```js
class BasePage extends $falcon.Page {}

class App extends $falcon.App {
  onLaunch(options) {
    super.onLaunch(options);
    $falcon.useDefaultBasePageClass(BasePage);   // 注册默认 Page 基类（必须）
  }
  onShow()    { super.onShow(); }
  onHide()    { super.onHide(); }
  onDestroy() { super.onDestroy(); }
}

App.meta = {
  name: "X7 Hello",
  version: "1.0.0",
  isSingleJsBundle: false,          // 多包模式：页面按需 import
  pages: { index: "index.js" },     // 页面名 → 模块文件
  options: { style: { lessPaths: [] } },
  services: {},                      // 可选：后台服务
  meta: { otaVersion: "4.34.0" },
  props: { supportUnInstall: true, addDesktop: { y02_1_platform: true } }
};

$falcon.__AppClazz = App;

// 框架按页面名加载页面模块（框架源码就是这么调的，必须实现）
$falcon.__loadModuleDefault = async function (name) {
  if (App.__pages && App.__pages[name]) return App.__pages[name];
  try {
    return (await import("./" + name + ".js")).default;
  } catch (e) {
    console.log(e.message, e.stack);
  }
};
```

**为什么要有 `__loadModuleDefault`**：Falcon 的 `loadPage` 不直接 `import`，而是回调这个函数。
不实现它 → 页面永远加载不出来（表现为「点了图标没反应」或「白屏但进程活着」）。

**isSingleJsBundle**：
- `false`（推荐）：入口极小、页面按需加载、冷启动 200~350ms、常驻 1.8~3.2MB。
- `true`：所有页面打进一个 app.js.bin，冷启动 1000~1500ms、常驻 4.5~8MB。

---

## 4. index.js：页面 = Page 类 + Vue 组件

这是整个开发里**最容易踩雷**的地方。Falcon 的页面模块 default export **不是一个 Vue 组件**，
而是一个 `$falcon.Page` 子类，组件要通过 `this.setRootComponent()` 交上去。

```js
// 1) 先写组件（纯 Vue 对象）
const HelloComponent = {
  name: "HelloComponent",
  data() { return { count: 0, message: "Hello X7 Pro" }; },
  methods: {
    tap() { this.count = this.count + 1; }
  },
  render() {
    const _vm = this, _h = _vm.$createElement, _c = _vm._self._c || _h;
    return _c("div", { style: S.wrap }, [
      _c("text", { style: S.title }, [_vm._v(_vm.message)]),
      _c("text", { style: S.num },   [_vm._v(_vm._s(_vm.count))]),
      _c("text", { style: S.btn, on: { click: _vm.tap } }, [_vm._v("点我 +1")])
    ]);
  }
};
HelloComponent._compiled = true;
HelloComponent.staticRenderFns = [];
HelloComponent._scopeId = "data-v-584d7000";

// 2) 再写页面类（default export 的是它！）
class IndexPage extends $falcon.Page {
  onLoad(query) {
    super.onLoad(query);
    this.setRootComponent(HelloComponent);   // ← 唯一把组件挂上去的方式
  }
  onShow()   { super.onShow(); }
  onHide()   { super.onHide(); }
  onUnload() { super.onUnload(); }
}
export default IndexPage;
```

### 4.1 生命周期（框架源码顺序，实测一致）

```
FalconApp::loadPage
  → JSFM loadPage
    → await __loadModuleDefault(pageName)          // 你实现的
    → new Page()                                   // 你的 Page 类
    → page.$pageName / $pageId / $app / $falcon    // 注入
    → page.onLoad(query)                           // ★ 早于 Vue 实例化，不能用 this.$root
    → beforeVueInstantiate(Vue)
    → page.$root = new Vue({ ...component })       // 你的组件在这里才存在
    → $mount("#root")
    → page.onShow(query)                           // 这里才能用 this.$root.setData()
```

- `onLoad` 里**只能**做数据准备和 `setRootComponent`，不能碰 DOM/this.$root。
- `onShow` 每次页面回到前台都会调；`onLoad` 只第一次。
- 返回上一页不重跑 `onLoad`。

---

## 5. 样式：必须内联（本机第一大坑）

**Falcon 运行时不会解析 `staticClass`**。你写：

```js
_c("text", { staticClass: "title" }, [...])   // ❌ 不会应用组件 style 表里的 .title
```

结果是：节点建出来了、文字也在，但 `size(style)=0` → 用默认字号+默认颜色（黑字）→ 深色背景上看就是**全屏黑**。
（用 `miniapp_cli memoryApp` 能直接看到 `size(style)=0`，这是最快的诊断信号。）

正确写法 —— 全部内联：

```js
const S = {
  wrap:  { width: "100%", height: "100%", backgroundColor: "#0B1220",
           paddingLeft: "24px", paddingTop: "20px", flexDirection: "column" },
  title: { fontSize: "30px", color: "#FFFFFF" },
  btn:   { marginTop: "16px", paddingLeft: "18px", paddingRight: "18px",
           paddingTop: "8px", paddingBottom: "8px", borderRadius: "8px",
           backgroundColor: "#41B883", color: "#08231A", fontSize: "20px" }
};
```

样式属性名是 **camelCase**，值用 px 字符串（`"24px"`）或纯数字。

### 5.1 布局只有 flex

- 默认 `flexDirection: "column"`；横排必须显式写 `"row"`。
- 支持：`justifyContent`、`alignItems`、`flex`、`flexGrow`、`flexShrink`、`flexWrap`、`gap`(待验证)、
  `padding*`、`margin*`、`width/height/min/max`、`position:"absolute"` + `top/left/right/bottom`。
- **没有**：`display`(block/inline)、`float`、CSS 选择器、`transition/animation`、`@media`。
- 需要动画 → `setInterval` 改 style（见 docs/09 的 clock）。

### 5.2 组件清单

| 标签 | 状态 | 备注 |
|---|---|---|
| `div` / `text` | ✅ 实测 | 基础容器与文本 |
| `modal` | ✅ 实测 | `system="true"` → 浮层（docs/09） |
| `image` | ✅ 间接（桌面 app 用） | `src` 指向包内相对路径 |
| `image-frame` | ✅ 间接（BootAnimation 用） | `interval`/`loopCount` 帧动画 |
| `button` | ⚠️ 未知 | 实测用 `text` + `on:{click}` 即可，不必用 button |
| `video` | ⚠️ 文档有、未实测 | 方法 `setSrc/play/pause/resume/stop/seekto/setRate` |
| `scroll-view` / `swiper` | ⚠️ 未知 | 桌面 app 里有滚动卡片，可能用的是 `scroll-view` |

---

## 6. 状态与事件

```js
data() { return { count: 0 }; },
methods: {
  tap() { this.count = this.count + 1; }   // 直接改 this.xxx 就触发重渲染（Vue2 风格）
}
```

- 响应式是 **Vue 2** 风格：`this.x = v` 生效；对象新增属性要用 `Object.assign` 重建对象。
- 列表渲染用 `_c('div',{...}, _vm.list.map(item => _c('text',{...},[_vm._v(item)])))`（`v-for` 的编译产物形态）。
- 事件：`on: { click: handler }`，绑定在任意节点上。

---

## 7. 多页面与导航

```js
// app.js
App.meta.pages = { index: "index.js", detail: "detail.js" };

// 页面里跳转
$falcon.navTo("detail", { id: 42 });   // 压栈，目标页 onLoad(query) 收到 { id: 42 }
this.$page.finish();                   // 出栈返回上一页
this.$app.finish();                    // 直接回桌面
```

目录组织（与 demo 一致）：

```
index.js            → 编译成 index.js.bin
detail.js           → detail.js.bin
pages/foo/foo.js    → pages/foo/foo.js.bin（框架自动补 .bin 后缀）
```

> 框架会把相对路径补成 `/userdisk/secondary/miniapp/data/mini_app/pkg/<appid>/<slot>/` 并追加 `.bin`，
> 然后 `JS_ReadObject` 反序列化。所以 **包里不能放 .js 源码**，必须是 .js.bin。

---

## 8. 排错表（按现象查）

| 现象 | 最可能原因 | 验证 | 修法 |
|---|---|---|---|
| 全屏黑，但 `onStart` 正常 | ① 页面模块 export 裸组件 ② 样式用 staticClass | `miniapp_cli memoryApp` 看 `size(style)=0` | 改成 Page 类 + `setRootComponent`；样式内联 |
| 点了图标没反应 | 没实现 `__loadModuleDefault` | 日志无 `PageLifecycle->onStart` | 补上（§3） |
| 报 `could not load module filename '--index.js'` | `start` 传了 `--index` | 日志 `fpath ... stat failed` | `miniapp_cli start <appid> index`（不带 `--`） |
| `Error connect` + `install failed.` 但 exit 0 | 调试 socket 挂了 | `miniapp_cli memoryUsage` | `kill -9 $(pidof miniapp)`，等 20s |
| 装完看不见图标 | `addDesktop` 没给 `y02_1_platform` | 看桌面第二屏 | 设 `true` 并重启桌面 app |
| 截图是上一张 | 屏幕熄灭导致 capture 失败 | `hal-screen state` | 先 `hal-screen on; set 80; keep` |
| 文字竖排/挤在一起 | 忘了 `flexDirection:"row"` | 看图 | 显式写 row |
| 中文变方块 | 字体缺字 | 看 `/etc/miniapp/resources/fonts` | 用系统自带字体（HarmonyOS_Sans_SC / Alibaba-PuHuiTi） |
| app 启动 4 秒后自己没了 | 被别的 app 抢了前台或桌面回收 | 日志 `onStop/onDestroy` | 正常行为；浮层见 docs/09 §6 |
| 编译报 `SyntaxError: unexpected character` | .js 文件带 BOM | `Format-Hex` 看前 3 字节 | 用 UTF-8 无 BOM 保存 |

---

## 9. 让你的 app 出现在桌面

桌面 app（8080222437664451）的图标来源（docs/03 详述）：
`pm.getInstalledPackages()` + `manifest.props.addDesktop["y02_1_platform"]` + SKU 过滤 + 家长控制过滤。

实测：即使 `y02_1_platform: false`，新装的 app 仍会出现在桌面"第二屏"（应用商店/x7probe/设置/相册那一屏）。
想让图标稳定出现，设 `true`，然后 `miniapp_cli start 8080222437664451 index` 刷新桌面。

---

## 10. 写一个"灵动岛"（最短路径）

```powershell
cd sdk
copy-item -Recurse templates\island templates\myisland
# 改 manifest.json 的 appid / appName
python -m x7sdk.cli build templates\myisland -o ..\_out\myisland.amr
python -m x7sdk.cli install ..\_out\myisland.amr --start
```

然后按 docs/09 改胶囊内容。核心就一行：

```js
_c("modal", { attrs: { system: "true", cancelable: "false" }, style: { position:"absolute", top:"10px", ... } }, [...])
```

---

## 11. 发布前检查清单

- [ ] `manifest.json` 的 appid 唯一（16 位数字）
- [ ] 所有 `.js` 已编译成 `.js.bin`，包里没有源码
- [ ] 页面 default export 是 `class extends $falcon.Page`
- [ ] 所有样式内联、camelCase、显式 flexDirection
- [ ] `__loadModuleDefault` 已实现
- [ ] 图标 128x128 PNG
- [ ] 冷启动 < 1s（`dmesg`/日志时间戳对比）
- [ ] 内存：`miniapp_cli memoryApp` 看单个 app 常驻 < 8MB
- [ ] 卸载能干净移除（`miniapp_cli uninstall <appid>`）
- [ ] 不依赖任何 `/userdata` 下的临时文件

---

*配套：docs/02（包格式）、docs/04（API 参考）、docs/09（浮层实战）、sdk/README.md（命令速查）。*
