import argparse
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(
    0,
    os.path.join(os.path.dirname(__file__), "..", "skills", "code-review-pr", "scripts"),
)

import post_review as pr  # noqa: E402

DIFF = """diff --git a/src/a.py b/src/a.py
index 111..222 100644
--- a/src/a.py
+++ b/src/a.py
@@ -1,3 +1,4 @@
 line1
-old2
+new2
+new3
 line3
diff --git a/src/gone.py b/src/gone.py
deleted file mode 100644
--- a/src/gone.py
+++ /dev/null
@@ -1,1 +0,0 @@
-bye
"""


def lines(files, path, side):
    return set(files[path][side])


class ParseDiffTest(unittest.TestCase):
    def test_追加行と文脈行はRIGHTに載り削除行はLEFTにだけ載る(self):
        f = pr.parse_diff(DIFF)
        self.assertEqual(lines(f, "src/a.py", "RIGHT"), {1, 2, 3, 4})
        self.assertEqual(lines(f, "src/a.py", "LEFT"), {1, 2, 3})

    def test_削除されたファイルは旧パスでLEFTの行が記録される(self):
        f = pr.parse_diff(DIFF)
        self.assertEqual(lines(f, "src/gone.py", "LEFT"), {1})
        self.assertEqual(lines(f, "src/gone.py", "RIGHT"), set())

    def test_差分に含まれない行はhunkが見つからない(self):
        files = pr.parse_diff(DIFF)
        self.assertIsNotNone(pr._hunk_of(files, "src/a.py", 2, "RIGHT"))
        self.assertIsNone(pr._hunk_of(files, "src/a.py", 99, "RIGHT"))
        self.assertIsNone(pr._hunk_of(files, "src/none.py", 1, "RIGHT"))

    def test_hunkの行数が実際より多くても次のファイルの行は次のパスに記録される(self):
        d = ("diff --git a/f1 b/f1\n--- a/f1\n+++ b/f1\n@@ -1,10 +1,10 @@\n a\n-b\n+c\n"
             "diff --git a/f2 b/f2\n--- a/f2\n+++ b/f2\n@@ -1,1 +1,1 @@\n-x\n+y\n")
        f = pr.parse_diff(d)
        self.assertEqual(sorted(f), ["f1", "f2"])
        self.assertEqual(lines(f, "f1", "RIGHT"), {1, 2})
        self.assertEqual(lines(f, "f1", "LEFT"), {1, 2})
        self.assertEqual(lines(f, "f2", "RIGHT"), {1})
        self.assertEqual(lines(f, "f2", "LEFT"), {1})

    def test_文脈行が空行のdiffでも行番号がずれない(self):
        d = "diff --git a/f b/f\n--- a/f\n+++ b/f\n@@ -1,3 +1,3 @@\n a\n\n-b\n+c\n"
        f = pr.parse_diff(d)
        self.assertEqual(lines(f, "f", "RIGHT"), {1, 2, 3})
        self.assertEqual(lines(f, "f", "LEFT"), {1, 2, 3})

    def test_リネームは新しいパスで記録される(self):
        d = ("diff --git a/old.py b/new.py\nsimilarity index 90%\nrename from old.py\nrename to new.py\n"
             "--- a/old.py\n+++ b/new.py\n@@ -1,2 +1,2 @@\n a\n-b\n+c\n")
        f = pr.parse_diff(d)
        self.assertEqual(lines(f, "new.py", "RIGHT"), {1, 2})
        self.assertNotIn("old.py", f)

    def test_新規ファイルはRIGHTだけに行が載る(self):
        d = "diff --git a/n.py b/n.py\nnew file mode 100644\n--- /dev/null\n+++ b/n.py\n@@ -0,0 +1,2 @@\n+x\n+y\n"
        f = pr.parse_diff(d)
        self.assertEqual(lines(f, "n.py", "RIGHT"), {1, 2})
        self.assertEqual(lines(f, "n.py", "LEFT"), set())

    def test_No_newline_at_end_of_fileの行は行番号を進めない(self):
        d = ("diff --git a/f b/f\n--- a/f\n+++ b/f\n@@ -1,2 +1,2 @@\n a\n-b\n"
             "\\ No newline at end of file\n+c\n\\ No newline at end of file\n")
        f = pr.parse_diff(d)
        self.assertEqual(lines(f, "f", "RIGHT"), {1, 2})
        self.assertEqual(lines(f, "f", "LEFT"), {1, 2})

    def test_複数のhunkは別のhunk_idを持つ(self):
        d = ("diff --git a/f b/f\n--- a/f\n+++ b/f\n@@ -1,1 +1,2 @@\n a\n+b\n@@ -10,1 +11,2 @@\n x\n+y\n")
        f = pr.parse_diff(d)
        self.assertEqual(lines(f, "f", "RIGHT"), {1, 2, 11, 12})
        self.assertNotEqual(f["f"]["RIGHT"][2], f["f"]["RIGHT"][12])
        self.assertEqual(f["f"]["RIGHT"][1], f["f"]["RIGHT"][2])

    def test_空白を含むパスを扱える(self):
        d = "diff --git a/d s/f.py b/d s/f.py\n--- a/d s/f.py\n+++ b/d s/f.py\t\n@@ -1,1 +1,2 @@\n a\n+b\n"
        self.assertIn("d s/f.py", pr.parse_diff(d))

    def test_クォートされた日本語パスを戻す(self):
        q = '"\\346\\227\\245\\346\\234\\254.py"'
        d = ("diff --git %s %s\n--- \"a/\\346\\227\\245\\346\\234\\254.py\"\n+++ \"b/\\346\\227\\245\\346\\234\\254.py\"\n"
             "@@ -1,1 +1,2 @@\n a\n+b\n") % (q, q)
        self.assertIn("日本.py", pr.parse_diff(d))

    def test_クォートされた削除ファイルの旧パスも戻す(self):
        d = ("diff --git x y\ndeleted file mode 100644\n--- \"a/\\346\\227\\245.py\"\n+++ /dev/null\n"
             "@@ -1,1 +0,0 @@\n-x\n")
        self.assertEqual(lines(pr.parse_diff(d), "日.py", "LEFT"), {1})

    def test_hunk内の_ハイフン2つや_プラス2つで始まる行をヘッダと取り違えない(self):
        d = ("diff --git a/f.py b/f.py\n--- a/f.py\n+++ b/f.py\n@@ -1,2 +1,2 @@\n--- c1\n+++ c2\n ctx\n")
        f = pr.parse_diff(d)
        self.assertEqual(list(f), ["f.py"])
        self.assertEqual(lines(f, "f.py", "RIGHT"), {1, 2})
        self.assertEqual(lines(f, "f.py", "LEFT"), {1, 2})

    def test_hunk内の_diff_gitで始まる行をファイルの区切りと取り違えない(self):
        d = ("diff --git a/f.py b/f.py\n--- a/f.py\n+++ b/f.py\n@@ -1,3 +1,3 @@\n"
             " diff --git a/x b/x\n-diff --git a/y b/y\n+diff --git a/z b/z\n diff --git q\n")
        f = pr.parse_diff(d)
        self.assertEqual(list(f), ["f.py"])
        self.assertEqual(lines(f, "f.py", "RIGHT"), {1, 2, 3})
        self.assertEqual(lines(f, "f.py", "LEFT"), {1, 2, 3})

    def test_同じファイルで次のhunkヘッダが来たら行数が多すぎる前のhunkを閉じる(self):
        d = ("diff --git a/f b/f\n--- a/f\n+++ b/f\n@@ -1,5 +1,5 @@\n a\n-b\n+c\n"
             "@@ -10,1 +10,1 @@\n-x\n+y\n")
        f = pr.parse_diff(d)
        self.assertEqual(lines(f, "f", "RIGHT"), {1, 2, 10})
        self.assertEqual(lines(f, "f", "LEFT"), {1, 2, 10})

    def test_差分末尾の行数が多すぎるhunkでも末尾の空文字列を文脈行に数えない(self):
        d = "diff --git a/f b/f\n--- a/f\n+++ b/f\n@@ -1,3 +1,3 @@\n a\n-b\n+c\n"
        f = pr.parse_diff(d)
        self.assertEqual(lines(f, "f", "RIGHT"), {1, 2})
        self.assertEqual(lines(f, "f", "LEFT"), {1, 2})

    def test_末尾に改行がない差分でも最後の行を数える(self):
        d = "diff --git a/f b/f\n--- a/f\n+++ b/f\n@@ -1,2 +1,2 @@\n a\n-b\n+c"
        f = pr.parse_diff(d)
        self.assertEqual(lines(f, "f", "RIGHT"), {1, 2})
        self.assertEqual(lines(f, "f", "LEFT"), {1, 2})

    def test_次のファイルの区切りで前のファイルを閉じる(self):
        d = ("diff --git a/f b/f\n--- a/f\n+++ b/f\n@@ -1 +1 @@\n-a\n+b\n"
             "diff --git a/g b/g\n@@ -5 +5 @@\n-x\n+y\n")
        f = pr.parse_diff(d)
        self.assertEqual(lines(f, "f", "RIGHT"), {1})
        self.assertEqual(lines(f, "f", "LEFT"), {1})

    def test_フォームフィードを含む行で行番号がずれない(self):
        d = "diff --git a/f b/f\n--- a/f\n+++ b/f\n@@ -1,2 +1,2 @@\n a\x0cb\n c\n"
        f = pr.parse_diff(d)
        self.assertEqual(lines(f, "f", "RIGHT"), {1, 2})
        self.assertNotIn(3, f["f"]["RIGHT"])

    def test_行末のCRは落とし行の中のCRでは分割しない(self):
        d = "diff --git a/f b/f\r\n--- a/f\r\n+++ b/f\r\n@@ -1,2 +1,2 @@\r\n a\rb\r\n c\r\n"
        f = pr.parse_diff(d)
        self.assertEqual(lines(f, "f", "RIGHT"), {1, 2})


