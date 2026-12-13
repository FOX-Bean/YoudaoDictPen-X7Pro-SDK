# 03 · 桌面（Home）与卡片/小组件系统

> 逆向对象：**X7 Pro**（设备名 YDPX7-6，SKU OVERHEAD_Y02-1_SKU_CHN_PLUS，固件 4.34.0，serial MFB1400010602289）
> 桌面包：appid **8080222437664451**（"桌面"，Category=HOME，version 2.34.0 / otaVersion 4.34.0，预置 amr 82,481,506 字节）
> 证据等级：**【实测】** adb 只读读取 / 设备日志 / 真机截图；**【实测反汇编】** 用 qjs_disasm.py 逐指令核对；**【推断】** 由符号、字符串或旁证推理
> 阅读顺序：本章回答"桌面长什么样、图标/卡片从哪来、能不能改"。编译/打包/上机见 [08-toolchain-and-workflow.md](08-toolchain-and-workflow.md)；浮层实操见 [09-island-and-floating-window.md](09-island-and-floating-window.md)

---

## 0. 摘要（只读这一段也能拿到结论）

- 桌面**不是**"原生 UI + 数据绑定"，而是一个 **QuickJS + greenui(Skia) 的 miniapp**。所有页面、卡片、主题样式都是 JS/Vue 组件，编译期内联进 `*.js.bin`，引擎只负责渲染 VDOM。
- 页面路由只有一层：`index.js.bin`（Page 壳）在 `created()` 里按主题动态 import 根页面；X7 Pro 主题是 **theme-y02-1**，因此根页面 = **`index-e11cf169.js.bin`**（`vScreenIndex-5a6bb3cc.js.bin` 只在 theme-y03/y05/y07 使用）。
- 桌面**没有**独立 widget host / AppWidget / 远程卡片数据通道。"卡片"就是**桌面图标卡片**（`Card` / `ApolloCard` 组件），长按进入的 `MovingStatusCardsList` 是**编辑态**（拖动排序、拖到边界删除），不是常驻小组件。
- 图标列表 = **运行时生成**：`pm.getInstalledPackages()`（PMS 的 packages.json 47 项）→ `checkAddDesktopIcon()` 按 `manifest.props.addDesktop[平台键]` 过滤 → `getDesktopAppIcon/Title()` 取主题图标/标题 → 家长控制改 `visible` → 按主题插入系统入口 → `updateSortedItems()` 与持久化顺序 `dictpenHomeSortedItems` 合并。
- 主题名来自 **native `YSettingManagerPrivate::themeName()`**：`MOCK_THEME` 环境值优先，否则按 `YSystemInfoModule::getDeviceName()` 查硬编码 map（YDPX7-6 → theme-y02-1），未命中默认 theme-melon。CSS 主题表（22 个主题）编译在 `app.js.bin` / 各组件里。
- "灵动岛"式浮层在本机**已真机验证可行**：页面里放 `<modal system="true" cancelable="false">` → 引擎实例化 `JQuick::ModalWindow` 并 `addFlag(FLAG_FLOATING)`（Z 序 10000），可跨 app 悬浮、appPaused 时仍刷新；**边界是 app 生命周期**，app 被销毁浮层即消失。详见 [09-island-and-floating-window.md](09-island-and-floating-window.md)。
- 桌面侧原本就有一套原生浮层：**TOP_PANEL（appid 8080222501178405）由 libfalcon 的 `falcon::SettingPanel` 托管**，靠顶部/底部滑动手势拉出，appid 硬编码在 `libfalcon.so` 里。
- 改外观最省事且可逆：**保留文件名替换 `images/*.png`，重新生成 manifest cert 的 size/md5，重打 amr**。不需要 qjsc 重编译 JS；但**必须同步 cert**，否则 PMS 的 md5 校验会失败。

---

## 1. 桌面 app 的页面结构（问题 1）

### 1.1 设备落点与本地副本

设备安装目录（【实测】）：

```
/userdata/miniapp/data/mini_app/pkg/8080222437664451/a/
├── app.js.bin                      18101 B   App 入口
├── index.js.bin                     2285 B   Page 壳 + 主题路由
├── index-e11cf169.js.bin          115360 B   默认主题根页面（src/pages/index/index.vue）
├── vScreenIndex-5a6bb3cc.js.bin   646785 B   竖屏主题(y03/y05/y07)根页面
├── indexPage-b6434364.js.bin      138585 B   共享 mixin / BaseCardsList / 图标列表逻辑
├── Card-66980c69.js.bin            82172 B   图标卡片组件
├── ApolloCard-d55c6da9.js.bin      55497 B   apollo/hermes 主题卡片变体
├── MovingStatusCard-047a9210.js.bin 18850 B  编辑态拖拽"幽灵卡片"
├── MovingStatusCardsList.js.bin    38329 B   桌面编辑页（拖动/删除/排序持久化）
├── BasePage-b1652030.js.bin        39763 B   页面基类
├── HorizontalScroller-b9eba724.js.bin       横向滑动容器
├── VerticalScroller-7534a037.js.bin         纵向滑动容器
├── VerticalIndicators-*.js.bin              竖屏页指示器
├── manifest.json                  155257 B  包清单 + cert 表
├── app_icon.png
├── images/                        222 个 png（webpack 资源，32 位 hex 文件名）
├── assets/                        68 MB：images/{y02,y03,y05,y15,os_loading,...}、commons
└── libs/                          libbusiness_dictpen_home_633781129.so、libjsapi_dictpen_home_633781129.so
```

本地只读副本在 `_re/pkg/home/a/`（同结构），反编译结果在 `_re/decomp/home/`（70 个 .js），逐指令反汇编在 `_re/dis/`（`index.dis.txt`、`app.dis.txt`、`indexPage.dis.txt`、`vScreenIndex.dis.txt`）。

> 注意：仓库里的 `_re/pkg/home/a/assets/images/` 是**漏拉**的（y02 为空，y03 25 个、y05 26 个、y15 10 个），设备上 `assets/images/` 共 859 个文件、`y02/` 下 605 个文件（全是启动/入场动画帧）。需要分析资源时用 adb 重新拉。

### 1.2 `index.js.bin` —— Page 壳与主题路由

反编译产物 `_re/decomp/home/index.js` 被三元/短路表达式破坏得很厉害（例如 `render` 里两个 return 并存），**语义以 `_re/dis/index.dis.txt` 为准**【实测反汇编】：

- 文件头：`Exports [(0,'default',None,None)]`；`Imports [(0,'default',0),(1,'YScanKeys',1),(2,'DictAppID',1),(3,'YScanType',1)]`（`_re/dis/index.dis.txt` 顶部）。
- 定义一个 `extends $falcon.Page` 的类（偏移 79-94 `get $falcon.Page; define_class`），只有 `onLoad/onNewOptions/onShow/onHide/onUnload` 五个 Page 钩子。
- `created()`（偏移 2-33）：

```js
// 伪代码，来自 index.dis.txt 偏移 2-33
this.$page.$npage.setSupportTopPanel(false);   // 桌面主界面默认"禁止下拉面板手势"
this.loadRootPage();
```

- `render(vnode)`（偏移 87-109）：`rootPage` 为空时渲染 `div`，否则渲染 `rootPage` 并挂 `ref:'root'`。
- `loadRootPage()`（偏移 39-107，**核心路由**）：

```js
e = globalManager.themeName();
console.warn('dictpenHome===loadRootPage themeName=', e);
if (e === 'theme-y03' || e === 'theme-y05' || e === 'theme-y07') {
  this.rootPage = (await import('./vScreenIndex-5a6bb3cc.js')).default;
} else {
  this.rootPage = (await import('./index-e11cf169.js')).default;
}
```

- `pageHidden()`（偏移 158-193）：`$nextTick(() => { $falcon.env.custom.$set('isShowdictpenHome', false); if (this.$refs.root) this.$refs.root.pageHidden(); })`。
- `pageShowing()`（偏移 196-356）：**只有 theme-y07 才干活**（`if_false -> 484` 直接跳过），内容是 `multiScan_littleP/article/reciter/dictation/aiMistakeBook` 一串 `$falcon.env.custom.$set(...)`、`globalManager.addUseOcrAppId(JSON.stringify(...))`、`$nextTick`。X7 Pro 的 theme-y02-1 走短路，**pageShowing ≈ no-op**。
- `onLoad(query)`（偏移 402-422）：`super.onLoad(query); this.setRootComponent(页面组件)` —— 这是 Falcon 页面契约：Page 壳必须 `setRootComponent`，否则全屏黑。
- `onShow/onHide`：先 `super`，再转调 `this.$root.pageShowing()/pageHidden()`；`onUnload` 只 `super`。

