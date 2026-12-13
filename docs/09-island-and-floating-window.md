# 09 · 灵动岛与浮层实战（<modal system="true">）

> 本文全部结论来自 **X7 Pro 真机实测**（serial MFB1400010602289，Linux 5.10.160，miniapp PID 1011）。
> 标注约定：**【实测】** 有截图/日志/dump 佐证；**【推断】** 由符号、字符串或旁证推理，未直接验证。
> 配套代码：`sdk/templates/island/`（appid `8099000000000002`），构建产物 `_out/island.amr`（5772 字节）。

---

## 0. 一句话结论

在页面 VDOM 里放一个 `_c('modal', { attrs:{ system:'true', cancelable:'false' }, style:{...} })` 节点，
Falcon 会把它实例化成 **独立的原生浮层窗口**（`JQuick::ModalWindow` + `FLAG_FLOATING`，Z 序 10000）。
该窗口 **不随 app 退到后台而消失**，且 **app 处于 appPaused 时其中的 JS 定时器仍在跑、VDOM 更新仍会重绘**。
→ 这是 X7 Pro 上做"灵动岛"的正确、且唯一不需要改系统分区的路径。

**边界**：app 被 `onDestroy`（例如返回桌面，桌面 app 会把前一个 app 销毁）时浮层随之消失。见 §6 三种"跨桌面常驻"方案。

---

## 1. 证据链

### 1.1 引擎侧符号（libfalcon.so，_re/lib/libfalcon.so）

```
JQuick::FloatingWindow::onDestroy()
JQuick::ModalWindow::onWindowDestroy()
JQuick::ModalRootView::*
greenui::Window::addFlag(unsigned int)
greenui::Window::isFloating() const
falcon::FalconStack::startAppNotShowPage(...)
falcon::FalconStack::Callback::appDestroyed(FalconApp*)

# 字符串
"---appAnimation-----addFlag FLAG_FLOATING  isFloating : %d"
"WindowManager::dispatchKeyEvent Screen is not on."
```

引擎里本来就有两套浮层：`FloatingWindow`（常驻）与 `ModalWindow`（模态）。`<modal system="true">` 走后者但带 `FLAG_FLOATING`，所以既模态又浮在最上层。**【实测符号 + 推断语义】**

### 1.2 S7Pro 文档互证（不同机型，同一 Falcon 引擎家族）

`S7pro/youdao-dictpen-s7pro-guide-main/docs/falcon_statusbar_notification_and_dropdown_panel_manual.md`：

- §5.3（约 L1060-1090）：`<modal system="true" cancelable="false">` 实例化为 `JQuick::ModalWindow`，`system="true"` 触发 `addFlag(FLAG_FLOATING)`，`mLayer` = **10000**（系统保留 Z-Order）。
- L97 窗口 Z 序：Page(0) < TopPanel(1000~) < Modal/Floating(**10000**)。
- `$falcon.showToast()` 四层链路：`libjsapi_export_core.so` 的 `JSGlobalProxy::showToast` → `libyddal_business_core.so` 的 `YDALAPI::YToastModule` → 官方 `Toast.vue` 里的 `<modal system="true">`。

X7 Pro 的 `/etc/miniapp/jsapis/libjsapi_export_core.so` 里 `showToast` 有 4 处命中，`libfalcon.so` 里 `modal`/`cancelable` 各有命中 → 同一套机制。**【实测字符串】**

### 1.3 真机渲染（决定性）

实验脚本：`_tools/island_test.py`、`_tools/island_ov.py`、`_tools/island_tick.py`。

| 步骤 | 结果 | 证据 |
|---|---|---|
| 安装 + 启动 island app | 顶部居中出现黑色圆角胶囊浮层（绿点 + 文字） | `../artifacts/island1.png`（18300 B, 936x280） |
| 再 `miniapp_cli start 8080252464522508 index`（查词翻译到前台） | 查词页面上仍浮着胶囊 | `../artifacts/ov1.png`、`_out/ov2.png`（7455 B） |
| 同上，且 app 已 `onStop`/`appPaused` | 胶囊里的时钟 **每秒在跳**：20:05:40 → 20:05:46 | `../artifacts/t1.png`（9484 B）、`../artifacts/t2.png`（10001 B） |

对应日志（`/userdata/applog/DictPen_*.log`）：

```
4794:AppLifecycle->appResumed:*app=[app.getId()=1. app.getAppName()=8080252464522508 ...]
4795:PageLifecycle->onStop:_app->getNickName()=X7 Island. _pageName=index.
4796:AppLifecycle->appPaused:*app=[app.getId()=20. app.getAppName()=8099000000000002 ...]
```

