#!/usr/bin/env python3
"""pr_dashboard.py のテスト。 python3 -m unittest discover -s plugins/pr-dashboard/tests"""
import http.client
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import pr_dashboard as d  # noqa: E402


def node(**over):
    n = {
        "number": 1, "title": "t", "url": "https://github.com/o/r/pull/1", "isDraft": False,
        "updatedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "headRefName": "feat/x", "mergeable": "MERGEABLE",
        "repository": {"nameWithOwner": "o/r"}, "headRepository": {"nameWithOwner": "o/r"},
        "author": {"login": "me"}, "latestReviews": {"nodes": []},
        "totalCommentsCount": 0, "reviewDecision": None,
        "latestOpinionatedReviews": {"nodes": []}, "reviewRequests": {"totalCount": 0},
        "reviewThreads": {"totalCount": 0, "nodes": []}, "statusCheckRollup": None,
    }
    n.update(over)
    return n


def opinions(*states):
    return {"nodes": [{"state": s} for s in states]}


def rollup(state, runs=(), contexts=()):
    return {"state": state, "contexts": {
        "checkRunCountsByState": [{"state": s, "count": c} for s, c in runs],
        "statusContextCountsByState": [{"state": s, "count": c} for s, c in contexts]}}


class ReviewState(unittest.TestCase):
    def test_decision_wins(self):
        self.assertEqual(d.review_state(node(
            reviewDecision="REVIEW_REQUIRED",
            latestOpinionatedReviews=opinions("APPROVED"))), "review_required")
        self.assertEqual(d.review_state(node(
            reviewDecision="CHANGES_REQUESTED")), "changes_requested")

    def test_null_decision_uses_reviews(self):
        self.assertEqual(d.review_state(node(
            latestOpinionatedReviews=opinions("APPROVED"))), "approved")
        self.assertEqual(d.review_state(node(
            latestOpinionatedReviews=opinions("APPROVED", "CHANGES_REQUESTED"))),
            "changes_requested")

    def test_null_decision_uses_requests(self):
        self.assertEqual(d.review_state(node(reviewRequests={"totalCount": 2})), "review_required")
        self.assertEqual(d.review_state(node(
            latestOpinionatedReviews=opinions("DISMISSED"))), "none")
        self.assertEqual(d.review_state(node(latestOpinionatedReviews=None,
                                             reviewRequests=None)), "none")


    def test_comment_only_review(self):
        def by(login):
            return {"nodes": [{"state": "COMMENTED", "author": {"login": login}}]}
        self.assertEqual(d.review_state(node(latestReviews=by("bot"))), "commented")
        self.assertEqual(d.review_state(node(latestReviews=by("me"))), "none")


class CiStatus(unittest.TestCase):
    def test_states(self):
        for raw, want in (("SUCCESS", "success"), ("FAILURE", "failure"), ("ERROR", "failure"),
                          ("PENDING", "running"), ("EXPECTED", "running"), ("NEW", "unknown")):
            self.assertEqual(d.ci_status(node(statusCheckRollup=rollup(raw)))["state"], want)

    def test_no_ci(self):
        self.assertEqual(d.ci_status(node())["state"], "none")

    def test_counts(self):
        ci = d.ci_status(node(statusCheckRollup=rollup(
            "FAILURE", [("SUCCESS", 3), ("FAILURE", 1), ("IN_PROGRESS", 2)], [("ERROR", 1)])))
        self.assertEqual((ci["total"], ci["failed"], ci["running"]), (7, 2, 2))


class Lane(unittest.TestCase):
    def check(self, want, **over):
        self.assertEqual(d.normalize_pr(node(**over))["lane"], want)

    def test_lanes(self):
        self.check("idle")
        self.check("idle", reviewDecision="REVIEW_REQUIRED")
        self.check("waiting", reviewRequests={"totalCount": 1})
        self.check("stale", updatedAt="2020-01-01T00:00:00Z", mergeable="CONFLICTING")
        self.check("approved", reviewDecision="APPROVED")
        self.check("fix", reviewDecision="APPROVED", statusCheckRollup=rollup("FAILURE"))
        self.check("fix", reviewDecision="APPROVED", mergeable="CONFLICTING")
        self.check("fix", reviewDecision="CHANGES_REQUESTED")
        self.check("draft", isDraft=True, reviewDecision="CHANGES_REQUESTED")

    def test_unresolved(self):
        pr = d.normalize_pr(node(reviewThreads={
            "totalCount": 4, "nodes": [
                {"isResolved": True}, {"isResolved": False},
                {"isResolved": False, "comments": {"nodes": [{"state": "PENDING"}]}}]}))
        self.assertEqual((pr["unresolved"], pr["unresolved_more"]), (1, True))


