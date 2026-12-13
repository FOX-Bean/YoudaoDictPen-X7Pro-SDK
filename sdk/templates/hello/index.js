/**
 * 页面模块：class extends $falcon.Page，在 onLoad 里 setRootComponent(组件)。
 *
 * 【实测要点 1】default export 必须是 Page 子类；只 export 裸组件 → 页面 onStart 正常但全屏黑。
 * 【实测要点 2】render 函数里的样式必须写成**内联 style 对象**。
 *   组件上挂的 style / themes 类名映射表在运行时**不会**被解析（用 miniapp_cli memoryApp
 *   可以看到走 staticClass 的节点 size(style)=0），那是官方 .vue 工具链在编译期做类名内联时才用的。
 *   证据：同一页面里 staticClass:'title' 的文字用默认字号/颜色渲染，而内联 style 的文字正常。
 */
const styles = {
  page: {
    width: "100%",
    height: "100%",
    flexDirection: "row",
    backgroundColor: "#0B1220"
  },
  left: {
    width: "300px",
    height: "280px",
    flexDirection: "column",
    justifyContent: "center",
    alignItems: "flex-start",
    paddingLeft: "28px"
  },
  badge: {
    fontSize: "18px",
    color: "#41B883",
    backgroundColor: "#12351F",
    borderRadius: "10px",
    paddingLeft: "10px",
    paddingRight: "10px",
    paddingTop: "3px",
    paddingBottom: "3px"
  },
  title: {
    fontSize: "40px",
    color: "#FFFFFF",
    fontWeight: "bold",
    marginTop: "10px"
  },
  sub: {
    fontSize: "20px",
    color: "#7C8AA5",
    marginTop: "6px"
  },
  right: {
    width: "636px",
    height: "280px",
    flexDirection: "column",
    justifyContent: "center",
    alignItems: "center"
  },
  counter: {
    fontSize: "64px",
    color: "#FFFFFF",
    fontWeight: "bold"
  },
  btn: {
    marginTop: "8px",
    fontSize: "22px",
    color: "#0B1220",
    backgroundColor: "#41B883",
    borderRadius: "12px",
    paddingLeft: "22px",
    paddingRight: "22px",
    paddingTop: "8px",
    paddingBottom: "8px"
  },
  tip: {
    marginTop: "6px",
    fontSize: "16px",
    color: "#55617A"
  }
};

const HelloComponent = {
  name: "HelloComponent",
  data() {
    return { count: 0 };
  },
  methods: {
    tap() {
      this.count += 1;
      console.log("[hello] tap " + this.count);
    }
  },
  render() {
    const _vm = this;
    const _h = _vm.$createElement;
    const _c = _vm._self._c || _h;
    return _c("div", { style: styles.page }, [
      _c("div", { style: styles.left }, [
        _c("text", { style: styles.badge }, [_vm._v("X7 Pro SDK")]),
        _c("text", { style: styles.title }, [_vm._v("Hello, 有道词典笔")]),
        _c("text", { style: styles.sub }, [_vm._v("QuickJS + Falcon 原生渲染")])
      ]),
      _c("div", { style: styles.right }, [
        _c("text", { style: styles.counter }, [_vm._v(_vm._s(_vm.count))]),
        _c("text", { style: styles.btn, on: { click: _vm.tap } }, [_vm._v("点我 +1")]),
        _c("text", { style: styles.tip }, [_vm._v("点击次数会实时刷新（响应式验证）")])
      ])
    ]);
  }
};

HelloComponent._withStripped = true;
HelloComponent._compiled = true;
HelloComponent.staticRenderFns = [];
HelloComponent._scopeId = "data-v-584d7000";
HelloComponent.themes = {};
HelloComponent.style = {};
HelloComponent.__file = "src/pages/index/index.vue";

class IndexPage extends $falcon.Page {
  onLoad(query) {
    super.onLoad(query);
    this.setRootComponent(HelloComponent);
  }
  onNewOptions(query) {
    super.onNewOptions(query);
  }
  onShow() {
    super.onShow();
  }
  onHide() {
    super.onHide();
  }
  onUnload() {
    super.onUnload();
  }
}

export default IndexPage;
