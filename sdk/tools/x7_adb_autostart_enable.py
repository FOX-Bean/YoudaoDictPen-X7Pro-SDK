import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

HOOK = "/userdisk/skip_re/skip_login.sh"
TMPDIR = "/userdata/tmp_x7"
BLOCK = """# x7-adb-autostart
[ -f /tmp/.usb_config ] || cp -f /etc/init.d/.usb_config /tmp/.usb_config
if ! grep -q "^usb_adb_en" /tmp/.usb_config 2>/dev/null; then
  echo usb_adb_en >> /tmp/.usb_config
  /usr/bin/S98usbdevice restart
fi
"""


def run(cmd, check=True, timeout=60):
    p = subprocess.run(
        [str(x) for x in cmd],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    if check and p.returncode != 0:
        raise RuntimeError((p.stderr or p.stdout or "command failed").strip())
    return p


def find_adb(explicit):
    if explicit:
        p = Path(explicit).expanduser()
        if not p.is_file():
            raise RuntimeError(f"adb not found: {p}")
        return p.resolve()
    here = Path(__file__).resolve()
    candidates = [
        here.parents[3] / "adb.exe",
        here.parents[2] / "adb.exe",
        Path.cwd() / "adb.exe",
    ]
    found = shutil.which("adb")
    if found:
        candidates.append(Path(found))
    for p in candidates:
        if p.is_file():
            return p.resolve()
    raise RuntimeError("adb not found; pass --adb or put adb.exe beside the System folder")


def pick_serial(adb, serial):
    p = run([adb, "devices"])
    devices = []
    for line in p.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            devices.append(parts[0])
    if serial:
        if serial not in devices:
            raise RuntimeError(f"device not online: {serial}; online: {', '.join(devices) or 'none'}")
        return serial
    if len(devices) == 1:
        return devices[0]
    if not devices:
        raise RuntimeError("no adb device online")
    raise RuntimeError("multiple adb devices; pass --serial: " + ", ".join(devices))


def shell(adb, serial, command, check=True, timeout=60):
    return run([adb, "-s", serial, "shell", command], check=check, timeout=timeout)


def ensure_root(adb, serial):
    p = shell(adb, serial, "id -u")
    if p.stdout.strip() != "0":
        raise RuntimeError("device shell is not root")


def remote_exists(adb, serial, path):
    p = shell(adb, serial, f"[ -f {path} ] && echo yes || echo no")
    return p.stdout.strip() == "yes"


def pull_text(adb, serial, remote, td):
    local = Path(td) / "skip_login.sh"
    run([adb, "-s", serial, "pull", remote, str(local)])
    return local.read_bytes().decode("utf-8", "surrogateescape")


def push_text(adb, serial, text, remote, td):
    local = Path(td) / "skip_login.sh.new"
    local.write_bytes(text.encode("utf-8", "surrogateescape"))
    shell(adb, serial, f"mkdir -p {TMPDIR}")
    run([adb, "-s", serial, "push", str(local), remote])


def insert_block(text):
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if re.match(r"^\s*while\s+true\s*;\s*do\b", line.rstrip("\r\n")):
            prefix = "".join(lines[:i])
            if prefix and not prefix.endswith(("\n", "\r")):
                prefix += "\n"
            return prefix + BLOCK + "".join(lines[i:])
    raise RuntimeError("while true; do not found; refusing to append after the loop")


def ensure_now(adb, serial):
    p = shell(adb, serial, "cat /tmp/.usb_config 2>/dev/null || true")
    if re.search(r"(?m)^usb_adb_en$", p.stdout):
        print("current ADB already enabled")
        return
    print("enabling current ADB; the adb connection may drop for a few seconds")
    shell(
        adb,
        serial,
        "nohup sh -c 'sleep 1; [ -f /tmp/.usb_config ] || cp -f /etc/init.d/.usb_config /tmp/.usb_config; grep -q \"^usb_adb_en\" /tmp/.usb_config 2>/dev/null || echo usb_adb_en >> /tmp/.usb_config; /usr/bin/S98usbdevice restart' >/dev/null 2>&1 &",
        check=False,
    )


def main():
    ap = argparse.ArgumentParser(description="Enable ADB autostart after boot on X7 Pro")
    ap.add_argument("--adb")
    ap.add_argument("--serial")
    ap.add_argument("--now", action="store_true", help="also enable ADB for the current boot")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    adb = find_adb(args.adb)
    serial = pick_serial(adb, args.serial)
    ensure_root(adb, serial)
    if not remote_exists(adb, serial, HOOK):
        raise RuntimeError(f"not found: {HOOK}")

    with tempfile.TemporaryDirectory() as td:
        text = pull_text(adb, serial, HOOK, td)
        if re.search(r"(?m)^# x7-adb-autostart\b", text):
            print(f"already installed: {HOOK}")
            if args.now and not args.dry_run:
                ensure_now(adb, serial)
            return 0
        new_text = insert_block(text)
        if args.dry_run:
            print(f"would install ADB autostart into {HOOK}")
            print(f"backup would be {HOOK}.bak.adbautostart.<timestamp>")
            return 0
        stamp = datetime.now().strftime("%Y%m%d%H%M%S")
        backup = f"{HOOK}.bak.adbautostart.{stamp}"
        remote_new = f"{TMPDIR}/skip_login.sh.new.{os.getpid()}"
        push_text(adb, serial, new_text, remote_new, td)
        script = (
            f"sh -n {remote_new} && cp -f {HOOK} {backup} && chmod 755 {remote_new} "
            f"&& mv -f {remote_new} {HOOK} && sh -n {HOOK} && echo X7_ADB_OK"
        )
        p = shell(adb, serial, script, check=False)
        if "X7_ADB_OK" not in p.stdout:
            raise RuntimeError((p.stderr or p.stdout or "install failed").strip())
        print(f"installed: {HOOK}")
        print(f"backup: {backup}")
        if args.now:
            ensure_now(adb, serial)
        else:
            print("reboot to take effect")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
