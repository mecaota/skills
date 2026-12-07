#!/usr/bin/env python3
"""static/ が ui/ のソースから作り直されているかのテスト。npm がなくても動くように、記録したハッシュと比べる。"""
import hashlib
import json
import os
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
HINT = "ui/ で npm run build を実行して、作り直す"


def read(path):
    with open(os.path.join(ROOT, *path.split("/")), "rb") as f:
        return f.read()


class Build(unittest.TestCase):
    def test_up_to_date(self):
        manifest = json.loads(read("ui/manifest.json").decode("utf-8"))
        names = {"ui/%s/%s" % (d, f) for d in ("src", "licenses") for f in os.listdir(os.path.join(ROOT, "ui", d))
                 if not f.startswith(".")}
        self.assertEqual(names - set(manifest["sources"]), set(), HINT)
        for path, digest in {**manifest["sources"], **manifest["outputs"]}.items():
            self.assertEqual(hashlib.sha256(read(path)).hexdigest(), digest, "%s: %s" % (path, HINT))

    def test_self_contained(self):
        """CSP で外部への接続を禁じているので、外部のファイルを読み込まない。"""
        css = read("static/style.css").decode("utf-8")
        self.assertNotIn("@import", css)
        self.assertNotRegex(css, r"url\(['\"]?(?!['\"]?data:)")
        self.assertNotIn(b"sourceMappingURL", read("static/app.js") + read("static/style.css"))


if __name__ == "__main__":
    unittest.main()