`_re/decomp/home/index.js` 对应可见行：`:14` `this.$page.$npage.setSupportTopPanel(!1)`、`:25` `loadRootPage()`、`:27` `e = a.themeName()`、`:38` `$falcon.env.custom.$set("isShowdictpenHome", !0)`。

### 1.3 `index-e11cf169.js.bin` —— 默认主题根页面（X7 Pro 实际使用）

反编译 `_re/decomp/home/index-e11cf169.js`（5118 行）。结构（行号可核对）：

| 行号 | 内容 | 说明 |
|---|---|---|
| `:1` | `import {b, m, P, a, c, O, R, d} from './indexPage-b6434364.js'` | 从共享模块取 mixin/组件 |
| `:2` | `import HorizontalScroller_b9eba724` | 横向滑动容器 |
| `:4` 起 | 大量 `images/<32hex>.png` 常量 | 主题图片经 webpack 打包进 images/ |
| `:2199` | `m.__file = "../../../../yd-dictpen-haasui/ui/commons/BaseCardsList.vue"` | BaseCardsList 组件源 |
| `:2200-2239` | `CardsList`（`name:"CardsList"`，`props.homeModeIconShow`，methods `setHomeModeIcon/haveNewEditCardListUpdate`），`__file="src/pages/entrance/CardsList.vue"` | 图标卡片列表的壳 |
| `:2243-4154` | `HomePage`（`name:"HomePage"`，components `HorizontalScroller`，computed 里大量背景图）`__file="src/pages/entrance/HomePage.vue"` | 桌面顶部主视觉 936x280 |
| `:4155-4210` | `Entrances`（`name:"Entrances"`，components `{PagesSlider, HomePage, CardsList}`），render 里 `CardsList` + `HomePage`，`__file="src/pages/entrance/Entrances.vue"` | 组装桌面 |
| `:4211-4220` | `T = {name:"index", components:{Entrances, PowerOffing, OSLoading, RequestNetwork}, mixins}` | 根页面 |
| `:4221` 起 | 样式表（含 `home-page` 等） | 组件化样式 |
| `:5107` | `export default T` | Page 壳拿到的 root 组件 |
| `:5117` | `I.__file = "src/pages/index/index.vue"` | 源路径 |

**X7 Pro（theme-y02-1）的 936x280 直接证据**（`index-e11cf169.js:3817-3828`【实测】）：

```js
'theme-y02-1': {
  'home-page-scroller': { width: '936px', height: '280px', alignItems: 'center' },
  'home-page':          { width: '938px', height: '280px', flexDirection: 'row', justifyContent: 'space-between' },
  'right-container':    { height: '100%', flexDirection: 'column' },
  'entrance-anim':      { width: '177px', height: '180px', position: 'absolute', left: '148px', bottom: '2px' },
  'image-tip':          { width: '241px', height: '29px' }
}
```

同文件 `:4888-4892` 还有 `theme-y02-1: { home-page: {width:'936px',height:'280px'}, waiting-tips-bg:{width:'936px',height:'280px'} }`。

### 1.4 `vScreenIndex-5a6bb3cc.js.bin` —— 竖屏主题变体

- 只在 `loadRootPage()` 命中 theme-y03/y05/y07 时加载；X7 Pro 不走这条分支【实测反汇编】。
- 体积 646785 B（反编译 2.7 万+ 行），依赖表（`qjs_dumper.py` 实测）包含 `VerticalScroller`、`mediaPlayerManager`、`recordManager`、`brightnessManager`、`Card` 等，且大量 `this._imagePath + '/xxx.png'`（播放器按钮、背板）与竖屏布局。
- 【推断】theme-y03/y05/y07 对应竖屏/大屏笔型（YDPX7-3/5、YDLE7P 等），页面带媒体播放器 UI；X7 Pro 是 936x280 横屏，所以走 `index-e11cf169`。

### 1.5 `indexPage-b6434364.js.bin` —— 共享 Mixin / 卡片列表逻辑 / 全局主题数据

反编译 `_re/decomp/home/indexPage-b6434364.js`（7720 行），`Exports` 为 10 个命名导出（`O,P,R,a,b,c,d,e,m,s`，见 `_re/dis/indexPage.dis.txt` 头部）。它是**桌面两套根页面共用的"运行时库"**：

- `BaseCardsList` mixin（`:4986` name；`:5022` mounted；`:5046` beforeDestroy；`:5067` created）：
  - data：`items`、`sortedAppids`、`parentControlList`、`installedAppids`、`pmToken`、`initCards` 等（`:13082` 附近 define_field `sortedAppids`）。
  - mounted：`initReady()`；监听 `$falcon.on("cardsSortFinished")`、`$falcon.on("editAppRemoveAppid")`；`refreshApps()`。
  - created：`isApolloFramework = (globalThemeName === 'theme-apollo')`；`createCardComponent()`。
- `refreshApps()`（`:5544-5682`）：图标列表生成主流程（见 §3.6）。
- `checkAddDesktopIcon()`（`:5717`）、`getDesktopAppIcon()`（`:5751`）、`getDesktopAppTitle()`（`:5761`）、`createCardComponent()`（`:5769`）：见 §3.7/§3.8。
- `updateSortedItems()`（`:5701`）：排序合并 + `$emit("haveNewEditCardListUpdate")`。
- 全局主题状态：`:6063` `globalThemeName: te.themeName()`；`:6993` 重新取 `e.globalThemeName = te.themeName()`。
- 屏幕尺寸映射：`:7003` 附近 `"936".theme-y02-1 = "280"`（宽→高表）。
- TOP_PANEL 控制：`:6187`、`:6459`、`:6932`、`:6958`、`:7411`（详见 §4.2）。
- 底部手势：`:7440` `$falcon.on("bottom_swipe_gesture", ...)`，`:7456-7480` handler。
- 指示器位置：`:7645`、`:7662` 按主题分支；`:7683` `isShowCardsPageOnly`。

> 反编译伪码对三元/短路不可靠（例如 `:5217` 出现 `i = undefined(this.checkAddDesktopIcon)`），关键语义一律回到 `_re/dis/indexPage.dis.txt`。

### 1.6 `app.js.bin` —— App 入口

`_re/decomp/home/app.js`（70 行）+ `_re/dis/app.dis.txt`【实测反汇编】：

- 定义一个 `extends $falcon.App` 的类 `a`，只有 `onLaunch/onShow/onHide/onDestroy` 四个钩子；`onLaunch` 里做 `super.onLaunch`、`$falcon.useDefaultBasePageClass(BasePage)`（App 入口契约）。
- `beforeVueInstantiate`（`:app.dis.txt` 偏移 0-407）：整包全局初始化，设置：
  - `App.prototype.$workspace = $workspace`
  - `theme = globalManager.themeName()`
  - `_imagePath`（**主题图片根**）：
    - theme-y03/y07 → `file://<workspace>/assets/images/y03`
    - theme-y05 → `file://<workspace>/assets/images/y05`
    - theme-y09 → `.../assets/images/y15`
    - theme-popcorn / **theme-y02-1** / theme-olive → `.../assets/images/y02`
  - `isY05`、`isY07`、`globalSubThemeName`、`$isAIProTheme = (custom.theme === 'theme-popcorn') || (custom.theme === 'theme-y02-1')`