def session(**over):
    raw = {"sessionId": "local_a-1", "title": "s", "isArchived": False, "lastActivityAt": 1}
    raw.update(over)
    return d.parse_session(raw)


def entry(**over):
    e = {"prNumber": 1, "repo": "o/r", "host": "github.com", "branch": "feat/x"}
    e.update(over)
    return e


REPOS = {"/o/r": "o/r", "/o/other": "o/other"}


class Linking(unittest.TestCase):
    pr = d.normalize_pr(node())

    def linked(self, **over):
        return d.is_linked(session(**over), self.pr, REPOS.get)

    def test_own(self):
        self.assertTrue(self.linked(prs=[entry(own=True)]))
        self.assertTrue(self.linked(prs=[entry(own=True, repo="O/R")]))
        self.assertTrue(self.linked(prs=[entry(own=True, unvouched=True)]))

    def test_other_pr(self):
        self.assertFalse(self.linked(prs=[entry(own=True, prNumber=2)]))
        self.assertFalse(self.linked(prs=[entry(own=True, repo="o/other")]))
        self.assertFalse(self.linked(prs=[entry(own=True, host="ghe.example.com")]))

    def test_only_read(self):
        # リリースノート作成やレビューなど、PR を読んだだけのセッション
        self.assertFalse(self.linked(prs=[entry()]))
        self.assertFalse(self.linked(prs=[entry(onlySeen=True)]))
        self.assertFalse(self.linked(prs=[entry(notOwnRead=True)],
                                     writtenBranches=["/o/r\0feat/x"]))

    def test_dismissed_or_inherited(self):
        self.assertFalse(self.linked(prs=[entry(own=True, dismissed=True)]))
        self.assertFalse(self.linked(prs=[entry(own=True, inherited=True)]))
        self.assertTrue(self.linked(prs=[entry(own=True, inherited=True)],
                                    writtenBranches=["/o/r\0feat/x"]))

    def test_written_branch_without_entry(self):
        self.assertTrue(self.linked(writtenBranches=["/o/r\0feat/x"]))
        self.assertFalse(self.linked(writtenBranches=["/o/r\0feat/y"]))

    def test_same_branch_name_in_other_repo(self):
        self.assertFalse(self.linked(writtenBranches=["/o/other\0feat/x"]))
        self.assertFalse(self.linked(writtenBranches=["/o/other\0feat/x"], prs=[entry()]))
        self.assertFalse(self.linked(branch="feat/x", cwd="/o/other"))

    def test_session_branch(self):
        self.assertTrue(self.linked(branch="feat/x", cwd="/o/r"))
        self.assertFalse(self.linked(branch="feat/x", cwd="/gone"))

    def test_worked_branch_needs_entry(self):
        self.assertTrue(self.linked(workedBranches=["feat/x"], prs=[entry()]))
        self.assertFalse(self.linked(workedBranches=["feat/x"]))
        self.assertFalse(self.linked(workedBranches=["feat/x"], prs=[entry(onlySeen=True)]))

    def test_gone_folder_falls_back_to_entry(self):
        self.assertTrue(self.linked(writtenBranches=["/gone\0feat/x"], prs=[entry()]))
        self.assertFalse(self.linked(writtenBranches=["/gone\0feat/x"]))

    def test_fork(self):
        pr = d.normalize_pr(node(headRepository={"nameWithOwner": "me/r"}))
        self.assertTrue(d.is_linked(session(writtenBranches=["/f\0feat/x"]), pr, {"/f": "me/r"}.get))
        # fork から出した PR に、base 側の同名ブランチの作業を紐づけない
        self.assertFalse(d.is_linked(session(writtenBranches=["/o/r\0feat/x"]), pr, REPOS.get))
        gone = d.normalize_pr(node(headRepository=None))
        self.assertFalse(d.is_linked(session(writtenBranches=["/x\0feat/x"]), gone, REPOS.get))

    def test_order(self):
        own = [entry(own=True)]
        ss = [session(sessionId="local_1", prs=own, isArchived=True, lastActivityAt=9),
              session(sessionId="local_2", prs=own, lastActivityAt=1),
              session(sessionId="local_3", prs=own, lastActivityAt=5),
              session(sessionId="local_4")]
        self.assertEqual([s["id"] for s in d.sessions_for(self.pr, ss, REPOS.get)],
                         ["local_3", "local_2", "local_1"])

    def test_remote_url(self):
        for url in ("git@github.com:O/r.git", "https://github.com/o/r", "https://github.com/o/r.git\n",
                    "ssh://git@github.com/o/r.git", "git@github.com-work:o/r.git",
                    "ssh://git@ssh.github.com:443/o/r.git", "https://x@github.com/o/r/"):
            self.assertEqual(d.parse_remote(url), "o/r", url)
        for url in ("", "git@gitlab.com:o/r.git", "https://evilgithub.com/o/r"):
            self.assertIsNone(d.parse_remote(url), url)


