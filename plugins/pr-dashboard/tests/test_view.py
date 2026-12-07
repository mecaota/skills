#!/usr/bin/env python3
"""static/view.js のテスト。node がなければ飛ばす。"""
import json
import os
import shutil
import subprocess
import unittest

VIEW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "static", "view.js")
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "node がない")
class View(unittest.TestCase):
    def js(self, expression, storage="throw new Error('使えない')"):
        """view.js を読み込んで式を評価する。storage は localStorage を返す関数の中身。"""
        with open(VIEW, encoding="utf-8") as f:
            code = f.read()
        script = ("Object.defineProperty(globalThis, 'localStorage', {get() {%s}});\n%s\n"
                  "console.log(JSON.stringify(%s));" % (storage, code, expression))
        p = subprocess.run([NODE, "-"], input=script.encode(), capture_output=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr.decode())
        return json.loads(p.stdout.decode())

    def test_settings(self):
        memory = ("const m = globalThis.m ||= {}; "
                  "return {getItem: (k) => m[k] ?? null, setItem: (k, v) => { m[k] = v; }};")
        expression = "(saveSetting('x', ['me']), loadSetting('x', Array.isArray, []))"
        self.assertEqual(self.js(expression, memory), ["me"])
        self.assertEqual(self.js("loadSetting('x', Array.isArray, [])", memory), [])
        self.assertEqual(self.js(expression), [])   # localStorage が使えない

    def test_broken_setting(self):
        for raw in ("{", "1", "null"):
            self.assertEqual(self.js("loadSetting('x', Array.isArray, [])",
                                     "return {getItem: () => '%s'};" % raw), [], raw)


    def test_dependencies(self):
        prs = "[{n: 1, dependencies: true}, {n: 2, dependencies: false}]"
        for hide, shown, excluded in (("true", [2], [1]), ("false", [1, 2], [])):
            got = self.js("splitScope(%s, %s)" % (prs, hide))
            self.assertEqual([p["n"] for p in got["shown"]], shown)
            self.assertEqual([p["n"] for p in got["excluded"]], excluded)


if __name__ == "__main__":
    unittest.main()