即：**我们的 app 已 paused、页面已 onStop，浮层照样在别的 app 之上刷新。** 灵动岛的三个必要条件（独立窗口 / 高 Z 序 / 后台可刷新）同时成立。

---

## 2. 最小可用代码

### 2.1 页面组件（`sdk/templates/island/index.js` 节选）

Falcon 两条硬规则（写错就是全屏黑，详见 docs/10）：
1. 页面模块 default export 必须是 `class extends $falcon.Page`，并在 `onLoad` 里 `this.setRootComponent(组件)`。
2. **样式必须内联**：运行时不会把 `staticClass` 解析成组件 `style` 映射表。

```js
const S = {
  bg:     { width:"100%", height:"100%", backgroundColor:"#1B2030", flexDirection:"column" },
  island: { position:"absolute", top:"10px", left:"288px", width:"360px", height:"56px",
            borderRadius:"28px", backgroundColor:"#0E1117",
            flexDirection:"row", justifyContent:"space-between", alignItems:"center",
            paddingLeft:"22px", paddingRight:"22px" },
  dot:    { width:"16px", height:"16px", borderRadius:"8px", backgroundColor:"#41B883" },
  big:    { fontSize:"26px", color:"#FFFFFF" },
  sub:    { fontSize:"18px", color:"#7C8AA5" }
};

const IslandComponent = {
  name: "IslandComponent",
  data() { return { t: "--:--" }; },
  methods: {
    tick() {
      const d = new Date();
      this.t = ("0"+d.getHours()).slice(-2) + ":" + ("0"+d.getMinutes()).slice(-2)
             + ":" + ("0"+d.getSeconds()).slice(-2);
    }
  },
  mounted() { this.tick(); this._tm = setInterval(() => this.tick(), 1000); },
  beforeDestroy() { if (this._tm) { clearInterval(this._tm); this._tm = null; } },
  render() {
    const _vm = this, _h = _vm.$createElement, _c = _vm._self._c || _h;
    return _c("div", { style: S.bg }, [
      _c("text", { style: S.hint }, [_vm._v("桌面背景（模拟）")]),
      _c("modal", { ref: "island", attrs: { system: "true", cancelable: "false" }, style: S.island }, [
        _c("div", { style: { flexDirection:"row", alignItems:"center" } }, [
          _c("div",  { style: S.dot }),
          _c("text", { style: S.big }, [_vm._v(_vm.t)])
        ]),
        _c("text", { style: S.sub }, [_vm._v("灵动岛 demo")])
      ])
    ]);
  }
};
IslandComponent._compiled = true;
IslandComponent.staticRenderFns = [];
IslandComponent._scopeId = "data-v-95270001";

class IndexPage extends $falcon.Page {
  onLoad(query) { super.onLoad(query); this.setRootComponent(IslandComponent); }
}
export default IndexPage;
```

### 2.2 manifest.json

```json
{
  "appName": "X7 Island", "version": "1.0.0", "appid": "8099000000000002",
  "icon": "app_icon.png",
  "quickjs": { "version": "20200705", "bigNum": false },
  "meta": { "otaVersion": "4.34.0" },
  "props": { "supportUnInstall": true, "addDesktop": { "y02_1_platform": false } },
  "cert": {}
}
```

### 2.3 构建 / 安装 / 观察

```powershell
cd sdk
python -m x7sdk.cli build templates\island -o ..\_out\island.amr
python -m x7sdk.cli install ..\_out\island.amr --start
python -m x7sdk.cli shot ..\_out\shot.png
python -m x7sdk.cli log -g Lifecycle -n 10
```

---

## 3. 关键参数表

| 参数 | 值 | 说明 | 证据 |
|---|---|---|---|
| 屏幕 | 936 × 280（横屏，direction=270） | 所有 left/top 按这个坐标系 | `/etc/miniapp/resources/cfg.json` |
| 浮层层级 | 10000 | 高于 TopPanel、高于所有 Page | S7Pro 文档 + 引擎符号 |
| `system` | `"true"`（字符串） | 触发 FLAG_FLOATING | 实测生效 |
| `cancelable` | `"false"` | 不被返回键/点击外部关闭 | 实测未误关 |
| 定位 | `position:"absolute"` | 相对页面根容器 | 实测偏移正确 |
| 布局 | `flexDirection:"row"` | **必须显式写**，默认是 column | 实测：不写时子节点竖排 |
| 尺寸/圆角 | `width`/`height`/`borderRadius` | 支持 px 字符串 | 实测生效 |

---

## 4. 可用的窗口能力（已实测 / 待实测）

