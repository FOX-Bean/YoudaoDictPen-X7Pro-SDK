# X7 Pro MiniApp JavaScript API 参考

> 目标设备：有道词典笔 X7 Pro（Rockchip RK3562 / aarch64 / Linux 5.10.160 / Buildroot / 无 Android）
> 运行时：/usr/bin/miniapp + /usr/lib/libfalcon.so（QuickJS 2020-07-05 + greenui(Skia) + DRM NativeWindow + JSAms）
> 文档定位：第三方开发者在 X7 Pro 上编写 Falcon/QuickJS 小程序时，**到底有哪些 JS 全局对象、模块与原生能力可用，以及怎么调用**。

## 本文档的证据基础

本文的每一条结论都来自以下**本地静态分析产物**（本仓库内可复核）。凡是标【实测】的，表示证据链完整（符号表 / 字节码反汇编 / 真实调用点三者互证，或曾被 x7sdk 开发链路端到端跑通）；标【推断】的表示由命名、调用形态或 S7 Pro 文档类比得出，未在 X7 Pro 上直接验证；标【未验证】的表示目前只有单一弱证据。

| 证据类别 | 具体来源（工作区相对路径） | 用途 |
|---|---|---|
| 框架字节码 atom 表 | _re/framework/framework_dump.txt（js-framework.min.bin 的结构 dump，1137 个 atom） | 框架层 API 名字的**最硬证据** |
| 框架字节码 atom 表 | _re/jsapi_syms/nvue.dump.txt、_re/jsapi_syms/jsfmservice.dump.txt | nvue 与 service 框架 API |
| 框架反编译 | _re/decomp/framework/{js-framework.min.js, jsfm-nvue.js, jsfm-service.js, qjs-dbus.js, events.js, util.js} | 读实现结构（反编译质量差处只用 atom） |
| 原生库动态符号表 | _re/jsapi_syms/*.syms.txt（由 _re/elf_jsapi.py 解析 .dynsym 生成） | JSAPI 模块注册符号、Proxy 类名 |
| 原生库字符串表 | _re/jsapi_syms/*.strings.txt（由 _re/x7_strings2.py 按 section 抽取） | 方法名 / 事件名 / 错误串 |
| 系统 JSAPI 库 | _re/lib/libjsapi_export_core.so（1451944B，设备 /etc/miniapp/jsapis/ 同步副本）、_re/lib/libjsapi_export.so（448408B，来自 /oem/secondary/etc/miniapp/jsapis/）、_re/lib/libjsapi_proxy.so、_re/lib/libydhal_devices.so、_re/lib/libydhal_base.so | 系统级原生模块清单 |
| 官方 demo 包 | _re/demo_record_full/（appid 8001670668055425「录音服务」的完整解包） | 服务（Service）注册与页面调用范例 |
| demo 反汇编 | _out/demo_index_disasm.txt、_out/demo_page_disasm.txt、_out/demo_app_disasm.txt；_re/dis/ 目录 | 页面生命周期 / 服务 import 的精确语义 |
| 桌面 app 真实调用 | _re/decomp/home/*.js（70 个文件，来自 _re/pkg/home/a/） | 每个原生模块在 JS 侧的真实 import / new / 调用形态 |
| 设备侧清单 | adb shell ls/find 只读命令（serial MFB1400010602289） | 系统与各 app 私有的 libjsapi_*.so 分布 |
| S7 Pro 文档（仅概念参考） | S7pro/youdao-dictpen-s7pro-guide-main/docs/（59 篇） | 命名体系与设计意图的旁证，**不代表 X7 Pro 版本行为** |

**版本事实**（证据：atom 表 + 反编译）：

- js-framework.min.bin 的启动日志 atom 为 START JS FRAMEWORK 0.0.32, Build 2021-10-28 16:11. (Vue: 2.6.12)（_re/framework/framework_dump.txt atom[3]）。
- jsfm-nvue.js.bin 的启动日志为 START JS FRAMEWORK 1.3.0, Build 2023-12-01 15:24，含 __NVUE_MVVM__:true、__WEEX__:true、__VERSION__:2.6.12（_re/jsapi_syms/nvue.dump.txt atom[36]）。
- jsfm-service.js 与 jsfm-nvue.js 都以 export default "1.3.0" 暴露版本（_re/decomp/framework/jsfm-service.js:44、_re/decomp/framework/jsfm-nvue.js:2040），并写入 globalThis.frameworkVersion（atom[1090]）。
- 所有 .js.bin 均为 QuickJS 2020-07-05 字节码；manifest 中 quickjs:{version:'20200705', bigNum:false}。

**复现本文所有 atom 证据的命令**（Windows，工作区根目录执行）：

```bat
set PYTHONIOENCODING=utf-8
C:\Users\Administrator\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe ^
  sdk\tools\qjs_dumper.py _re\framework\js-framework.min.bin > _re\jsapi_syms\jsframework.dump.txt
C:\Users\Administrator\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe ^
  sdk\tools\qjs_dumper.py _re\framework\jsfm-nvue.js.bin > _re\jsapi_syms\nvue.dump.txt
C:\Users\Administrator\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe ^
  sdk\tools\qjs_disasm.py _re\demo_record_full\page.js.bin > _out\demo_page_disasm.txt
```

**复现符号/字符串证据的命令**：

```bat
C:\Users\Administrator\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe ^
  _re\elf_jsapi.py _re\jsapi_syms _re\lib\libjsapi_export_core.so _re\lib\libjsapi_export.so _re\lib\libjsapi_proxy.so
C:\Users\Administrator\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe ^
  _re\x7_strings2.py _re\jsapi_syms _re\lib\libjsapi_export_core.so _re\lib\libjsapi_export.so
```

---

## 0. 阅读约定：稳定性标注

| 标注 | 含义 |
|---|---|
| 【实测】 | 在 X7 Pro 上由字节码反汇编/符号表/真实调用点三方互证，或由 sdk/ 开发链路端到端运行验证过 |
| 【推断】 | 名字与调用形态清楚，但未在 X7 Pro 上直接运行验证（常见于 Manager 包装类的方法语义） |
| 【未验证】 | 只有单一弱证据（例如只在一个字符串表里出现过） |
| 【S7 沿用】 | 来自 S7 Pro 文档的概念（不同芯片 CV1813H ARMv7、不同屏幕 240x1020、不同框架版本），在 X7 Pro 上未复核 |

另外所有 API 都需区分**可用范围**：

- **全局（任何包）**：$falcon / $page / $app / $npage / $root 等框架对象，以及 libjsapi_export_core.so + libjsapi_export.so 注册的系统模块。
- **仅 HOME/预置包**：如 dictpenHome、settings、appStoreIndependent 等 app 私有 libjsapi_*.so 注册的模块；第三方包 import 同名模块会失败（模块由加载该包的 libs/ 提供）。

---

## 1. 全局对象与入口

Falcon 运行时在 QuickJS 全局作用域里注入的对象并不多，主要就是 $falcon（框架单例），以及页面/组件上下文上的 $page / $app / $root / $npage。下面逐个给出**定义证据**与**真实调用点**。

### 1.1 $falcon —— 框架单例

定义位置：jsfm-service.js 末尾 `Falcon.$falcon = new Falcon()`，并把 $falcon 暴露到全局（_re/decomp/framework/jsfm-service.js；atom[991] '$falcon'、atom[253] '$_Falcon'、atom[1090] 'frameworkVersion'）。

$falcon 上的成员分为四类：类（App/Page/Service/Event）、导航与生命周期控制、环境变量 env、事件总线与底层 jsapi 通道。

#### 1.1.1 页面/应用基类

| 成员 | 证据 | 说明 |
|---|---|---|
| $falcon.App | frame atom[205] 'App'；demo app.js.bin 中含 'useDefaultBasePageClass' 与 '__AppClazz' | App 基类，app.js 里 class App extends $falcon.App |
| $falcon.Page | frame atom[213] 'Page'；demo index.js.bin 的 class 定义（_out/demo_index_disasm.txt:117 define_class） | Page 基类，页面模块默认 export 必须继承它 |
| $falcon.Service | demo record-service.js 顶层 get_var '$falcon' + get_field 'Service' + define_class | 服务基类（前后台常驻逻辑的载体） |
| $falcon.Event / $falcon.EventEmitter | jsfm-service.js 中 FalconEvent 类；_re/decomp/framework/events.js 为完整 Node EventEmitter | 事件对象基类，模块上的 XXXChanged 事件即它的实例【推断】 |
| $falcon.useDefaultBasePageClass(cls) | frame atom[227] 'useDefaultBasePageClass'；错误串 atom[1094] 'DefauBasePageClass must extend from $falcon.App'（原文如此拼写） | 设置默认 BasePage 类；BasePage **必须**继承 $falcon.App（注意报错文案写的是 App，不是 Page，属于框架自身的文案 bug） |

最小 app.js（与官方 demo 完全同构，证据：_re/decomp/demo/app.js + _out/demo_app_disasm.txt）：

```js
import BasePage from './BasePage.js';
import IndexPage from './pages/index/index.js';

class App extends $falcon.App {
  onLaunch(options) {
    super.onLaunch(options);
    $falcon.useDefaultBasePageClass(BasePage);
  }
  onShow() { super.onShow(); }
  onHide() { super.onHide(); }
  onDestroy() { super.onDestroy(); }
}

App.meta = {
  pages: { index: 'pages/index/index.js' },   // 页面名 -> 页面文件（编译后为 .js.bin）
  options: { style: { lessPaths: 'styles' } },
  services: { 'record-service': 'services/record-service.js' }, // 服务注册表
  meta: { otaVersion: '4.34.0' },
  props: { supportUnInstall: false, addDesktop: false },
};
App.meta.name = 'record_service';
App.meta.version = '2.34.0';
App.meta.isSingleJsBundle = false;

$falcon.__AppClazz = App;
$falcon.__loadModuleDefault = function (e) { console.log(e.message, e.stack); };
export default App;
```

要点（【实测】来自 demo 的反汇编与 x7sdk hello 链路）：

- app.js 必须把 App 类赋给 $falcon.__AppClazz，否则运行时不会把它当 App；
- $falcon.__loadModuleDefault 是模块加载失败的兜底函数，官方 demo 用它打印 e.message/e.stack；
- App.meta.pages 的键就是 navTo 的目标名；值为相对包根的 js 路径；
- App.meta.services 的键是服务名，页面上通过框架的服务代理取得实例（见 4.4）。

#### 1.1.2 导航

| 成员 | 证据 | 说明 |
|---|---|---|
| $falcon.navTo(url, params, options?) | frame atom[218] 'navTo'、atom[1083] 'navToApp'、atom[1084] 'navToPage'、atom[1085] '$falcon.navTo(target) error, params target is null or empty!' | 页面跳转。**两种形态**：站内 navTo('pageName', {query})；跨应用 navTo('falcon://AppName/pagePath', {query}, {launchMode, inAnimation, outAnimation}) |
| $falcon.closeApp() | frame atom[219] 'closeApp'；_re/decomp/home/indexPage-b6434364.js:6799 | 关闭当前 App（回到桌面/上一个 App） |
| $falcon.closePageByName(name) | frame atom[220] 'closePageByName' | 按页面名关闭 |
| $falcon.closePageById(id) | frame atom[221] 'closePageById' | 按页面 id 关闭 |

站内跳转【实测】（_out/demo_page_disasm.txt，page.js 的 jump 方法）：

```js
// 反汇编：get_var '$falcon' ; get_field2 'navTo' ; push_atom_value 'index' ; object{from:'page'} ; call_method 2
jump() { $falcon.navTo('index', { from: 'page' }); }
```

跨应用跳转【实测】（_re/decomp/home/indexPage-b6434364.js:4707-4713，桌面 app 点开子 app）：

```js
$falcon.navTo('falcon://' + appid + '/index', { from: 'entrance', value: card }, {
  launchMode: 'multi-instance',
  inAnimation: this.navToAnimation.inAnimation,
  outAnimation: this.navToAnimation.outAnimation,
});
```

另一个跨应用调用样例在 _re/decomp/home/indexPage-b6434364.js:2926（跳设置页 wifi）：$falcon.navTo('falcon://' + Settings + '/wifi')，说明 **falcon:// 后既可以跟 appid，也可以跟 App.meta.name 形式的逻辑名**【推断：本机同时存在两种注册名，需按桌面 app 的 Constant-abffd079.js 常量核对】。

#### 1.1.3 环境变量 env.custom —— 官方推荐的跨应用共享状态

frame atom[4] 'env'、atom[1126] 'custom'、atom[1127] 'system_env_custom_theme'、atom[1115] '_apply_page_mode'；jsapi_proxy 侧有 JQuick::setCustomEnvJson / getCustomEnvJson / getEnvJson（_re/jsapi_syms/libjsapi_proxy.so.syms.txt）。

【实测】用法（_re/decomp/home/index.js，pageShowing 钩子）：

```js
$falcon.env.custom.$set('isShowdictpenHome', true);       // 写
const v = $falcon.env.custom.multiScan_littleP;          // 读
$falcon.env.custom.$set('multiScan_littleP', true);
const theme = $falcon.env.custom.theme;                  // 主题对象
```

【实测】主题切换（_re/decomp/home/ApolloCard-d55c6da9.js:74）：

```js
$falcon.env.custom.theme.globalThemeName = 'theme-apollo';
```

注意：custom 是**按 key 存 JSON 的全局 KV**，写值时用 $set(key, value)，读值时直接当对象属性读；值会被序列化（jsapi_proxy 的 _serializeJson/_deserializeJson，证据：jqutil_v2::_serializeJson / _deserializeJson 符号）。

#### 1.1.4 全局事件总线：$falcon.on / off / trigger

【实测】_re/decomp/home/indexPage-b6434364.js:4086/4091（mounted / beforeDestroy）：

```js
mounted()        { $falcon.on('preventSliding', this.preventSliding); }
beforeDestroy()  { $falcon.off('preventSliding', this.preventSliding); }
```

【实测】_re/decomp/home/DeleteAppDialog.js:74（跨页面/跨 app 广播）：

```js
$falcon.trigger('removeAppResult', { result: 'success' });
```

语义与 Node EventEmitter 对齐（jsfm-service.js 的 FalconEvent / _re/decomp/framework/events.js 提供完整 EventEmitter）：on=addListener、off=removeListener、trigger=emit。事件名是**全局字符串**，不同 app 之间通过它广播（例如桌面 app 广播 removeAppResult 给设置页）。

#### 1.1.5 底层 JSAPI 通道：$falcon.jsapi

frame atom[1092] 'jsapi'、atom[1088] 'conflict jsapi:'、atom[1087] ', api:'。

【实测】_re/decomp/home/MovingStatusCardsList.js:538：

```js
$falcon.jsapi.storage.setStorage({ data: { key: 'dictpenHomeSortedItems', value: json } }, cb);
```

说明：$falcon.jsapi 是**模块名 -> API 名 -> 函数**的一级命名空间映射，由 jsfm-service.js 的 _modular()/modular() 把各原生模块的方法按首个点号拆分挂载（见 2.4）。它对开发者是**半私有 API**：方法签名由原生库决定，没有 Promise 化的保证（jsfm-service 里另有 _promisefy 包装，但只有走 $service_proxy 的模块才自动 Promise 化，见 3.9）。

#### 1.1.6 其它 $falcon 成员（弱证据，标注推断）

| 成员 | 证据 | 结论 |
|---|---|---|
| $falcon.asrScene | _re/decomp/home/vScreenIndex-5a6bb3cc.js:13198 | 【未验证】疑似语音场景枚举/配置，仅此一处出现 |
| $falcon.getRegisteredModules() / requireModule(name) | frame atom[167]/[168]、atom[423] 'isRegisteredModule'、atom[425] '[JS Framework] Failed to requireModule("' | 【推断】框架内部模块注册表访问器，第三方业务不建议直接用 |
| $falcon.registerModules / _registerModule / callModule / callNativeModule | frame atom[449]/[228]/[142]/[460] | 【推断】框架内部模块总线 |
| $falcon.changeTheme / doChangeTheme | frame atom[249]/[250]、atom[251]/[252] 主题广播注册/注销 | 【推断】主题切换；实际 app 更常用 env.custom.theme |
| $falcon.__pages / _modules / $meta / $_appInfo | frame atom[1095]/[1096]/[1099]/[1093] | 【推断】框架内部状态表，**不要改** |

### 1.2 $page —— 当前页面的 JS 句柄

frame atom[1118] '$page'、atom[1116] '$_page'、atom[1075] '$pageId'、atom[1111] '$pageName'、atom[1124] '$currentPageId'、atom[1122] 'onPageLifeCycle'。

| 成员 | 证据 | 说明 |
|---|---|---|
| this.$page.loadOptions | _re/decomp/home/indexPage-b6434364.js:6131-6133（this.$page.loadOptions.from / startVerifyTimestamp）、DeleteAppDialog.js:100（this.$page.loadOptions.removeAppInfo） | navTo 传进来的 query 对象，等价于 onLoad(query) 的参数 |
| this.$page.finish() | _out/demo_page_disasm.txt（finishPage: get_loc0; get_field '$page'; get_field2 'finish'; call_method 0）；DeleteAppDialog.js:95 | 关闭当前页面 |
| this.$page.$npage | _re/decomp/home/index.js:14 等 | 原生页面句柄，见 1.4 |
| this.$page._instance | _re/decomp/framework/jsfm-nvue.js:90 | 【推断】nvue 侧 Vue 实例引用 |

### 1.3 $app —— 当前 App 的 JS 句柄

frame atom[1097] '$app'、atom[1093] '$_appInfo'、atom[1098] '__AppClazz'。

| 成员 | 证据 | 说明 |
|---|---|---|
| this.$app.finish() | _out/demo_page_disasm.txt（finishApp: push_this; get_field '$app'; get_field2 'finish'）；_re/decomp/home/indexPage-b6434364.js:6606 | 结束整个 App（不只是当前页） |
| this.$app.version.osAppVersion | _re/decomp/home/vScreenIndex-5a6bb3cc.js:13197 | App 版本信息对象【推断】还含 name/version 等字段，来源于 manifest |

注意：$app 只存在于页面/组件上下文里（this.$app），全局作用域里没有 $app。frame atom[1097] 的 $app 是框架内部挂载点。

### 1.4 $npage —— 原生页面句柄（Native Page）

$npage 是 this.$page.$npage 的简称，**不在 frame 的 atom 表里**（对 _re/framework/framework_dump.txt 全文检索 npage 无命中），说明它由 miniapp 原生侧在创建页面时挂到 page 对象上，而不是 JS 框架定义。

【实测】已验证的两个方法：

| 方法 | 证据 | 语义 |
|---|---|---|
| this.$page.$npage.setSupportTopPanel(bool) | _re/decomp/home/index.js:14（created 里 setSupportTopPanel(false)）、indexPage-b6434364.js:6187/6459/6932/6958/7411 | 是否允许顶栏（悬浮通知栏/状态栏）覆盖本页；true=允许 |
| this.$page.$npage.setDisableLeftSwipeBack(bool) | _re/decomp/home/vScreenIndex-5a6bb3cc.js:25973 | 是否禁用左滑返回手势；true=禁用 |

【推断】同一族还有 setDisableRightSwipeBack、setFullScreen、setKeepScreenOn 等（命名规律），但在 X7 Pro 本地样本中没有调用点，未验证。

典型用法（在页面 created 或 onLoad 里调用）：

```js
created() { this.$page.$npage.setSupportTopPanel(false); }  // 全屏页面，不要顶栏
```

### 1.5 $root 与 $createElement

| 成员 | 证据 | 说明 |
|---|---|---|
| $root | frame atom[917] '$root'（Vue 2 内部属性） | 【推断】Vue 根实例，vue 官方语义；仅组件树内部可用，业务代码不建议依赖 |
| $createElement / _c | frame atom[830] '$createElement'、atom[165] 'createElement'、atom[407] '[createElement](' | render 函数里的 h 函数。**注意**：Falcon 的 h 创建的是原生组件（div/text/img/scroller…），不是 HTML 元素 |
| $falcon.create? | 无 atom 证据 | **不存在** $falcon.createElement；网上若看到这种写法是错的 |

【实测】render 的正确写法（x7sdk templates/hello + demo 页面）：

```js
render(h) {
  return h('div', { style: { flexDirection: 'column', padding: '20px' } }, [
    h('text', { style: { fontSize: '40px', color: '#fff' } }, 'Hello X7 Pro'),
  ]);
}
```

---

## 2. 框架层：四个框架二进制的组成与 API

设备上 /etc/miniapp/resources/framework/ 下有 4 类 JS 字节码，本地副本在 _re/framework/：

| 文件 | 大小 | 作用 | 本地分析产物 |
|---|---|---|---|
| js-framework.min.bin | 110905B | 旧版 Falcon JS 框架（0.0.32，Vue 2.6.12），提供 App/Page/navTo/模块系统 | _re/framework/framework_dump.txt（1137 atoms）、_re/decomp/framework/js-framework.min.js |
| jsfm-nvue.js.bin | 60023B | 新版 MVVM 框架（1.3.0，Build 2023-12-01，Weex 风格 nvue） | _re/jsapi_syms/nvue.dump.txt、_re/decomp/framework/jsfm-nvue.js（反编译质量差，以 atom 为准） |
| jsfm-service.js.bin | 4991B | 服务（Service）/模块注册框架，定义 $falcon | _re/jsapi_syms/jsfmservice.dump.txt、_re/decomp/framework/jsfm-service.js |
| js_modules/{events,util,qjs-dbus}.js.bin | 见下 | Node EventEmitter、inherits、D-Bus 绑定 | _re/decomp/framework/{events,util,qjs-dbus}.js |

**为什么必须用 atom 表**：jsfm-nvue.js.bin 的反编译结果有大量三元/短路求值重建错误（官方 decompiler 的已知缺陷），但 atom 表是字节码里原样存储的常量池字符串，**导出/调用名字以 atom 为准**。下表所有 frame atom[N] 均可在 _re/framework/framework_dump.txt 里按行号复核。

### 2.1 js-framework.min.bin：App/Page 生命周期与页面管理 API

| atom# | 字符串 | 归属/语义 |
|---|---|---|
| 205 | App | App 基类 |
| 206-209 | onLaunch / onShow / onHide / onDestroy | App 生命周期四个钩子 |
| 213 | Page | Page 基类 |
| 214 | setRootComponent | 页面绑定根组件（**必须调用**，见 4.3/7） |
| 215-217 | onLoad / onNewOptions / onUnload | Page 生命周期钩子 |
| 218-221 | navTo / closeApp / closePageByName / closePageById | 导航 |
| 226-227 | initAppContext / useDefaultBasePageClass | 初始化上下文、设置默认 BasePage |
| 229-235 | _dispatchModuleEvent / _performAppLifeCycle / launchApp / showApp / hideApp / destroyApp / onAppError | App 状态机（框架内部） |
| 237-248 | loadPage / __loadPage / _performPageLifeCycle / showPage / newPageOptions / hidePage / unloadPage / getPage / forceUpdatePage / tryForceUpdateCurrentPage / tryForceUpdateAllPage | Page 状态机（框架内部） |
| 1063-1080 | eventMap / _uniqueId / findIndex / launchOptions / onLaunch: / onError: / viewPort / _component / root component has set! / loadOptions / onLoad: / newOptions / onNewOptions: / onShow,instance: / onHide,instance: / onUnload,instance: | 生命周期分发实现（错误串 root component has set! 说明 setRootComponent 重复调用会被忽略） |
| 1094 | DefauBasePageClass must extend from $falcon.App | useDefaultBasePageClass 的类型检查报错 |
| 1105-1108 | $animation / loadKeyframes / __KEYFRAMES / please NOTE no $animation module | 动画模块（未随包提供，有兜底提示） |

### 2.2 jsfm-nvue.js.bin：MVVM/Weex 侧 API

| atom# | 字符串 | 语义 |
|---|---|---|
| 2-6 | FalconEvent / App / Page / FalconModule / WeexInstance | 类 |
| 21-29 | JSAPI / canObserverHook / falconPluginFactory / vue_factory / instanceOptions / createVueClass / destroyInstance / createVueModuleInstance / createInstance | 实例与 Vue 集成 |
| 23 | falconPluginFactory | Vue 插件工厂（$falcon 通过它注册 Vue 插件） |
| 30-33 | COPYS_FROM_APPCONTEXT_TO_FALCON / EVENT_REGEXP / setTimeoutNative / setNativeTimer | 上下文同步、定时器 |
| 46-54 | getDlogFun / parseQuery / parseUri / init / register / unRegister / trigger / on / off | 事件与 URI 工具（register/trigger/on/off 即 $falcon.on/trigger 的实现层） |
| 55-58 | NextTick / handleError / MvvmEnv / $nextTick | 下一帧/错误处理 |
| 38-45 | scheme / slash / host / port / path / query / hash | URI 解析字段（navTo 的 falcon:// 解析） |

【实测】nvue 框架与旧 js-framework **共存**：具体用哪个取决于包 manifest 的编译目标与页面写法。桌面 app 用旧框架（_re/pkg/home/a 里 index.js.bin 含 $npage/$root，且 js-framework 的 0.0.32 atom 与页面报到一致）；录音 demo 也用旧框架（其 index.js.bin 含 setRootComponent，而 jsfm-nvue 的 atoms 中没有 setRootComponent）。

### 2.3 jsfm-service.js.bin：Service / 模块注册框架（$falcon 的定义者）

反编译结构（_re/decomp/framework/jsfm-service.js，全文仅 1770 字符，可信度高）：

| 符号 | 语义 |
|---|---|
| FalconEvent | 事件类（带 on/off/trigger） |
| FalconModule | 模块类：保存 modules 列表与 api 映射 |
| _promisefy(fn) | 把回调式 api 包成 Promise：返回 function(options, callback){ return new Promise(...) } |
| _modular(obj) / modular(obj) | 遍历 Object.keys(obj)，按 apiName.split('.') 建嵌套命名空间；冲突时抛 Error('conflict moduleName: ' + ...)、Error('conflict jsapi: ' + ...) |
| Service | 服务基类；含正则 '^(.+)\\.([^.]+)$' 解析 serviceName.apiName |
| ServiceProvider | 服务提供者（页面侧拿服务实例的代理） |
| Falcon / Falcon.$falcon = new Falcon() | 框架单例 |
| export default '1.3.0' | 版本号，并写 globalThis.frameworkVersion |

对应 atom：1086 'conflict moduleName: '、1087 ', api:'、1088 'conflict jsapi:'、1089 'native'、1090 'frameworkVersion'、1091 'transformerVersion'、1092 'jsapi'、1114 'module conflict:'。

**模块注册协议**（【推断】但结构与 native 导出一一对应）：原生库通过 *_module_init_jsapis 拿到 JSContext 后，把 { apiName: fn } 交给 modular()，于是 JS 侧可以用 import xxx from '<moduleName>' 或 $falcon.jsapi.<moduleName>.<apiName> 访问。

### 2.4 js_modules/qjs-dbus.js.bin：D-Bus 的 JS 绑定

证据：_re/decomp/framework/qjs-dbus.js 第 1 行 `import {*} from 'dbus'; import util from 'util'; import events from 'events';`，export default DBus（qjs-dbus.js:544）。

| API | 签名/语义 |
|---|---|
| new DBus() / dbus.getBus(0或1) | 系统总线(0)/会话总线(1)，见 Bus 构造里 connection = _dbus.getBus(0) / (1) |
| Bus.prototype.getInterface(serviceName, objectPath, interfaceName, cb) | 取得 Interface，回调式 |
| Interface.prototype.init(cb) | 把 introspect 得到的 method/signal 定义挂到实例上 |
| Interface.prototype.callMethod / setProperty / getProperty / getProperties | 方法调用与属性读写（callback 或 options+callback） |
| Interface.prototype.registerSignalHandler / Bus.prototype.addSignalFilter(sender, objectPath, interfaceName, cb) | 信号订阅（addSignalFilter 里拼 type=signal,sender=...,interface=...,path=...） |
| Bus.prototype.disconnect/reconnect/introspect/getUniqueServiceName/setMaxMessageSize | 连接管理 |
| ServiceInterface(object, interfaceName) + addMethod/addProperty/addSignal | 导出自己的 D-Bus 服务 |
| Utils.Signature(type) | 只支持有限签名：v, s, d, b, av, a{sv}（反编译里可见的返回分支） |

这意味着：**小程序除了 jsapi 模块，还可以通过 'dbus' 原生模块直接和系统守护进程通信**【推断：设备上确实存在 runWifiMgr/runBtMgr/runOtaMgr 等 dbus 服务进程】。

### 2.5 js_modules/events.js.bin 与 util.js.bin

- events.js：完整 Node EventEmitter 移植（_re/decomp/framework/events.js:277 export default EventEmitter; :279 export { once };）。可用 API：on/addListener、once、prependListener、prependOnceListener、off/removeListener、removeAllListeners、emit、listenerCount、listeners、rawListeners、eventNames、setMaxListeners/getMaxListeners（默认 10）、once(emitter, name) 返回 Promise。emit 'error' 且无监听者会 throw。
- util.js：只有 inherits（_re/decomp/framework/util.js 全文；export default { inherits }），用于把类做成 EventEmitter 子类。

在业务代码里通常不需要 import 这两个模块——框架已经替你把事件对象挂在原生模块上（见 3.7/4.4）。

---

## 3. 原生 JSAPI 桥：.so 导出符号 → JS 模块

这一章回答开发者最关心的问题：**导入哪个模块名，能拿到什么对象，方法怎么调**。全部结论来自 .dynsym 符号表与字符串表，并由桌面 app / 录音 demo 的真实 JS 调用点反向印证。

### 3.1 加载机制与库的分层

miniapp 启动时按以下顺序装入 JSAPI 原生库，每个库向 QuickJS 注册一个或多个 ES 模块：

| 层 | 库 | 设备路径 | 大小 | 注册模块数 | 证据 |
|---|---|---|---|---|---|
| 基础对象模型 | libjsapi_proxy.so | /usr/lib/libjsapi_proxy.so（本地 _re/lib/） | 657304B | - | dynsym 1384（defined 1212），含 JQBaseObject/JQBaseRef/jqutil_v2 序列化符号 |
| 系统核心 | libjsapi_export_core.so | /etc/miniapp/jsapis/libjsapi_export_core.so | 1451944B | 21（含 custom 钩子） | dynsym 3689（defined 3229），21 个 *_module_init_jsapis |
| OEM 扩展 | libjsapi_export.so | /oem/secondary/etc/miniapp/jsapis/libjsapi_export.so | 448408B | 12 | dynsym 1275（defined 1097） |
| app 私有 | libs/arm64-y02_1/libjsapi_<name>.so | /userdata/miniapp/data/mini_app/pkg/<appid>/…/libs/ | 各不同 | 1~4 | 设备 find 结果（见 3.10） |

**注册协议**（【实测】符号名 + 结构推断）：每个库导出 `custom_init_jsapis(JSContext*)`、`custom_init_jsapi_core(JSContext*)` 与一批 `<moduleName>_module_init_jsapis`，返回该模块的 API 对象，交给 jsfm-service.js 的 modular() 注册。因此 **JS 侧模块名 = 符号名去掉 _module_init_jsapis 后缀**。

三个特例要记住：

- sound_player 的符号是下划线风格，但 JS 侧 import 的是 camelCase 的 'soundPlayer'（证据：_re/decomp/home/soundPlayerManager-a18b95e5.js:1 `import soundPlayer from 'soundPlayer'`）。说明注册名可与符号名不同，**以 desktop app 的真实 import 为准**。
- headSetInfo 符号同为 headSetInfo_module_init；JS 侧 import 'headSetInfo'（_re/decomp/home/headSetManager-4e76944e.js）。
- app 私有库的模块名与包同名域（如 record、capt、speech、poemRecite 来自 libjsapi_record.so），**只有加载该 app 时才存在**。

### 3.2 系统核心模块清单（libjsapi_export_core.so）

| JS 模块名 | 初始化符号（偏移/大小） | 对应 Proxy 类 | 备注/自定义导出 |
|---|---|---|---|
| wifi | wifi_module_init_jsapis @0x111438(20) | JSWifiProxy | |
| bluetooth | bluetooth_module_init_jsapis @0xec0a8(48) | JSBlueToothProxy | |
| brightness | brightness_module_init_jsapis @0xf0968(48) | JSBrightnessProxy | |
| volume | volume_module_init_jsapis @0x10f3bc(48) | JSVolumenessProxy | 音量键/音量值 |
| gsensor | gsensor_module_init_jsapis @0xf9f48(48) | JSGsensornessProxy | 重力/姿态 |
| headSetInfo | headSetInfo_module_init_jsapis @0xfbd00(48) | JHeadSetInfoProxy | 耳机状态 |
| headCamera | headCamera_module_init_jsapis @0xcbd1c(20) | JSHeadCameraProxy | 头戴/摄像头预览 |
| sound_player | sound_player_module_init_jsapis @0xdcd50(48) | JSSoundPlayerProxy | JS 侧 import 'soundPlayer' |
| systemInfo | systemInfo_module_init_jsapis @0x103a40(48) | JSystemInfoProxy | getHandedness 等 |
| global | global_module_init_jsapis @0xa69d4(36) | JSGlobalProxy | showToast/powerOff/themeName |
| buttonEvent | buttonEvent_module_init_jsapis @0xf3338(48) | JSButtonEventModuleProxy | 物理键事件 |
| logmanager | logmanager_module_init_jsapis @0xdb578(20) | JSLogManagerProxy | logSpy |
| tel | tel_module_init_jsapis @0x106850(20) | JSTelProxy | 电话 |
| lte | lte_module_init_jsapis @0x10234c(20) | JSLteProxy | 4G |
| userCenterCommon | userCenterCommon_module_init_jsapis @0x1150a4(56) | JSUserCenterCommonProxy | 账号 |
| andlink | andlink_module_init_jsapis @0xe9ef8(48) | JSAndLinkProxy | 移动和家亲/联动【推断】 |
| alipay | alipay_module_init_jsapis @0xe7a94(48) | JSAliPayProxy | 支付宝支付码 |
| httpbridge | httpbridge_module_init_jsapis @0xcd2a4(20) | JSHttpBridgeProxy | HTTP 桥 |
| sseBridge | sseBridge_module_init_jsapis @0xd14c8(20) | JSSSEBridgeProxy | SSE/云签名；另有 buildSignedUrl(std::string const&, JQuick::Json const&, std::string const&)@0xd2130(1244) |
| str_utils | str_utils_module_init_jsapis @0x119350(48) | JSStrUtilsProxy | md5sum、createUuid、pinyin 等工具 |
| stitch | stitch_module_init_jsapis @0xe62d0(20) | JSStitchProxy | 拼接【推断】 |
| custom_init_jsapis | custom_init_jsapis @0xdb284(4) | - | 库级钩子 |
| custom_init_jsapi_core | custom_init_jsapi_core @0xdaf9c(744) | - | 核心初始化（744B，注册所有模块） |

### 3.3 OEM 扩展模块清单（libjsapi_export.so）

| JS 模块名 | 初始化符号 | Proxy 类 | 说明 |
|---|---|---|---|
| batteryInfo | batteryInfo_module_init_jsapis @0x3db58(52) | -（在 core 侧无类；模块自带） | 电量/充电状态 |
| pin | pin_module_init_jsapis @0x40184(204) | JSPinnessProxy | PIN 码/锁屏状态，初始化体较大（204B）|
| ota | ota_module_init_jsapis @0x47c54(216) | JSOtaProxy | 系统升级，初始化体最大 |
| camera | camera_module_init_jsapis @0x34388(20) | JSCameraProxy | 拍照 |
| videoplayer | videoplayer_module_init_jsapis @0x54aa8(48) | JSVideoPlayerProxy | 视频播放 |
| cvplayer | cvplayer_module_init_jsapis @0x51b04(44) | JSCVPlayerProxy | 自定义视频播放 |
| screenCast | screenCast_module_init_jsapis @0x39b9c(20) | JScreenCastProxy | 投屏 |
| streamtts | streamtts_module_init_jsapis @0x43618(48) | JSStreamTTSProxy | 流式 TTS |
| resource | resource_module_init_jsapis @0x4d0c8(48) | JSResourceProxy | 资源下载/管理 |
| uploadapplog | uploadapplog_module_init_jsapis @0x41514(48) | JSUploadAppLogProxy | 日志上报 |
| vhuman | vhuman_module_init_jsapis @0x50d8c(20) | - | 虚拟人【推断】 |
| vhumanonline | vhumanonline_module_init_jsapis @0x51088(20) | - | 在线虚拟人【推断】 |

### 3.4 libjsapi_proxy.so：JS 对象模型与 JSON 序列化

这是所有模块的公共底座，导出（证据：_re/jsapi_syms/libjsapi_proxy.so.syms.txt）：

| 符号 | 用途 |
|---|---|
| jqutil_v2::_serializeJson(JSContext*, JSValue) / _deserializeJson(JSContext*, Bson) | JSValue ↔ Bson 序列化，所有 jsapi 参数/返回值都经过它 |
| JQuick::setCustomEnvJson / getCustomEnvJson / getEnvJson | 读写 env.custom（对应 1.1.3 的 $falcon.env.custom） |
| JQBaseObject / jqutil_v2::JQBaseObject 与 JQBaseRef 的 __js_init_object_class / __js_object_finalizer / __js_object_gc_mark / __js_ref_finalizer / __js_ref_gc_mark / on_js_attach / on_js_detach | Proxy 类生命周期：原生对象挂到 JS 对象上、JS 对象释放时反注册 |

对开发者的意义：**所有模块方法都走同步/回调式 JSON 编解码**，所以在 JS 侧给方法传对象/数组很自然，但不要传函数或循环引用（序列化会失败【推断】）。

### 3.5 JS 侧调用范式：Manager 包装类（最值得抄的模式）

桌面 app 把每个原生模块都包了一个 单例 Manager（_re/decomp/home/*Manager-*.js），模式完全一致：

```js
// 例：_re/decomp/home/wifiManager-c4516d12.js（反编译原文）
import wifi from 'wifi';
const wifiInstance = new NS.Wifi();      // 原生模块对象上的类，new 出实例

export default {
  getWifiManager: function () { return wifiInstance; },
};
```

页面里则：

```js
import wifiManager from '../modules/wifiManager-c4516d12.js';
const wifi = wifiManager.getWifiManager();
wifi.getWifiQual({}, function (res) { console.log(res); });  // 【推断】回调式签名
```

X7 Pro 桌面 app 中**已确认存在的 Manager 包装**（模块名 / 类名 / 文件名，全部为 _re/decomp/home/ 下的真实 import）：

| JS 模块名 | new 的类 | Manager 文件 | 取实例方法 |
|---|---|---|---|
| wifi | Wifi | wifiManager-c4516d12.js | getWifiManager |
| bluetooth | BlueTooth | bluetoothManager-23bf1c27.js | getBluetoothManager |
| batteryInfo | BatteryInfo | batteryInfoManager-1377e846.js | getBatteryInfoManager |
| brightness | Brightness | brightnessManager-b52588bb.js | getBrightnessManager |
| buttonEvent | ButtonEvent | buttonEventManager-3485f2ef.js | getButtonEventManager |
| dictpenHome | DictpenHome | dictpenHomeManager-ce29544a.js | getDictpenHomeManager（**仅桌面 app 私有库**） |
| global | Global | globalManager-3d6cf71e.js | getGlobalManager |
| gsensor | Gsensor | gsensorManager-91ea0054.js | getGsensorManager |
| headSetInfo | HeadSetInfo | headSetManager-4e76944e.js | getHeadSetManager |
| logmanager | LogManager | logManager-2eb961c4.js | getLogManager |
| lte | Lte | lteManager-cdcf34de.js | getLteManager |
| ota | Ota | otaManager-9b3d9fba.js | getOtaManager |
| pin | Pin | pinManager-2a3ea7f9.js | getPinManager |
| soundPlayer | SoundPlayer | soundPlayerManager-a18b95e5.js | getSoundPlayerManager |
| tel | Tel | telManager-a9662502.js | getTelManager |
| uploadapplog | Uploadapplog | uploadapplog-c9a6f064.js | getUploadLogManager |
| userCenterCommon | UserCenterCommon | userCenterCommon-a57553b1.js | getUserCenterManager |
| volume | Volume | volumeManager-4d4aa03c.js | getVolumeManager |
| systemInfo | SystemInfo（实测类名） | （在 DictpenVolumeAdjustToast 内联取用） | getSystemInfoManager |

**真实方法调用证据**（都来自桌面 app 反编译，可直接对照学习）：

| 调用 | 证据行 | 语义 |
|---|---|---|
| pm.removePackage(appid, callback) | _re/decomp/home/DeleteAppDialog.js:72 | 卸载 app；回调参数 e.res 为错误码 |
| getGlobalManager().showToast(text) | DeleteAppDialog.js:79、HeadSetSelectDialog-0318f20a.js:98 | 全局 toast |
| getGlobalManager().powerOff() | indexPage-b6434364.js:743 | 关机 |
| getGlobalManager().startAlmondMultiScan() | vScreenIndex-5a6bb3cc.js:1911 | 启动多扫描 |
| getGlobalManager().themeName() | home/index.js loadRootPage | 取当前主题名（决定加载 vScreenIndex 还是 index） |
| getLogManager().logSpy(name, data) | indexPage-b6434364.js:4630 | 埋点日志 |
| getSystemInfoManager().getHandedness() | DictpenVolumeAdjustToast-75b9cf4c.js:29 | 取左右手设置 |
| getAppStoreManager().reportAppList() | DeleteAppDialog.js:72 之后 | 上报已安装列表 |

### 3.6 方法名证据（字符串表，按模块归类的【推断】）

原生库的 .rodata 里有大量 camelCase 方法名与事件名（由 _re/x7_strings2.py 抽取，表内共 425 条 verb-like 名字）。由于 C++ 的 export 是按模块注册的，**无法只靠字符串表确定某方法属于哪个模块**，下表的分组是按命名语义 + Proxy 类名做的【推断】，接入具体模块时请以运行时 typeof 探测为准（3.8 给出探测代码）。

| 模块 | 字符串表中可用名（节选） |
|---|---|
| wifi | getWifiQual、isOpen、onGetWifiPassWd、getIP、getMacInfo、getNetUse、getDataFlow、getSIMState 相关（getSimState）、exitAirplaneMode、isConnected【推断】 |
| bluetooth | isBtOpen、isBleOpen、isConnectBle、disconnectBleDevice、disconnectDevice、bluetoothScanChanged、bluetoothConnectStatusChanged、bluetoothSwitchChanged、bluetoothBleSwitchChanged |
| lte | getLteImei、getLteProvider、getLteQual、getIccid、getCMCCSN、getCmei、enterSimpin、isInCalling |
| tel | getTelImei、getTelNumber、getTelProvider、getTelQual、getTelNetWorkType、onCallState、onAnswerState、onHangupState、getCallingWaitOpen |
| batteryInfo | batteryChanged、getBatteryInfoVisible、getDataFlow【推断】 |
| brightness | getBrightness、brightnessChanged、brightnessValueChanged、getCloseScreenTime、onBrightnessChange |
| volume | getVolume、callBackVolumeValue、getIsSetShaked、setVolume【推断】 |
| gsensor | getHallDownState、getIsSetShaked、getShakeControlScanModeEnabled、getSwitchScanModeEnabled、inputTypeChanged |
| headSetInfo | getHeadSetState、headsetStateChanged、onHeadsetStateChanged、isHeadButtonPressed |
| systemInfo | getDeviceName、getDeviceType、getDeviceSKUInfo、getSKU、getSKUSerial、getSKUCfg、getSNInfo、getUUIDInfo、getVersion、getHandedness、getStorageInfo、getAvailableSpace、getSystemFlashSize、getSystemTime、getMacInfo、getAdbEnable、getCommonParams、getCmei、getCMCCSN（**getPlatform/isThirdParty/isLowMemoryPlatform 属 global**；运行时全表见 3.11） |
| global | powerOff、reboot、rebootRecovery、getPlatform、isThirdParty、isLowMemoryPlatform、currentAppId、currentPageName、getCurAppIdPageName、getLastAppId、getPreviousAppId、getCurrentShowPage、addNewApp、addUseOcrAppId、clearCompletedTasks、emitBottomSwipeBackEvent、onCurrentAppIdChanged、onExitApp、onHomeStart、getTopPanelShowing、getScreenState |
| buttonEvent | inputTypeChanged、isHeadButtonPressed、onHeadCameraPreviewButtonClick、disableCapAndOcr、enableHandwritten、disableHandwritten |
| logmanager | logSpy【推断】、clearReport、clearTextEditContent、closeTextEdit |
| userCenterCommon | isLogin、isLoginChanged、getLogonId、getNickName、getBindingStatus、getBindingCode、getCollectionCode、getPayCode、getPrivacyCode、getSettingCode、getAidCode、onBound、onBindingProcessNotify |
| str_utils | md5sum、createUuid、getCharType、getCommonParams、getEnvValue、getSelfEnvValue、getRevision |
| httpbridge | httpGetOvermindConfig、isUsingTestMode、isTest、getAppKey/onAppKey【推断】 |
| headCamera | notifyHeadCameraViewStatus、onDrawHeadCameraFrame、onHeadCameraViewStatus、getBalanceBitmap |
| pin | isSupportPin、onEnterPinState、pin 相关状态查询【推断】 |
| ota | 升级包下载进度/版本检查类方法（初始化体 216B，含大量子 api）【推断】 |

此外字符串表里还有一组明显的**文件/存储类**方法：createDirectory、createFile、deleteArticleImages、fileExists、getDirectorySize、getArticleImage、getArticleImageBase64、clearCompletedTasks、getStorageInfo——它们属于 global 或某 app 私有库（dictpenHome）【推断】。第三方包若需要文件能力，**优先自己用 QuickJS 的 std/os 模块或 http 模块**，不要依赖这些未文档化的全局方法。

### 3.7 事件：模块对象上的 XXXChanged

原生模块把事件对象直接挂成模块对象的属性，事件对象本身有 .on/.off（FalconEvent 实例【推断】）。**录音 demo 的 service 给出了最完整的用法**（3.5 有全表），形态是：

```js
import capt from 'capt';
capt.asrResultChanged.on((res) => { console.log('asr result', res); });
capt.serviceStateChanged.on((state) => { /* 0/1/2 服务状态 */ });
```

字符串表里出现的事件名（core + OEM + record 库合计）：batteryChanged、brightnessChanged、brightnessValueChanged、bluetoothScanChanged、bluetoothConnectStatusChanged、bluetoothSwitchChanged、bluetoothBleSwitchChanged、headsetChanged、headsetStateChanged、currentAppIdChanged、isLoginChanged、inputTypeChanged、listChanged、onCurrentAppIdChanged、onAddNewAppId、onBound、onCallState、onAnswerState、onHangupState、onEnterPinState、onBrightnessChange、onDesktopStartupComplete、onHomeStart、onDirUploadReady、onDrawHeadCameraFrame、onGetWifiPassWd、onMessageSent、onCmdIncoming 等（_re/jsapi_syms/libjsapi_export_core.so.strings.txt、libjsapi_export.so.strings.txt）。

### 3.8 运行时探测：拿到模块后怎么确认有哪些方法

因为大量 API 没有任何文档，最靠谱的自查方式是在页面里打印：

```js
import wifi from 'wifi';
onLoad() {
  console.log('wifi keys =', Object.keys(wifi));
  const Wifi = wifi.Wifi;
  if (Wifi) console.log('Wifi proto =', Object.getOwnPropertyNames(Wifi.prototype));
  const inst = new Wifi();
  console.log('instance own =', Object.getOwnPropertyNames(inst));
  for (const k of Object.keys(inst)) {
    const v = inst[k];
    console.log(k, typeof v, v && typeof v.on === 'function' ? 'EVENT' : '');
  }
}
```

配合日志通道：miniapp 的 stdout 会进 /userdata/miniapp/log/（【推断】路径，实测 /tmp/miniapp.log 也可通过 adb shell 只读查看），或直接用 x7sdk 的截图/miniapp_cli 观察。

### 3.9 服务代理模块：$service_proxy / $am / pm

除 Manager 包装外，桌面 app 还有第二类模块——**服务代理**（跨进程 RPC 的 JS 封装）。它们的 import 形态是（证据：_re/decomp/home/settingsManager-39749b9e.js、appStoreManager-3c0c57c4.js、mediaPlayerManager-e290ca3d.js、recordManager-705cb370.js、parentrcontrolManager-9e89c317.js、spellManager-e428e481.js、userPhoneManager-0812fea9.js）：

```js
import $service_proxy from '$service_proxy';   // 服务代理框架
import pm from 'pm';                            // 包管理
const ins = new SomeServiceClass();
ins.init();                                     // 建立连接（部分带回调）
export default { getSomeManager: () => ins };
```

| 模块名 | 证据文件 | 说明 |
|---|---|---|
| $service_proxy | settingsManager-39749b9e.js、appStoreManager-3c0c57c4.js 等 8 处 import | 服务代理基座；服务模块的 api 会被 _promisefy 化（jsfm-service.js） |
| pm | 7 处 import；DeleteAppDialog.js:72 调用 pm.removePackage | 包管理（安装/卸载/查询），会发 'package' 事件（demo record-service.js 里 pm.on('package', ...)） |
| $am | _re/decomp/home/OccPreviewPage.js:62 | 【未验证】Activity Manager 风格的应用管理，仅此一处 |
| settings / appStoreIndependent / mediaplayer / record / parentControl / spell / phoneControl | 各 Manager 文件名 + 设备私有库清单（3.10） | 均为 **app 私有服务**，第三方包不可直接复用 |

### 3.10 app 私有 JSAPI 库清单（设备实测 find 结果）

以下库位于 /userdata/miniapp/.../pkg/<appid>/.../libs/ 或 /userdisk/secondary/...，**只有加载对应 app 时才注册模块**（只读 adb find 得到，未修改设备）：

| 库文件名（去掉 libjsapi_ 与哈希） | 归属 appid | 注册模块名（推断） |
|---|---|---|
| libjsapi_dictpen_home_633781129.so | 8080222437664451（桌面） | dictpenHome |
| libjsapi_record_1832453202.so | 8001670668055425（录音 demo） | record、capt、speech、poemRecite |
| libjsapi_settings_424996606.so | 8080272425914438 | settings |
| libjsapi_mediaplayer_1050580739.so | 8001650599023931 | mediaPlayer |
| libjsapi_appstoreIndependent_1892345237.so | 8001657592345846 | appStoreIndependent |
| libjsapi_user_center_1496037667.so | 8080282263329158 | userCenter |
| libjsapi_history_822937068.so | 8080292157485624 | history |
| libjsapi_spell_2135273823.so | 8080262605498742 | spell |
| libjsapi_lookup_1793574793.so | 8080252464522508 | lookup |
| libjsapi_bridge / pstore_license / photograph_reading / classnote / article / reciter_plus / browser_12345 / newtextbook / penchat_rescue / translation-assistant / chinesebook / youdao_openear / verify / multidisciplinary_study / parentcontrol / wordbook / mathbook / dictation / chinese_article / clouddisk / imageviewer / lumail / littlep / listening / studygroup / photo_album / textbook / sixi / translator / hiecho / ai_camera / cloudmusic / softvideo | 多个 | 各自的模块名 |

**结论**：X7 Pro 的 JSAPI 生态 = 系统层（core + OEM，任何包可用）+ 每个 app 自带的私有层。第三方开发者能依赖的只有系统层 + 自己包内 libs/ 里带的库；桌面 app 的 20 多个 Manager 里，只有 global/wifi/bluetooth/brightness/volume/gsensor/headSetInfo/systemInfo/logmanager/tel/lte/ota/pin/soundPlayer/buttonEvent/headCamera/httpbridge/str_utils 等系统模块可复用，dictpenHome/settings/appStore 等不行。

### 3.11 运行时实测：systemInfo / global / buttonEvent（2026-12-07）

用 `sdk/templates/sysinfo` 探针（appid `8099000000000013`）在本机跑出的确定结论，完整说明见 `docs/13-device-info-power-and-miniapp.md`：

```js
import systemInfo from "systemInfo";
const info = new systemInfo.SystemInfo();   // default export 是类，必须 new
info.getSNInfo();                            // "MFB1400010602289"（string）

