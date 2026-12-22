#!/usr/bin/env python3
"""GitHub のイベントとの連動(hook.py、notifications.py、再取得)のテスト。"""
import contextlib
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
import hook  # noqa: E402
import notifications as n  # noqa: E402
import pr_dashboard as d  # noqa: E402


def bash(command, event="PostToolUse"):
    return {"hook_event_name": event, "tool_name": "Bash", "tool_input": {"command": command}}


class HookFilter(unittest.TestCase):
    def test_changes(self):
        for command in ("git push", "git -C /a/b push -u origin x", "cd a && git push",
                        "git add . && git commit -m x && git push 2>&1 | tail -1",
                        "git \\\n push",
                        "gh pr create --draft", "gh pr edit 1 --add-reviewer a", "gh pr merge",
                        "gh -R o/r pr ready 1", "gh pr review 1 --approve", "gh run rerun 1",
                        "gh api -X POST repos/o/r/pulls/1/comments",
                        "gh api repos/o/r/pulls/1 --method=PATCH",
                        "gh api repos/o/r/issues/1/comments -f body=x",
                        "gh api repos/o/r/issues/1/comments -fbody=x",
                        "gh api repos/o/r/pulls -F draft=true", "gh api x --field a=b",
                        "gh api x --raw-field=a=b", "gh api x --input - <<'E'\n{}\nE",
                        "gh api 'repos/o/r/x?a=1&b=2' -X POST", "gh api \"x?a=1&b=2\" -XDELETE",
                        "gh api graphql -f query='\nmutation { x }'",
                        # レビュアー、アサイン、ラベル、下書き
                        "gh pr edit 1 --remove-reviewer example-org/team",
                        "gh pr -R o/r edit 1 --add-assignee @me", "gh --repo=o/r pr ready 1 --undo",
                        "gh issue edit 1 --add-label dependencies", "gh issue close 1",
                        "gh api --method DELETE repos/o/r/pulls/1/requested_reviewers -f 'reviewers[]=a'",
                        "gh api repos/o/r/pulls/1/requested_reviewers -f 'reviewers[]=a'",
                        "gh api repos/o/r/pulls/1/reviews/2/dismissals -X PUT -f message='a b'",
                        # 下書きのレビュー
                        "gh api repos/o/r/pulls/1/reviews --input review.json",
                        "gh api -X POST repos/o/r/pulls/1/reviews/2/events -f event=COMMENT",
                        "gh api -X DELETE repos/o/r/pulls/1/reviews/2",
                        "python3 ~/a/post_pending_review.py --repo o/r --pr 1 --input x.json",
                        "python3 \"$HOME/a/post_pending_review.py\" --pr 1",
                        "python3 a/post_pending_review.py --dry-run && python3 a/post_pending_review.py",
                        "gh workflow run ci.yml", "gh run delete 1", "gh stack submit",
                        "gh auth switch", "gh repo sync o/r",
                        # 呼び出し方
                        "/opt/homebrew/bin/gh pr edit 1 --add-reviewer a", "env A=1 gh pr ready",
                        "bash -c 'git push'", "bash -c 'gh api x -X POST'", "x=$(gh pr create)",
                        "git -C \"/a b\" push", "git -c a.b=c --no-pager push", "git subtree push -P a",
                        "for i in 1 2; do gh pr edit $i --add-reviewer a; done",
                        # gh api graphql の書き方
                        "Q='mutation { x }'; gh api graphql -f query=\"$Q\"",
                        "gh api graphql -F query=@q.graphql", "gh api graphql --input q.json",
                        "cat > q <<'E'\nmutation { x }\nE\ngh api graphql -F query=@q",
                        "gh api graphql -f query=\"$(cat <<'E'\nmutation { x(a: \"b\") }\nE\n)\"",
                        "gh api graphql -Fquery=@q", "gh api graphql --field=query=@q",
                        # 引用符
                        "gh api \"repos/o/r/pulls/1\" -X PATCH -f title=\"a\"",
                        "gh api 'repos/o/r/pulls/1' -X PATCH -f 'state=closed'",
                        "gh api \"repos/$R/issues/1/comments\" -f body=\"$B\"",
                        "gh api -H \"Accept:x\" --method \"POST\" \"repos/o/r/x\"",
                        "gh api repos/o/r/pulls/$(gh pr view --json number | jq .number)/x -f a=b",
                        "gh api x 2>&1 -X POST", "x=\"$(gh api x -X POST)\"",
                        "git -c user.name=\"A B\" push", "git -C . -c a=\"b\" push",
                        "git -C \"$D\"/sub push", "git --git-dir=\"/a b\" push", "git -C /a\\ b push",
                        "git -C $(git rev-parse --show-toplevel) push", "gh -R \"$O\"/r pr merge 1",
                        "git subtree --prefix=a push", "gh --hostname h pr create",
                        "cat <<E\nit's\nE\ngit push",
                        "cat <<E\nit's\nE\ngh api 'repos/o/r/issues/1/comments' -F body=@b",
                        "# don't\ngh api -H 'Accept: x' repos/o/r/pulls/1 -X PATCH",
                        "gh api x --jq '.a | .b' -X PATCH", "gh api x -X GET; gh api y -X POST"):
            self.assertTrue(hook.should_refresh(bash(command)), command)
            self.assertTrue(hook.should_refresh(bash(command, "PostToolUseFailure")), command)

    def test_other_commands(self):
        for command in ("git status", "git pull", "git stash list; echo push", "gh pr view 1",
                        "gh pr list", "gh pr checks", "gh run watch", "gh api repos/o/r/pulls",
                        "gh api graphql -f query='query { x }'", "ls", "",
                        "git stash push -m x", "git commit -m 'fix push'", "git log --grep push",
                        "git fetch && git rebase origin/main", "gh pr diff 1", "gh pr checkout 1",
                        "gh issue view 1", "gh issue list", "gh run view 1", "gh run list",
                        "gh workflow list", "gh label list", "gh auth status", "gh stack view",
                        "python3 a/post_pending_review.py --pr 1 \\\n --dry-run",
                        "python3 tests/test_post_pending_review.py", "cat a/post_pending_review.py",
                        "gh api repos/o/r/pulls/1/reviews", "gh repo view", "gh search prs --review-requested=@me",
                        "gh api -X GET search/issues -f q=x", "gh api --method get x -F a=1",
                        "gh api x | cut -f1", "gh api x > a; rm -f a", "gh api x && curl -X POST y",
                        "gh api x --jq '.a | select(.b == \" -f \")'",
                        "gh api graphql -F query=@q <<'E'\nquery { x }\nE"):
            self.assertFalse(hook.should_refresh(bash(command)), command)

    def test_prompt(self):
        def prompt(text):
            return hook.should_refresh({"hook_event_name": "UserPromptSubmit", "prompt": text})
        self.assertTrue(prompt('<ci-monitor-event>"Auto-fix pull requests" detected'))
        self.assertFalse(prompt("<ci-monitor-event> とは何ですか".join(["これ: ", ""])))
        self.assertFalse(prompt("git push して"))

    def test_mcp(self):
        self.assertTrue(hook.should_refresh({
            "hook_event_name": "PostToolUse", "tool_name": "mcp__x__create_pull_request"}))
        self.assertFalse(hook.should_refresh({"hook_event_name": "PreToolUse",
                                              "tool_name": "mcp__x__create_pull_request"}))

    def test_other_shells(self):
        for tool in ("Monitor", "mcp__terminal__run_in_terminal", "mcp__x__start_process"):
            for command, expected in (("git push", True), ("git status", False)):
                self.assertEqual(hook.should_refresh(dict(bash(command), tool_name=tool)), expected)

    def test_long_command(self):
        started = time.monotonic()
        for text in ("git " + "-a " * 20000, "gh api " + "\"' " * 20000, "gh api x '" + "a\\" * 20000,
                     "gh " + "-R a " * 20000, "git " + "-C " * 20000, "gh pr " + "-R " * 20000,
                     "\\\"" * 20000, "$(" * 20000, "gh api x \"" + "'\" " * 20000, "gh api graphql " * 2000):
            hook.should_refresh(bash(text))
        self.assertLess(time.monotonic() - started, 3)


