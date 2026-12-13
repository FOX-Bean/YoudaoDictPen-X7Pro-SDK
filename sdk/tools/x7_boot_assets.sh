#!/bin/sh
# X7 Pro 开机 logo / 开机动画替换（设备端，root）
#   x7_boot_assets.sh install [dir]    把 dir 下的文件 bind mount 到 /etc/miniapp/resources
#   x7_boot_assets.sh reload           杀掉 miniapp，让它重放开机 logo/动画（会回桌面）
#   x7_boot_assets.sh uninstall        取消所有替换（重启也会自动取消）
#   x7_boot_assets.sh status           查看当前挂载
#
# dir 结构（与 /etc/miniapp/resources 对应）：
#   youdao_startup_logo.bmp
#   youdao_ota_logo.bmp            （可选）
#   boot_animation/0.bmp ...       （可选，文件名必须与设备上的帧号一致）
#
# 依赖 make_boot_bmp.py 生成 1,078,272 字节的裸 framebuffer 文件。
# 替换只在本次开机有效；install 后执行 reload 可立即看到效果（无需重启，ADB 不断）。
# 每次开机都生效：把 install 加入 /userdisk/skip_re/skip_login.sh 的 while 循环之前，
# 再 reload；代价是这次开机先播原 logo、S99 后再重放一次新 logo。彻底无感需要改/重刷 rootfs。
# 重启有 ADB 失联风险，先准备后路。
set -u

RES=/etc/miniapp/resources
SRC=${2:-/userdata/tmp_x7/boot_assets}

mounted() {
  grep -q " $1 " /proc/mounts
}

case "${1:-}" in
  install)
    if [ ! -d "$SRC" ]; then
      echo "ERROR: $SRC not found" >&2
      exit 1
    fi
    n=0
    for name in youdao_startup_logo.bmp youdao_ota_logo.bmp; do
      f="$SRC/$name"
      t="$RES/$name"
      if [ -f "$f" ] && [ -f "$t" ] && ! mounted "$t"; then
        mount --bind "$f" "$t" && n=$((n+1)) && echo "bind $name"
      fi
    done
    if [ -d "$SRC/boot_animation" ]; then
      for f in "$SRC"/boot_animation/*.bmp; do
        [ -f "$f" ] || continue
        name=$(basename "$f")
        t="$RES/boot_animation/$name"
        if [ -f "$t" ] && ! mounted "$t"; then
          mount --bind "$f" "$t" && n=$((n+1)) && echo "bind boot_animation/$name"
        fi
      done
    fi
    echo "installed $n bind mount(s); run '$0 reload' to replay boot logo now"
    ;;
  reload)
    p=$(pidof miniapp 2>/dev/null)
    if [ -z "$p" ]; then
      echo "miniapp not running; nothing to reload" >&2
      exit 1
    fi
    echo "killing miniapp $p; it will replay boot logo and return to home"
    kill -9 $p 2>/dev/null
    ;;
  uninstall)
    n=0
    for t in "$RES/youdao_startup_logo.bmp" "$RES/youdao_ota_logo.bmp" "$RES"/boot_animation/*.bmp; do
      if mounted "$t"; then
        umount "$t" && n=$((n+1)) && echo "umount $t"
      fi
    done
    echo "removed $n bind mount(s)"
    ;;
  status)
    grep -E " $RES/(youdao_|boot_animation/)" /proc/mounts || echo "no boot asset bind mounts"
    ;;
  *)
    echo "usage: $0 {install|reload|uninstall|status} [dir]" >&2
    exit 2
    ;;
esac
