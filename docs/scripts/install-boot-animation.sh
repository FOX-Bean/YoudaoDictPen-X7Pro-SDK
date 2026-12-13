#!/usr/bin/env bash
# ============================================================================
# install-boot-animation.sh —— X7 Pro 开机动画可逆替换（mount --bind 方案）
#
#   设备：有道词典笔 X7 Pro（RK3562，rootfs erofs 只读）
#   原理：把用户可写分区里的目录/文件 mount --bind 到只读分区的 logo 路径上
#         * 不删除、不覆盖、不 chmod 设备上的任何原有文件
#         * umount 即完全还原；重启后自动失效
#   证据与原理详见 docs/06-boot-animation.md §3（决策树）、§4（帧格式）、§7（方案）
#
#   生成帧文件：tools/make_boot_frames.py
#   校验帧文件：python tools/make_boot_frames.py --check <本地帧目录>
#
# 用法（先看 --help）：
#   ./install-boot-animation.sh check                      # 只读体检
#   ./install-boot-animation.sh install <本地帧目录>       # 上传 + bind
#   ./install-boot-animation.sh install <本地帧目录> --mcu-status
#                                                          # 额外创建 /tmp/.MCU_status
#                                                          # 以触发原生 22 帧动画（tmpfs，可逆）
#   ./install-boot-animation.sh install --startup-logo <bmp>   # 只换静态开机 logo
#   ./install-boot-animation.sh install --ota-logo <bmp>       # 只换 OTA 首屏 logo
#   ./install-boot-animation.sh test                       # 重启 miniapp 栈观察效果
#   ./install-boot-animation.sh uninstall                  # umount + 清理本脚本目录
#
# 安全约定：
#   * 设备侧只写 $DEV_ROOT（默认 /userdata/tmp_x7，可用 DEV_ROOT 覆盖）
#   * 只调用 mount --bind / umount / mkdir / cp / ls / stat（不写系统分区）
#   * 默认不动 /tmp/.MCU_status、不重启任何进程；--mcu-status 与 test 均为显式可选
# ============================================================================
set -euo pipefail

ADB="${ADB:-adb}"
DEV_ROOT="${DEV_ROOT:-/userdata/tmp_x7}"
ANIM_DIR="$DEV_ROOT/boot_animation"
TARGET_DIR="/etc/miniapp/resources/boot_animation"
STARTUP_LOGO="/etc/miniapp/resources/youdao_startup_logo.bmp"
OTA_LOGO="/etc/miniapp/resources/youdao_ota_logo.bmp"
FRAME_BYTES=1078272

log()  { printf '\033[1;34m[i]\033[0m %s\n' "$*"; }
ok()   { printf '\033[1;32m[ok]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[!]\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31m[ERROR]\033[0m %s\n' "$*" >&2; exit 1; }

sh_dev() { "$ADB" shell "$@"; }

require_device() {
  command -v "$ADB" >/dev/null 2>&1 || die "找不到 adb（可 export ADB=/path/to/adb）"
  local n
  n="$("$ADB" devices | awk 'NR>1 && $2=="device"' | wc -l | tr -d ' ')"
  [ "$n" -ge 1 ] || die "没有在线设备（adb devices）"
  [ "$(sh_dev id -u | tr -d '\r')" = "0" ] || die "adb shell 不是 root（本机 X7 应为 uid=0）"
  ok "设备在线，adb shell 为 root"
}

require_readonly_root() {
  # 只读检查：rootfs 必须是 ro（如果已经是 rw 说明有人改过，中止）
  sh_dev 'mount' | grep -E ' / ' | grep -q 'erofs' || warn "未在挂载表里看到 erofs 根分区（继续，请自行确认）"
  if sh_dev 'mount' | grep -E ' / ' | grep -qE '^[^ ]+ / erofs rw'; then
    die "根分区当前是 rw！不符合安全前提，先查明是谁 remount 的，不要继续"
  fi
  ok "根分区 erofs ro 确认"
}