class HookProcess(unittest.TestCase):
    def run_hook(self, stdin, port="1"):
        started = time.monotonic()
        p = subprocess.run([sys.executable, os.path.join(ROOT, "hook.py")], input=stdin,
                           capture_output=True, env=dict(os.environ, PR_DASH_PORT=port))
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, b"", b""))
        return time.monotonic() - started

    def test_always_silent(self):
        push = json.dumps(bash("git push")).encode()
        for stdin in (push, b"", b"{", b"[]", b"null", b"{}", b"\xff", json.dumps(bash(None)).encode()):
            self.run_hook(stdin)
        for port in ("x", "99999", "-1"):
            self.run_hook(push, port)

    def serve(self, reply):
        server = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(server.close)
        got = []

        def accept():
            with contextlib.suppress(OSError):
                conn, _ = server.accept()
                got.append(conn.recv(65536))
                if reply:
                    conn.sendall(reply)
                    conn.close()
                else:
                    got.append(conn)   # 応答しないまま、つないでおく
        thread = threading.Thread(target=accept, daemon=True)
        thread.start()
        return str(server.getsockname()[1]), got, thread

    def test_sends_no_content(self):
        port, got, thread = self.serve(b"HTTP/1.1 404 x\r\nContent-Length: 0\r\n\r\n")
        self.run_hook(json.dumps(bash("git push origin SECRET")).encode(), port)
        thread.join(5)
        self.assertTrue(got[0].startswith(b"POST /api/refresh HTTP/1.1\r\n"))
        self.assertTrue(got[0].endswith(b"\r\n\r\n"))
        self.assertNotIn(b"SECRET", got[0])

    def test_unresponsive_server(self):
        port, got, _ = self.serve(None)
        self.assertLess(self.run_hook(json.dumps(bash("git push")).encode(), port), 3)
        got[1].close()