- App 元数据（`_re/dis/app.dis.txt` 偏移 122-543）：
  - `options.pages = { index:'pages/index/index.js', MovingStatusCardsList:'pages/entrance/MovingStatusCardsList.vue', DeleteAppDialog:'pages/entrance/DeleteAppDialog.vue', MoreEntryPage:'components/MoreEntryPage.vue', OccPreviewPage:'components/OcrPrewiewPage.vue' }`
  - `options.themes` = 22 个主题名数组：`theme-coco, theme-almond, theme-apollo, theme-x3s, theme-plum, theme-melon, theme-exam, theme-olive, theme-pear, theme-pineapple, theme-popcorn, theme-y03, theme-y03-270, theme-y09, theme-y09p, theme-y08, theme-y11, theme-y02-1, theme-y05, theme-y05-270, theme-y07, theme-y07-270`
  - `options.style/alias = {commonsPath:'../commons', commonImages:'../commons/images'}`；`options.meta={otaVersion:'4.34.0'}`；`options.props={supportUnInstall:false, addDesktop:{...12 键全 false}}`
  - `App.meta.name='youdao-home'`、`version='2.34.0'`、`isSingleJsBundle=false`
  - `$falcon.__AppClazz = App`
  - `$falcon.__loadModuleDefault = name => s.__pages[name].default`（逻辑页名 → 模块 default，配合 `options.pages`）
- 尾部还注册 `$falcon.__KEYFRAMES`（`animation-indata-v-a367118a` 的 translateY(-96px)→0 等），即**全局动画关键帧也放在 app.js**。

### 1.7 页面注册与路由（loadRootPage 之外的导航）

- **没有 vue-router**。桌面 app 内部页面用 `app.js` 的 `options.pages` 注册逻辑名；页面跳转用 `$falcon.navTo(<页面逻辑名>, params, {inAnimation, outAnimation})`。
- **进入编辑页**（从反汇编定位，`_re/dis/indexPage.dis.txt` L17804 附近）【实测反汇编】：

```js
if (this.isYoudaoListeningPod || this.isY03Theme) return;
$falcon.navTo('MovingStatusCardsList',
  { from: 'cardsList', cards: JSON.stringify(this.items) },
  { inAnimation: 'none', outAnimation: 'none' });
```

- **跳其它 app**：`$falcon.navTo('falcon://' + appid + '/index', {from:'index'}, {launchMode:'single-instance'|'standard'|'multi-instance', inAnimation, outAnimation})`（桌面 `:4707`、`:5447`、应用商店 `:5683-5696`，`launchMode:'multi-instance'`）。`from` 只用于日志/统计。
- **关闭 app**：`this.$page.finish()`（页面栈弹出）与 `$falcon.closeApp()`（整 app 关闭）——见 09 文档与 S7Pro 手册。

### 1.8 生命周期

| 层 | 钩子 | 说明/证据 |
|---|---|---|
| App | `onLaunch/onShow/onHide/onDestroy` | `_re/dis/app.dis.txt` 偏移 76-108 |
| Page 壳 | `created/onLoad/onNewOptions/onShow/onHide/onUnload` | `_re/dis/index.dis.txt` 偏移 68-499 |
| Page 壳转发 | `onShow → $root.pageShowing()`；`onHide → $root.pageHidden()` | `index.dis.txt` 偏移 424-499 |
| 根组件 | `pageShowing/pageHidden` | `index.js` 方法；`index-e11cf169` 里 Entrances 也有同名方法再次向下转调 |
| App 全局 | `beforeVueInstantiate`（原型钩子，早于 Vue 实例） | `app.dis.txt` 偏移 0-407 |

关键顺序：`Page.created → setSupportTopPanel(false) → loadRootPage() → Page.onLoad → setRootComponent(rootPage) → Vue 渲染 → Page.onShow/pageShowing`。

### 1.9 `$falcon` / `$page.$npage` / `$falcon.env.custom`

三者是桌面代码里出现频率最高的框架 API：

| API | 语义 | 证据 |
|---|---|---|
| `$falcon.env.custom` | 全局响应式环境表，即 native `YSettingManagerModule` 的 **envJson**（持久化在 `/userdata/miniapp/resources/env.json`）；`$set(key,val)` 写、读属性取值 | 设备日志 `[YSettingManagerModule] [load] envJson.dump()===>{...}`；env.json 85 个 key |
| `$falcon.env.custom.theme` | **用户侧**所选主题（与系统实际主题可能不同步） | 桌面日志 `dictpen-home ===> $falcon.env.custom.theme: theme-y02-1` |
| `$falcon.navTo` | 页面/app 跳转 | 见 §1.7 |
| `$falcon.on/trigger` | app 内事件总线：`cardsSortFinished`、`editAppRemoveAppid`、`removeAppResult`、`bottom_swipe_gesture`、`topPanelShowingStatusChanged`、`lockStateChanged` 等 | `indexPage-b6434364.js:5028/5036/6353/7440`、`MovingStatusCardsList.js:253/523` |
| `$falcon.jsapi.storage` | sharedpreferences 读写 | `MovingStatusCardsList.js:538` |
| `$page.loadOptions` | 页面启动参数（`navTo` 第二参） | 桌面 `:6131` 读 `from`；编辑页 `MovingStatusCardsList.js:503` 读 `cards` |
| `$page.$npage` | native 注入的 **npage 模块**（页面级原生能力） | `libfalcon.so` 符号 `falcon::init_npage_modules(...)`、`_npage_class_id`；桌面只用到 2 个方法 |
| `$npage.setSupportTopPanel(bool)` | **当前页面是否允许 TOP_PANEL 下拉面板被手势拉出** | `index.js:14`、`indexPage:6187/6459/6932/6958/7411` |
| `$npage.setDisableLeftSwipeBack(bool)` | 禁用左滑返回（桌面用 1 处） | `_re/decomp/home` 全部反编译仅 1 处 |
| `$falcon.__AppClazz` / `__loadModuleDefault` | App 入口注册："逻辑页名 → 模块 default" | `app.js:41-46` |
| `$falcon.__KEYFRAMES` | 全局动画帧注册 | `app.js:47-69` |

### 1.10 运行时组件树（X7 Pro）

```
miniapp 进程 (/usr/bin/miniapp)
└─ FalconApp (app.js: class extends $falcon.App)
   └─ FalconPage  (index.js: class extends $falcon.Page, created→setSupportTopPanel(false))
      └─ index-e11cf169 根组件 (T, src/pages/index/index.vue)
         └─ Entrances
            ├─ HomePage         936x280 顶部主视觉 + HorizontalScroller
            ├─ CardsList        BaseCardsList mixin → Card / ApolloCard 图标卡片
            └─ PagesSlider      横滑分页（仅部分主题/模式）
      ├─ PowerOffing / OSLoading / RequestNetwork / toast / traffic / indicator（同级浮层）
      └─ 编辑页 MovingStatusCardsList（navTo 进入的全屏页面）
```

---


## 2. 主题系统（问题 2）

### 2.1 themeName 的完整来源链【实测反编译】

设备上"当前主题"不是配置文件里的一项，而是 **native 根据设备名硬编码映射出来的**。证据链：

1) 桌面 JS 调用 globalManager.themeName()（index.js:27，日志 dictpenHome===loadRootPage themeName= theme-y02-1）。
2) globalManager-3d6cf71e.js 是 stub，真正的实现在 libjsapi_export_core.so：符号 _ZN13JSGlobalProxy9themeNameER22JQFunctionCallbackInfo（0x25928）→ _ZN7YDALAPI21YSettingManagerModule9themeNameB5cxx11Ev（0x2595f）→ /oem/YoudaoDictPen/output/libs/libyddal_business_core.so 的 YSettingManagerPrivate::themeName。
3) 对 libyddal_business_core.so 用 Ghidra 反编译 themeName（0x229560，size 284），逻辑为：

       std::string themeName() {
           if (YDALBASEAPI::YEnvironment::value("MOCK_THEME", &out) && !out.empty())
               return out;                         // ① 调试覆盖
           name = YSystemInfoModule::Instance()->getDeviceName();
           node = _Hashtable::find(DAT_002be9c8, hash(name), name);   // ② 设备名 → 主题
           if (!node) return "theme-melon";        // ③ 兜底
           return node->second;
       }

4) 映射表（libyddal_business_core.so .rodata 0x169a11 起）中与 X7 Pro 相关的相邻项：0x169c16 YDPX7-2、0x169c1e theme-y02-1、0x169c2a YDPX7-6、0x169c32 YDPX8-1。设备 system_info.bin 里 device_name = YDPX7-6，落在 theme-y02-1 旁边，结合运行时日志 themeName=theme-y02-1，可判定 **X7 Pro = theme-y02-1**。
5) 该库还含 YSettingManagerPrivate::setSkuRegion / setSkuVersion / setSkuHwCfg（0x75c2b/0x75c9d/0x75d10）、字符串 /data/cfg/debug.cfg、MOCK_THEME。即主题与 SKU 区域也相关，但主题名最终由设备名决定。
6) subThemeName 同样出自该库：读 SKU 信息与 4 个常量串比较，命中则返回特殊值，否则回退 themeName()。

