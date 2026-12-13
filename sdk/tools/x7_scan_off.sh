#!/bin/sh
# X7 Pro 笔头扫描开关（设备端，root）
#   x7_scan_off.sh start   禁用笔头扫描：对 led_control 做 EVIOCGRAB
#   x7_scan_off.sh stop    恢复笔头扫描
#   x7_scan_off.sh status  查看状态
# 依赖同目录的 x7_scan_grab.pl 和设备自带 /bin/perl（5.32.1）。
# 用法：adb push x7_scan_grab.pl x7_scan_off.sh /userdata/tmp_x7/
#       adb shell "sh /userdata/tmp_x7/x7_scan_off.sh start"
# 注意：不要用 app 的 global.execShell 调本脚本——execShell 返回后会清理后台进程，
#       grab 守护会立刻被杀。请在 adb shell 里执行，或写进开机钩子。
set -u

DIR=$(cd "$(dirname "$0")" && pwd)
PID=/tmp/x7_scan_grab.pid
LOG=/tmp/x7_scan_grab.log
DEV=${2:-/dev/input/event2}

running() {
  [ -f "$PID" ] || return 1
  p=$(cat "$PID" 2>/dev/null) || return 1
  [ -n "$p" ] || return 1
  kill -0 "$p" 2>/dev/null
}

case "${1:-}" in
  start)
    if running; then
      echo "already disabled (pid $(cat "$PID"))"
      exit 0
    fi
    rm -f "$PID"
    nohup setsid /bin/perl "$DIR/x7_scan_grab.pl" "$DEV" >"$LOG" 2>&1 </dev/null &
    p=$!
    sleep 1
    if kill -0 "$p" 2>/dev/null; then
      echo "$p" > "$PID"
      echo "scan disabled (pid $p, $DEV)"
    else
      echo "ERROR: grab failed" >&2
      cat "$LOG" >&2
      exit 1
    fi
    ;;
  stop)
    if ! running; then
      rm -f "$PID"
      echo "already enabled"
      exit 0
    fi
    p=$(cat "$PID")
    kill "$p" 2>/dev/null
    i=0
    while kill -0 "$p" 2>/dev/null && [ $i -lt 20 ]; do
      sleep 0.1
      i=$((i+1))
    done
    kill -9 "$p" 2>/dev/null
    rm -f "$PID"
    echo "scan enabled"
    ;;
  status)
    if running; then
      echo "scan disabled (pid $(cat "$PID"))"
    else
      echo "scan enabled"
    fi
    ;;
  *)
    echo "usage: $0 {start|stop|status} [event-device]" >&2
    exit 2
    ;;
esac