class HooksJson(unittest.TestCase):
    def test_shell_form(self):
        """args を知らない版の Claude Code でも、フックが余計な出力をしないようにする。"""
        with open(os.path.join(ROOT, "hooks", "hooks.json"), encoding="utf-8") as f:
            hooks = json.load(f)["hooks"]
        handlers = [h for groups in hooks.values() for g in groups for h in g["hooks"]]
        self.assertFalse([h for h in handlers if "args" in h])
        commands = [h["command"] for h in handlers if "hook.py" in h["command"]]
        self.assertEqual(commands, ['/usr/bin/env python3 "${CLAUDE_PLUGIN_ROOT}/hook.py"'] * 11)
        p = subprocess.run(["/bin/sh", "-c", commands[0]], input=b"{}", capture_output=True,
                           env=dict(os.environ, CLAUDE_PLUGIN_ROOT=ROOT))
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, b"", b""))

    def test_tools(self):
        with open(os.path.join(ROOT, "hooks", "hooks.json"), encoding="utf-8") as f:
            hooks = json.load(f)["hooks"]
        self.assertEqual(hooks["PostToolUse"], hooks["PostToolUseFailure"])
        shells, tools = [re.compile(g["matcher"]) for g in hooks["PostToolUse"][1:]]
        for name in ("create_pull_request", "update_pull_request", "update_pull_request_branch",
                     "update_pull_request_draft_state", "merge_pull_request",
                     "pull_request_review_write", "request_copilot_review",
                     "add_comment_to_pending_review", "create_pending_pull_request_review",
                     "submit_pending_pull_request_review", "delete_pending_pull_request_review",
                     "request_pull_request_reviewers", "resolve_review_thread", "issue_write",
                     "update_issue", "update_issue_assignees", "update_issue_labels",
                     "add_issue_comment", "actions_run_trigger", "push_files"):
            for server in ("github", "2851d491-5161", "plugin_engineering_github"):
                self.assertTrue(tools.search("mcp__%s__%s" % (server, name)), name)
        for name in ("pull_request_read", "list_pull_requests", "search_pull_requests", "issue_read",
                     "list_issues", "get_file_contents", "actions_list", "get_job_logs",
                     "update_issue_type", "get_status"):
            self.assertFalse(tools.search("mcp__github__" + name), name)
        self.assertTrue(tools.search("mcp__ccd_pr__set_auto_merge"))
        self.assertFalse(tools.search("create_pull_request"))
        for name, expected in (("Monitor", True), ("mcp__terminal__run_in_terminal", True),
                               ("mcp__terminal__read_terminal", False)):
            self.assertEqual(bool(shells.search(name)), expected, name)

    def test_async(self):
        with open(os.path.join(ROOT, "hooks", "hooks.json"), encoding="utf-8") as f:
            hooks = json.load(f)["hooks"]
        for event, groups in hooks.items():
            for group in groups:
                for handler in group["hooks"]:
                    self.assertIs(handler["async"], True, event)


