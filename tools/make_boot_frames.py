#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
make_boot_frames.py —— 把 PNG/JPG 序列或 MP4 生成 有道 X7 Pro 开机动画帧

设备格式（逆向结论，证据见 docs/06-boot-animation.md §4）：
  * 每帧文件大小必须 = 1078272 字节
  * 布局 = 936 行 × 288 像素/行 × 4 字节（行 pitch = 288 px，其中 x=0..279 可见，x=280..287 为右侧填充）
  * 像素 = B,G,R,A（小端 ARGB8888 / DRM fourcc 'AR24'），A 必须为 255
  * 无 BMP 头，纯 framebuffer 内存 dump；行序从上到下
  * 文件名 0.bmp, 1.bmp, ...（无前导零），帧数 = 目录内普通文件数

用法：
  # 图片序列 -> 帧
  python tools/make_boot_frames.py --input frames/ --out _out/boot_anim/

  # 视频 -> 帧（需要 ffmpeg 在 PATH）
  python tools/make_boot_frames.py --input demo.mp4 --out _out/boot_anim/ --fps 10

  # 校验目录（本地目录或 adb pull 下来的设备帧）
  python tools/make_boot_frames.py --check _re/bmps/
  python tools/make_boot_frames.py --check _re/bmps/ --allow-missing

  # 设备原始帧 -> PNG 预览（竖屏可见区 280x936）
  python tools/make_boot_frames.py --preview _re/bmps/ --out-png _out/preview/

依赖：Pillow（必装）；MP4 需要系统 ffmpeg。
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    sys.exit("[ERROR] 需要 Pillow：pip install pillow")

# ------------------------- 设备硬性常量（勿改） -------------------------
H = 936                # 行数（DRM mode 280x936p60 的 height）
VIS_W = 280            # 每行可见像素数
PITCH_PX = 288         # 每行占像素（= 1152 B / 4），含 8 px 右侧填充
BPP = 4
ROW_BYTES = PITCH_PX * BPP          # 1152
FRAME_BYTES = H * ROW_BYTES         # 1078272
PAD_RGBA = (0, 0, 0, 255)           # padding 必须纯黑且 A=255
FNAME_RE = re.compile(r"^(\d+)\.bmp$")


def check_constants():
    assert ROW_BYTES == 1152, ROW_BYTES
    assert FRAME_BYTES == 1078272, FRAME_BYTES
    assert VIS_W + (PITCH_PX - VIS_W) == PITCH_PX