class SplitCommentsTest(unittest.TestCase):
    def setUp(self):
        self.files = pr.parse_diff(DIFF)

    def test_差分内はインライン差分外は本文送りに振り分ける(self):
        cs = [{"path": "src/a.py", "line": 2, "body": "in"}, {"path": "src/a.py", "line": 50, "body": "out"}]
        inline, moved = pr.split_comments(self.files, cs)
        self.assertEqual([c["body"] for c in inline], ["in"])
        self.assertEqual([c["body"] for c in moved], ["out"])
        self.assertEqual(inline[0]["side"], "RIGHT")

    def test_複数行コメントはstart_lineだけが差分外ならlineが差分内でも本文送りになる(self):
        d = "diff --git a/f b/f\n--- a/f\n+++ b/f\n@@ -1,1 +1,2 @@\n a\n+b\n@@ -10,1 +11,2 @@\n x\n+y\n"
        files = pr.parse_diff(d)
        self.assertNotIn(5, files["f"]["RIGHT"])
        c = {"path": "f", "start_line": 5, "line": 11, "body": "ng"}
        inline, moved = pr.split_comments(files, [c])
        self.assertEqual((len(inline), len(moved)), (0, 1))

    def test_LEFT側のコメントはインラインに残る(self):
        c = {"path": "src/a.py", "line": 2, "side": "LEFT", "body": "削除行"}
        inline, moved = pr.split_comments(self.files, [c])
        self.assertEqual((len(inline), len(moved)), (1, 0))
        self.assertEqual(inline[0]["side"], "LEFT")

    def test_startとlineでsideが違う複数行コメントは本文送りになる(self):
        c = {"path": "src/a.py", "start_line": 1, "start_side": "LEFT", "line": 3, "side": "RIGHT", "body": "x"}
        inline, moved = pr.split_comments(self.files, [c])
        self.assertEqual((len(inline), len(moved)), (0, 1))

    def test_複数行コメントは同じhunkにあるときだけインラインにする(self):
        d = "diff --git a/f b/f\n--- a/f\n+++ b/f\n@@ -1,1 +1,2 @@\n a\n+b\n@@ -10,1 +11,2 @@\n x\n+y\n"
        files = pr.parse_diff(d)
        cross = {"path": "f", "start_line": 2, "line": 11, "body": "x"}
        same = {"path": "f", "start_line": 1, "line": 2, "body": "y"}
        inline, moved = pr.split_comments(files, [cross, same])
        self.assertEqual([c["body"] for c in inline], ["y"])
        self.assertEqual([c["body"] for c in moved], ["x"])

    def test_start_lineがline以上なら本文送りになる(self):
        c = {"path": "src/a.py", "start_line": 3, "line": 3, "body": "x"}
        inline, moved = pr.split_comments(self.files, [c])
        self.assertEqual((len(inline), len(moved)), (0, 1))

    def test_lineやpathが無い指摘は本文送りになる(self):
        cs = [{"path": "src/a.py", "body": "a"}, {"path": "src/a.py", "line": None, "body": "b"},
              {"line": 2, "body": "c"}, {"body": "d"}]
        inline, moved = pr.split_comments(self.files, cs)
        self.assertEqual(len(inline), 0)
        self.assertEqual(len(moved), 4)