class Poke(unittest.TestCase):
    def setUp(self):
        for key, value in (("POKE_MIN_SEC", 0.05), ("POKE_AGAIN_SEC", 0.3)):
            patch = mock.patch.object(d, key, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.running = self.most = self.count = 0
        self.gate = threading.Event()
        self.gate.set()
        self.cache = d.PrCache(self.fetch, fetch_merged=lambda: {
            "viewer": "me", "nodes": [], "partial": False, "at": 0})

    def fetch(self):
        self.running += 1
        self.most = max(self.most, self.running)
        self.gate.wait(5)
        self.running -= 1
        self.count += 1
        return {}, {"author": "offline"}

    def idle(self):
        for _ in range(500):
            with self.cache._lock:
                if not self.cache._poking and not self.cache._running:
                    return
            time.sleep(0.01)
        self.fail("取得が終わらない")

    def test_twice(self):
        self.cache.poke()
        self.idle()
        self.assertEqual(self.count, 2)   # すぐ1回と、反映を待って1回

    def test_burst(self):
        for _ in range(50):
            self.cache.poke()
        self.idle()
        self.assertLessEqual(self.count, 3)
        self.assertEqual(self.most, 1)

    def test_during_fetch(self):
        self.gate.clear()
        self.cache.snapshot()   # 画面からの取得の最中
        self.cache.poke()
        time.sleep(0.05)
        self.assertEqual(self.most, 1)
        self.gate.set()
        self.idle()
        self.assertEqual(self.most, 1)
        self.assertGreaterEqual(self.count, 2)   # 知らせのあとに、取得し直している

    def test_again_after_idle(self):
        self.cache.poke()
        self.idle()
        self.cache.poke()
        self.idle()
        self.assertEqual(self.count, 4)

    def test_after_display(self):
        self.cache.snapshot()
        self.idle()
        self.cache.snapshot()
        self.idle()
        self.assertEqual(self.count, 1)
        self.cache.poke()
        self.idle()
        self.assertEqual(self.count, 3)

    def test_first_display_after_poke(self):
        self.cache.poke()   # 画面を開く前のイベント
        self.idle()
        for _ in range(2):
            self.cache.snapshot()
            self.idle()
        self.assertEqual(self.count, 3)   # 最初の表示でだけ、取得し直す


    def test_back(self):
        def back():
            self.cache.snapshot(back=True)
            self.idle()
            return self.count
        self.assertEqual(back(), 1)
        self.assertEqual(back(), 1)   # 取得したばかり
        with mock.patch.object(d, "BACK_MIN_SEC", 0):
            self.assertEqual(back(), 2)
            self.cache.snapshot()   # 画面が定期的に読むだけでは、取得しない
            self.idle()
            self.assertEqual(self.count, 2)

    def test_stale_without_fetch(self):
        """取得し直さなくても、30日たった PR は自分の作業から外れる。"""
        pr = dict.fromkeys(("url", "conflict", "answered", "unresolved", "has_reviewer", "my_review", "pending"))
        pr.update(updated_at=d.datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
                  relations=["author"], draft=True, review="none", ci={"state": "none"})
        self.cache._prs, self.cache._shown = [d.classify(pr)], True
        self.assertEqual(self.cache.snapshot()["prs"][0]["turn"], "me")
        with mock.patch.object(d, "STALE_DAYS", -1):
            self.assertEqual(self.cache.snapshot()["prs"][0]["turn"], "other")
        self.assertEqual(self.count, 0)

    def test_back_during_fetch(self):
        with mock.patch.object(d, "BACK_MIN_SEC", 0):
            self.gate.clear()
            for _ in range(5):   # 複数の画面や、重なったイベント
                self.cache.snapshot(back=True)
            self.gate.set()
            self.idle()
        self.assertEqual((self.count, self.most), (1, 1))


class Endpoint(unittest.TestCase):
    def test_back(self):
        server = d.Server(("127.0.0.1", 0), d.Handler)
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        empty = {"prs": None, "problems": [], "error": None}
        with mock.patch.object(d.CACHE, "snapshot", return_value=empty) as snapshot:
            for query, header in (("?back=1", "1"), ("", "1"), ("?back=1", "0")):
                conn = d.http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                self.addCleanup(conn.close)
                conn.request("GET", "/api/prs" + query, headers={"X-PR-Dashboard": header})
                self.assertEqual(conn.getresponse().status, 200)
        self.assertEqual(snapshot.call_args_list, [mock.call(force=False, back=True),
                                                   mock.call(force=False, back=False)])

    def test_refresh(self):
        server = d.Server(("127.0.0.1", 0), d.Handler)
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def req(method, **headers):
            conn = d.http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            self.addCleanup(conn.close)
            conn.request(method, "/api/refresh",
                         headers={k.replace("_", "-"): v for k, v in headers.items()})
            return conn.getresponse().status

        with mock.patch.object(d.CACHE, "poke") as poke:
            self.assertEqual(req("POST"), 403)
            self.assertEqual(req("POST", X_PR_Dashboard="1", Host="evil.example"), 403)
            self.assertEqual(req("GET", X_PR_Dashboard="1"), 404)
            poke.assert_not_called()
            self.assertEqual(req("POST", X_PR_Dashboard="1"), 202)
            poke.assert_called_once_with()


def note(id_, minute, reason="review_requested", type_="PullRequest", number=None):
    number = number or id_
    return {"id": str(id_), "reason": reason, "updated_at": "2026-01-01T00:%02d:00Z" % minute,
            "subject": {"type": type_, "title": "t%s" % id_,
                        "url": "https://api.github.com/repos/o/r/pulls/%s" % number
                        if type_ == "PullRequest" else None}}


class FakeGitHub:
    def __init__(self):
        self.answers, self.bots, self.calls = [], set(), []

    def get(self, path, etag):
        self.calls.append((path, etag))
        if path == n.PATH:
            answer = self.answers.pop(0)
            return answer if isinstance(answer, tuple) else (
                200, {"etag": "e%d" % len(self.calls), "x-poll-interval": "60"},
                json.dumps(answer))
        number = path.rsplit("/", 1)[1]
        if number == "404":
            return 404, {}, "{}"
        kind = "Bot" if number in self.bots else "User"
        return 200, {}, json.dumps({"user": {"type": kind}})


class Watch(unittest.TestCase):
    def setUp(self):
        self.gh, self.shown = FakeGitHub(), []
        self.changed = mock.Mock()

    def watcher(self):
        return n.Watcher(self.gh.get, self.changed, lambda *row: self.shown.append(row))

    def run_polls(self, *answers, w=None):
        self.gh.answers = list(answers)
        w = w or self.watcher()
        return [w.poll() for _ in answers]

    def titles(self):
        return [row[2] for row in self.shown]

    def test_existing_is_silent(self):
        old = [note(i, i) for i in range(1, 40)]
        self.run_polls(old, old)
        self.run_polls(old)   # 再起動
        self.assertEqual(self.shown, [])
        self.changed.assert_not_called()

    def test_new_thread_once(self):
        new = [note(2, 5), note(1, 1)]
        self.run_polls([note(1, 1)], new, new)
        self.assertEqual(self.shown, [("レビュー担当の PR に動きがあります", "o/r #2", "t2",
                                       "https://github.com/o/r/pull/2")])
        self.assertEqual(self.changed.call_count, 1)
        self.run_polls(new)   # 再起動
        self.assertEqual(len(self.shown), 1)

    def test_updated_thread(self):
        self.run_polls([note(1, 1, "author")], [note(1, 9, "author")])
        self.assertEqual(self.titles(), ["t1"])

    def test_first_after_empty(self):
        self.run_polls([], [note(1, 1)])
        self.assertEqual(self.titles(), ["t1"])

    def test_old_thread_surfaces(self):
        """既読にした通知が消えて、古い通知が1ページ目に上がってきても、新着ではない。"""
        self.run_polls([note(2, 30)], [note(1, 1)])
        self.assertEqual(self.shown, [])

    def test_late_arrival(self):
        self.run_polls([note(2, 30)], [note(2, 30), note(3, 28)])
        self.assertEqual(self.titles(), ["t3"])

    def test_bots_are_not_shown(self):
        self.gh.bots = {"2", "3"}
        self.run_polls([note(1, 1)], [note(2, 5), note(3, 5), note(4, 5, "assign")])
        self.assertEqual(self.titles(), ["t4"])
        self.assertEqual(self.changed.call_count, 1)

    def test_bot_check_is_cached(self):
        self.gh.bots = {"1"}
        self.run_polls([], [note(1, 1)], [note(1, 2)])
        self.assertEqual([p for p, _ in self.gh.calls].count("repos/o/r/pulls/1"), 1)

    def test_unknown_author_is_shown(self):
        self.run_polls([], [note(1, 1, number=404)])
        self.assertEqual(self.titles(), ["t1"])

    def test_bot_check_stops_after_failure(self):
        w = self.watcher()
        self.run_polls([], [note(1, 1, number=404), note(2, 2), note(3, 3)], w=w)
        self.assertEqual([p for p, _ in self.gh.calls if p != n.PATH], ["repos/o/r/pulls/404"])
        self.assertEqual(self.titles(), ["t1", "t2", "t3"])
        self.gh.bots = {"2"}   # 次の回では、また問い合わせる
        self.run_polls([note(2, 9)], w=w)
        self.assertEqual(self.gh.calls[-1][0], "repos/o/r/pulls/2")
        self.assertEqual(len(self.shown), 3)

    def test_many_are_summarized(self):
        self.run_polls([], [note(i, i) for i in range(1, 6)])
        self.assertEqual(self.shown, [("5 件の PR に動きがあります", "",
                                       "o/r #1、o/r #2、o/r #3、o/r #4、o/r #5", None)])

    def test_url_must_be_a_pull_request(self):
        api = "https://api.github.com/repos/"
        for url in ("https://evil.example/repos/o/r/pulls/2", api + "o/r/pulls/2/x",
                    api + "o/r?/pulls/2", api + "あ/r/pulls/2"):
            bad = note(2, 5)
            bad["subject"]["url"] = url
            self.run_polls([], [bad])
        self.assertEqual(self.shown, [])

    def test_reasons(self):
        self.run_polls([], [note(1, 1, "subscribed"), note(2, 1, "state_change")])
        self.assertEqual((self.shown, self.changed.call_count), ([], 1))
        self.run_polls([], [note(1, 1, "ci_activity", "CheckSuite")])
        self.assertEqual((self.shown, self.changed.call_count), ([], 2))
        self.run_polls([], [note(1, 1, "subscribed", "Release"), note(2, 1, "mention", "Issue")])
        self.assertEqual((self.shown, self.changed.call_count), ([], 2))
        self.run_polls([], [note(1, 1, "approval_requested", "WorkflowRun")])   # 知らない種類
        self.assertEqual((self.shown, self.changed.call_count), ([], 3))

    def test_etag(self):
        self.assertEqual(self.run_polls([], (304, {"x-poll-interval": "120"}, ""), []),
                         [60, 120, 60])
        self.assertEqual([e for _, e in self.gh.calls], [None, "e1", "e1"])

    def test_offline(self):
        """起動時にオフラインでも、つながって最初の通知は既存のものとして扱う。"""
        down = (None, {}, "")
        self.assertEqual(self.run_polls(down, down, [note(1, 1)]), [60, 60, 60])
        self.assertEqual(self.shown, [])

    def test_errors_back_off(self):
        w = self.watcher()
        self.assertEqual(self.run_polls(*[(500, {}, "")] * 5, w=w), [120, 240, 480, 900, 900])
        self.assertEqual(self.run_polls([], (502, {}, ""), w=w), [60, 120])

    def test_rate_limit(self):
        self.assertEqual(self.run_polls((403, {"retry-after": "300"}, "")), [300])
        reset = {"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(int(time.time()) + 600)}
        self.assertAlmostEqual(self.run_polls((403, reset, ""))[0], 600, delta=5)
        self.assertEqual(self.run_polls((429, {"retry-after": "999999"}, "")), [3600])

    def test_broken_answer_does_not_stop(self):
        waits = []

        def sleep(sec):
            waits.append(sec)
            if len(waits) == 2:
                raise SystemExit
        self.gh.answers = [(200, {}, "<html>"), []]
        with mock.patch.object(n.time, "sleep", sleep), self.assertRaises(SystemExit):
            self.watcher()._run()
        self.assertEqual(waits, [900, 60])


class Gh(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(n.parse_response(b"HTTP/2.0 304 Not Modified\r\nEtag: \"x\"\r\n\r\n"),
                         (304, {"etag": '"x"'}, ""))
        self.assertEqual(n.parse_response(b"HTTP/2.0 200 OK\r\nA: b:c\r\n\r\n[]\n\n[]"),
                         (200, {"a": "b:c"}, "[]\n\n[]"))
        for raw in (b"", b"{}", b"\xff"):
            self.assertIsNone(n.parse_response(raw)[0])

    def test_read_only(self):
        with mock.patch.object(n.subprocess, "run") as run:
            run.return_value.stdout = b""
            n.gh_get("gh", {}, n.PATH, 'W/"x"')
        self.assertEqual(run.call_args[0][0], [
            "gh", "api", "-i", "--hostname", "github.com", "--method", "GET",
            "/notifications?per_page=50", "-H", 'If-None-Match: W/"x"'])

    def test_failures(self):
        for error in (FileNotFoundError(), subprocess.TimeoutExpired("gh", 1)):
            with mock.patch.object(n.subprocess, "run", side_effect=error):
                self.assertIsNone(n.gh_get("gh", {}, n.PATH)[0])
        with mock.patch.object(d, "find_gh", return_value=None):
            self.assertIsNone(d.gh_get(n.PATH, None)[0])


class Alerts(unittest.TestCase):
    URL = "https://github.com/o/r/pull/1"

    def test_contents(self):
        alerts = n.Alerts()
        alerts.add("固定", "o/r #1", "<b>\n‮\x00" + "x" * 500, self.URL)
        alerts.add("まとめ", "", "o/r #1", None)
        one, many = alerts.list()
        self.assertEqual((one["title"], one["url"]), ("固定", self.URL))
        where, text = one["body"].split("\n")
        self.assertEqual((where, text[:3], len(text)), ("o/r #1", "<b>", 120))
        self.assertTrue(text.isprintable())
        self.assertEqual((many["body"], many["url"]), ("o/r #1", None))

    def test_ids(self):
        """id は時刻で、同じ時刻や、時計が戻ったときも増える。"""
        alerts = n.Alerts()
        for now in (100, 100, 50, 200):
            with mock.patch.object(n.time, "time", return_value=now):
                alerts.add("t", "", "x", None)
        self.assertEqual([a["id"] for a in alerts.list()], [100000, 100001, 100002, 200000])

    def test_only_recent(self):
        alerts = n.Alerts()
        for i in range(n.MAX_ALERTS + 5):
            alerts.add(str(i), "", "x", None)
        self.assertEqual([a["title"] for a in alerts.list()][::n.MAX_ALERTS - 1],
                         ["5", str(n.MAX_ALERTS + 4)])



if __name__ == "__main__":
    unittest.main()