def image_to_frame(img, fit="cover", bg=(0, 0, 0, 255)):
    """把任意 PIL 图像转成设备帧字节串。

    fit:
      cover   —— 等比缩放铺满 280x936 后居中裁切（推荐，无黑边）
      contain —— 等比缩放完整放入 280x936，空余处填 bg（会留黑边）
      stretch —— 直接拉伸（会变形，仅测试用）
    """
    canvas = Image.new("RGBA", (VIS_W, H), PAD_RGBA)
    img = img.convert("RGBA")
    iw, ih = img.size
    if iw <= 0 or ih <= 0:
        return b"\x00\x00\x00\xff" * (PITCH_PX * H)

    if fit == "stretch":
        canvas.paste(img.resize((VIS_W, H), Image.LANCZOS), (0, 0))
    elif fit == "contain":
        scale = min(VIS_W / iw, H / ih)
        nw, nh = max(1, int(iw * scale)), max(1, int(ih * scale))
        scaled = img.resize((nw, nh), Image.LANCZOS)
        canvas.paste(scaled, ((VIS_W - nw) // 2, (H - nh) // 2), scaled)
    else:  # cover
        scale = max(VIS_W / iw, H / ih)
        nw, nh = max(1, int(iw * scale)), max(1, int(ih * scale))
        scaled = img.resize((nw, nh), Image.LANCZOS)
        left = max(0, (nw - VIS_W) // 2)
        top = max(0, (nh - H) // 2)
        canvas.paste(scaled.crop((left, top, left + VIS_W, top + H)), (0, 0))

    # RGBA -> BGRA（小端 ARGB8888），A 强制 255
    b, g, r, _a = canvas.split()
    alpha = Image.new("L", (VIS_W, H), 255)
    bgra = Image.merge("RGBA", (b, g, r, alpha))
    vis = bgra.tobytes()  # VIS_W*H*4

    # 每行右侧补 8 px 纯黑
    pad = b"\x00\x00\x00\xff" * (PITCH_PX - VIS_W)
    row_vis = VIS_W * BPP
    out = bytearray()
    for y in range(H):
        off = y * row_vis
        out += vis[off:off + row_vis]
        out += pad
    assert len(out) == FRAME_BYTES, (len(out), FRAME_BYTES)
    return bytes(out)


def frame_to_image(data):
    """设备帧字节串 -> 竖屏可见区 PIL 图像（280x936，RGB）。"""
    if len(data) != FRAME_BYTES:
        raise ValueError("帧大小 %d != %d" % (len(data), FRAME_BYTES))
    row_vis = VIS_W * BPP
    rows = []
    for y in range(H):
        rows.append(data[y * ROW_BYTES: y * ROW_BYTES + row_vis])
    img = Image.frombytes("RGBA", (VIS_W, H), b"".join(rows))
    b, g, r, _a = img.split()
    return Image.merge("RGB", (r, g, b))


def is_raw_device_frame(path):
    """设备原始帧伪装成 .bmp（无 BMP 头、大小恰为 FRAME_BYTES）；当图片读会失败，需跳过。"""
    return path.lower().endswith(".bmp") and os.path.getsize(path) == FRAME_BYTES


def list_images(d):
    exts = (".png", ".jpg", ".jpeg", ".bmp", ".webp")
    files = [f for f in os.listdir(d) if f.lower().endswith(exts)]
    files.sort(key=lambda s: [(0, int(t)) if t.isdigit() else (1, t)
                              for t in re.split(r"(\d+)", s)])
    return [os.path.join(d, f) for f in files]


def _safe_open_images(files):
    for f in files:
        try:
            yield Image.open(f).copy()
        except Exception as e:  # 非图片/损坏文件跳过
            print("[warn] 跳过无法识别的文件 %s（%s）" % (f, e))


def iter_mp4_frames(path, fps):
    """用 ffmpeg 把视频按 fps 解码为 PNG，逐帧 yield PIL Image。"""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        sys.exit("[ERROR] 未找到 ffmpeg（MP4 需要）。可先手动抽帧成 PNG 目录再喂 --input。")
    tmp = tempfile.mkdtemp(prefix="bframes_")
    try:
        pattern = os.path.join(tmp, "%06d.png")
        cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-i", path,
               "-vf", "fps=%s" % fps, "-start_number", "1", pattern]
        print("[info] " + " ".join(cmd))
        subprocess.run(cmd, check=True)
        for f in list_images(tmp):
            yield Image.open(f).copy()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def cmd_convert(args):
    os.makedirs(args.out, exist_ok=True)
    src = args.input
    if not os.path.exists(src):
        sys.exit("[ERROR] 输入不存在：%s" % src)

    if os.path.isdir(src):
        files = [f for f in list_images(src) if not is_raw_device_frame(f)]
        if not files:
            sys.exit("[ERROR] 目录里没有可用图片：%s"
                     "（注：设备原始帧 1078272 B 的 .bmp 会被跳过，它不是标准 BMP）" % src)
        imgs = _safe_open_images(files)
        label = "图片 %d 张" % len(files)
    elif src.lower().endswith(".mp4"):
        imgs = iter_mp4_frames(src, args.fps)
        label = "视频 @ %.3f fps" % args.fps
    else:
        sys.exit("[ERROR] 仅支持 目录 或 .mp4：%s" % src)

    n = 0
    for img in imgs:
        data = image_to_frame(img, fit=args.fit)
        out = os.path.join(args.out, "%d.bmp" % n)
        with open(out, "wb") as f:
            f.write(data)
        n += 1
        if args.limit and n >= args.limit:
            break
    print("[ok] 写出 %d 帧到 %s（%s，fit=%s）" % (n, args.out, label, args.fit))
    print("[ok] 每帧 %d 字节；总时长约 %.2f s（按 100 ms/帧）" % (FRAME_BYTES, n * 0.1))
    if n > 40:
        print("[warn] 帧数 > 40：原生侧无上限检查，但实际显示受 bootComplete 时机截断（见文档 §7.2 A.2）")


def scan_frame_dir(d):
    """返回 (帧数, 问题列表)。帧数 = 目录内普通文件数（与设备 parse 函数一致）。"""
    problems = []
    if not os.path.isdir(d):
        return 0, ["目录不存在：%s" % d]
    entries = [e for e in os.listdir(d) if os.path.isfile(os.path.join(d, e))]
    n = len(entries)
    expected = set("%d.bmp" % i for i in range(n))
    actual = set(entries)
    if actual != expected:
        missing = sorted(expected - actual)
        extra = sorted(actual - expected)
        if missing:
            problems.append("缺少文件：%s" % ", ".join(missing[:8]))
        if extra:
            problems.append("多余文件（会被计为帧数却拼不出路径，导致读取失败）：%s" % ", ".join(extra[:8]))
    for e in sorted(entries):
        p = os.path.join(d, e)
        sz = os.path.getsize(p)
        if sz != FRAME_BYTES:
            problems.append("%s 大小 %d != %d" % (e, sz, FRAME_BYTES))
            break
    return n, problems


def cmd_check(args):
    d = args.check
    n, problems = scan_frame_dir(d)
    print("[check] %s：%d 个普通文件（原生 readdir 计为 %d 帧）" % (d, n, n))
    if n == 0:
        problems.append("没有帧文件")
    if not problems:
        print("[check] OK：文件命名 0..%d、尺寸全部 %d、无多余文件" % (n - 1, FRAME_BYTES))
        return
    for p in problems:
        print("[check] 问题：" + p)
    if not args.allow_missing:
        sys.exit(1)


def cmd_preview(args):
    d = args.preview
    n, problems = scan_frame_dir(d)
    if n == 0:
        sys.exit("[ERROR] 没有帧文件：%s" % d)
    for p in problems:
        print("[warn] " + p)
    os.makedirs(args.out_png, exist_ok=True)
    for i in range(n):
        p = os.path.join(d, "%d.bmp" % i)
        if not os.path.isfile(p):
            continue
        with open(p, "rb") as f:
            data = f.read()
        img = frame_to_image(data)
        img.save(os.path.join(args.out_png, "%02d.png" % i))
    print("[ok] 预览 PNG 写出到 %s" % args.out_png)


def main():
    check_constants()
    ap = argparse.ArgumentParser(
        description="X7 Pro 开机动画帧生成/校验工具（936 行 × 288 px pitch × BGRA，无头，1078272 B/帧）")
    ap.add_argument("--input", help="输入：图片目录 或 .mp4")
    ap.add_argument("--out", help="输出帧目录（文件名 0.bmp,1.bmp,...）")
    ap.add_argument("--fps", type=float, default=10.0, help="MP4 抽帧帧率，默认 10（=100 ms/帧）")
    ap.add_argument("--fit", choices=["cover", "contain", "stretch"], default="cover",
                    help="缩放方式：cover=铺满裁切（默认）/ contain=完整留边 / stretch=拉伸")
    ap.add_argument("--limit", type=int, default=0, help="最多输出 N 帧（0=全部）")
    ap.add_argument("--check", metavar="DIR", help="校验已有帧目录")
    ap.add_argument("--allow-missing", action="store_true", help="--check 允许命名/尺寸问题")
    ap.add_argument("--preview", metavar="DIR", help="把设备帧渲染成 PNG")
    ap.add_argument("--out-png", default="_out/preview", help="--preview 输出目录")
    args = ap.parse_args()

    if args.check:
        cmd_check(args)
    elif args.preview:
        cmd_preview(args)
    elif args.input and args.out:
        cmd_convert(args)
    else:
        ap.print_help()
        sys.exit(2)


if __name__ == "__main__":
    main()
