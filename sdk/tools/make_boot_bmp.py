#!/usr/bin/env python3
"""把普通图片转换成 X7 Pro(Y02-1) 开机动画/开机 logo 的裸 framebuffer 文件。

格式（真机实测，2026-12-12）：
  936x288 BGRA 竖屏 buffer（内存序 B,G,R,A，即 DRM AR24 little-endian），
  先画 936x280 可见区，底部补 8 行黑，再逆时针旋转 90 度，
  按 B,G,R,A 顺序裸写，无 BMP 头。
  文件大小固定 936*288*4 = 1,078,272 字节。

用法：
  python make_boot_bmp.py logo.png -o out/youdao_startup_logo.bmp
  python make_boot_bmp.py frames/ -o out/boot_animation
  python make_boot_bmp.py logo.png -o out/logo.bmp --fit cover

frames/ 下按文件名数字排序，输出 0.bmp、1.bmp...；只接受 png/jpg/webp。
"""
import argparse
import os
import re
import sys

from PIL import Image

W, H = 936, 280
BUF_H = 288
SIZE = W * BUF_H * 4
EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")


def fit_image(im, mode):
    im = im.convert("RGBA")
    if mode == "stretch":
        return im.resize((W, H), Image.LANCZOS)
    scale = max(W / im.width, H / im.height) if mode == "cover" else min(W / im.width, H / im.height)
    nw, nh = max(1, round(im.width * scale)), max(1, round(im.height * scale))
    im = im.resize((nw, nh), Image.LANCZOS)
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    canvas.alpha_composite(im, ((W - nw) // 2, (H - nh) // 2))
    return canvas


def encode(im, mode):
    canvas = fit_image(im, mode)
    full = Image.new("RGBA", (W, BUF_H), (0, 0, 0, 255))
    full.paste(canvas, (0, 0))
    rot = full.rotate(90, expand=True)
    r, g, b, a = rot.split()
    raw = Image.merge("RGBA", (b, g, r, a)).tobytes()
    if len(raw) != SIZE:
        raise SystemExit("internal error: %d bytes, expected %d" % (len(raw), SIZE))
    return raw


def natural_key(name):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def main():
    ap = argparse.ArgumentParser(description="X7 Pro boot framebuffer encoder")
    ap.add_argument("src", help="image file, or a directory of frames")
    ap.add_argument("-o", "--out", required=True, help="output file, or output directory for a frame directory")
    ap.add_argument("--fit", choices=("contain", "cover", "stretch"), default="contain",
                    help="how to fit a non-936x280 image (default: contain, black borders)")
    args = ap.parse_args()

    if os.path.isdir(args.src):
        names = sorted([n for n in os.listdir(args.src) if n.lower().endswith(EXTS)], key=natural_key)
        if not names:
            raise SystemExit("no images in " + args.src)
        os.makedirs(args.out, exist_ok=True)
        for i, name in enumerate(names):
            raw = encode(Image.open(os.path.join(args.src, name)), args.fit)
            dst = os.path.join(args.out, "%d.bmp" % i)
            with open(dst, "wb") as f:
                f.write(raw)
            print("%s -> %s (%d bytes)" % (name, dst, len(raw)))
    else:
        raw = encode(Image.open(args.src), args.fit)
        parent = os.path.dirname(os.path.abspath(args.out))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(args.out, "wb") as f:
            f.write(raw)
        print("%s -> %s (%d bytes)" % (args.src, args.out, len(raw)))


if __name__ == "__main__":
    main()