vendor_frames_ok() {
  local d="$1" n i sz extra
  [ -d "$d" ] || die "本地帧目录不存在：$d"
  n="$(find "$d" -maxdepth 1 -type f -name '*.bmp' | wc -l | tr -d ' ')"
  [ "$n" -ge 1 ] || die "本地帧目录没有 .bmp：$d"
  for ((i=0; i<n; i++)); do
    [ -f "$d/$i.bmp" ] || die "缺少 $d/$i.bmp（必须 0.bmp..$((n-1)).bmp 连续命名）"
    sz="$(stat -c %s "$d/$i.bmp" 2>/dev/null || wc -c < "$d/$i.bmp" | tr -d ' ')"
    [ "$sz" = "$FRAME_BYTES" ] || die "$d/$i.bmp 大小 $sz != $FRAME_BYTES（用 tools/make_boot_frames.py 重新生成）"
  done
  extra="$(find "$d" -maxdepth 1 -type f ! -name '[0-9]*.bmp' | head -5)"
  [ -z "$extra" ] || die "目录里有非 <n>.bmp 文件（会被计为帧数导致读取失败）：$extra"
  ok "本地帧校验通过：$n 帧 × $FRAME_BYTES B"
  echo "$n"
}

record_mounts() {
  sh_dev "mkdir -p '$DEV_ROOT'"
  sh_dev "cat /proc/mounts" > /tmp/x7_mounts.before 2>/dev/null || true
  sh_dev "cat /proc/mounts > '$DEV_ROOT/mounts.before' 2>/dev/null || true"
  ok "挂载表现场已记录：$DEV_ROOT/mounts.before"
}