**结论**：改 /data/cfg 或 sys_config 里的 sku 字段**不会**直接换主题；主题是设备型号级硬编码。能干预 themeName() 的入口只有 MOCK_THEME 环境变量（若可注入）或直接改这个 .so。

### 2.2 主题名怎样变成图片路径【实测反汇编】

app.js.bin 的 App 原型钩子 beforeVueInstantiate（app.dis.txt 偏移 0-407）：

- theme = globalManager.themeName(); console.log("globalThemeName=====" + theme);
- theme-y03 / theme-y07 → _imagePath = file://<workspace>/assets/images/y03
- theme-y05 → _imagePath = file://<workspace>/assets/images/y05
- theme-y09 → _imagePath = file://<workspace>/assets/images/y15
- theme-popcorn / **theme-y02-1** / theme-olive → _imagePath = file://<workspace>/assets/images/y02
- isY05 = (theme === "theme-y05")；isY07 = (theme === "theme-y07")
- globalSubThemeName = subThemeName() || ""
- $isAIProTheme = ($falcon.env.custom.theme === "theme-popcorn") || ($falcon.env.custom.theme === "theme-y02-1")

=> X7 Pro 的 _imagePath 指向 assets/images/y02。但设备实测：assets/images/y02/ 下只有 bootAnimation、defaultAnimation、entrance 三个子目录（递归 605 个 png，都是开机动画帧），**没有** back-noplay-image.png 这类扁平按钮图；桌面静态图几乎全部来自 webpack 的 images/ 目录（index-e11cf169.js 内 76 处 images/<32hex>.png 引用）。_imagePath 主要服务竖屏主题组件（vScreenIndex、HeadCameraFrameNew、littlePAnimation 等，共 19 处 .concat(this._imagePath,...)）。

### 2.3 $falcon.env.custom 与 env.json【实测】

- $falcon.env.custom 是 native YSettingManagerModule 的 envJson，持久化文件 /userdata/miniapp/resources/env.json（4931B，85 个 key）。
- 设备日志实测：启动时打印 [YSettingManagerModule] [load] envJson.dump()===>{...}，内容含 "theme":"theme-y02-1","subTheme":"theme-y02-1"、"isShowdictpenHome":true、parentControlMap、volumeValue、currentScreenWidth/Height 等。
- env.json 当前 theme/subTheme 均 = theme-y02-1；它与 themeName() 独立（themeName 是设备名映射）。二者在正常设备上恰好一致，但改 env.json 只影响读 $falcon.env.custom.theme 的代码。
- 所有环境的 key 与桌面相关者：theme、subTheme、isShowdictpenHome、multiScan_*（theme-y07 才有）、parentControlMap、currentScreenWidth/Height、volumeValue、scanAudioEnabled 等。

### 2.4 X7 Pro = 936x280 的四条证据【实测】

| 证据 | 内容 |
|---|---|
| index-e11cf169.js:3817-3828 样式表 | theme-y02-1 分支：home-page-scroller {width:936px;height:280px}、home-page {width:938px;height:280px;flexDirection:row}、entrance-anim {width:177px;height:180px;position:absolute;left:148px;bottom:2px}、image-tip {width:241px;height:29px} |
| index-e11cf169.js:4888-4892 | theme-y02-1：home-page {width:936px;height:280px}、waiting-tips-bg {width:936px;height:280px} |
| indexPage-b6434364.js:7003 | 主题宽度→高度表：宽度 "936" 时 theme-y02-1 → "280" |
| 系统与设备 | /etc/miniapp/resources/cfg.json screen 936x280；system_info.bin 936*280；面板实际 936x288（WORKSPACE_NOTES 记录，UI 用 280 高度） |

### 2.5 主题切换会改变什么

| 变化点 | 说明 | 证据 |
|---|---|---|
| 根页面组件 | theme-y03/y05/y07 用 vScreenIndex 竖屏版；其余（含 y02-1）用 index-e11cf169 | index.js loadRootPage（index.dis.txt 偏移 39-107） |
| 图片根路径 | _imagePath 指向 assets/images/{y02,y03,y05,y15} | app.js beforeVueInstantiate |
| 组件内样式表 | 每个组件按 globalThemeName 取不同 style（Card/CardsList/MovingStatusCardsList/占位页都有 theme-XXX 分支） | Card-66980c69.js:10 起；MovingStatusCardsList computed |
| 卡片尺寸/类名 | Card 的 containerStyle/iconStyle/classSuffix 按主题分支（尺寸从 76x76 到 287x256 不等） | Card-66980c69.js |
| 桌面可见 app 集合 | checkAddDesktopIcon 用 globalThemeName 映射 platform 键（y02-1 → y02_1_platform）过滤 | indexPage:5717-5748 |
| 标题/图标 | props.AppTitle[theme] / props.Icons[theme] 优先 | indexPage:5751-5768 |
| 下拉面板根页面 | TOP_PANEL 用 $falcon.env.custom.theme 选择 three roots | toppanel/index.js:37-44 |
| 动画表 | app.js __KEYFRAMES 里带主题后缀（y05 专属 animation-in-y05data-v-56e0139e） | app.js:47-69 |

### 2.6 是否支持第三方主题

结论：**不支持**。

- App.options.themes 是 22 个主题名的硬编码数组（app.dis.txt 偏移 194-307）：theme-coco、theme-almond、theme-apollo、theme-x3s、theme-plum、theme-melon、theme-exam、theme-olive、theme-pear、theme-pineapple、theme-popcorn、theme-y03、theme-y03-270、theme-y09、theme-y09p、theme-y08、theme-y11、theme-y02-1、theme-y05、theme-y05-270、theme-y07、theme-y07-270。
- 样式是 webpack 编译进各组件的静态 CSS（less），新增主题名没有任何样式表可加载。
- themeName() 只从设备名映射表取值，第三名无法注入（除非 MOCK_THEME）。
- 能做的只是"换图"：替换 images/ 下 png 或 assets/images/<theme>/ 下图片（§6）。

## 3. 卡片 / 小组件系统（问题 3）

### 3.1 结论：没有 widget host，卡片就是"应用图标 + 文本"

桌面里不存在"注册卡片/小组件"的 API：没有 widget provider、没有第三方卡片清单、没有 ubus 卡片服务。桌面上的每个"卡片"是一个已安装包的一条记录（text/icon/appid），由 Card 组件统一渲染；编辑模式下可拖动排序、可删除，顺序存在 sharedpreferences 的 dictpenHomeSortedItems。

### 3.2 Card 组件（Card-66980c69.js，82172B）【实测】

- name: "Card"；data: globalThemeName = globalManager.themeName()。
- components: Busying（loading 动画）。
- props 精确如下：

| prop | 类型/默认 | 用途 |
|---|---|---|
| text | String required | 卡片标题（AppTitle[theme] 或 name） |
| icon | String default "" | 图标 URL/path |
| appid | String required | 所属包 appid（点击启动用） |
| visible | Boolean default true required | 是否可见（家长控制等） |
| loading | Boolean default false required | 显示 Busying |
| isShowPointTip | Boolean default false | 右上角红点（消息/任务提醒） |
| isEditing | Boolean default false required | 编辑态（抖动/删除按钮） |
| isDropping | Boolean default false | 拖动落点态 |
| isExamTheme | Boolean default false | theme-exam 专用外观 |

- computed：iconStyle/appVisible/containerStyle/classSuffix 等按 globalThemeName 分支；每个主题有自己的卡片尺寸（76x76、100x111、154x154、164x198、186x186、204x208、220x220、226x226、228x228、257x226、287x256 等）与类名后缀。
- 事件：点击 appid → $falcon.navTo('falcon://' + appid + '/index' 之类，含 launchMode/动画)；长按 → 进入编辑（父组件 CardsList 处理）。红点由 isShowPointTip 控制，来源见 §3.7。

### 3.3 ApolloCard（ApolloCard-d55c6da9.js，55497B）【实测】