class LoadSessions(unittest.TestCase):
    def test_broken_files_are_skipped(self):
        with tempfile.TemporaryDirectory() as root:
            for name, body in (("local_1.json", '{"sessionId": "local_1"}'), ("local_2.json", "{"),
                               ("local_3.json", "[]"), ("local_4.json", '{"sessionId": "x;y"}'),
                               ("local_5.json", '{"sessionId": "local_5", "prs": {}, "branch": 3,'
                                                ' "writtenBranches": [1, "nosep"]}'),
                               ("other.json", '{"sessionId": "local_9"}')):
                with open(os.path.join(root, name), "w") as f:
                    f.write(body)
            self.assertEqual(sorted(s["id"] for s in d.load_sessions(root)), ["local_1", "local_5"])

    def test_missing_dir(self):
        self.assertEqual(d.load_sessions("/nonexistent"), [])


class Fetch(unittest.TestCase):
    @staticmethod
    def page(nodes, cursor=None):
        return {"nodes": nodes, "pageInfo": {"hasNextPage": bool(cursor), "endCursor": cursor}}

    def test_pages_and_duplicates(self):
        n2 = node(number=2, url="https://github.com/o/r/pull/2")
        pages = {None: (self.page([node()], "c"), False), "c": (self.page([node(), n2]), False)}
        prs, partial = d.fetch_prs(pages.get)
        self.assertEqual(([p["number"] for p in prs], partial), ([1, 2], False))

    def test_empty(self):
        self.assertEqual(d.fetch_prs(lambda c: (self.page([]), False)), ([], False))

    def test_partial(self):
        prs, partial = d.fetch_prs(lambda c: (self.page([node(), None]), True))
        self.assertEqual((len(prs), partial), (1, True))

    def test_error_kinds(self):
        for code, err, want in (
                (4, "", "auth"), (1, "gh: Bad credentials (HTTP 401)", "auth"),
                (1, "error connecting to api.github.com", "offline"),
                (1, 'Post "https://api.github.com/graphql": tls: failed to verify', "offline"),
                (1, "API rate limit exceeded", "rate_limit"), (1, "?", "other")):
            self.assertEqual(d.classify_gh_error(code, err), want)

    def run_fake_gh(self, script):
        with tempfile.TemporaryDirectory() as root:
            gh = os.path.join(root, "gh")
            with open(gh, "w") as f:
                f.write("#!/bin/sh\n" + script)
            os.chmod(gh, 0o755)
            with mock.patch.dict(os.environ, PR_DASH_GH=gh):
                return d.fetch_prs()

    def test_gh_process(self):
        body = json.dumps({"data": {"search": self.page([node()])}})
        self.assertEqual(len(self.run_fake_gh("echo '%s'" % body)[0]), 1)
        self.assertEqual(self.run_fake_gh("echo '%s'; exit 1" % body)[1], True)
        for script, want in (("exit 4", "auth"), ("echo '{\"data\":null}'; exit 1", "other"),
                             ("echo not-json", "other")):
            with self.assertRaises(d.GhError) as e:
                self.run_fake_gh(script)
            self.assertEqual(e.exception.kind, want)

    def test_gh_missing(self):
        with mock.patch.dict(os.environ, PR_DASH_GH="/nonexistent/gh"):
            with self.assertRaises(d.GhError) as e:
                d.fetch_prs()
        self.assertEqual(e.exception.kind, "gh_missing")


class Cache(unittest.TestCase):
    def settle(self, cache, **kw):
        cache.snapshot(**kw)
        for _ in range(200):
            snap = cache.snapshot()
            if not snap["refreshing"]:
                return snap
            time.sleep(0.01)
        self.fail("refresh did not finish")

    def test_error_keeps_previous_list(self):
        fetch = mock.Mock(side_effect=[(["pr"], False), d.GhError("offline"), KeyError("x")])
        cache = d.PrCache(fetch)
        with mock.patch.object(d, "MIN_REFRESH_SEC", 0):
            self.assertEqual(self.settle(cache)["prs"], ["pr"])
            for kind in ("offline", "other"):
                snap = self.settle(cache, force=True)
                self.assertEqual((snap["prs"], snap["error"]["kind"]), (["pr"], kind))

    def test_not_refetched_while_fresh(self):
        fetch = mock.Mock(return_value=([], False))
        cache = d.PrCache(fetch)
        self.settle(cache)
        self.settle(cache, force=True)   # 最短間隔の内側
        self.assertEqual(fetch.call_count, 1)