import global from "global";
const g = new global.Global();
typeof g.powerOff;                           // "function"
typeof g.reboot;                             // "function"

import buttonEvent from "buttonEvent";
const be = new buttonEvent.ButtonEvent();    // 事件对象都在实例上
be.powerButtonPress.on(cb);                  // 必须在组件 created() 里注册
```

- `systemInfo` 运行时方法：`getStorageInfo/getDeviceName/feedWatchdog/closeBootLogo/getDeviceType/getVersion/getAvailableSpace/getSNInfo/getMacInfo/getUUIDInfo/getNetCodeId/setHandedness/getHandedness/getSystemTime/getSKU/getSKUSerial/getSKUCfg/getSystemFlashSize/setAdbEnable/getAdbEnable/getCompanyMainBody/getCommonParams/getShakeControlScanModeEnabled/getDeviceSKUInfo/updateCurrentSystemTime/getSwitchScanModeEnabled/getCmei/getCMCCSN`。
- **纠错**：`getPlatform`、`isThirdParty`、`isLowMemoryPlatform` 不在 systemInfo（调用返回 `NO_FN`），在 `global` 上；本机 `getPlatform()="unknown"`、`isThirdParty()=false`。
- `global` 有 `powerOff/reboot/rebootRecovery`，以及 `screenOnOff/getScreenState/setBrightness/keepScreenOn/startAlwaysScreenOn/stopAlwaysScreenOn/showToast/execShell/restartMiniapp/getPlatform/isThirdParty/fileExists/createFile/md5sum/getEnvValue` 等。
- `buttonEvent` 的电源键事件：`powerButtonPress/powerButtonRelese/powerButtonClick/powerButtonLongPress/powerButtonDoubleClick`；**注册时机**：在 `Page.onLoad`（setRootComponent 之前）注册不触发，放到根组件的 `created()` 才触发。实测 `send_event rk8xx_pwrkey press/release` 可稳定触发。
- `getCommonParams()` 返回云端公共参数对象（product/appVersion/client/deviceSn/mid/screen/model/imei/deviceSku），可直接复用。

---

## 4. 官方 demo 深入：录音服务（appid 8001670668055425）

这是设备预置包里**唯一一个带完整 Service 范例**的包，本地已解包到 _re/demo_record_full/，可以直接当作「服务 + 页面 + 原生库」的模板。

### 4.1 包结构与 manifest

```text
_re/demo_record_full/
  app.js.bin                     1445B   App 入口
  index.js.bin                   1632B   页面 pages/index/index
  page.js.bin                    1333B   页面 pages/page/page
  services/record-service.js.bin  8619B   服务实现
  manifest.json                  1279B   清单（appName=录音服务, version=2.34.0, otaVersion=4.34.0）
  libs/arm64-y02_1/libjsapi_record.so   206744B  私有 JSAPI：record/capt/speech/poemRecite
  libs/arm64-y02_1/libbusiness_record.so 190360B 业务逻辑（无 JS 符号）