- 仅 theme-apollo / theme-hermes / theme-hermes-plus 使用的卡片变体。
- props：icon、text、appid、visible、loading、isShowPointTip、isApolloProSku（Boolean default true）。
- computed：classSuffix = "-hermes" 或 "-hermes-plus"；isSameWithHermesTheme / isHermesPlusTheme。
- 样式：apply-item 132x128、apply-item-hermes 102x94、apply-background 白底、apply-item-icon 90x90。X7 Pro（y02-1）不走它。

### 3.4 MovingStatusCard（MovingStatusCard-047a9210.js，18850B）【实测】

- name: "MovingStatusCard"，**不是常驻浮层**，而是编辑/拖动时跟随手指的"幽灵卡片"预览：computed posStyle = position:absolute + left=dragHolderX + top=dragHolderY，并按主题给尺寸（100x111、164x168、186x186、204x208 等）。
- props：text、icon、appid、isShowPointTip、dragHolderX(Number)、dragHolderY(Number)、isShowCard(Boolean default false)。
- 样式：container/card-icon/card-text/update-point（红点 #f9532f）。

### 3.5 MovingStatusCardsList（编辑页，38329B）【实测】

- 页面：src/pages/entrance/MovingStatusCardsList.vue（:1476 __file）。
- 进入方式：桌面 CardsList 的编辑入口执行 $falcon.navTo('MovingStatusCardsList', {from:'cardsList', cards:JSON.stringify(this.items)}, {inAnimation:'none', outAnimation:'none'})；若是 youdao 听力 pod 或 y03 主题则直接 return（不进入编辑）。
- data：initCards/items（卡片快照）、parentControlList.movingItem、dragHolderX/Y、droppingIndex、isEditing:true、pageWidth:800、pageHeight:254、dragHolderY:50、appCardMap、accompanyMoveAppId 等。
- 关键方法：dragStart/draging/dragEnd（长按拖动排序）、clickDeleteApp（:231，navTo DeleteAppDialog，from:MovingStatusCardsList，removeAppInfo）、onRemoveAppResult（:523 移除并触发 editAppRemoveAppid）、beforeDestroy（:535 initCards.sort + **:538 $falcon.jsapi.storage.setStorage({key:"dictpenHomeSortedItems"})** + :544 $falcon.trigger("cardsSortFinished",{cards:...})）。
- 主列表收到 cardsSortFinished 后更新顺序；删除 app 走 native pm 卸载流程，结果通过 removeAppResult 回传。
- 反编译提示：$page.loadOptions.cards（:503）说明编辑页拿到的就是主页序列化后的 items 快照。

### 3.6 桌面卡片数据从哪里来【实测】

| 数据 | 来源 | 证据 |
|---|---|---|
| 已安装包列表 | **pm.getInstalledPackages()**（native PMS），不是读 packages.json、不是 ubus | indexPage-b6434364.js:5546、6963；反编译无 packages.json 字样 |
| 是否上桌面 | 每包 props.addDesktop[platformKey]（theme-y02-1 → y02_1_platform）+ 部分主题的 _support_sku；家长控制 operationEnabled=false 则 visible=false | indexPage:5717-5748、5567 |
| 卡片标题 | props.AppTitle[globalThemeName] 优先，否则 packageInfo.name | indexPage:5761-5768 |
| 卡片图标 | props.Icons[globalThemeName] 优先，否则 packageInfo.icon | indexPage:5751-5760 |
| 内置固定入口 | 按主题插入 Settings/Listening/ScanTransl/Points/Reciter/ChineseBook/WordBook/FenjiListening/StudyGroup/GradingTest/History/Zanzan/Dictation/EdificationListening 等（DictAppID 常量） | indexPage:5544-5681 |
| 排序 | sharedpreferences dictpenHomeSortedItems（43 个 appid 数组），见 §3.8 | 设备 prefs 文件；MovingStatusCardsList:538 |
| 红点 | onHasPersonTutorNews：AnswerQuestions/QuestionTutor 的 state=alert 时 isShowPointTip=true；应用商店红点用 appStoreShowPointTip | indexPage:5191-5205、5686 |
| 其余卡片提示数据 | native dictpenHome 模块（requestData/onRequestDataResult、lockStateChanged、onScanStatusResult 等），经 getDictpenHomeManager() 注册 | indexPage:6441-6469；libjsapi_dictpen_home 符号 |

### 3.7 图标过滤（checkAddDesktopIcon / getDesktopAppIcon / getDesktopAppTitle）

- 过滤函数 indexPage-b6434364.js:5717-5748。23 条主题→platform 键映射，X7 Pro 对应：

      theme-y02-1 -> y02_1_platform
      theme-coco  -> coco_platform
      theme-y05   -> y05_platform
      theme-hermes -> hermes_platform
      ...（其余见附录 B / §3.7 映射表）

- 判定：packageInfo.props.addDesktop[platformKey] 为真才进入桌面列表；部分主题再检查 packageInfo.props.addDesktop[name + "_support_sku"] 是否包含当前 SKU（:5745-5747）——**注意这是"按主题差异化的 SKU 白名单"，只有部分主题实现**。
- 特殊：olive 主题有单独 continue 分支（:5749 日志 @orange continue）。
- getDesktopAppIcon（:5751-5760）：props.Icons[globalThemeName] 优先，否则 icon；getDesktopAppTitle（:5761-5768）：props.AppTitle[globalThemeName] 优先，否则 name。
- 结论：**第三方 app 只要 manifest.props.addDesktop.y02_1_platform = true，并且 PMS 安装成功，桌面 refreshApps 就会自动出现它的卡片；图标/标题可用 Icons/AppTitle 定制。不需要改桌面。**

### 3.8 实测数据：43 个已排序 appid vs 47 个已安装包

- 设备 prefs（/userdata/miniapp/data/mini_app/pkg/8080222437664451/data/sharedpreferences/preferences.json）只有一个 key dictpenHomeSortedItems，值是 43 个 appid 的 JSON 数组，顺序即用户保存的桌面顺序。
- 47 个已安装包（packages.json）与 43 个 appid 的差异：4 个 appid 在顺序表但已不在包列表（8001729069392689、8001680085293935、8001654057944134、8001747311818360，疑似卸载残留）；8 个包不在顺序表（VIDEOPLAYER、CLOUDDISK、全科知识点、AI_CAMERA、LITTLE_P、拍照朗读、PenChat、SCANTRANS）。
- 说明：**顺序表是"用户排序偏好"，不是可见性真相**；可见性由 refreshApps 每次运行时重新计算（addDesktop/SKU/家长控制/主题内置插入）。所以对第三方 app 上桌面来说，改 prefs 不如改包 manifest 有效。

### 3.9 卡片点击与导航

- 点击卡片 → $falcon.navTo('falcon://' + appid + '/index', {launchMode:'single-instance' 或 'standard', inAnimation, outAnimation, fromApp:'desktop'})；S7 Pro 文档 analysis_desktop_system.md 记录同一调用链（$falcon.navTo → falcon::JSNavigatorHandler::wrap_navToApp → FalconStack::startApp）。
- 编辑入口/删除/拖动都在 CardsList/MovingStatusCardsList 内完成，见 §1.7、§3.5。



## 4. 桌面图标与安装包过滤（问题 3 续：列表怎样生成）

### 4.1 refreshApps 流水线【实测，indexPage-b6434364.js:5544-5681】

    refreshApps() {
      packages = this.getPmModule().getInstalledPackages();      // :5546 native PMS
      for (pkg of packages) {
        installedAppids.push(pkg.appid);
        if (!checkAddDesktopIcon(pkg)) continue;                // :5556 addDesktop 过滤
        card = { text: getDesktopAppTitle(pkg), icon: getDesktopAppIcon(pkg),
                 appid: pkg.appid, visible: true, isShowPointTip: false };
        if (parentControlList 中有该 appId) card.visible = parentControlList[appId].operationEnabled;
        items.push(card);
      }
      insertBuiltinEntriesByTheme();                            // 按主题插入固定入口
      arrangeY05AppOrder(); updateHomeModeVisible();
      updateSortedItems(this.sortedAppids);                     // :5680 按 prefs 顺序重排
    }

触发时机：mounted（:5040）、cardsSortFinished 事件、卸载结果（removeAppResult）、presetAppInstalled watch、secondary 启动完成等；另外 :4847 处还有 getEntrancePmModule().getInstalledPackages() 供入口页使用。

