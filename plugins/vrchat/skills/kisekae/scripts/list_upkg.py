import sys, tarfile, os
# usage: list_upkg.py <unitypackage> [filter_ext,...]
pkg = sys.argv[1]
exts = tuple(sys.argv[2].split(",")) if len(sys.argv) > 2 else None
out = []
with tarfile.open(pkg, "r|gz") as tf:
    for m in tf:
        if m.name.endswith("/pathname"):
            p = tf.extractfile(m).read().decode("utf-8", "replace").splitlines()[0]
            if exts is None or p.lower().endswith(exts):
                out.append(p)
for p in sorted(out):
    print(p)
