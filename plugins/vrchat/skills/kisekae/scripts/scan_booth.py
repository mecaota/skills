"""List recently added BOOTH Library Manager items and the prefabs inside their unitypackages.

usage:
  python -I scan_booth.py [--root DIR] [--days N] [--since YYYY-MM-DD] [--avatar NAME] [--project DIR]
- root:    BOOTH Library Manager folder (default: %LOCALAPPDATA%/BOOTHLibraryManager)
- days:    items whose folder changed in the last N days (default 7)
- avatar:  mark prefabs whose path contains this avatar name (e.g. the base avatar name used in outfit prefab paths)
- project: Unity project; reports whether each package's top asset folder already exists there
Output is JSON: one entry per item folder with its unitypackages, prefab paths and hints.
"""
import argparse
import datetime as dt
import json
import os
import sys
import tarfile


def pathnames(pkg):
    out = []
    with tarfile.open(pkg, "r|gz") as tf:
        for m in tf:
            if m.name.endswith("/pathname"):
                out.append(tf.extractfile(m).read().decode("utf-8", "replace").splitlines()[0])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.path.join(os.environ.get("LOCALAPPDATA", ""), "BOOTHLibraryManager"))
    ap.add_argument("--days", type=float, default=7)
    ap.add_argument("--since")
    ap.add_argument("--avatar")
    ap.add_argument("--project")
    a = ap.parse_args()
    since = dt.datetime.fromisoformat(a.since) if a.since else dt.datetime.now() - dt.timedelta(days=a.days)
    items = []
    for name in os.listdir(a.root):
        d = os.path.join(a.root, name)
        if not os.path.isdir(d):
            continue
        # BOOTH Library Manager はフォルダーの更新時刻がダウンロード時刻になる
        mtime = dt.datetime.fromtimestamp(os.path.getmtime(d))
        if mtime < since:
            continue
        pkgs, texts = [], []
        for cur, _, files in os.walk(d):
            for f in files:
                p = os.path.join(cur, f)
                if f.lower().endswith(".unitypackage"):
                    pkgs.append(p)
                elif f.lower().endswith(".txt"):
                    texts.append(p)
        entry = {"item": name, "modified": mtime.isoformat(timespec="seconds"), "readmes": texts, "packages": []}
        # 再ダウンロードで "xxx (1)" ができるので、同名パッケージは新しい方だけ残す
        latest = {}
        for p in pkgs:
            k = os.path.basename(p)
            if k not in latest or os.path.getmtime(p) > os.path.getmtime(latest[k]):
                latest[k] = p
        for p in sorted(latest.values()):
            try:
                names = pathnames(p)
            except Exception as e:  # noqa: BLE001
                entry["packages"].append({"path": p, "error": str(e)})
                continue
            prefabs = sorted(n for n in names if n.lower().endswith(".prefab"))
            mats = [n for n in names if n.lower().endswith(".mat")]
            tops = sorted({"/".join(n.split("/")[:3]) for n in names if n.count("/") >= 2})
            pk = {
                "path": p,
                "sizeMB": round(os.path.getsize(p) / 2**20, 1),
                "topFolders": tops[:10],
                "prefabCount": len(prefabs),
                "materialCount": len(mats),
                "hasScripts": any(n.endswith(".cs") or n.endswith(".dll") for n in names),
                "prefabs": prefabs[:80],
            }
            if a.avatar:
                pk["avatarPrefabs"] = [n for n in prefabs if a.avatar.lower() in n.lower()]
            if a.project:
                pk["alreadyInProject"] = [t for t in tops if os.path.exists(os.path.join(a.project, *t.split("/")))]
            entry["packages"].append(pk)
        items.append(entry)
    items.sort(key=lambda x: x["modified"], reverse=True)
    json.dump(items, sys.stdout, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