```

manifest 关键字段（_re/demo_record_full/manifest.json）：appid=8001670668055425、quickjs:{version:'20200705', bigNum:false}、meta.otaVersion='4.34.0'、props.supportUnInstall=false、props.addDesktop=false，cert 表逐文件记录 size+md5（record-service md5=587ff56e881fa04cec33e5024fff9df8）。

### 4.2 app.js：页面表与服务注册表

反编译（_re/decomp/demo/app.js）+ 反汇编（_out/demo_app_disasm.txt）一致表明 app.js 只做三件事：定义 App 类（onLaunch/onShow/onHide/onDestroy）、写 App.meta、挂到 $falcon：

```js
App.meta = {
  pages: {
    index: 'pages/index/index.js',   // navTo('index')
    page:  'pages/page/page.js',     // navTo('page')
  },
  options: { style: { lessPaths: 'styles' } },
  services: { 'record-service': 'services/record-service.js' },  // 服务注册表
  meta: { otaVersion: '4.34.0' },
  props: { supportUnInstall: false, addDesktop: false },
};
$falcon.__AppClazz = App;
$falcon.__loadModuleDefault = function (e) { console.log(e.message, e.stack); };
```

（对应 atom：'pages/index/index.js'、'pages/page/page.js'、'services/record-service.js'、'record-service'、'record_service'、'useDefaultBasePageClass'、'__AppClazz'、'__loadModuleDefault'，见 _re/decomp/demo/app.js 与 qjs_dumper 的 atom 表。）

### 4.3 页面：必须 setRootComponent（反汇编级证据）

index.js.bin 的页面类定义顺序（_out/demo_index_disasm.txt:117-129）：define_class 'l' → define_method 'onLoad' → 'onNewOptions' → 'onShow' → 'onHide' → 'onUnload'。onLoad 的字节码（同文件 265-277 行）：

```text
get_loc0 ; get_field2 'onLoad' ... get_super ; push_atom_value 'onLoad' ; get_arg0 ; call_method 1   → super.onLoad(query)
get_loc0 ; get_field2 'setRootComponent' ; get_var_ref0 ; call_method 1                                → this.setRootComponent(HelloComponent)
```

所以页面的标准写法是：

```js
import HelloComponent from '../components/HelloWorld.vue.js';
import Page from './page-base.js';   // 可选，自定义基类

