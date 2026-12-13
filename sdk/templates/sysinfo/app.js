/**
 * 系统信息探测 app 的入口（结构与 hello/app.js 完全一致）。
 */
class BasePage extends $falcon.Page {}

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
  pages: { index: "index.js" },
  options: { style: { lessPaths: ["styles"] } },
  meta: { otaVersion: "4.34.0" },
  props: { supportUnInstall: true, addDesktop: { y02_1_platform: false } }
};
App.meta.name = "x7sysinfo";
App.meta.version = "1.0.0";
App.meta.isSingleJsBundle = false;

$falcon.__AppClazz = App;

$falcon.__loadModuleDefault = async function (pageName) {
  if (App.__pages && App.__pages[pageName]) return App.__pages[pageName];
  const mod = await import("./" + pageName + ".js");
  return mod.default;
};