| 能力 | 状态 | 做法 |
|---|---|---|
| 悬浮于其他 app 之上 | ✅ 已实测 | `<modal system="true">` |
| app 退后台仍可见 | ✅ 已实测（`appPaused`） | 同上 |
| 后台定时刷新 | ✅ 已实测（1s 滴答） | `setInterval` + 数据驱动 |
| 顶部居中胶囊造型 | ✅ 已实测 | `top:10px; left:288px; width:360px; borderRadius:28px` |
| 多块浮层叠加 | ⚠️ 推断可行 | 多个 `<modal>` 节点，同层 10000，靠 DOM 顺序 |
| 点击事件 | ⚠️ 待实测 | 内联 style + `on:{click}`；注意浮层别挡住触摸屏上半区 |
| 动画（宽度/透明度过渡） | ⚠️ 待实测 | Falcon 无 CSS transition，需 JS 定时改 style 逐帧动画 |
| Toast | ⚠️ 部分 | `$falcon.showToast({title, duration})` 调用无异常但未观察到视觉反馈，参数名可能不同 |

> 触摸注意：整块屏幕只有 936×280，胶囊宽 360 就占掉近 40% 宽度。做常驻浮层时建议
> ①默认半透明细条，②点击才展开，③避开左上角返回键与右上角状态区。

---

## 5. 性能与资源（实测）

- 组件树：`miniapp_cli memoryApp` 显示 `App(8099000000000002)` 下 `Page(index) Elm=5`（div + text + modal + div + text + text）。
- 1s 定时器 + 文本更新时，`adb shell` 交互无明显卡顿；整机 4×A53 + 1GB RAM，建议刷新率 ≤ 10fps。
- 浮层是独立 surface，重绘区域仅胶囊本身，不触发整页重排。**【推断，依据 Falcon 窗口模型】**

---

## 6. 跨桌面常驻：四种方案与风险

实测已知：**返回桌面时 app 会被 `onDestroy`**（日志 `PageLifecycle->onDestroy` → `AppLifecycle->appDestroyed`），浮层随之销毁。

| 方案 | 做法 | 可行性 | 风险 / 回滚 |
|---|---|---|---|
| A. 前台常驻 app | 把 island app 当"桌面替代"，用户不回桌面 | ✅ 立即可用 | 用户一按 Home 就没了；适合演示、不适合日用 |
| B. 后台 Service 持有窗口 | `App.meta.services` 注册服务，在 service 里创建浮层；配合 `falcon::FalconStack::startAppNotShowPage` | ⚠️ 未验证（demo 的 `record-service` 证明 service 机制存在） | 需实测 service 能否创建 modal；失败无副作用 |
| C. 改桌面 app 内置浮层 | 把胶囊写进桌面 app（8080222437664451）的 `index-e11cf169.js.bin` 同级页面 | ⚠️ 需重打包系统 app（`/oem/secondary/etc/miniapp/resources/presetpkgs/` 只读 erofs，需 bind mount 或放 /userdisk 覆盖） | **高风险**：桌面 app 84MB，改错会开机黑屏；必须先 `cp` 备份整包 + 准备 ADB 回滚 |
| D. 原生守护进程直接建窗 | 用 `startAppNotShowPage` 从 `runDictPen` 侧拉起常驻 app | ⚠️ 未验证 | 需改 `/userdata/cfg` 或 init.d，需备份 |

**建议落地顺序**：A（今天就能用）→ B（一个下午的实验）→ C/D 只在用户明确要"开机就有"时才做。

---

## 7. 复现与排错

```powershell
# 1. 调试通道挂了（所有 miniapp_cli 输出 Error connect）
python -m x7sdk.cli install ..\_out\island.amr --start   # deploy.ensure_cli() 会自动 kill -9 并等重连

# 2. 装了但一片黑
#    a) 页面模块是否 export class extends $falcon.Page（不是裸组件）
#    b) 样式是否内联（staticClass 无效）
python -m x7sdk.cli log -g "onStart|onDestroy|ERROR" -n 20

# 3. 截图是黑的
adb shell hal-screen on; adb shell hal-screen set 80; adb shell hal-screen keep
python -m x7sdk.cli shot ..\_out\s.png
```

---

## 8. 下一步实验清单（给后来者）

1. `<modal>` 里放 `<button>` 并点击，确认浮层是否接收触摸、是否阻断下层触摸。
2. 多个 `<modal>` 同时存在时的叠放顺序与内存占用。
3. `App.meta.services` 里注册的 service 能否创建 modal（方案 B）。
4. `$falcon.showToast` 的正确参数（读 `libjsapi_export_core.so` 的绑定签名或 S7Pro 的 Toast.vue 反编译产物）。
5. 浮层能否跨"桌面 app 重启"存活（当前结论：不能，随 app 销毁）。

---

*截图位于 `_out/`：island1.png、ov1.png、ov2.png、t1.png、t2.png。*