export default class IndexPage extends $falcon.Page {
  onLoad(query) {
    super.onLoad(query);              // 必须调用父类
    this.setRootComponent(HelloComponent);  // 必须调用，否则黑屏
  }
  onNewOptions(options) { super.onNewOptions(options); }
  onShow() { super.onShow(); console.log('index onShow'); }
  onHide() { super.onHide(); }
  onUnload() { super.onUnload(); }
}
```

页面跳转/关闭（_out/demo_page_disasm.txt 的 jump/finishApp/finishPage 三个函数体）：

```js
jump()       { $falcon.navTo('index', { from: 'page' }); }   // 站内跳转，2 参
finishApp()  { this.$app.finish(); }                         // 关整个 App
finishPage() { this.$page.finish(); }                        // 关当前页
```

### 4.4 services/record-service.js：服务（Service）的完整范例

这是全设备最有价值的服务写法（反汇编 75980 字符，_re/dis/ 与本地反编译互证）。顶层结构：

```js
import pm from 'pm';
import record from 'record';
import capt from 'capt';
import speech from 'speech';
import poemRecite from 'poemRecite';

const recordMgr = new record.Record();
const captMgr   = new capt.Capt();
const speechMgr = new speech.Speech();
const poemMgr   = new poemRecite.PoemRecite();