class MovedHeadingTest(unittest.TestCase):
    def test_通常は_path_line(self):
        self.assertEqual(pr.moved_heading({"path": "a.py", "line": 3}), "#### `a.py:3`")

    def test_複数行は_path_開始行_終了行(self):
        self.assertEqual(pr.moved_heading({"path": "a.py", "start_line": 2, "line": 5}), "#### `a.py:2-5`")

    def test_LEFTは末尾に削除側を付ける(self):
        self.assertEqual(pr.moved_heading({"path": "a.py", "line": 3, "side": "LEFT"}), "#### `a.py:3`(削除側)")

    def test_lineが無ければ行は特定できずと書く(self):
        self.assertEqual(pr.moved_heading({"path": "a.py"}), "#### `a.py`(行は特定できず)")

    def test_pathが無ければ場所を特定できなかった指摘と書く(self):
        self.assertEqual(pr.moved_heading({"body": "x"}), "#### (場所を特定できなかった指摘)")


class MergeBodyTest(unittest.TestCase):
    def test_差分外の指摘は署名フッターの前に差し込まれる(self):
        body = "## レビュー結果\n結論\n\n---\n🤖 署名"
        out = pr.merge_moved_into_body(body, [{"path": "x.py", "line": 9, "body": "指摘"}])
        self.assertLess(out.index("### 差分外の指摘"), out.index("🤖 署名"))
        self.assertIn("`x.py:9`", out)

    def test_確認した観点があればその直前に差し込まれる(self):
        body = "## 結果\n\n### 指摘\n- a\n\n### 確認した観点\nバグ\n\n---\n🤖 署名"
        out = pr.merge_moved_into_body(body, [{"path": "x.py", "line": 9, "body": "指摘"}])
        self.assertLess(out.index("### 指摘\n"), out.index("### 差分外の指摘"))
        self.assertLess(out.index("### 差分外の指摘"), out.index("### 確認した観点"))
        self.assertLess(out.index("### 確認した観点"), out.index("🤖 署名"))

    def test_行頭以外の確認した観点には一致しない(self):
        body = "## 結果\n\n#### 確認した観点メモ\nx\n\n---\n🤖 署名"
        out = pr.merge_moved_into_body(body, [{"path": "x.py", "line": 9, "body": "指摘"}])
        self.assertLess(out.index("#### 確認した観点メモ"), out.index("### 差分外の指摘"))
        self.assertLess(out.index("### 差分外の指摘"), out.index("🤖 署名"))

    def test_差分外が無ければ本文は変わらない(self):
        self.assertEqual(pr.merge_moved_into_body("b", []), "b")


