const S = {
  bg: { width: "100%", height: "100%", backgroundColor: "#1B2030", flexDirection: "column" },
  hint: { fontSize: "24px", color: "#8892A8", marginTop: "90px", width: "936px" },
  island: {
    position: "absolute",
    top: "10px",
    left: "288px",
    width: "360px",
    height: "56px",
    borderRadius: "28px",
    backgroundColor: "#0E1117",
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    paddingLeft: "22px",
    paddingRight: "22px"
  },
  rowC: { flexDirection: "row", alignItems: "center" },
  dot: { width: "16px", height: "16px", borderRadius: "8px", backgroundColor: "#41B883" },
  big: { fontSize: "26px", color: "#FFFFFF" },
  sub: { fontSize: "18px", color: "#7C8AA5" }
};

const IslandComponent = {
  name: "IslandComponent",
  data() { return { t: "--:--", n: 0 }; },
  methods: {
    tick() {
      const d = new Date();
      this.t = ("0" + d.getHours()).slice(-2) + ":" + ("0" + d.getMinutes()).slice(-2) + ":" + ("0" + d.getSeconds()).slice(-2);
      this.n = this.n + 1;
    }
  },
  mounted() {
    this.tick();
    this._tm = setInterval(() => this.tick(), 1000);
  },
  beforeDestroy() {
    if (this._tm) { clearInterval(this._tm); this._tm = null; }
  },
  render() {
    const _vm = this, _h = _vm.$createElement, _c = _vm._self._c || _h;
    return _c("div", { style: S.bg }, [
      _c("text", { style: S.hint }, [_vm._v("桌面背景（模拟）—— 上方黑色胶囊是 modal 浮层")]),
      _c("modal", {
        ref: "island",
        attrs: { system: "true", cancelable: "false" },
        style: S.island
      }, [
        _c("div", { style: S.rowC }, [
          _c("div", { style: S.dot }),
          _c("text", { style: S.big }, [_vm._v(_vm.t)])
        ]),
        _c("text", { style: S.sub }, [_vm._v("灵动岛 demo")])
      ])
    ]);
  }
};

IslandComponent._withStripped = true;
IslandComponent._compiled = true;
IslandComponent.staticRenderFns = [];
IslandComponent._scopeId = "data-v-95270001";
IslandComponent.themes = {};
IslandComponent.style = {};
IslandComponent.__file = "src/pages/index/index.vue";

class IndexPage extends $falcon.Page {
  onLoad(query) {
    super.onLoad(query);
    this.setRootComponent(IslandComponent);
  }
  onShow() {
    super.onShow();
    try {
      $falcon.showToast({ title: "toast API 测试", duration: 3000 });
    } catch (e) {
      console.log("[island] showToast failed: " + e.message);
    }
  }
  onHide() { super.onHide(); }
  onUnload() { super.onUnload(); }
}
export default IndexPage;