### 4.2 props.addDesktop 的键全集（跨包统计，32 个）

almond、apollo、cherry、coco、d2、d3、exam、hermes、hermes_plus、kiwi、mango、melon、olive、orange、p6、peach、pear、pineapple、plum、popcorn、y02、y02_1、y03、y05、y06、y07、y08、y09、y09p、y11、y24、x3s（来自查词包 8080252464522508 的 manifest；各包只写自己关心的子集）。

桌面只认 23 个（含 y02_1_platform），命名规则是 **主题名把 "-" 换成 "_" 再拼 "_platform"**，例如 theme-y02-1 → y02_1_platform、theme-hermes-plus → hermes_plus_platform。

**y02_1_platform=true 的包（实测 11 个）**：8001725935438060 RECITER、8001666679481944 IM_PANEL_DICT、8001670668055425 RECORD_SERVICES、8001671616562847 PARENTCONTROL、8001782559140681 学习计划、8001788800000011 Lumo邮箱、8001650599023931 MEDIAPLAYER、8080212246010681 WORD_BOOK、8001687764241349 LoliMedia、8001749691786666 PulseBox、8080282263329158 USER_CENTER。这些就是"当前在 X7 Pro 桌面上有卡片"的第三方/系统包集合（另加主题内置入口与 HOME/TOP_PANEL 自身）。

### 4.3 家长控制与 SKU 过滤

- 家长控制：parentControlList 来自 getParentControlModule().getControlMap()（indexPage:5567 附近）；每项 {appId, operationEnabled, sceneId}，operationEnabled=false 时卡片 visible=false（隐藏但仍占排序）。
- SKU：checkAddDesktopIcon 的 _support_sku 检查只在部分主题下生效（:5745-5747）；设备 SKU 为 OVERHEAD_Y02-1_SKU_CHN_PLUS（/userdata/cfg/sys_config.conf: sku=OVERHEAD_Y02-1_SKU_CHN_PLUS，同文件 dev_sn=MFB1400010602289、bright_time=180、brightness=28、idle_poweroff_time=8）。
- 因此第三方 app 若在某些主题下"看不到"，先查它 manifest 的 addDesktop 与 _support_sku，而不是查桌面 bug。

### 4.4 让第三方 app 出现在桌面（配方，不改桌面一个字节）【推断，基于实测代码】

    // 你的 miniapp manifest.json
    {
      "appName": "我的卡片",
      "version": "1.0.0",
      "appid": "80xxxxxxxxxxxxxx",
      "icon": "app_icon.png",
      "quickjs": {"version": "20200705", "bigNum": false},
      "meta": {"otaVersion": "4.34.0"},
      "props": {
        "supportUnInstall": true,
        "addDesktop": {"y02_1_platform": true},
        "Icons": {"theme-y02-1": "assets/images/app_icon.png"},
        "AppTitle": {"theme-y02-1": "我的卡片"}
      },
      "cert": {}
    }

要点：① 普通 app 的 `category` 为空（**manifest 里写 Category 也不保证生效**，见 docs/02 §4.2）；想让自己的 app 成为**系统桌面**不是靠 manifest，而是改 `packages.json` 里该 appid 的 `category` 为 `HOME` —— 详见 **docs/12 §2**（含安全边界：升级/重装会重置该字段，且 HOME 加载失败时引擎只黑屏不砖）；② addDesktop 必须有 y02_1_platform（或覆盖多主题）；③ 图标建议 200x200 以上白底；④ 打包时 cert 用 build_amr.py 自动生成（或空 cert 依赖 PMS 跳过，但空 cert 只在安装阶段可跳过，是否已被 PMS 接受需实测）；⑤ 安装后桌面 refreshApps 自动刷新（若没有立即出现，重启 miniapp）。风险与限制同 §4.6（安装属设备状态变更，由 lead 执行）。

## 5. 修改桌面外观的可逆方案（问题 6）

### 5.1 三种可改的层次