class PayloadTest(unittest.TestCase):
    def test_作成ペイロードにeventは入らない(self):
        p = pr.build_create_payload("sha", "body", [{"path": "a", "line": 1, "side": "RIGHT", "body": "c"}])
        self.assertNotIn("event", p)
        self.assertEqual(p["commit_id"], "sha")

    def test_入力JSONのeventは取り除かれ警告対象になる(self):
        data, had_event = pr.strip_event({"event": "APPROVE", "body": "b"})
        self.assertTrue(had_event)
        self.assertNotIn("event", data)

    def test_eventが無ければ警告対象にならない(self):
        self.assertFalse(pr.strip_event({"body": "b"})[1])

    def test_送信ペイロードはeventとPendingの本文を持つ(self):
        self.assertEqual(pr.build_submit_payload("COMMENT", "本文"), {"event": "COMMENT", "body": "本文"})


class VerdictTest(unittest.TestCase):
    def test_指摘0件はAPPROVE(self):
        self.assertEqual(pr.decide_verdict(0), "APPROVE")

    def test_指摘1件以上はREQUEST_CHANGES(self):
        self.assertEqual(pr.decide_verdict(1), "REQUEST_CHANGES")


class SubmitGuardTest(unittest.TestCase):
    def review(self, **kw):
        r = {"id": 5, "state": "PENDING", "user": {"login": "me"}, "body": "本文", "commit_id": "h1"}
        r.update(kw)
        return r

    def check(self, event="COMMENT", review=None, author="other", head="h1", n=0):
        return pr.check_submittable(review or self.review(), "me", author, event, head, n)

    def test_自分のPendingなら検証を通る(self):
        self.assertEqual(self.check(), [])

    def test_送信済みレビューは拒否する(self):
        with self.assertRaises(ValueError):
            self.check(review=self.review(state="COMMENTED"))

    def test_userがnullのレビューは拒否する(self):
        with self.assertRaises(ValueError):
            self.check(review=self.review(user=None))

    def test_他人のレビューは拒否する(self):
        with self.assertRaises(ValueError):
            self.check(review=self.review(user={"login": "x"}))

    def test_自分のPRではAPPROVEとREQUEST_CHANGESを拒否しCOMMENTは許可する(self):
        for e in ("APPROVE", "REQUEST_CHANGES"):
            with self.assertRaises(ValueError):
                self.check(e, author="me")
        self.check("COMMENT", author="me")

    def test_未知のeventは拒否する(self):
        with self.assertRaises(ValueError):
            self.check("DISMISS")

    def test_APPROVEはインラインコメントがあれば拒否する(self):
        with self.assertRaises(ValueError):
            self.check("APPROVE", n=1)

    def test_APPROVEは本文に差分外の指摘があれば拒否する(self):
        with self.assertRaises(ValueError):
            self.check("APPROVE", review=self.review(body="x\n### 差分外の指摘\ny"))

    def test_APPROVEはcommit_idが古いと拒否する(self):
        with self.assertRaises(ValueError):
            self.check("APPROVE", head="h2")

    def test_COMMENTとREQUEST_CHANGESはcommit_idが古いと警告して続ける(self):
        for e in ("COMMENT", "REQUEST_CHANGES"):
            self.assertEqual(len(self.check(e, head="h2")), 1)


