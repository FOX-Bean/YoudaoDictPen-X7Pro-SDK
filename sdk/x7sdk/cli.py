import argparse, json, os, shutil, sys, tempfile

from . import amr, deploy, qjs
from .config import ROOT, WORKSPACE

TPL = os.path.join(ROOT, "templates")


def cmd_toolchain(args):
    print("qjsc :", qjs.QJSC, "OK" if os.path.exists(qjs.QJSC) else "MISSING")
    for name in ("qjs_dumper.py", "qjs_disasm.py", "falcon_qjs_decompiler.py"):
        p = os.path.join(qjs.TOOLS, name)
        print("%-26s %s" % (name, "OK" if os.path.exists(p) else "MISSING"))
    if not os.path.exists(qjs.QJSC):
        print("""
Build qjsc (QuickJS 2020-07-05 bytecode compiler, matches the device engine):

  curl -LO https://bellard.org/quickjs/quickjs-2020-07-05.tar.xz
  # unpack, then with zig cc (no MSVC needed):
  zig cc -O1 -w -DCONFIG_VERSION=\"2020-07-05\" -o qjsc.exe \\
      quickjs.c libregexp.c libunicode.c cutils.c libbf.c qjsc.c -lm
  # copy qjsc.exe into sdk/tools/
""")


def _compile_tree(src_dir, module=True):
    """编译目录下所有 .js（跳过 node_modules 等），生成同名 .js.bin。"""
    n = 0
    for root, dirs, names in os.walk(src_dir):
        dirs[:] = [d for d in dirs if d not in ("node_modules", ".git", "dist")]
        for name in names:
            if not name.endswith(".js"):
                continue
            full = os.path.join(root, name)
            qjs.compile_js(full, full + ".bin", module=module)
            n += 1
    return n


def cmd_build(args):
    src = os.path.abspath(args.dir)
    if not os.path.exists(os.path.join(src, "manifest.json")):
        sys.exit("%s 里没有 manifest.json" % src)
    n = _compile_tree(src)
    print("compiled %d js -> js.bin" % n)
    out = args.out or os.path.join(src, "..", os.path.basename(src.rstrip("\\/")) + ".amr")
    path = amr.pack(src, os.path.abspath(out), cert=not args.no_cert)
    print("packed:", path, os.path.getsize(path), "bytes")


def cmd_install(args):
    with open(args.amr, "rb") as f:
        pass
    appid = args.appid
    if not appid:
        appid = amr.unpack(args.amr, tempfile.mkdtemp())["appid"]
    print(deploy.install(args.amr, start=not args.no_start, appid=appid, page=args.page))


def cmd_start(args):
    print(deploy.start_app(args.appid, args.page))


def cmd_shot(args):
    print(deploy.capture(args.out))


def cmd_unpack(args):
    m = amr.unpack(args.amr, args.dir)
    print(json.dumps({k: m[k] for k in ("appName", "version", "appid") if k in m},
                     ensure_ascii=False))


def cmd_decompile(args):
    path = os.path.abspath(args.path)
    if os.path.isdir(path):
        out = os.path.abspath(args.out or (path + "_js"))
        os.makedirs(out, exist_ok=True)
        n = 0
        for root, _d, names in os.walk(path):
            for name in names:
                if name.endswith(".js.bin"):
                    src = os.path.join(root, name)
                    rel = os.path.relpath(src, path)[:-7]
                    dst = os.path.join(out, rel)
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    with open(dst, "w", encoding="utf-8") as f:
                        f.write(qjs.decompile(src))
                    n += 1
        print("decompiled %d files -> %s" % (n, out))
    else:
        print(qjs.decompile(path))


def cmd_disasm(args):
    print(qjs.disasm(args.path))


def cmd_log(args):
    if args.grep:
        print(deploy.log_grep(args.grep, args.lines))
    else:
        print(deploy.log_tail(args.lines))


def cmd_screen(args):
    if args.action == "on":
        deploy.wake_screen()
    elif args.action == "keep":
        from .config import shell

        print(shell("hal-screen keep"))
        return
    print(deploy.screen_state())


def main(argv=None):
    p = argparse.ArgumentParser(prog="x7sdk", description="X7 Pro Falcon miniApp SDK")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("toolchain").set_defaults(func=cmd_toolchain)

    b = sub.add_parser("build", help="编译 .js -> .js.bin 并打包成 .amr")
    b.add_argument("dir")
    b.add_argument("-o", "--out")
    b.add_argument("--no-cert", action="store_true")
    b.set_defaults(func=cmd_build)

    i = sub.add_parser("install")
    i.add_argument("amr")
    i.add_argument("--appid")
    i.add_argument("--page")
    i.add_argument("--no-start", action="store_true")
    i.set_defaults(func=cmd_install)

    s = sub.add_parser("start")
    s.add_argument("appid")
    s.add_argument("--page")
    s.set_defaults(func=cmd_start)

    sh = sub.add_parser("shot")
    sh.add_argument("out", nargs="?", default="shot.png")
    sh.set_defaults(func=cmd_shot)

    u = sub.add_parser("unpack")
    u.add_argument("amr")
    u.add_argument("dir")
    u.set_defaults(func=cmd_unpack)

    d = sub.add_parser("decompile")
    d.add_argument("path")
    d.add_argument("-o", "--out")
    d.set_defaults(func=cmd_decompile)

    da = sub.add_parser("disasm")
    da.add_argument("path")
    da.set_defaults(func=cmd_disasm)

    lg = sub.add_parser("log", help="miniapp 日志")
    lg.add_argument("-n", "--lines", type=int, default=40)
    lg.add_argument("-g", "--grep")
    lg.set_defaults(func=cmd_log)

    sc = sub.add_parser("screen", help="屏幕状态 / 唤醒")
    sc.add_argument("action", nargs="?", default="state", choices=["state", "on", "keep"])
    sc.set_defaults(func=cmd_screen)

    args = p.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