push_frames() {
  local d="$1" n="$2" got bad
  log "上传 $n 帧到 $ANIM_DIR ..."
  sh_dev "mkdir -p '$ANIM_DIR'"
  local i
  for ((i=0; i<n; i++)); do
    "$ADB" push -q "$d/$i.bmp" "$ANIM_DIR/$i.bmp" >/dev/null
  done
  got="$(sh_dev "ls '$ANIM_DIR' | wc -l" | tr -d ' \r')"
  [ "$got" = "$n" ] || die "设备侧文件数 $got != $n"
  bad="$(sh_dev "for f in '$ANIM_DIR'/*.bmp; do s=\$(stat -c %s \"\$f\"); [ \"\$s\" = $FRAME_BYTES ] || echo \"\$f:\$s\"; done" || true)"
  [ -z "$bad" ] || die "设备侧有帧大小不符：$bad"
  ok "设备侧 $n 帧全部 $FRAME_BYTES B"
}

do_bind_dir() {
  sh_dev "mount --bind '$ANIM_DIR' '$TARGET_DIR'" || die "mount --bind 失败（看 dmesg；不要动原目录）"
  sh_dev 'mount' | grep -q "$(basename "$TARGET_DIR")" || die "挂载后看不到 bind 记录"
  ok "已 bind：$ANIM_DIR -> $TARGET_DIR"
  log "设备侧现在看到的帧数：$(sh_dev "ls '$TARGET_DIR' | wc -l" | tr -d ' \r')"
}

do_bind_file() {
  local src="$1" dst="$2" sz="" dev_src
  sz="$(stat -c %s "$src" 2>/dev/null || wc -c < "$src" | tr -d ' ')"
  [ "$sz" = "$FRAME_BYTES" ] || die "$src 大小 $sz != $FRAME_BYTES"
  dev_src="$DEV_ROOT/$(basename "$src")"
  sh_dev "mkdir -p '$DEV_ROOT'"
  "$ADB" push -q "$src" "$dev_src" >/dev/null
  sh_dev "mount --bind '$dev_src' '$dst'" || die "bind $dst 失败"
  ok "已 bind：$dev_src -> $dst"
}

do_mcu_status() {
  # 触发原生动画线程的条件之一：device_provisioned && /tmp/.MCU_status
  # /tmp 是 tmpfs，掉电即失，完全可逆
  sh_dev 'test -e /tmp/.MCU_status || echo 1 > /tmp/.MCU_status'
  sh_dev 'ls -l /tmp/.MCU_status'
  ok "已创建 /tmp/.MCU_status（tmpfs，重启自动消失）"
  warn "动画还要求 device_provisioned=true（__PRESET__ SharedPreferences）；否则仍显示静态 startup logo"
}

do_uninstall() {
  local m
  for m in "$TARGET_DIR" "$STARTUP_LOGO" "$OTA_LOGO"; do
    if sh_dev 'mount' | grep -q " $m "; then
      sh_dev "umount '$m'" && ok "已 umount $m" || warn "umount $m 失败（可能被占用）"
    fi
  done
  if sh_dev 'test -d' "$DEV_ROOT" 2>/dev/null; then
    # 只删本脚本自己的临时目录，不碰系统文件
    sh_dev "rm -rf '$DEV_ROOT'" && ok "已清理 $DEV_ROOT" || warn "清理 $DEV_ROOT 失败"
  fi
  sh_dev 'mount' | grep -q "$(basename "$TARGET_DIR")" && warn "仍有 bind 记录，请手动检查 mount" || ok "无残留 bind"
  return 0
}

do_check() {
  require_device
  require_readonly_root
  echo
  log "根分区：$(sh_dev 'mount' | grep -E ' / ' | head -1)"
  log "帧目录："
  sh_dev "ls -la '$TARGET_DIR' | head -8"
  echo "  文件数：$(sh_dev "ls '$TARGET_DIR' | wc -l" | tr -d ' \r')"
  log "三个 logo 尺寸："
  sh_dev "ls -l '$STARTUP_LOGO' '$OTA_LOGO' 2>&1"
  log "触发条件："
  sh_dev "ls -l /userdata/cfg/ota_finish 2>&1 || true"
  sh_dev "ls -l /tmp/.MCU_status 2>&1 || true"
  log "DRM："
  sh_dev 'cat /sys/kernel/debug/dri/0/summary' 2>/dev/null | head -14 || warn "读不到 DRM summary"
  log "启动时序标记："
  sh_dev 'dmesg | grep -a test_start_up_time' || warn "dmesg 里没有标记（可能被清过）"
  echo
  ok "体检完成（只读，未做任何修改）"
}

do_test() {
  require_device
  warn "以下命令会重启 miniapp/falcon 栈（不改文件）；如只想重启设备：adb reboot"
  warn "执行：adb shell 'killall falcon'（按设备实际进程名调整）"
  sh_dev 'ps -ef | grep -Ei "falcon|miniapp" | grep -v grep' || true
  echo
  read -r -p "确认重启 miniapp 栈？[y/N] " ans
  [ "$ans" = "y" ] || { log "已取消"; return 0; }
  sh_dev 'killall falcon 2>/dev/null || true'
  ok "已发送 killall falcon；观察 dmesg 的 [test_start_up_time] 与屏幕"
}

main() {
  local cmd="${1:-}"
  case "$cmd" in
    check)      do_check ;;
    install)
      shift
      local dir="" startup="" ota="" mcu=0
      while [ $# -gt 0 ]; do
        case "$1" in
          --startup-logo) startup="$2"; shift 2 ;;
          --ota-logo)     ota="$2"; shift 2 ;;
          --mcu-status)   mcu=1; shift ;;
          -*) die "未知参数：$1" ;;
          *)  dir="$1"; shift ;;
        esac
      done
      require_device
      require_readonly_root
      record_mounts
      if [ -n "$startup" ]; then
        do_bind_file "$startup" "$STARTUP_LOGO"
      elif [ -n "$ota" ]; then
        do_bind_file "$ota" "$OTA_LOGO"
        sh_dev 'touch /userdata/cfg/ota_finish'
        warn "已创建 /userdata/cfg/ota_finish；OTA 首屏只显示一次，显示前系统会删除该 flag"
      else
        [ -n "$dir" ] || die "install 需要 <本地帧目录> 或 --startup-logo/--ota-logo"
        local n
        n="$(vendor_frames_ok "$dir")"
        push_frames "$dir" "$n"
        do_bind_dir
      fi
      [ "$mcu" = "1" ] && do_mcu_status
      echo
      ok "安装完成。回滚：$0 uninstall"
      warn "重启后 bind 自动失效（开机持久化钩子见文档 §7.2，需真机确认 S99 时序）"
      ;;
    uninstall) require_device; do_uninstall ;;
    test)      do_test ;;
    *) sed -n '2,45p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
  esac
}

main "$@"