class FakeGH:
    """gh / gh_json の差し替え。呼び出しを (メソッド, パス, 入力) で fake.calls に記録する。"""

    def __init__(self, viewer="me", pr_author="other", head="h1", pending=None, diff=DIFF):
        self.viewer, self.pr_author, self.head, self.diff = viewer, pr_author, head, diff
        self.head_seq = None
        self.pending = pending if pending is not None else []
        self.calls = []
        self.post_fails = False
        self.events_fails = False
        self.create_state = "PENDING"
        self.reviews = {5: {"id": 5, "state": "PENDING", "user": {"login": viewer}, "body": "本文",
                            "commit_id": head}}
        self.comments = {5: [{"id": 1}, {"id": 2}]}
        self.new_comments = None
        self.review_get = {}  # id -> 単体取得(GET /reviews/<id>)で返す内容。一覧には影響しない

    def _path(self, args):
        p = next((a for a in args if a.startswith("repos/")), None)
        return p.split("?")[0] if p else None

    def gh(self, *args, input_text=None):
        if args[:2] == ("api", "user"):
            return self.viewer + "\n"
        method = args[args.index("-X") + 1] if "-X" in args else "GET"
        self.calls.append((method, self._path(args), input_text))
        if method == "DELETE":
            return ""
        raise AssertionError("unexpected gh %r" % (args,))

    def gh_json(self, *args, input_text=None):
        method = args[args.index("-X") + 1] if "-X" in args else "GET"
        path = self._path(args)
        self.calls.append((method, path, input_text))
        slurp = "--slurp" in args
        if method == "POST" and path.endswith("/events"):
            if self.events_fails:
                raise RuntimeError("events failed")
            return {"state": "APPROVED", "html_url": "u"}
        if method == "POST":
            if self.post_fails:
                raise RuntimeError("post failed")
            self.new_comments = len(json.loads(input_text)["comments"])
            return {"id": 99, "state": self.create_state, "html_url": "u"}
        if path.endswith("/pulls/1"):
            head = self.head_seq.pop(0) if self.head_seq else self.head
            return {"head": {"sha": head}, "user": {"login": self.pr_author}}
        if path.endswith("/pulls/1/reviews"):
            rs = [self.reviews[i] for i in self.pending]
            return [rs] if slurp else rs
        if path.endswith("/pulls/1/reviews/99/comments"):
            cs = [{"id": i} for i in range(self.new_comments or 0)]
            return [cs] if slurp else cs
        for rid in self.reviews:
            if path.endswith("/reviews/%d/comments" % rid):
                return [self.comments[rid]] if slurp else self.comments[rid]
            if path.endswith("/reviews/%d" % rid):
                return self.review_get.get(rid, self.reviews[rid])
        raise AssertionError("unexpected path %s" % path)

    def methods(self):
        return [m for m, _, _ in self.calls]


def patched(fake):
    st = contextlib.ExitStack()
    st.enter_context(mock.patch.object(pr, "gh", fake.gh))
    st.enter_context(mock.patch.object(pr, "gh_json", fake.gh_json))
    st.enter_context(mock.patch.object(pr, "gh_diff", lambda repo, n: fake.diff))
    return st


class GhListTest(unittest.TestCase):
    def test_複数ページを平らにする(self):
        with mock.patch.object(pr, "gh_json", return_value=[[1, 2], [3]]):
            self.assertEqual(pr.gh_list("repos/o/r/x"), [1, 2, 3])

    def test_per_pageを付けて取得する(self):
        with mock.patch.object(pr, "gh_json", return_value=[]) as m:
            pr.gh_list("repos/o/r/x")
            pr.gh_list("repos/o/r/y?a=1")
        self.assertIn("repos/o/r/x?per_page=100", m.call_args_list[0][0])
        self.assertIn("repos/o/r/y?a=1&per_page=100", m.call_args_list[1][0])


