"""AMR package handling.

An .amr is a plain ZIP whose root holds manifest.json plus every asset:

  {
    "appName": "...",
    "version": "2.34.0",
    "appid": "8080222437664451",      # 16 digit id, also the install dir name
    "icon": "app_icon.png",
    "quickjs": {"version": "20200705", "bigNum": false},
    "meta": {"otaVersion": "4.34.0"},
    "props": {"supportUnInstall": false,
              "addDesktop": {"<platform>_platform": false, ...}},
    "cert": {"<relative path>": {"size": N, "md5": "..."}}
  }
"""
import hashlib, json, os, zipfile

MANIFEST = "manifest.json"
_SKIP_EXT = (".amr", ".tmp.c", ".c")


def _md5(path):
    h = hashlib.md5()
    n = 0
    with open(path, "rb") as f:
        while True:
            b = f.read(1 << 16)
            if not b:
                break
            h.update(b)
            n += len(b)
    return h.hexdigest(), n


def collect(src_dir, include_source_js=True):
    src_dir = os.path.abspath(src_dir)
    out = []
    for root, _dirs, names in os.walk(src_dir):
        for name in sorted(names):
            full = os.path.join(root, name)
            rel = os.path.relpath(full, src_dir).replace(os.sep, "/")
            if rel == MANIFEST or name.endswith(_SKIP_EXT):
                continue
            if not include_source_js and name.endswith(".js") and os.path.exists(full + ".bin"):
                continue
            out.append((rel, full))
    out.sort()
    return out


def build_cert(src_dir):
    cert = {}
    for rel, full in collect(src_dir, include_source_js=False):
        digest, size = _md5(full)
        cert[rel] = {"size": size, "md5": digest}
    return cert


def pack(src_dir, out_amr=None, cert=True):
    src_dir = os.path.abspath(src_dir)
    with open(os.path.join(src_dir, MANIFEST), "r", encoding="utf-8") as f:
        manifest = json.load(f)
    if cert:
        manifest["cert"] = build_cert(src_dir)
    else:
        manifest.setdefault("cert", {})
    if out_amr is None:
        out_amr = os.path.join(os.path.dirname(src_dir),
                               "%s.amr" % manifest.get("appid", "app"))
    os.makedirs(os.path.dirname(os.path.abspath(out_amr)) or ".", exist_ok=True)
    with zipfile.ZipFile(out_amr, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2))
        for rel, full in collect(src_dir):
            zf.write(full, arcname=rel)
    return out_amr


def unpack(amr_path, dst_dir):
    with zipfile.ZipFile(amr_path) as zf:
        zf.extractall(dst_dir)
    with open(os.path.join(dst_dir, MANIFEST), "r", encoding="utf-8") as f:
        return json.load(f)