class Launch(unittest.TestCase):
    def launch(self, running, force=False, in_use=False):
        answers = [running, None]
        with mock.patch.object(d, "running_version", side_effect=answers), \
                mock.patch.object(d, "VERSION", "0.10.0"), \
                mock.patch.object(d, "port_in_use", return_value=in_use), \
                mock.patch.object(d, "ask") as ask, \
                mock.patch.object(d, "open_window") as window, \
                mock.patch.object(d.subprocess, "Popen") as popen:
            d.launch(force)
        spawned = popen.call_args[0][0][2:] if popen.called else None
        return spawned, ask.called, window.called

    def test_launch(self):
        self.assertEqual(self.launch(None), (["--open"], False, False))
        self.assertEqual(self.launch(None, in_use=True), (None, False, False))
        self.assertEqual(self.launch("0.10.0"), (None, False, False))
        self.assertEqual(self.launch("0.11.0"), (None, False, False))
        self.assertEqual(self.launch("0.10.0", True), (None, False, True))
        self.assertEqual(self.launch("0.9.0"), ([], True, False))


class Http(unittest.TestCase):
    def setUp(self):
        self.server = d.Server(("127.0.0.1", 0), d.Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def req(self, method, path, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        self.addCleanup(c.close)
        c.request(method, path, headers=headers or {})
        r = c.getresponse()
        return r.status, r.read().decode("utf-8")

    def test_pages(self):
        for path in ("/", "/app.js", "/style.css", "/health"):
            self.assertEqual(self.req("GET", path)[0], 200, path)
        for path in ("/../pr_dashboard.py", "/pr_dashboard.py"):
            self.assertEqual(self.req("GET", path)[0], 404, path)

    def test_foreign_host(self):
        for host in ("evil.example", "evil.example:%d" % self.port):
            self.assertEqual(self.req("GET", "/api/prs", {"Host": host})[0], 403)

    def test_api(self):
        pr = d.normalize_pr(node())
        snap = {"prs": [pr], "partial": False, "fetched_at": 1, "error": None, "refreshing": False}
        with mock.patch.object(d.CACHE, "snapshot", return_value=snap), \
                mock.patch.object(d, "load_sessions", return_value=[session(prs=[entry(own=True)])]):
            status, body = self.req("GET", "/api/prs")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["prs"][0]["sessions"],
                         [{"id": "local_a-1", "title": "s", "archived": False}])

    def test_broken_surrogate_in_title(self):
        snap = {"prs": [d.normalize_pr(node())]}
        bad = session(title="x\ud83d", prs=[entry(own=True)])
        with mock.patch.object(d.CACHE, "snapshot", return_value=snap), \
                mock.patch.object(d, "load_sessions", return_value=[bad]):
            self.assertEqual(self.req("GET", "/api/prs")[0], 200)

    def test_archived_session_is_not_opened(self):
        with mock.patch.object(d, "load_sessions", return_value=[session(isArchived=True)]), \
                mock.patch.object(d, "open_session") as opened:
            self.assertEqual(self.req("POST", "/api/sessions/local_a-1/open",
                                      {"X-PR-Dashboard": "1"})[0], 403)
            opened.assert_not_called()

    def test_quit_needs_header(self):
        self.assertEqual(self.req("POST", "/api/quit")[0], 403)
        self.assertEqual(self.req("GET", "/health")[0], 200)

    def test_open_is_whitelisted(self):
        head = {"X-PR-Dashboard": "1"}
        with mock.patch.object(d, "load_sessions", return_value=[session()]), \
                mock.patch.object(d, "open_session", return_value=True) as opened:
            self.assertEqual(self.req("POST", "/api/sessions/local_a-1/open")[0], 403)
            self.assertEqual(self.req("POST", "/api/sessions/local_zzz/open", head)[0], 403)
            self.assertEqual(self.req("POST", "/api/sessions/last/open", head)[0], 404)
            self.assertEqual(self.req("GET", "/api/sessions/local_a-1/open", head)[0], 404)
            opened.assert_not_called()
            self.assertEqual(self.req("POST", "/api/sessions/local_a-1/open", head)[0], 200)
            opened.assert_called_once_with("local_a-1")

    def test_open_command(self):
        with mock.patch.object(d.subprocess, "run") as run:
            run.return_value.returncode = 0
            d.open_session("local_a-1")
        self.assertEqual(run.call_args[0][0],
                         ["/usr/bin/open", "claude://code/continue?session=local_a-1"])


if __name__ == "__main__":
    unittest.main()