const managers = {
  getRecordManager:     () => recordMgr,
  getCaptManager:       () => captMgr,
  getSpeedManager:      () => speechMgr,   // 反编译原文如此（Speed 应为 Speech，字节码 atom 为 getSpeedManager）
  getPoemReciteManager: () => poemMgr,
};

export default class RecordService extends $falcon.Service {
  onCreate() {
    super.onCreate();                    // 反汇编：get_super + 'onCreate' + call_method 1
    this.packageToken = pm.on('package', cb);              // 包变化事件
    record.on('onRecordFileSaved', this.onRecordFileSaved); // 录音文件落盘
    capt.asrResultChanged.on(cb);        // 识别结果
    capt.captResultChanged.on(cb);
    capt.wordScoreChanged.on(cb);
    capt.badwordsSentChanged.on(cb);
    capt.wavFileSavedChanged.on(cb);
    capt.serviceStateChanged.on(cb);
    capt.modelLoadStateChanged.on(cb);
    speech.asrResultChanged.on(cb);
    speech.asrTransResultChanged.on(cb);
    speech.asrVipTransResultChanged.on(cb);
    speech.asrXunfeiTransResultChanged.on(cb);
    speech.longAsrResultChanged.on(cb);
    speech.shortAsrResultChanged.on(cb);
    speech.localAsrResultChanged.on(cb);
    speech.speechResultChanged.on(cb);
  }
  onNewOptions() {}
  onDestroy() {}
  onConnected() {}
  onDisconnected() {}
  onCommand() {}
}
```

**服务生命周期与注册规则（【实测】反汇编）**：

- 服务类必须继承 $falcon.Service（反汇编：get_var '$falcon' → get_field 'Service' → define_class 'u'）；
- 服务通过 App.meta.services 注册，key 即服务名；
- Service 的生命周期方法（按 define_method 顺序）：onCreate → onNewOptions → onDestroy → onConnected → onDisconnected → onCommand；
- onCreate 里必须 super.onCreate()（反汇编明确有 get_super 调用），然后把原生事件桥接成 service 自身属性，供页面读取；
- 页面通过服务代理拿实例（【推断】页面 import 服务模块的 default 或通过 App 的服务表；本地样本没有页面调用服务的字节码，故标注推断）。

### 4.5 libjsapi_record.so 的全部导出 API

库文件：_re/demo_record_full/libs/arm64-y02_1/libjsapi_record.so（206744B，dynsym 610 defined 454）。

**注册的模块与 Proxy 类**：record→JSRecordProxy、capt→JSCaptProxy、speech→JSSpeechProxy、poemRecite→JSPoemReciteProxy。

**方法（字符串表精确命中，全部属于该库）**：

| 模块 | 方法 |
|---|---|
| record | start / stop / startRemoteWkp / stopRemoteWkp / resetSelfWkpCount / selfWkpCount / selfWkpStatus / wavProducted / queryResourceDetail / queryResourceDetailResult |
| capt | startCapt / stopCapt / setUseYDOnlineCAPT / setThresholdScore / wordScore / badwordsSent / wavProducted / startGenieSpeechForWake / stopGenieSpeechForWake / genie 相关 |
| speech | startSpeechService / stopSpeechService / setSpeechParam / setSpeechInfo / setAccent / startAsrTrans / startSpeechVipAsrTrans / startSpeechXunfeiAsrTrans / setSpeechAsrTransParam / setSpeechXunfeiAsrTransParam / setUseYDOnlineASR / getServiceState / getLongServiceState / getShortServiceState / getAsrTransServiceState / getModelLoadState / sendSpeechTextData / breakStreamResult / shortAsrOneTimeResult / getShortAsrOneTime / speechFeedback / pinYinPos / pinyinWithNum |
| poemRecite | startPoemRecite / stopPoemRecite / setPoemReciteAccent / setPoemReciteAppKeyAndSecret |

**事件（同一字符串表）**：asrResultChanged、asrTransResultChanged、asrVipTransResultChanged、asrXunfeiTransResultChanged、longAsrResultChanged、shortAsrResultChanged、localAsrResultChanged、speechResultChanged、captResultChanged、wordScoreChanged、badwordsSentChanged、wavFileSavedChanged、serviceStateChanged、modelLoadStateChanged、onRecordFileSaved、asrTransServiceStateChanged、longServiceStateChanged、shortServiceStateChanged、genieAsrResultChanged、genieAsrQuestionChanged、poemReciteResultChanged、listChanged。

### 4.6 一条完整的调用链（照着抄就能跑）

```text
用户说话
  → speech.asrResultChanged 事件（原生线程 → QuickJS 事件队列）
  → record-service.js 的 onCreate 注册的回调（this.asrResultChanged 属性）
  → 页面（或服务内部）读取 this.asrResultChanged / 调用 getSpeechManager().getServiceState()
  → 页面渲染结果；结束时调用 speech.stopSpeechService()
  → onRecordFileSaved 事件拿到 wav 路径（由原生写文件）
