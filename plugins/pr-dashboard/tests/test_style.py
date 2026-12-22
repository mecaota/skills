#!/usr/bin/env python3
"""まとまりの順序と配色のテスト。"""
import os
import re
import unittest

SOURCE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "ui", "src")


def read(name):
    with open(os.path.join(SOURCE, name), encoding="utf-8") as f:
        return f.read()


class Style(unittest.TestCase):
    def test_turn_order(self):
        block = re.search(r"^export const TURNS = \[\n(.*?)^\];", read("model.js"), re.M | re.S).group(1)
        self.assertEqual(re.findall(r'^  \["(\w+)", "(.+?)"', block, re.M), [
            ("me", "自分の作業"), ("done", "マージ待ち"),
            ("others", "他の人の作業待ち"), ("other", "その他"), ("merged", "マージ済み")])

    def test_lanes_match_server(self):
        """画面の区分(model.js)は、サーバーが決める区分(pr_dashboard.TURNS)と、同じ組み合わせにする。"""
        import pr_dashboard
        block = re.search(r"^export const TURNS = \[\n(.*?)^\];", read("model.js"), re.M | re.S).group(1)
        lanes = {}
        for turn in re.split(r'^  \["', block, flags=re.M)[1:]:
            for lane in re.findall(r'^    \["(\w+)"', turn, re.M):
                lanes[lane] = turn.split('"')[0]
        self.assertEqual(lanes, pr_dashboard.TURNS)

    def test_filter_names(self):
        """同じ行の中に、同じ名前の絞り込みを並べない。状態と区分の間では、同じ名前でもキーを分ける。"""
        source = read("model.js")
        filters = re.search(r"^const FILTERS = \[\n(.*?)^\];", source, re.M | re.S).group(1)
        badges = re.search(r"^export const REVIEW_BADGES = \[\n(.*?)^\];", read("view.js"), re.M | re.S).group(1)
        turns = re.search(r"^export const TURNS = \[\n(.*?)^\];", source, re.M | re.S).group(1)
        self.assertIn("  ...badgeFilters(),\n", filters)
        states = re.findall(r'^  \["(\w+)", "(.+?)"', filters + badges, re.M)
        lanes = re.findall(r'^    \["\w+", "(.+?)"', turns.split('  ["merged"')[0], re.M)
        lanes += re.findall(r'\.\.\.laneFilters\(TURNS\), \["merged", "(.+?)", \(p\) => Boolean\(p\.merged_at\)\]', source)
        for name in ("マージできそう", "しばらく更新なし", "最近マージされたPR"):
            self.assertIn(name, lanes)
        keys = [key for key, _ in states]
        self.assertNotIn("merged", keys)   # 区分のキーは、merged 以外は lane: で始まる
        for names in (keys, [name for _, name in states], lanes):
            self.assertEqual(len(names), len(set(names)))

    def test_review_badges(self):
        """「レビュー」列は reviewBadges の結果だけを出し、どのバッジにもアイコンがある。"""
        badges = re.search(r"^export const REVIEW_BADGES = \[\n(.*?)^\];", read("view.js"), re.M | re.S).group(1)
        icons = re.search(r"^export const REVIEW_ICONS = \{\n(.*?)^\};", read("model.js"), re.M | re.S).group(1)
        self.assertEqual(re.findall(r'^  \["(\w+)"', badges, re.M), re.findall(r"^  (\w+):", icons, re.M))
        cell = re.search(r"^function ReviewCell\(.*?^}", read("board.jsx"), re.M | re.S).group(0)
        self.assertIn("reviewBadges(pr).map(", cell)
        self.assertNotIn("<Badge ", cell)

    def test_colors(self):
        css = read("style.css")
        for turn, color in (("me", "danger"), ("done", "attention"), ("others", "success"), ("other", "neutral"),
                            ("merged", "done")):
            self.assertIn(".turn.%s { --tone-fg: var(--fgColor-%s); --tone-bar: var(--borderColor-%s-emphasis); }"
                          % (turn, color, color), css)
        self.assertRegex(css, r"\.badge\.me \{[^}]*background: var\(--bgColor-danger-emphasis\)")
        # 成功や承認済みは、まとまりの黄ではなく緑。Label の done は紫なので、マージ済みだけに使う
        self.assertIn('const TONES = { me: "danger", done: "success", others: "success", other: "secondary", merged: "done" };',
                      read("board.jsx"))


if __name__ == "__main__":
    unittest.main()
