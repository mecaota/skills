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
        names = ("REVIEW_BADGES, badgeFilters, filterMatch, freshAlerts, laneFilters, loadSetting, notifyProblem, notionHref, ownerChoices, "
                 "reviewBadges, saveSetting, splitScope")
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

    def test_filter_match(self):
        """同じグループの中は、どれかに当てはまればよい。グループの間は、すべてに当てはまる。空のグループは絞り込まない。"""
        groups = ("[['states', '状態', [['a', 'A', (p) => p.s.includes('a')], ['b', 'B', (p) => p.s.includes('b')]]],"
                  " ['lanes', '区分', [['x', 'X', (p) => p.lane === 'x'], ['y', 'Y', (p) => p.lane === 'y']]]]")
        prs = ("[{n: 1, s: ['a'], lane: 'x'}, {n: 2, s: ['b'], lane: 'y'}, {n: 3, s: ['a', 'b'], lane: 'y'},"
               " {n: 4, s: [], lane: 'x'}]")

        def shown(chosen, skip="undefined"):
            return self.js("%s.filter(filterMatch(%s, %s, %s)).map((p) => p.n)" % (prs, groups, chosen, skip))

        self.assertEqual(shown("{states: [], lanes: []}"), [1, 2, 3, 4])
        self.assertEqual(shown("{states: ['a'], lanes: []}"), [1, 3])
        self.assertEqual(shown("{states: ['a', 'b'], lanes: []}"), [1, 2, 3])
        self.assertEqual(shown("{states: [], lanes: ['x', 'y']}"), [1, 2, 3, 4])
        self.assertEqual(shown("{states: ['a', 'b'], lanes: ['y']}"), [2, 3])
        self.assertEqual(shown("{states: ['a'], lanes: ['x']}"), [1])
        # ボタンの件数は、そのグループの選択を除いて数える
        self.assertEqual(shown("{states: ['a'], lanes: ['x']}", "'states'"), [1, 4])
        self.assertEqual(shown("{states: ['a'], lanes: ['x']}", "'lanes'"), [1, 3])

    def test_review_badges(self):
        """「レビュー」列に出るバッジの文言と順序。"""
        tones = dict.fromkeys(("review", "my_review", "conflict"), "other")
        mine = {"relations": ["author"], "my_review": None, "review": "none", "requested": False,
                "has_reviewer": False, "pending": False, "conflict": False, "tones": tones}
        others = dict(mine, relations=["reviewer"], has_reviewer=True)
        asked = {"my_review": {"state": "requested"}, "requested": True}
        cases = [
            (dict(mine), ["レビュアー未設定"]),
            (dict(mine, draft=True, lane="draft"), ["レビュアー未設定"]),
            (dict(mine, ci={"state": "failure"}, lane="fix"), ["レビュアー未設定"]),
            (dict(mine, updated_at="2020-01-01T00:00:00Z", lane="stale"), ["レビュアー未設定"]),
            (dict(mine, review="review_required"), ["レビュアー未設定"]),
            (dict(mine, has_reviewer=True, requested=True, review="review_required"), ["他の人のレビュー待ち"]),
            (dict(mine, has_reviewer=True, review="review_required"), ["承認待ち"]),
            (dict(mine, has_reviewer=True, review="commented"), ["コメントのみ"]),
            (dict(mine, has_reviewer=True, requested=True, review="changes_requested"), ["変更依頼あり"]),
            (dict(mine, has_reviewer=True, requested=True, review="approved", conflict=True), ["承認済み", "コンフリクト"]),
            (dict(others), ["レビューなし"]),
            (dict(others, review="review_required"), ["レビュー待ち"]),
            (dict(others, review="review_required", **asked), ["要レビュー"]),
            (dict(others, review="approved", draft=True, lane="misc", **asked), ["要レビュー", "承認済み"]),
            (dict(others, review="review_required", updated_at="2020-01-01T00:00:00Z", lane="stale", **asked), ["要レビュー"]),
            (dict(others, review="review_required", pending=True, **asked), ["submit待ち"]),
            (dict(others, review="changes_requested", pending=True, my_review={"state": "approved"}),
             ["submit待ち", "自分は承認済み", "変更依頼あり"]),
            (dict(others, review="changes_requested", my_review={"state": "changes_requested"}),
             ["自分が変更依頼", "変更依頼あり"]),
            (dict(others, review="commented", my_review={"state": "commented"}), ["自分はコメント済み"]),
            (dict(others, review="review_required", my_review={"state": "dismissed"}),
             ["自分のレビューは取消", "レビュー待ち"]),
        ]
        prs = json.dumps([pr for pr, _ in cases])
        labels = self.js("%s.map((p) => reviewBadges(p).map(([k]) => Object.fromEntries(REVIEW_BADGES)[k]))" % prs)
        filters = self.js("%s.map((p) => badgeFilters().filter((f) => f[2](p)).map((f) => f[1]))" % prs)
        for (pr, expected), label, matched in zip(cases, labels, filters):
            with self.subTest(pr):
                self.assertEqual(label, expected)
                self.assertEqual(matched, expected)   # 絞り込みも、バッジが出るものだけに当てはまる
        merged = json.dumps([dict(pr, merged_at="2026-01-01T00:00:00Z") for pr, _ in cases])
        self.assertEqual(self.js("%s.filter((p) => badgeFilters().some((f) => f[2](p)))" % merged), [])

    def test_all_review_badges(self):
        """出うるすべてのバッジに、同じ名前と順序の絞り込みがある。"""
        found = self.js("""(() => {
          const found = new Set();
          const tones = {};
          const flags = [true, false];
          for (const relations of [["author"], ["reviewer"], ["assignee"]])
            for (const mine of [null, "requested", "approved", "changes_requested", "commented", "dismissed"])
              for (const review of ["changes_requested", "approved", "review_required", "commented", "none"])
                for (const requested of flags) for (const has_reviewer of flags)
                  for (const pending of flags) for (const conflict of flags)
                    reviewBadges({ relations, my_review: mine && { state: mine }, review, requested, has_reviewer, pending, conflict, tones })
                      .forEach(([key]) => found.add(key));
          return [...found].sort();
        })()""")
        self.assertEqual(found, sorted(self.js("badgeFilters().map((f) => f[0])")))
        self.assertEqual(self.js("badgeFilters().map((f) => f.slice(0, 2))"), self.js("REVIEW_BADGES"))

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

    def test_notion_href(self):
        for url in ("https://app.notion.com/p/x", "https://www.notion.so/x"):
            self.assertEqual(self.js("notionHref('%s')" % url), url)
        for url in ("http://app.notion.com/x", "https://app.notion.com.evil.example/", "https://app.notion.com@evil.example/",
                    "javascript:alert(1)", " https://evil.example/https://app.notion.com/"):
            self.assertIsNone(self.js("notionHref('%s') ?? null" % url), url)

    def test_notify_problem(self):
        for permission, word in (("granted", ""), ("denied", "http://x"), ("default", "許可"),
                                 ("unsupported", "対応していません")):
            got = self.js("notifyProblem('%s', 'http://x')" % permission)
            self.assertIn(word, got)
            self.assertEqual(bool(got), bool(word))


if __name__ == "__main__":
    unittest.main()