```

**注意**：录音服务本身**不产生 UI**，它只注册事件与状态；UI 在 pages/index 与 pages/page 两个页面里。因此写自己的服务时，只要把「原生事件 → service 属性」这一层照抄，页面负责显示即可。

---

## 5. 事件与生命周期（精确时序）

### 5.1 App 生命周期

js-framework atom[206-209] 定义四个钩子，demo app.js 逐一定义（_out/demo_app_disasm.txt:58/66/74/82 define_method 'onLaunch'/'onShow'/'onHide'/'onDestroy'）。顺序（【实测】框架分发串 atom 1066-1068）：

```text
App 启动：  onLaunch(launchOptions)  →  onShow()
切后台：    onHide()
回前台：    onShow()
App 结束：  onDestroy()
```

要点：

- onLaunch 里必须 super.onLaunch(options) 并调 $falcon.useDefaultBasePageClass(BasePage)；
- onLaunch 的 options 即 launchOptions（atom[1066]），包含启动来源/参数【推断】；
- 框架内部由 _performAppLifeCycle（atom[230]）统一分发，开发者不要自己调用 launchApp/showApp/hideApp/destroyApp。

### 5.2 Page 生命周期（字节码级时序）

页面类必须定义的方法（demo index.js.bin 的 define_method 顺序，_out/demo_index_disasm.txt:119-129）：onLoad → onNewOptions → onShow → onHide → onUnload。分发串见 atom[1073] 'onLoad:'、[1077] 'onNewOptions:'、[1078] 'onShow,instance:'、[1079] 'onHide,instance:'、[1080] 'onUnload,instance:'。

```text
创建页面：  onLoad(query)                  ← query 就是 navTo 的 params / $page.loadOptions
            this.setRootComponent(Comp)   ← 必须；重复调用会被框架忽略（atom[1071] 'root component has set!'）