| 层次 | 改什么 | 难度 | 是否需 qjsc | 可逆性 |
|---|---|---|---|---|
| 换图片 | images/*.png、assets/images/<theme>/*、app_icon.png | 低 | 否 | 高（保留原图/原包即可） |
| 换主题选择 | env.json 的 theme/subTheme（只影响读 custom.theme 的代码） | 低 | 否 | 高（备份 json） |
| 改布局/逻辑 | .js.bin（webpack 产物） | 高 | 是（macOS arm64 qjsc 或自编 QuickJS 20200705） | 中（依赖完整包备份） |

### 5.2 方案 A：改 env.json 换主题 + 重启 miniapp（实验，由 lead 执行）

依据：$falcon.env.custom 持久化在 /userdata/miniapp/resources/env.json；主题消费者分两类——桌面根页面/图片路径读 globalManager.themeName()（设备名映射，不受 env.json 影响），TOP_PANEL 根页面读 $falcon.env.custom.theme（受影响），部分组件/日志读 custom.theme（如 Toast globalThemeName、$isAIProTheme）。

预期（按代码分析，待真机确认）：桌面主页面与图片**不变**；下拉面板可能换样式；Toast/设置类界面可能出现主题名变化。这正是"验证 themeName() 与 env.custom.theme 是两条链"的最小实验。

步骤（含回滚）：

    # 0) 记录现状
    adb shell "cat /userdata/miniapp/resources/env.json" > _re/backup/env.json.before
    adb shell "cp /userdata/miniapp/resources/env.json /userdata/tmp_x7/env.json.bak"

    # 1) 在主机改 theme/subTheme（例如改成 theme-y05），push 到 /userdata/tmp_x7
    python -c "import json;d=json.load(open('_re/backup/env.json.before',encoding='utf-8'));d['theme']='theme-y05';d['subTheme']='theme-y05';json.dump(d,open('_out/env_y05.json','w',encoding='utf-8'),ensure_ascii=False)"
    adb push _out/env_y05.json /userdata/tmp_x7/env_y05.json

    # 2) 覆盖并重启 miniapp（guardian 会自动拉起）
    adb shell "cp /userdata/tmp_x7/env_y05.json /userdata/miniapp/resources/env.json"
    adb shell "kill -9 $(pidof miniapp)"

    # 3) 等约 20 秒，截图对比桌面与下拉面板
    adb shell "miniapp_cli capture /tmp/env_y05_home.png"

    # 4) 回滚
    adb shell "cp /userdata/tmp_x7/env.json.bak /userdata/miniapp/resources/env.json"
    adb shell "kill -9 $(pidof miniapp)"

判读：若桌面完全不变 → 证明根页面/图片走 themeName()（与 §2.1 一致）；若下拉面板变 → 证明 TOP_PANEL 读 custom.theme（§4.2）；若桌面也变 → 还有第三个消费者，需要继续查。

### 5.3 方案 B：bind mount 覆盖资源目录（无需改包，可瞬间回滚）【推断，需 root】

思路：把自制的 images/ 或 assets/images/ 放到 /userdata/tmp_x7/ovl/，用 mount --bind 覆盖安装目录下的同名子目录。文件系统层面"换脸"，原目录不动，umount 即回滚；但需要每次启动后重新挂载（可写 init 脚本或手动）。

    # 备份（主机 + 设备 tmp）
    adb pull /userdata/miniapp/data/mini_app/pkg/8080222437664451/a/images _re/backup/home_images_orig
    adb shell "mkdir -p /userdata/tmp_x7/ovl/images && cp -a /userdata/miniapp/data/mini_app/pkg/8080222437664451/a/images/. /userdata/tmp_x7/ovl/images/"

    # 改图：替换 /userdata/tmp_x7/ovl/images/<32hex>.png，保持文件名
    adb push _out/my_bg.png /userdata/tmp_x7/ovl/images/563813c291c511be8f81b1ea7f7ed75f.png

    # 挂载（设备重启后失效）
    adb shell "mount --bind /userdata/tmp_x7/ovl/images /userdata/miniapp/data/mini_app/pkg/8080222437664451/a/images"
    adb shell "kill -9 $(pidof miniapp)"

    # 回滚
    adb shell "umount /userdata/miniapp/data/mini_app/pkg/8080222437664451/a/images"
    adb shell "kill -9 $(pidof miniapp)"

优点：不动 cert、不动 manifest、秒级回滚、对 JS 零改动。缺点：挂载只对本次启动有效（重启丢失）；PMS 若在启动时做 md5 校验，可能读到 bind 后内容导致校验失败（未验证）；mount 属于系统级操作，设备红线内需 lead 执行。

### 5.4 方案 C：重打 amr + 重算 cert（最正规，长期有效）

若要让修改"持久化并像官方包一样被 PMS 接受"，必须重打包并更新 manifest.cert（安装时 verifyAmrContent 逐项核对 size+md5，见 §5.5 与 libfalcon verifyAmrContent 反汇编）。

1) 取原始包并解包（原始 amr 的 libs 是平台目录，安装目录是重命名后的 so，必须用原始 amr 解包）：
       adb pull /etc/miniapp/resources/presetpkgs/8080222437664451.amr _re/backup/home_orig.amr
       python -c "import zipfile;zipfile.ZipFile('_re/backup/home_orig.amr').extractall('_re/backup/home_unpack')"
2) 替换 images/ 下 png（保持文件名；webpack 引用是字面量文件名，换名需改 JS）。
3) 重算 cert：遍历包根所有文件（manifest.json 除外），cert[相对路径] = {size, md5}，写回 manifest.json。注意路径用正斜杠、json indent=2、ensure_ascii=false。
4) 重新 zip（deflate，manifest.json 在根）。可直接用 S7pro 的 host_tools/build_amr.py，但注意它会给 .js 源码重新编译（本包只有 .js.bin，无 .js，故只会重算 cert+zip，无需 qjsc）。
5) 安装验证（lead 执行）：adb push _out/home_mod.amr /userdata/tmp_x7/ → miniapp_cli install → capture 截图 → 检查日志无 [PMS] 失败。
6) 回滚：重新安装 _re/backup/home_orig.amr（或设备上 /etc 的原始包），必要时覆盖安装目录 + kill miniapp。

### 5.5 不推荐：原地改已安装目录（不改 cert）

直接替换 /userdata/.../a/images/xxx.png 而不更新 manifest.cert 时，任何一次"安装路径校验"（libfalcon 里存在 verifyPackageInstallPath 符号与 "[PMS]Failed to verify package install path(...)" 字符串）都可能判定失败，表现为包被禁用/回退/桌面异常。若坚持原地改，必须同步改 cert 的 size/md5；即便如此也有 A/B 槽与 OTA 覆盖问题。**优先方案 C 或 B。**

### 5.6 备份与回滚清单

| 对象 | 备份命令 | 回滚 |
|---|---|---|
| 原始 amr | adb pull /etc/miniapp/resources/presetpkgs/8080222437664451.amr _re/backup/home_orig.amr | 重新 install 原始 amr |
| 安装目录 | adb pull /userdata/miniapp/data/mini_app/pkg/8080222437664451/a _re/backup/home_a_orig | cp -a 回原目录 + kill miniapp（高风险时优先重装） |
| images/ | adb pull .../a/images _re/backup/home_images_orig | cp -a 回原目录 |
| manifest.json | adb pull .../a/manifest.json | 覆盖 + kill miniapp |
| env.json | adb pull /userdata/miniapp/resources/env.json | 覆盖 + kill miniapp |
| 排序 prefs | adb pull .../data/sharedpreferences/preferences.json | 覆盖 + kill miniapp |
| packages.json | adb pull /userdata/miniapp/data/mini_app/packages.json | 一般不需要（pstore 有备份） |

### 5.7 风险与限制

1) **qjsc 是 macOS ARM64 二进制**（S7pro/.../host_tools/qjsc 头 cf fa ed fe 0c 00 00 01），Windows 不能直接编译 .js.bin；改 JS 需 macOS/WSL + 自编 QuickJS 20200705。**只换图片则完全不需要 qjsc。**
2) **cert md5**：verifyAmrContent 逐项校验 size+md5（[PMS]...md5 ... not equal describe md5）；改文件必须重算 cert；manifest.json 自身不在 cert 表，可安全修改。
3) **空 cert 跳过校验**：build_amr.py 注释 "Falcon PMS skips verification when cert is empty"，但只对"新装包"有意义，且空 cert 是否被所有安装路径接受未实测。
4) **A/B 双槽**：安装器每次换槽，回滚前先 ls 确认当前槽与旧槽；旧槽可能被清理。
5) **HOME 不可卸载**：packages.json category=HOME、flag=3、supportUnInstall=false，local_packages_thirdparty.json 标 SystemApp=true Important=true；改坏后恢复依赖原始 amr 安装或 recovery。
6) **OTA 覆盖**：桌面随 OTA 整包替换，修改不持久（也是最终回滚手段）。
7) **设备只读红线**：写操作只允许 /userdata/tmp_x7；安装/杀进程/挂载等状态变更由 lead 统一执行。

## 6. 灵动岛式常驻浮层（问题 4）

### 6.1 已有机制

- **TOP_PANEL 下拉面板**：libfalcon.so 硬编码 appid 8080222501178405（str@0x880978）、initSettingPanel（0xbd943）、SettingPanel::pullToShow/autoHide 等；手势链 TopSwipeGesture/BottomSwipeGesture → Top/BottomSettingPanelGesture；桌面用 $page.$npage.setSupportTopPanel(bool) 控制当前页是否允许拉出（index.js:14 created 先 false；indexPage:6459 锁屏时 !isLocked；indexPage:7411 onSecondaryStartupReady 后 true）。面板包 index.js 的 loadRootPage 按 $falcon.env.custom.theme 选根组件（toppanel/index.js:37-44），并监听 delayHideAppEvent（300ms 后 emit hideAppEvent）。
- **桌面内浮层组件**：OSLoading/PowerOffing/RequestNetwork/toast/traffic/indicator，随桌面页存在（index-e11cf169.js:4211-4220、5108-5118）。
- **编辑态幽灵卡**：MovingStatusCard（§3.4），只在拖动时出现。

### 6.2 modal system=true 浮层（真机已验证，详见 docs/09）

- 页面 VDOM 里 _c("modal",{attrs:{system:"true",cancelable:"false"},style:{...}}) → JQuick::ModalWindow + FLAG_FLOATING（Z 序 10000）；不随 app 退后台消失；appPaused 时 JS 定时器仍跑、VDOM 更新仍重绘（docs/09 §1.3 用 t1/t2 两张截图的时钟 20:05:40→20:05:46 证明）。
- 边界：app 被 onDestroy（返回桌面时桌面会销毁前一个 app）则浮层消失；因此"常驻"取决于宿主 app 的存活。
- 最小示例、manifest、构建与复现步骤见 docs/09-island-and-floating-window.md §2/§3/§7；本文不复述。

### 6.3 第三方在桌面出现卡片/浮层的路径与难度排序

| # | 路径 | 难度 | 改动 | 证据 | 限制 |
|---|---|---|---|---|---|
| 1 | 独立 miniapp + modal system=true 浮层 | ★☆☆☆☆ | 新建 app，页面写 modal | docs/09 已实测 | 浮层随 app 销毁；非桌面原生卡片 |
| 2 | 新 amr + props.addDesktop.y02_1_platform=true | ★★☆☆☆ | 新包 manifest/Icons/AppTitle | §3.7、§4.1/4.4 | 需安装（设备状态变更）；同版本/cert 校验 |
| 3 | 改 TOP_PANEL 包（下拉面板内加内容） | ★★★☆☆ | 重编/patch index-744d6594.js.bin 等 | TOP_PANEL 结构与硬编码见 §6.1 | 面板仅在手势下拉时可见；需 qjsc；appid 硬编码不可换 |
| 4 | 改桌面 app 字节码/资源（新数据源、改布局） | ★★★★☆ | 重编 .js.bin 或换图+重算 cert | §5.4、§5.7 | HOME 不可卸载；qjsc 平台限制；OTA 覆盖 |
| 5 | 原生 C 覆盖层（LD_PRELOAD / 改启动器 / 直接 DRM） | ★★★★★ | 系统层注入 | libfalcon 无第三方插件 ABI；miniapp 由 runDictPen 拉起 | 破坏 OTA/保修；设备红线 |

推荐组合：**桌面入口用路径 2（卡片=图标入口），点开后的"灵动岛"用路径 1（modal 浮层）**；两者都不需要动桌面 app。若必须"桌面上原生风格的新卡片形态"，只能走路径 4。

## 7. 命令速查

    # 设备连通
    C:/Users/Administrator/Desktop/System/adb.exe devices
    adb.exe shell "ls /userdata/miniapp/data/mini_app/pkg/8080222437664451/a"

    # 拉取设备副本（反编译/比对）
    adb.exe pull /userdata/miniapp/data/mini_app/pkg/8080222437664451/a _re/pkg/home/a
    adb.exe pull /etc/miniapp/resources/presetpkgs/8080222437664451.amr _re/backup/home_orig.amr
    adb.exe pull /oem/secondary/etc/miniapp/resources/presetpkgs/8080222501178405.amr _re/preset/toppanel.amr

    # 反编译单个字节码
    python S7pro/youdao-dictpen-s7pro-guide-main/host_tools/falcon_qjs_decompiler.py _re/pkg/home/a/app.js.bin -o _re/decomp/home/app.js
    python S7pro/youdao-dictpen-s7pro-guide-main/host_tools/qjs_disasm.py _re/pkg/home/a/index.js.bin > _re/dis/index.dis.txt
    python S7pro/youdao-dictpen-s7pro-guide-main/host_tools/qjs_dumper.py _re/pkg/home/a/indexPage-b6434364.js.bin

    # 运行时数据
    adb.exe shell "cat /userdata/miniapp/resources/env.json"
    adb.exe shell "cat /userdata/miniapp/data/mini_app/pkg/8080222437664451/data/sharedpreferences/preferences.json"
    adb.exe shell "cat /userdata/miniapp/data/mini_app/packages.json"

    # 日志（JS console + native 混合）
    adb.exe shell "grep -a loadRootPage /userdata/applog/YD_PEN_APP.log | tail"
    adb.exe shell "grep -a -o 'theme-y02-1[^"]*' /userdata/applog/DictPen_*.log | tail"

    # 主题映射（离线）：libyddal_business_core.so 字符串表
    python _re/tools/strdump.py _re/lib/libyddal_business_core.so "theme-|YDPX"

    # Ghidra 反编译 themeName（工程已建，勿再 -import）
    ghidra_12.1.4_PUBLIC/support/analyzeHeadless.bat _re/ghidra_proj x7core -process libyddal_business_core.so -noanalysis -scriptPath C:/Users/Administrator/ghidra_scripts -postScript DecompAt.java 0x229560 0x2296bc

    # 截图（状态变更，lead 执行；休眠时先 hal-screen set 80）
    adb.exe shell "miniapp_cli capture /tmp/x7_home.png"
    adb.exe pull /tmp/x7_home.png _out/x7_home.png

## 8. 证据索引

| 结论 | 证据位置 |
|---|---|
| 桌面 = miniapp 8080222437664451，HOME 类不可卸载 | /userdata/miniapp/data/mini_app/packages.json；/etc/miniapp/resources/local_packages.json；local_packages_thirdparty.json |
| 桌面根页面路由（theme-y03/05/07 才用 vScreenIndex） | _re/dis/index.dis.txt 偏移 39-107；_re/decomp/home/index.js:25-31 |
| index-e11cf169 是默认主题根页面 | _re/decomp/home/index-e11cf169.js:4211-4220、5107-5118 |
| theme-y02-1 936x280 样式 | _re/decomp/home/index-e11cf169.js:3817-3828、4888-4892；indexPage-b6434364.js:7003 |
| themeName 来源（MOCK_THEME→设备名→theme-melon） | Ghidra 反编译 libyddal_business_core.so 0x229560；映射表 0x169a11 起 |
| YDPX7-6 → theme-y02-1 | 设备 system_info.bin device_name；日志 dictpenHome===loadRootPage themeName= theme-y02-1 |
| env.json = $falcon.env.custom（85 key） | /userdata/miniapp/resources/env.json；[YSettingManagerModule] [load] envJson.dump 日志 |
| Card props | _re/decomp/home/Card-66980c69.js:16-57 |
| MovingStatusCard 是幽灵卡 | MovingStatusCard-047a9210.js props/computed posStyle |
| 编辑页与排序持久化 | MovingStatusCardsList.js:503/523/535-545；设备 prefs dictpenHomeSortedItems（43 appid） |
| 卡片列表来自 pm.getInstalledPackages + addDesktop 过滤 | indexPage-b6434364.js:5544-5681、5717-5768 |
| 22 个主题名硬编码 | _re/dis/app.dis.txt 偏移 194-307 |
| 图片引用（76 处 images/32hex.png） | index-e11cf169.js:4/13/18/.../2241/2242 |
| cert 校验逻辑（cert/size/md5 三条日志） | _re/dis/verifyAmrContent.dis.txt；libfalcon strings 0x8aaad8/0x8aab30/0x8aaaf8/0x8aaae0 |
| TOP_PANEL 硬编码 appid 与 SettingPanel | libfalcon.so 字符串 0x880978/0x87cb08/0x87cb48；符号 0xbd943/0x87cbc8 |
| setSupportTopPanel 调用点 | index.js:14；indexPage-b6434364.js:6187/6459/6932/6958/7411/7635-7642 |
| modal 浮层可跨 app 常驻 | docs/09-island-and-floating-window.md §1.1-§1.3、§6 |
| qjsc 是 macOS ARM64 | S7pro/.../host_tools/qjsc 文件头 cf fa ed fe 0c 00 00 01 |
| build_amr cert 规则/空 cert 跳过 | S7pro/.../host_tools/build_amr.py:111/142-167/197/216 |

## 9. 未解问题

1) verifyPackageInstallPath 是否在每次启动时对已安装目录复检（符号与失败日志存在，调用点未定位）——决定"原地改安装目录"是否可行。
2) 同版本 amr 重装是否被 PMS 接受（HOME 包尤其重要）；若拒绝，需要 version 提升策略。
3) 空 cert 的包在实际安装路径上是否一律跳过校验（build_amr.py 注释如此，但未真机验证）。
4) MOCK_THEME 环境变量如何注入 miniapp 进程（YEnvironment::value 的取值来源未定位；/usr/bin/runDictPen、/etc/init.d 未见设置）。
5) 桌面 app 的 libs/*.so 数字后缀（_633781129）生成规则（内容哈希？时间？）。
6) dictpenHome native 模块 requestData("local/interface/resetArticle") 等接口的数据结构（卡片的非图标类状态数据可能来自它）。
7) TOP_PANEL 三套根页面（index-744d6594 / hScreenIndex / vScreenIndex）分别对应哪些主题、内容差异多大。
8) 桌面 app 是否有隐藏的"卡片数据源/服务"（如 dictpenHomeSortedItems 之外的排序/推荐数据）——目前 JS 层只看到 prefs + pm。

## 附录 A：Card 各主题尺寸（Card-66980c69.js 分支统计）

反编译中出现的卡片尺寸（px，按主题分支）：76x76、100x111、120x120、122x122、138x138、140x160、154x154、156x160、164x198、174x162、186x186、204x208、220x220、226x226、228x228、256x256/266、257x226、287x256。不同主题对应不同值，theme-y02-1 走其中白底/圆角的一组（具体分支以 Card 文件对应 theme-y02-1 的 computed 为准）。

## 附录 B：addDesktop 键全集与 y02_1_platform 命中包

32 键全集：almond、apollo、cherry、coco、d2、d3、exam、hermes、hermes_plus、kiwi、mango、melon、olive、orange、p6、peach、pear、pineapple、plum、popcorn、y02、y02_1、y03、y05、y06、y07、y08、y09、y09p、y11、y24、x3s。

y02_1_platform=true 的 11 个包：8001725935438060（RECITER）、8001666679481944（IM_PANEL_DICT）、8001670668055425（RECORD_SERVICES）、8001671616562847（PARENTCONTROL）、8001782559140681（学习计划）、8001788800000011（Lumo邮箱）、8001650599023931（MEDIAPLAYER）、8080212246010681（WORD_BOOK）、8001687764241349（LoliMedia）、8001749691786666（PulseBox）、8080282263329158（USER_CENTER）。

---

本文与 docs/09-island-and-floating-window.md（浮层真机验证）、docs/01-system-overview.md（系统/启动/进程）、docs/08-toolchain-and-workflow.md（编译/打包/安装命令）配合阅读。
