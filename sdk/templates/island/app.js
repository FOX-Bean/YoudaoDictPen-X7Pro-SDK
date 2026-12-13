/**
 * X7 Pro Falcon miniApp entry (app.js)
 *
 * 容器从安装目录加载固定的 app.js.bin：
 *   libfalcon.so: "FalconStack::startAppInternal load app.js"
 * 它必须是 ES module，并在顶层设置：
 *   $falcon.__AppClazz          —— 应用类（通常派生自 $falcon.App）
 *   $falcon.__loadModuleDefault —— 页面模块加载器（多包架构必需）
 */
class BasePage extends $falcon.Page {}

class App extends $falcon.App {
  onLaunch(options) {
    super.onLaunch(options);
    // 注入默认页面基类：之后纯 Vue SFC 页面都会用它的子类包装
    $falcon.useDefaultBasePageClass(BasePage);
  }
  onShow() { super.onShow(); }
  onHide() { super.onHide(); }
  onDestroy() { super.onDestroy(); }
}

App.meta = {
  // 页面名 -> 源文件路径（构建期路径，运行时只用来标识 pageName）
  pages: { index: "index.js" },
  options: { style: { lessPaths: ["styles"] } },
  meta: { otaVersion: "4.34.0" },
  props: { supportUnInstall: true, addDesktop: { y02_1_platform: false } }
};
App.meta.name = "x7hello";
App.meta.version = "1.0.0";
App.meta.isSingleJsBundle = false;   // 多包：页面按需 import('./<page>.js')

$falcon.__AppClazz = App;

$falcon.__loadModuleDefault = async function (pageName) {
  if (App.__pages && App.__pages[pageName]) {
    return App.__pages[pageName];
  }
  try {
    const mod = await import("./" + pageName + ".js");
    return mod.default;
  } catch (e) {
    console.log("[x7hello] load page failed:", pageName, e.message, e.stack);
    throw e;
  }
};