显示：      onShow()
被覆盖/newOptions： onNewOptions(newOptions)
隐藏：      onHide()
销毁：      onUnload()
```

navTo 的 params 会出现在 onLoad(query)；桌面 app 里更常用 this.$page.loadOptions 随时读取（_re/decomp/home/indexPage-b6434364.js:6131-6133、DeleteAppDialog.js:100）。

**onShow/onHide 与组件生命周期的关系**（【实测】桌面 app 首页）：页面钩子之外，组件还有 created/mounted/beforeDestroy；桌面 app 在 created 里设 $npage、在 mounted 里挂 $falcon.on、在 beforeDestroy 里 $falcon.off（_re/decomp/home/index.js:14、indexPage-b6434364.js:4086/4091）。

### 5.3 生命周期常见坑

1. **忘调 super**：onLoad/onShow/onLaunch 里的父类调用是框架用来重建内部状态的，漏掉会导致 $page/$app 句柄不完整（demo 字节码里每个钩子都显式 get_super）。
2. **忘 setRootComponent**：页面 onStart 正常、日志无报错，但整屏黑（x7sdk 实测过：只 export 裸组件时就是黑屏）。
3. **setRootComponent 传错对象**：必须是 VueComponent（{name,data,methods,render,_compiled,_scopeId,...}），不是页面类。
4. **在 onLoad 里做耗时同步操作**：会卡住页面首帧（QuickJS 单线程）。
5. **重复 navTo**：launchMode 默认可能是 single，重复跳同一页会复用并触发 onNewOptions 而不是 onLoad（【推断】来自框架 atom newOptions 的存在）。

---

## 6. 最小可用 API 清单

下表是**第三方开发者真正能依赖**的 API（全部有本地证据）。稳定性列：实测=在 X7 Pro 有直接调用/字节码证据；推断=符号/命名推断；未验证=单一弱证据。

| API | 来源库/框架 | 稳定性 | 示例 |
|---|---|---|---|
| $falcon.App | js-framework 0.0.32 | 实测 | class App extends $falcon.App {} |
| $falcon.Page | js-framework | 实测 | class P extends $falcon.Page {} |
| $falcon.Service | jsfm-service 1.3.0 | 实测 | class S extends $falcon.Service {} |
| $falcon.useDefaultBasePageClass(cls) | js-framework | 实测 | onLaunch 里调用 |
| $falcon.navTo(name, params) | js-framework | 实测 | $falcon.navTo('index', {from:'page'}) |
| $falcon.navTo('falcon://appid/page', params, opts) | js-framework | 实测 | 桌面 app 跨应用跳转 |
| $falcon.closeApp() | js-framework | 实测 | 退出当前 app |
| $falcon.on/off/trigger | jsfm-service FalconEvent | 实测 | $falcon.on('evt', cb) / $falcon.trigger('evt', data) |
| $falcon.env.custom.$set / 读属性 | jsapi_proxy (JQuick) | 实测 | $falcon.env.custom.$set('k', v) |
| $falcon.jsapi.<mod>.<api> | 各 jsapi 库 | 实测 | $falcon.jsapi.storage.setStorage(...) |
| this.$page.loadOptions | js-framework | 实测 | 读 navTo 参数 |
| this.$page.finish() | js-framework | 实测 | 关当前页 |
| this.$page.$npage.setSupportTopPanel(b) | miniapp 原生 | 实测 | 顶栏遮挡控制 |
| this.$page.$npage.setDisableLeftSwipeBack(b) | miniapp 原生 | 实测 | 禁左滑返回 |
| this.$app.finish() | js-framework | 实测 | 关整个 app |
| this.$app.version.osAppVersion | js-framework | 实测 | 版本号 |
| this.$root | Vue 2（框架内） | 推断 | 组件树根实例 |
| this.setRootComponent(Comp) | js-framework | 实测 | 页面 onLoad 必调 |
| onLoad/onNewOptions/onShow/onHide/onUnload | js-framework | 实测 | 页面钩子 |
| onLaunch/onShow/onHide/onDestroy | js-framework | 实测 | App 钩子 |
| import wifi from 'wifi' → new wifi.Wifi() | libjsapi_export_core.so | 实测 | 见 3.5 |
| import bluetooth from 'bluetooth' → new .BlueTooth() | core | 实测 | 同上 |
| import brightness from 'brightness' | core | 实测 | 同上 |
| import volume from 'volume' | core | 实测 | 同上 |
| import gsensor from 'gsensor' | core | 实测 | 同上 |
| import headSetInfo from 'headSetInfo' | core | 实测 | 同上 |
| import soundPlayer from 'soundPlayer' | core | 实测 | 同上 |
| import systemInfo from 'systemInfo' | core | 实测 | `new .SystemInfo()`；getSNInfo/getCommonParams 等见 3.11 |
| import global from 'global' | core | 实测 | showToast/powerOff/themeName 有调用点 |
| import buttonEvent from 'buttonEvent' | core | 实测 | 同上 |
| import logmanager from 'logmanager' | core | 实测 | logSpy 有调用点 |
| import tel from 'tel' / lte from 'lte' | core | 实测 | 同上 |
| import userCenterCommon from 'userCenterCommon' | core | 实测 | 同上 |
| import batteryInfo from 'batteryInfo' | libjsapi_export.so | 实测 | 同上 |
| import pin from 'pin' / ota from 'ota' | OEM | 实测 | 同上 |
| import httpbridge from 'httpbridge' | core | 推断 | 无 JS 调用点 |
| import andlink / alipay / sseBridge / str_utils / stitch / headCamera | core | 推断 | 无 JS 调用点 |
| import camera / videoplayer / cvplayer / screenCast / streamtts / resource / uploadapplog / vhuman | OEM | 推断 | 无 JS 调用点 |
| import pm from 'pm' → pm.removePackage(appid, cb) | libjsapi_proxy/系统 | 实测 | DeleteAppDialog.js:72 |
| import dbus from 'dbus'（Bus/Interface） | js_modules/qjs-dbus | 推断 | 见 2.4 |
| import record/capt/speech/poemRecite | libjsapi_record.so（app 私有） | 实测 | 录音 demo |

---

## 7. 硬规则与陷阱（写小程序前必读）

1. **页面必须 export class extends $falcon.Page，并在 onLoad 里 setRootComponent**（证据：demo index.js.bin 反汇编 + x7sdk 实测——只 export 裸组件时页面 onStart 正常、无报错，但全屏黑）。
2. **样式必须内联**：render 里用 {style:{...}}，**不要**用 staticClass + 组件 style 映射表。实测（miniapp_cli memoryApp）size(style)=0，运行时类名不生效，直接黑屏。官方 .vue 工具链在编译期会把 class 内联成 style，那是编译期行为，手写 JS 时没有这一步。
3. **布局只有 flex**：默认 display:flex; flex-direction:column。支持 flexDirection/justifyContent/alignItems/padding*/margin*/borderRadius/backgroundColor/linear-gradient 等；不支持 CSS 选择器、不支持 HTML 标签。
4. **组件是原生组件**：div/text/img/scroller 等，不是 HTML 元素；文本必须放在 text 里。
5. **app.js 必须挂 $falcon.__AppClazz**，并在 App.meta 里声明 pages/services；页面名（meta.pages 的 key）就是 navTo 的目标。
6. **QuickJS 2020-07-05**：manifest 里 bigNum:false（无 BigInt）；异步用 Promise/setTimeout；不要依赖 Node API（除框架提供的 events/util/dbus）。
7. **不要 import 别家 app 的私有模块**（dictpenHome/settings/record 等）：那些模块只在加载对应 app 的 libs/ 时注册，第三方包里 import 会得到 undefined 并触发 __loadModuleDefault 的报错兜底。
8. **系统模块的方法签名基本没有官方文档**：先 typeof/Object.keys 探测（3.8），再写业务；对未知方法务必 try/catch。
9. **一个前台**：本机只有一个 miniapp 进程、一个前台 app；调试/安装不要与用户抢前台（本项目的铁律：不要操作设备）。
10. **静态资源**：图片等放包内 images/ assets/，用相对路径；网络能力走 httpbridge 或 $service_proxy 的服务（【推断】没有开放的 fetch）。

---

## 8. 未解问题

按重要性排序（后续逆向可继续补）：

1. **$npage 的完整方法表**：只实测到 setSupportTopPanel / setDisableLeftSwipeBack。它由 miniapp 原生侧注入，需要反汇编 /usr/bin/miniapp 或 libfalcon.so 里 page 对象的 native 绑定才能列全（例如是否有 setFullScreen / setKeepScreenOn / setStatusBarColor）。
2. **系统模块的方法签名**：libjsapi_export_core.so 的 21 个模块、libjsapi_export.so 的 12 个模块，目前只拿到方法名字符串，没有参数/返回值/回调形态。需要 Ghidra 反编译各 <module>_module_init_jsapis 与对应 JSxxxProxy 的 connect_member_magic 模板实例化点。
3. **wifi/bluetooth 等模块的返回值结构**：字符串表里有 getWifiQual / getStorageInfo 等，但返回的 JSON 字段未知；建议在页面上打印实际返回（需要设备上有测试包，属下一阶段）。
4. **$falcon.jsapi 与 import 模块的关系**：$falcon.jsapi.<mod> 是 modular() 注册的同一批模块，但 demo service 用的是 import；两条路径是否完全等价需验证。
5. **服务（Service）如何被页面调用**：record demo 的服务只注册事件，页面里没有出现调用服务的字节码；服务实例的获取方式（App.meta.services 的消费方）未在样本中出现，标注【推断】。
6. **nvue 框架的实际启用条件**：jsfm-nvue 1.3.0 与 js-framework 0.0.32 共存，但本地样本全部走旧框架；什么 manifest 字段/编译选项会切到 nvue 未确认。
7. **D-Bus 原生模块 'dbus' 的可用性**：qjs-dbus.js 依赖 import {*} from 'dbus'，该原生模块由谁注册（libfalcon.so 内建还是 libjsapi_proxy）未定位。
8. **libjsapi_export.so 的加载顺序与权限**：OEM 库只在 /oem 分区，第三方包能否使用 batteryInfo/pin/ota 取决于 miniapp 是否对所有包统一加载，需要看 /usr/bin/miniapp 的加载逻辑（本地仅有 libfalcon.so，未反编译主程序）。
9. **事件回调线程模型**：原生事件回调是否在 JS 线程执行、回调里能否直接 setState 触发渲染，未验证（推测走 QuickJS 事件队列，安全）。
10. **$falcon.asrScene / $falcon.jsapi.storage 等边缘 API**：只有单点证据，语义未知。

---

（本文档由静态分析 + 只读设备命令写成，未对设备做任何写操作。所有本地产物路径均相对于工作区根 C:/Users/Administrator/Desktop/System。）
