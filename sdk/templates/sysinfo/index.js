/**
 * X7 设备探测页：在真机上枚举 systemInfo / global / buttonEvent 的真实 API 与返回值。
 * 结果同时:
 *   1) 显示在屏幕上（10 行）
 *   2) console.error 输出完整 JSON（/userdata/applog/DictPen_*.log）
 */
import systemInfo from "systemInfo";
import global from "global";
import buttonEvent from "buttonEvent";

const ORDER = [
  ["SN", "getSNInfo"],
  ["SKUSerial", "getSKUSerial"],
  ["UUID", "getUUIDInfo"],
  ["DeviceSKU", "getDeviceSKUInfo"],
  ["SKU", "getSKU"],
  ["Name", "getDeviceName"],
  ["Type", "getDeviceType"],
  ["Version", "getVersion"],
  ["Platform", "getPlatform"],
  ["ThirdParty", "isThirdParty"]
];

const SLOTS = {};
const META = { moduleKeys: [], globalKeys: [], powerOff: "?", reboot: "?", buttonKeys: [], sysMethods: [], btnMethods: [] };
const EXTRA = ["getHandedness", "getSystemTime", "getStorageInfo", "getAvailableSpace",
  "getSKUCfg", "getMacInfo", "getSystemFlashSize", "getAdbEnable", "getCompanyMainBody",
  "getCommonParams", "getNetCodeId", "getCmei", "getCMCCSN"];

function fmt(v) {
  if (v === undefined) return "undefined";
  if (v === null) return "null";
  if (typeof v === "object") {
    try { return JSON.stringify(v); } catch (e) { return "[obj]"; }
  }
  return String(v);
}

function syncRows() {
  const rows = [];
  for (let i = 0; i < ORDER.length; i++) {
    const label = ORDER[i][0], name = ORDER[i][1];
    rows.push(label + ": " + (SLOTS[name] !== undefined ? SLOTS[name] : "…"));
  }
  return rows;
}

function setSlot(name, v) {
  if (SLOTS[name] === undefined && v !== undefined) {
    SLOTS[name] = fmt(v);
    console.error("[probe] " + name + " = " + SLOTS[name]);
    if (global.__probeRefresh) global.__probeRefresh();
  }
}

function invoke(obj, name) {
  let fn;
  try { fn = obj[name]; } catch (e) { setSlot(name, "GET_ERR:" + e); return; }
  if (typeof fn !== "function") { setSlot(name, "NO_FN"); return; }
  // 1) 同步无参
  try {
    const r = fn.call(obj);
    if (r !== undefined) { setSlot(name, r); return; }
  } catch (e) {
    setSlot(name, "SYNC_ERR:" + (e && e.message ? e.message : e));
    return;
  }
  // 2) 回调风格：fn(cb) / fn(params, cb)
  const cb = function (res) { setSlot(name, res); };
  try { fn.call(obj, cb); } catch (e) {}
  try { fn.call(obj, {}, cb); } catch (e) {}
  setTimeout(function () {
    if (SLOTS[name] === undefined) setSlot(name, "TIMEOUT/undefined");
  }, 1200);
}

function instOf(mod, name) {
  try {
    const C = mod && mod[name];
    if (typeof C === "function") return new C();
  } catch (e) { console.error("[probe] new " + name + " failed: " + e); }
  return mod;
}

function protoNames(obj) {
  try {
    const p = Object.getPrototypeOf(obj);
    return Object.getOwnPropertyNames(p).filter(function (n) { return n !== "constructor"; });
  } catch (e) { return ["ERR:" + e]; }
}

function boot() {
  const sys = instOf(systemInfo, "SystemInfo");
  try { META.moduleKeys = Object.keys(systemInfo); } catch (e) {}
  try { META.globalKeys = Object.keys(global); } catch (e) {}
  try { META.buttonKeys = Object.keys(buttonEvent); } catch (e) {}
  META.sysMethods = protoNames(sys);
  const g = instOf(global, "Global");
  META.powerOff = typeof g.powerOff;
  META.reboot = typeof g.reboot;
  const gProto = protoNames(g);
  console.error("[probe] systemInfo keys = " + META.moduleKeys.join(","));
  console.error("[probe] SystemInfo methods = " + META.sysMethods.join(","));
  console.error("[probe] global keys = " + META.globalKeys.join(","));
  console.error("[probe] Global methods = " + gProto.join(","));
  console.error("[probe] global has powerOff=" + META.powerOff + " reboot=" + META.reboot);
  const be = instOf(buttonEvent, "ButtonEvent");
  META.btnMethods = protoNames(be);
  let btnProps = [];
  try { btnProps = Object.getOwnPropertyNames(be); } catch (e) {}
  console.error("[probe] buttonEvent keys = " + META.buttonKeys.join(","));
  console.error("[probe] ButtonEvent methods = " + META.btnMethods.join(","));
  console.error("[probe] ButtonEvent props = " + btnProps.join(","));
  META.be = be;
  for (let i = 0; i < ORDER.length; i++) invoke(sys, ORDER[i][1]);
  console.error("[probe-extra] Global.getPlatform = " + fmt(g.getPlatform && g.getPlatform.call(g)));
  console.error("[probe-extra] Global.isThirdParty = " + fmt(g.isThirdParty && g.isThirdParty.call(g)));
  invoke(g, "getScreenState");
  for (let j = 0; j < EXTRA.length; j++) {
    const nm = EXTRA[j];
    if (typeof sys[nm] === "function") {
      try { console.error("[probe-extra] " + nm + " = " + fmt(sys[nm].call(sys))); }
      catch (e) { console.error("[probe-extra] " + nm + " ERR " + e); }
    }
  }
}

