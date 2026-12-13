import os, shutil, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # sdk/
WORKSPACE = os.path.dirname(ROOT)

def find_adb():
    """Look for adb.exe next to the SDK, then in every parent dir, then on PATH."""
    d = WORKSPACE
    seen = set()
    while d and d not in seen:
        seen.add(d)
        for name in ("adb.exe", "adb"):
            c = os.path.join(d, name)
            if os.path.exists(c):
                return c
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    p = shutil.which("adb")
    if p:
        return p
    raise FileNotFoundError("adb not found (put adb.exe next to sdk/ or on PATH)")

ADB = find_adb()
DEVICE_TMP = "/userdata/tmp_x7"

def adb(*args, check=True, timeout=180):
    cmd = [ADB] + list(args)
    p = subprocess.run(cmd, capture_output=True, timeout=timeout)
    out = p.stdout.decode("utf-8", "replace") + p.stderr.decode("utf-8", "replace")
    if check and p.returncode != 0:
        raise RuntimeError("adb failed: %s\n%s" % (" ".join(cmd), out))
    return out

def shell(cmd, check=True, timeout=180):
    return adb("shell", cmd, check=check, timeout=timeout)

def pull(remote, local):
    os.makedirs(os.path.dirname(os.path.abspath(local)) or ".", exist_ok=True)
    return adb("pull", remote, local)

def push(local, remote):
    return adb("push", local, remote)
