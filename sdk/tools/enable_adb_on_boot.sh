#!/bin/sh
# X7 Pro（Y02-1）开机自动启用 ADB —— 可选工具，默认不改设备，运行后才生效。
#
# 背景：/etc/init.d/.usb_config 在只读 erofs 上，只有 usb_mtp_en；S98usbdevice 开机时
# 把它复制到 /tmp/.usb_config（tmpfs），所以重启后 ADB 不会出现。持久化只能改可写的
# 开机钩子 /userdisk/skip_re/skip_login.sh（由 /etc/init.d/S99_run_test_scripts 在 S98
# 之后执行）。该脚本末尾是 while 死循环，因此必须在循环之前插入。
#
# 本脚本：备份 -> 在第一个 "while true; do" 之前插入自启块 -> sh -n 校验 -> 原子替换。
# 幂等：带标记，重复运行不会重复插入。
#
# 用法（设备上，root）：
#   adb push enable_adb_on_boot.sh /userdata/tmp_x7/
#   adb shell "sh /userdata/tmp_x7/enable_adb_on_boot.sh"
# 之后重启才会生效；重启前请确认设备有串口/其他后路。

set -e

HOOK=/userdisk/skip_re/skip_login.sh
MARK="# x7-adb-autostart"

if [ ! -f "$HOOK" ]; then
  echo "ERROR: $HOOK not found" >&2
  exit 1
fi

if grep -q "$MARK" "$HOOK"; then
  echo "already installed: $HOOK"
  exit 0
fi

BAK="$HOOK.bak.$(date +%Y%m%d%H%M%S)"
cp -f "$HOOK" "$BAK"
TMP="$HOOK.new.$$"

BLOCK='# x7-adb-autostart: 由 sdk/tools/enable_adb_on_boot.sh 插入
[ -f /tmp/.usb_config ] || cp -f /etc/init.d/.usb_config /tmp/.usb_config
if ! grep -q "^usb_adb_en" /tmp/.usb_config 2>/dev/null; then
  echo usb_adb_en >> /tmp/.usb_config
  /usr/bin/S98usbdevice restart
fi'

# 在第一个 while true; do 之前插入；没有该行则追加到末尾并给出警告。
if grep -q '^while true; do' "$HOOK"; then
  awk -v block="$BLOCK" '
    /^while true; do/ && !done { print block; done=1 }
    { print }
  ' "$HOOK" > "$TMP"
else
  cp -f "$HOOK" "$TMP"
  printf '\n%s\n' "$BLOCK" >> "$TMP"
  echo "WARN: no 'while true; do' found, block appended at end" >&2
fi

if ! sh -n "$TMP"; then
  echo "ERROR: syntax check failed, original untouched (backup: $BAK)" >&2
  rm -f "$TMP"
  exit 1
fi

chmod 755 "$TMP"
mv -f "$TMP" "$HOOK"
echo "installed: $HOOK (backup: $BAK)"
echo "reboot to take effect; ADB should come up automatically after boot."
