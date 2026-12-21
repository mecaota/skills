#!/usr/bin/env python3
"""ui/src/view.js のテスト。node がなければ飛ばす。"""
import json
import os
import pathlib
import shutil
import subprocess
import unittest

VIEW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "ui", "src", "view.js")
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "node がない")
class View(unittest.TestCase):
    def js(self, expression, storage="throw new Error('使えない')"):
        """view.js を読み込んで式を評価する。storage は localStorage を返す関数の中身。"""
        names = "freshAlerts, laneFilters, loadSetting, notifyProblem, ownerChoices, saveSetting, splitScope"
        script = ("import {%s} from %s;\n"
                  "Object.defineProperty(globalThis, 'localStorage', {get() {%s}});\n"
                  "console.log(JSON.stringify(%s));"
                  % (names, json.dumps(pathlib.Path(VIEW).resolve().as_uri()), storage, expression))
        p = subprocess.run([NODE, "--input-type=module", "-"], input=script.encode(), capture_output=True, timeout=30)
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
        prs = "[{n: 1, repo: 'a/x', dependencies: true}, {n: 2, repo: 'a/x', dependencies: false}]"
        for hide, shown, excluded in (("true", [2], [1]), ("false", [1, 2], [])):
            got = self.js("splitScope(%s, '', %s)" % (prs, hide))
            self.assertEqual([p["n"] for p in got["shown"]], shown)
            self.assertEqual([p["n"] for p in got["excluded"]], excluded)

    def test_pending_dependencies(self):
        prs = ("[{n: 1, repo: 'example-org/x', dependencies: true, pending: true},"
               " {n: 2, repo: 'example-org/x', dependencies: true, pending: false},"
               " {n: 3, repo: 'Alice/x', dependencies: true, pending: true}]")
        for owner, hide, shown, excluded in (
                ("", "true", [1, 3], [2]),
                ("", "false", [1, 2, 3], []),
                ("example-org", "true", [1], [2]),   # Organizationの絞り込みは、pending でも効く
                ("gone", "true", [], [])):
            got = self.js("splitScope(%s, '%s', %s)" % (prs, owner, hide))
            self.assertEqual([p["n"] for p in got["shown"]], shown)
            self.assertEqual([p["n"] for p in got["excluded"]], excluded)
        self.assertEqual(self.js("ownerChoices(%s, '', true)" % prs),
                         [["", 2], ["Alice", 1], ["example-org", 1]])

    def test_owner(self):
        prs = ("[{n: 1, repo: 'example-org/x', dependencies: true}, {n: 2, repo: 'example-org/y'},"
               " {n: 3, repo: 'Alice/x'}, {n: 4, repo: 'example-org-2/x'}]")
        got = self.js("splitScope(%s, 'example-org', true)" % prs)
        self.assertEqual([p["n"] for p in got["shown"]], [2])
        self.assertEqual([p["n"] for p in got["excluded"]], [1])
        self.assertEqual(self.js("ownerChoices(%s, '', true)" % prs),
                         [["", 3], ["Alice", 1], ["example-org", 1], ["example-org-2", 1]])
        self.assertEqual(self.js("ownerChoices(%s, '', false)" % prs)[2], ["example-org", 2])
        self.assertEqual(self.js("splitScope(%s, 'gone', true).shown" % prs), [])
        self.assertIn(["gone", 0], self.js("ownerChoices(%s, 'gone', true)" % prs))

    def test_lane_filters(self):
        turns = ("[['done', 'マージ待ち', [['approved', 'マージできそう', '説明'], ['reviewed', '自分が承認済み', '']]],"
                 " ['other', 'その他', [['stale', 'しばらく更新なし', '']]],"
                 " ['merged', 'マージ済み', [['merged_author', '自分が作成したPR', '']]]]")
        self.assertEqual(self.js("laneFilters(%s).map((f) => f.slice(0, 2))" % turns), [
            ["lane:approved", "マージできそう"], ["lane:reviewed", "自分が承認済み"], ["lane:stale", "しばらく更新なし"]])
        prs = "[{n: 1, lane: 'approved'}, {n: 2, lane: 'fix', review: 'approved'}, {n: 3, lane: 'merged_author'}]"
        self.assertEqual(self.js("%s.filter(laneFilters(%s)[0][2])" % (prs, turns)), [{"n": 1, "lane": "approved"}])

    def test_fresh_alerts(self):
        alerts = "[{id: 100000}, {id: 150000}, {id: 200000}]"
        for seen, opened, now, expected in (
                (0, 0, 200000, [100000, 150000, 200000]),
                (150000, 0, 200000, [200000]),           # 出し終えたものは出さない
                (200000, 0, 200000, []),
                (0, 200000, 200000, [150000, 200000]),   # 画面を開くより前は、直近のものだけ
                (0, 0, 780000, [200000]),                # 止まっていた画面では、古いものを出さない
                (0, 900000, 900000, [])):
            got = self.js("freshAlerts(%s, %d, %d, %d)" % (alerts, seen, opened, now))
            self.assertEqual([a["id"] for a in got], expected)

    def test_notify_problem(self):
        for permission, word in (("granted", ""), ("denied", "http://x"), ("default", "許可"),
                                 ("unsupported", "対応していません")):
            got = self.js("notifyProblem('%s', 'http://x')" % permission)
            self.assertIn(word, got)
            self.assertEqual(bool(got), bool(word))


if __name__ == "__main__":
    unittest.main()
