"""Push / install / start / screenshot helpers.

设计要点（全部为实测结论，详见 docs/02-package-format-and-install.md）：

* 设备侧 miniapp_cli 的 start 语法是 `miniapp_cli start <appid> <page>`，
  **不能**写成 `--<page>`（帮助里 "start {appId} --{page}" 的 -- 只是占位符标记，
  真传 "--index" 会被拼成 "--index.js.bin"，日志报
  `ReferenceError: could not load module filename '--index.js'`）。
* miniapp_cli 与 miniapp 之间走 unix socket `/var/run/miniapp-dbg.socket`。
  若 socket 文件成了"孤儿"（inode 与内核里监听 socket 不匹配），
  所有子命令都只打印 `Error connect` 且 **exit code 还是 0**（假成功），
  唯一解法是硬杀 miniapp 让 guardian_run 重新拉起（会重新 bind）。
  `ensure_cli()` 封装了这个自愈流程。
* 屏幕在无操作 ~150s 后由 input-event-daemon 休眠（hal-screen down）。
  休眠状态下 `miniapp_cli capture` **抓到的是全黑图**，
  必须 `hal-screen on` + `hal-screen set 80` 唤醒后再抓
  （只 set 亮度不会点亮已经 down 的屏）。`hal-screen keep` 可续命 30s。
"""
import os
import time

from .config import DEVICE_TMP, pull, push, shell

_MIN_LOG_TAIL = 40


def _last_log():
    """返回设备上最新的 DictPen 日志路径。"""
    out = shell("ls -t /userdata/applog | grep DictPen | head -1")
    name = out.strip().splitlines()[-1].strip() if out.strip() else ""
    return "/userdata/applog/" + name if name else ""


def log_tail(lines=_MIN_LOG_TAIL):
    """抓取 miniapp 最新日志的尾部（调试 JS 报错的第一手材料）。"""
    path = _last_log()
    if not path:
        return ""
    return shell("tail -%d %s" % (lines, path), check=False)


def log_grep(pattern, lines=40):
    path = _last_log()
    if not path:
        return ""
    return shell("grep -nE %r %s | tail -%d" % (pattern, path, lines), check=False)


def cli_alive():
    """miniapp_cli 是否真的连上了 miniapp（而不是假成功）。"""
    out = shell("miniapp_cli memoryUsage", check=False, timeout=60)
    return "Error connect" not in out


def ensure_cli(timeout=60):
    """确保调试通道可用；必要时硬杀 miniapp 让它重新 bind socket。

    注意 /usr/bin/runDictPen 的崩溃计数（54-80 行）：两次退出间隔 <15s 会 +1，
    计数 >5 触发 update_engine --misc=clear + reboot。所以只在通道彻底不可用时杀一次，
    并且杀掉后先等一段时间（>15s）再重试。
    """
    if cli_alive():
        return True
    deadline = time.time() + timeout
    shell("kill -9 $(pidof miniapp) 2>/dev/null", check=False)
    while time.time() < deadline:
        time.sleep(6)
        if cli_alive():
            return True
    return False


def install(amr_path, start=True, appid=None, page=None):
    """把 .amr 推到设备并 miniapp_cli install。返回 CLI 原始输出。"""
    amr_path = os.path.abspath(amr_path)
    ensure_cli()
    shell("mkdir -p %s" % DEVICE_TMP)
    remote = "%s/%s" % (DEVICE_TMP, os.path.basename(amr_path))
    push(amr_path, remote)
    out = shell("miniapp_cli install %s" % remote)
    if "Error connect" in out:
        raise RuntimeError("miniapp debug socket dead even after restart:\n" + out)
    if start:
        start_app(appid or _appid_of(amr_path), page)
    return out


def _appid_of(amr_path):
    import json
    import zipfile

    with zipfile.ZipFile(amr_path) as zf:
        return json.loads(zf.read("manifest.json").decode("utf-8"))["appid"]


def start_app(appid, page=None):
    """启动 app（page 可选，即页面模块名，不带 .js）。"""
    cmd = "miniapp_cli start %s" % appid
    if page:
        cmd += " %s" % page
    return shell(cmd)


def uninstall(appid):
    return shell("miniapp_cli uninstall %s" % appid)


def screen_state():
    return shell("hal-screen get_screen_state 2>/dev/null || hal-screen state", check=False)


def wake_screen():
    """点亮屏幕。只 set 亮度不会唤醒已经 down 的屏，必须先 on。"""
    shell("hal-screen on", check=False)
    shell("hal-screen set 80", check=False)
    shell("hal-screen keep", check=False)
    return True


def capture(local_png, use_fb=False):
    """截屏到本地。返回本地路径。"""
    os.makedirs(os.path.dirname(os.path.abspath(local_png)), exist_ok=True)
    ensure_cli()
    wake_screen()
    time.sleep(0.3)
    tmp = "/tmp/x7cap.png"
    shell("rm -f %s" % tmp, check=False)
    out = shell("miniapp_cli captureFB %s" % tmp if use_fb else "miniapp_cli capture %s" % tmp)
    if "Error connect" in out:
        raise RuntimeError("capture failed: " + out)
    pull(tmp, local_png)
    return local_png


def install_and_shot(amr_path, appid, page, local_png, settle=3.0):
    """安装 → 启动 → 等 settle 秒 → 截图。开发时的常用一键流程。"""
    install(amr_path, start=False)
    start_app(appid, page)
    time.sleep(settle)
    return capture(local_png)