function registerKeys() {
  // 注册短按/长按/单击（只打日志，不做任何动作；长按绝不能调 gotoPowerOff）
  const be = META.be;
  if (!be) { console.error("[probe] registerKeys: no ButtonEvent"); return; }
  const names = ["powerButtonPress", "powerButtonClick", "powerButtonLongPress"];
  for (let i = 0; i < names.length; i++) {
    const ev = be[names[i]];
    try {
      if (ev && typeof ev.on === "function") {
        ev.on(function () { console.error("[probe-key] " + names[i] + " fired"); });
        console.error("[probe] registered " + names[i] + ".on OK");
      }
    } catch (e) { console.error("[probe] register " + names[i] + " ERR " + e); }
  }
}

const styles = {
  page: { width: "100%", height: "100%", flexDirection: "row", backgroundColor: "#0B1220" },
  left: { width: "560px", height: "280px", flexDirection: "column", paddingLeft: "18px", paddingTop: "12px" },
  title: { fontSize: "20px", color: "#41B883", fontWeight: "bold", marginBottom: "4px" },
  row: { fontSize: "14px", color: "#DDE3EE", marginTop: "2px" },
  right: { width: "358px", height: "280px", flexDirection: "column", paddingLeft: "10px", paddingTop: "12px" },
  h: { fontSize: "14px", color: "#7C8AA5", marginTop: "3px" },
  v: { fontSize: "13px", color: "#FFD166", marginTop: "2px" }
};

const ProbeComponent = {
  name: "ProbeComponent",
  data() { return { rows: [], pwr: "", reb: "", mods: "" }; },
  created() {
    const vm = this;
    registerKeys();
    global.__probeRefresh = function () {
      vm.rows = syncRows();
      vm.pwr = "powerOff: " + META.powerOff;
      vm.reb = "reboot: " + META.reboot;
      vm.mods = "systemInfo/" + META.moduleKeys.length + " global/" + META.globalKeys.length + " btn/" + META.buttonKeys.length;
    };
    global.__probeRefresh();
  },
  render() {
    const _vm = this, _h = _vm.$createElement, _c = _vm._self._c || _h;
    const texts = [];
    for (let i = 0; i < 10; i++) {
      texts.push(_c("text", { style: styles.row }, [_vm._v(_vm.rows[i] || "")]));
    }
    return _c("div", { style: styles.page }, [
      _c("div", { style: styles.left }, [
        _c("text", { style: styles.title }, [_vm._v("X7 Pro 设备探测")])
      ].concat(texts)),
      _c("div", { style: styles.right }, [
        _c("text", { style: styles.h }, [_vm._v("API 探测结果见日志")]),
        _c("text", { style: styles.v }, [_vm._v(_vm.pwr)]),
        _c("text", { style: styles.v }, [_vm._v(_vm.reb)]),
        _c("text", { style: styles.v }, [_vm._v(_vm.mods)]),
        _c("text", { style: styles.h }, [_vm._v("日志: /userdata/applog/")]),
        _c("text", { style: styles.h }, [_vm._v("DictPen_*.log")])
      ])
    ]);
  }
};
ProbeComponent._withStripped = true;
ProbeComponent._compiled = true;
ProbeComponent.staticRenderFns = [];
ProbeComponent._scopeId = "data-v-584d7001";
ProbeComponent.themes = {};
ProbeComponent.style = {};
ProbeComponent.__file = "src/pages/index/index.vue";

class IndexPage extends $falcon.Page {
  onLoad(query) {
    super.onLoad(query);
    boot();
    this.setRootComponent(ProbeComponent);
  }
  onShow() { super.onShow(); }
  onHide() { super.onHide(); }
  onUnload() { super.onUnload(); }
}

export default IndexPage;