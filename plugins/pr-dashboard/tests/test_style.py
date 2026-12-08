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