class LoadInputTest(unittest.TestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "r.json")
            with open(p, "w", encoding="utf-8") as f:
                f.write(text)
            return pr.load_input(p)

    def test_入力ファイルが無ければ入力エラー(self):
        with self.assertRaises(pr.InputError):
            pr.load_input("/nonexistent/x.json")

    def test_壊れたJSONは入力エラー(self):
        with self.assertRaises(pr.InputError):
            self.load("{")

    def test_lineが数値でなければ入力エラー(self):
        with self.assertRaises(pr.InputError):
            self.load('{"comments":[{"path":"a","line":"x","body":"b"}]}')

    def test_start_lineが数値でなければ入力エラー(self):
        with self.assertRaises(pr.InputError):
            self.load('{"comments":[{"path":"a","line":1,"start_line":"x","body":"b"}]}')

    def test_bodyが空やnullなら入力エラー(self):
        for b in ('""', "null", '"  "'):
            with self.assertRaises(pr.InputError):
                self.load('{"comments":[{"path":"a","line":1,"body":%s}]}' % b)

    def test_行の無いコメントは入力として受け付ける(self):
        data = self.load('{"body":"x","comments":[{"body":"b"}]}')
        self.assertEqual(len(data["comments"]), 1)


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.input = os.path.join(self.tmp.name, "review-1.json")
        with open(self.input, "w", encoding="utf-8") as f:
            json.dump({"event": "APPROVE", "body": "本文\n\n---\n署名", "comments": [
                {"path": "src/a.py", "line": 2, "body": "**[must]** x"}]}, f)

    def run_with(self, fake, func, args):
        out, err = io.StringIO(), io.StringIO()
        with patched(fake), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = func(args)
        return rc, out.getvalue(), err.getvalue()

    def create_args(self, **kw):
        d = dict(repo="o/r", pr=1, input=self.input, dry_run=False, replace_pending=False,
                 expect_head="h1", expect_pending_ids=None)
        d.update(kw)
        return argparse.Namespace(**d)

    def test_dry_runはPOSTもDELETEもしない(self):
        fake = FakeGH(pending=[5])
        rc, out, _ = self.run_with(fake, pr.cmd_create, self.create_args(dry_run=True))
        self.assertEqual(rc, 0)
        self.assertNotIn("POST", fake.methods())
        self.assertNotIn("DELETE", fake.methods())
        s = json.loads(out)
        self.assertEqual(s["existing_pending_comments"], {"5": 2})
        self.assertEqual(s["verdict_event"], "REQUEST_CHANGES")

    def test_期待するheadと違えば何もせず終了コード6(self):
        fake = FakeGH(head="h2")
        rc, _, _ = self.run_with(fake, pr.cmd_create, self.create_args())
        self.assertEqual(rc, 6)
        self.assertNotIn("POST", fake.methods())
        self.assertNotIn("DELETE", fake.methods())

    def test_diff取得後にheadが動いたら終了コード6(self):
        fake = FakeGH()
        fake.head_seq = ["h1", "h2"]
        rc, _, _ = self.run_with(fake, pr.cmd_create, self.create_args(replace_pending=True,
                                                                       expect_pending_ids=[]))
        self.assertEqual(rc, 6)
        self.assertNotIn("POST", fake.methods())

    def test_dry_runでもheadが違えば終了コード6(self):
        fake = FakeGH(head="h2")
        rc, _, _ = self.run_with(fake, pr.cmd_create, self.create_args(dry_run=True))
        self.assertEqual(rc, 6)

    def test_Pendingのcommit_idは期待したheadになる(self):
        fake = FakeGH()
        self.run_with(fake, pr.cmd_create, self.create_args())
        post = next(c for c in fake.calls if c[0] == "POST")
        self.assertEqual(json.loads(post[2])["commit_id"], "h1")

    def test_既存Pendingがあるとdeleteせず終了コード3(self):
        fake = FakeGH(pending=[5])
        rc, _, _ = self.run_with(fake, pr.cmd_create, self.create_args())
        self.assertEqual(rc, 3)
        self.assertNotIn("DELETE", fake.methods())
        self.assertNotIn("POST", fake.methods())

    def test_replace_pendingはバックアップ_DELETE_POSTの順になる(self):
        fake = FakeGH(pending=[5])
        real = pr.write_backup

        def spy(path, data):
            real(path, data)
            fake.calls.append(("BACKUP", path, None))

        with mock.patch.object(pr, "write_backup", spy):
            rc, _, _ = self.run_with(fake, pr.cmd_create,
                                     self.create_args(replace_pending=True, expect_pending_ids=[5]))
        self.assertEqual(rc, 0)
        write_like = [m for m in fake.methods() if m in ("BACKUP", "DELETE", "POST")]
        self.assertEqual(write_like, ["BACKUP", "DELETE", "POST"])
        backup = os.path.join(self.tmp.name, "pending-backup-1-5.json")
        with open(backup, encoding="utf-8") as f:
            self.assertEqual(len(json.load(f)["comments"]), 2)

    def test_expect_pending_idが実際の既存Pendingと違えば削除せず終了コード3(self):
        for expected in ([7], [5, 7], []):
            fake = FakeGH(pending=[5])
            rc, _, _ = self.run_with(fake, pr.cmd_create,
                                     self.create_args(replace_pending=True, expect_pending_ids=expected))
            self.assertEqual(rc, 3)
            self.assertNotIn("DELETE", fake.methods())

    def test_replace_pendingにはexpect_pending_idが必須(self):
        fake = FakeGH(pending=[5])
        with self.assertRaises(pr.InputError):
            self.run_with(fake, pr.cmd_create, self.create_args(replace_pending=True))
        self.assertNotIn("DELETE", fake.methods())

    def test_バックアップに失敗したらdeleteしない(self):
        fake = FakeGH(pending=[5])
        with mock.patch.object(pr, "write_backup", side_effect=OSError("disk")):
            with self.assertRaises(RuntimeError):
                self.run_with(fake, pr.cmd_create, self.create_args(replace_pending=True, expect_pending_ids=[5]))
        self.assertNotIn("DELETE", fake.methods())

    def test_バックアップ用に取得したレビューのidが違えばdeleteもpostもしない(self):
        fake = FakeGH(pending=[5])
        fake.review_get[5] = dict(fake.reviews[5], id=6)
        with self.assertRaises(RuntimeError) as cm:
            self.run_with(fake, pr.cmd_create, self.create_args(replace_pending=True, expect_pending_ids=[5]))
        self.assertIn("バックアップに失敗したため、削除していません", str(cm.exception))
        self.assertIn("id=5", str(cm.exception))
        self.assertIn("id=6", str(cm.exception))
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "pending-backup-1-5.json")))
        self.assertNotIn("DELETE", fake.methods())
        self.assertNotIn("POST", fake.methods())

    def test_バックアップ用に取得したレビューがdictでなければdeleteもpostもしない(self):
        for got in ([{"id": 5}], None):
            with self.subTest(got=type(got).__name__):
                fake = FakeGH(pending=[5])
                fake.review_get[5] = got
                with self.assertRaises(RuntimeError) as cm:
                    self.run_with(fake, pr.cmd_create,
                                  self.create_args(replace_pending=True, expect_pending_ids=[5]))
                self.assertIn("バックアップに失敗したため、削除していません", str(cm.exception))
                self.assertIn("id=5", str(cm.exception))
                self.assertIn(type(got).__name__, str(cm.exception))
                self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "pending-backup-1-5.json")))
                self.assertNotIn("DELETE", fake.methods())
                self.assertNotIn("POST", fake.methods())

    def test_DELETE後にPOSTが失敗したらエラーにバックアップのパスが出る(self):
        fake = FakeGH(pending=[5])
        fake.post_fails = True
        with self.assertRaises(RuntimeError) as cm:
            self.run_with(fake, pr.cmd_create, self.create_args(replace_pending=True, expect_pending_ids=[5]))
        self.assertIn("pending-backup-1-5.json", str(cm.exception))
        self.assertIn("保存しました", str(cm.exception))

    def test_mainはDELETE後の例外で削除済みとバックアップのパスを出す(self):
        fake = FakeGH(pending=[5])
        fake.post_fails = True
        err = io.StringIO()
        argv = ["x", "create", "--repo", "o/r", "--pr", "1", "--input", self.input, "--expect-head", "h1",
                "--replace-pending", "--expect-pending-id", "5"]
        with patched(fake), mock.patch.object(sys, "argv", argv), contextlib.redirect_stderr(err), \
                contextlib.redirect_stdout(io.StringIO()):
            rc = pr.main()
        self.assertEqual(rc, 1)
        self.assertIn("削除済み", err.getvalue())
        self.assertIn("pending-backup-1-5.json", err.getvalue())

    def test_POSTのペイロードにeventが無い(self):
        fake = FakeGH()
        rc, out, err = self.run_with(fake, pr.cmd_create, self.create_args())
        self.assertEqual(rc, 0)
        post = next(c for c in fake.calls if c[0] == "POST")
        self.assertNotIn("event", json.loads(post[2]))
        self.assertIn("event", err)
        self.assertEqual(json.loads(out)["review_id"], 99)

    def test_作成後の検証でコメント数が合わなければ終了コード4(self):
        fake = FakeGH()
        orig = fake.gh_json

        def bad(*a, input_text=None):
            if "reviews/99/comments" in (fake._path(a) or ""):
                return [[]]
            return orig(*a, input_text=input_text)

        fake.gh_json = bad
        rc, _, _ = self.run_with(fake, pr.cmd_create, self.create_args())
        self.assertEqual(rc, 4)

    def test_作成したレビューがPENDINGでなければ終了コード4(self):
        fake = FakeGH()
        fake.create_state = "COMMENTED"
        rc, _, _ = self.run_with(fake, pr.cmd_create, self.create_args())
        self.assertEqual(rc, 4)

    def test_reviewsのuserがnullでも落ちない(self):
        fake = FakeGH(pending=[5, 6])
        fake.reviews[6] = {"id": 6, "state": "PENDING", "user": None, "body": "", "commit_id": "h1"}
        rc, out, _ = self.run_with(fake, pr.cmd_create, self.create_args(dry_run=True))
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["existing_pending"], [5])

    def submit_args(self, event="COMMENT"):
        return argparse.Namespace(repo="o/r", pr=1, review_id=5, event=event)

    def assert_rejected(self, fake, event="COMMENT"):
        rc, _, _ = self.run_with(fake, pr.cmd_submit, self.submit_args(event))
        self.assertEqual(rc, 5)
        self.assertNotIn("POST", fake.methods())

    def test_submitは自分のPRのAPPROVEを拒否しPOSTしない(self):
        fake = FakeGH(pr_author="me")
        fake.comments[5] = []
        self.assert_rejected(fake, "APPROVE")

    def test_submitは自分のPRのREQUEST_CHANGESを拒否しPOSTしない(self):
        fake = FakeGH(pr_author="me")
        fake.comments[5] = []
        self.assert_rejected(fake, "REQUEST_CHANGES")

    def test_submitはPENDINGでないレビューを拒否しPOSTしない(self):
        fake = FakeGH()
        fake.reviews[5]["state"] = "COMMENTED"
        self.assert_rejected(fake)

    def test_submitは他人のレビューを拒否しPOSTしない(self):
        fake = FakeGH()
        fake.reviews[5]["user"] = {"login": "x"}
        self.assert_rejected(fake)

    def test_submitは指摘ありのAPPROVEを拒否しPOSTしない(self):
        self.assert_rejected(FakeGH(), "APPROVE")

    def test_submitはcommit_idが古いAPPROVEを拒否しPOSTしない(self):
        fake = FakeGH()
        fake.comments[5] = []
        fake.head = "h2"
        self.assert_rejected(fake, "APPROVE")

    def test_submitはPendingの本文をbodyとして送る(self):
        fake = FakeGH()
        rc, _, _ = self.run_with(fake, pr.cmd_submit, self.submit_args("COMMENT"))
        self.assertEqual(rc, 0)
        post = next(c for c in fake.calls if c[0] == "POST")
        self.assertTrue(post[1].endswith("/reviews/5/events"))
        self.assertEqual(json.loads(post[2]), {"event": "COMMENT", "body": "本文"})

    def test_指摘0件の本文だけのAPPROVEは送信できる(self):
        fake = FakeGH()
        fake.comments[5] = []
        rc, _, _ = self.run_with(fake, pr.cmd_submit, self.submit_args("APPROVE"))
        self.assertEqual(rc, 0)

    def test_submitのPOSTが失敗したら送信の成否が不明と伝える(self):
        fake = FakeGH()
        fake.events_fails = True
        with self.assertRaises(RuntimeError) as cm:
            self.run_with(fake, pr.cmd_submit, self.submit_args("COMMENT"))
        self.assertIn("review_id=5", cm.exception.progress)
        self.assertIn("成否が不明", cm.exception.progress)


class MainTest(unittest.TestCase):
    def run_main(self, argv):
        err = io.StringIO()
        with mock.patch.object(sys, "argv", ["x"] + argv), contextlib.redirect_stderr(err):
            rc = pr.main()
        return rc, err.getvalue()

    def test_入力ファイルが無ければ終了コード2(self):
        rc, _ = self.run_main(["create", "--repo", "o/r", "--pr", "1", "--input", "/nonexistent",
                               "--expect-head", "h"])
        self.assertEqual(rc, 2)

    def test_想定外の例外は終了コード1で何も作成していないと伝える(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "r.json")
            with open(p, "w", encoding="utf-8") as f:
                f.write('{"body":"b"}')
            with mock.patch.object(pr, "gh", side_effect=KeyError("boom")):
                rc, err = self.run_main(["create", "--repo", "o/r", "--pr", "1", "--input", p,
                                         "--expect-head", "h"])
        self.assertEqual(rc, 1)
        self.assertIn("何も作成していません", err)


if __name__ == "__main__":
    unittest.main()
