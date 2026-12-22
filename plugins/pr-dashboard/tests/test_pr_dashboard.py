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


NO_PRS = {"viewer": "me", "nodes": [], "partial": False, "at": 0}


def new_cache(fetch, fetch_pending=None, fetch_merged=lambda: NO_PRS, fetch_notion=lambda ids: {}):
    """gh を呼ばない PrCache。"""
    return d.PrCache(fetch, fetch_pending, fetch_merged, fetch_notion)


def days_ago(days):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - days * 86400))


def own(raw):
    return d.normalize_pr(raw, "me", {"author"})


def others(*found, **over):
    """他の人(alice)が作った PR。"""
    return d.normalize_pr(node(author={"login": "alice"}, **over), "me", set(found))


def requests(*logins):
    """None はチーム宛ての依頼。"""
    return {"totalCount": len(logins),
            "nodes": [{"requestedReviewer": {"login": x} if x else {}} for x in logins]}


def opinions(*states):
    return {"nodes": [{"state": s} for s in states]}


def rollup(state, runs=(), contexts=()):
    return {"state": state, "contexts": {
        "checkRunCountsByState": [{"state": s, "count": c} for s, c in runs],
        "statusContextCountsByState": [{"state": s, "count": c} for s, c in contexts]}}


THREAD = {"totalCount": 1, "nodes": [{"isResolved": False}]}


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


class Dependencies(unittest.TestCase):
    def test_label(self):
        def labeled(*names, **over):
            return own(node(labels={"nodes": [{"name": x} for x in names]}, **over))["dependencies"]
        self.assertTrue(labeled("dependencies"))
        self.assertTrue(labeled("bug", "Dependencies"))
        self.assertFalse(labeled("dependency", "security"))
        self.assertFalse(labeled(author={"login": "renovate", "__typename": "Bot"}))   # bot では決めない
        self.assertFalse(own(node(labels=None))["dependencies"])
        self.assertIn("labels(", d.QUERY)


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


def run(state, suite, name="test", workflow=1, event="pull_request", app=15368, at=None):
    """check run。完了していれば conclusion に、していなければ status に結果が入る。"""
    done = state not in d._CHECK_RUNNING
    return {"name": name, "status": "COMPLETED" if done else state, "conclusion": state if done else None,
            "startedAt": None if state == "QUEUED" else "2026-01-01T00:00:%02dZ" % (suite if at is None else at),
            "checkSuite": {"databaseId": suite, "app": {"databaseId": app}, "workflowRun": workflow and {
                "event": event, "workflow": {"databaseId": workflow}}}}


class Checks(unittest.TestCase):
    def check(self, want, *checks, state="FAILURE"):
        ci = d.ci_status({"statusCheckRollup": d.settle_checks(state, list(checks))})
        self.assertEqual((ci["state"], ci["total"], ci["failed"], ci["running"]), want)

    def test_superseded(self):
        old = run("CANCELLED", 1)
        for state in ("SUCCESS", "SKIPPED", "NEUTRAL"):
            self.check(("success", 1, 0, 0), old, run(state, 2))
            self.check(("success", 1, 0, 0), run(state, 2), old)   # 並び順によらない
        self.check(("success", 1, 0, 0), run("FAILURE", 1), run("SUCCESS", 2))
        self.check(("running", 1, 0, 1), old, run("QUEUED", 2))
        self.check(("failure", 1, 1, 0), old, run("FAILURE", 2))
        self.check(("success", 1, 0, 0), run("CANCELLED", 1, workflow=None), run("SUCCESS", 2, workflow=None))

    def test_not_superseded(self):
        self.check(("failure", 1, 1, 0), run("CANCELLED", 1))
        self.check(("failure", 1, 1, 0), run("SUCCESS", 1), run("CANCELLED", 2))   # 最新がキャンセル
        for other in ({"workflow": 2}, {"event": "push"}, {"app": 1}):
            self.check(("failure", 2, 1, 0), run("CANCELLED", 1), run("SUCCESS", 2, **other))

    def test_order(self):
        """suite の ID ではなく、開始時刻の新しいほうを使う。"""
        self.check(("success", 1, 0, 0), run("SUCCESS", 1, at=5), run("CANCELLED", 2, at=3))
        self.check(("failure", 1, 1, 0), run("FAILURE", 1, at=5), run("SUCCESS", 2, at=3))   # 古い run の再実行
        self.check(("running", 1, 0, 1), run("QUEUED", 1), run("CANCELLED", 2))
        self.check(("failure", 1, 1, 0), run("CANCELLED", 2, at=3), run("SUCCESS", 1, at=3))   # 同時なら ID の順

    def test_renamed_by_matrix(self):
        done = run("SUCCESS", 2, name="test (linux)")
        self.check(("success", 1, 0, 0), run("CANCELLED", 1), done)
        self.check(("running", 1, 0, 1), run("CANCELLED", 1), run("IN_PROGRESS", 2, name="test (linux)"))
        self.check(("failure", 2, 1, 0), run("FAILURE", 1), done)   # 本当の失敗は、名前が同じときだけ除く
        self.check(("failure", 2, 1, 0), run("SUCCESS", 1, name="a"), run("CANCELLED", 2, name="b"))   # 最新がキャンセル
        self.check(("failure", 2, 1, 0), run("CANCELLED", 1, name="a", workflow=None), run("SUCCESS", 2, workflow=None))

    def test_failure_is_not_lost(self):
        """2つの run が重なって動いても、キャンセルと一緒に本当の失敗を除かない。"""
        self.check(("failure", 2, 1, 0), run("FAILURE", 1, at=10), run("CANCELLED", 2, at=30),
                   run("SUCCESS", 1, name="report", at=59))

    def test_same_name_in_a_suite(self):
        self.check(("failure", 2, 1, 0), run("FAILURE", 1), run("SUCCESS", 1))
        self.check(("failure", 2, 1, 0), run("CANCELLED", 1), run("FAILURE", 2), run("SUCCESS", 2))

    def test_status_context(self):
        replaced = run("CANCELLED", 1), run("SUCCESS", 2)
        self.check(("failure", 2, 1, 0), {"state": "ERROR"}, *replaced)
        self.check(("running", 2, 0, 1), {"state": "EXPECTED"}, *replaced)
        self.check(("success", 2, 0, 0), {"state": "SUCCESS"}, *replaced)

    def test_query(self):
        """読めなくても一覧は出るので、クエリが欠けても気づけない。"""
        query = " ".join(d.CHECKS_QUERY.split())
        for part in ("contexts(first: 100, after: $endCursor)", "pageInfo { hasNextPage endCursor }",
                     "... on CheckRun { name status conclusion startedAt checkSuite { databaseId app { databaseId } "
                     "workflowRun { event workflow { databaseId } } } }", "... on StatusContext { state }"):
            self.assertIn(part, query)

    def test_deadline(self):
        def slow(ids, cursor):
            time.sleep(0.6)
            return {"A": self.page(*self.FIXED, after="c")}
        query = mock.Mock(side_effect=slow)
        with mock.patch.object(d, "CHECKS_TIMEOUT_SEC", 0.5):
            self.assertEqual(self.states([self.failing("A")], query), ["failure"])
        query.assert_called_once_with(["A"], None)

    def test_kept_state(self):
        self.check(("success", 1, 1, 0), run("FAILURE", 1), state="SUCCESS")   # 除くものがなければ、GitHub の結果のまま

    def test_unknown_state(self):
        self.check(("failure", 1, 0, 0), run("CANCELLED", 1), run("STALE", 2))   # GitHub の結果を使う

    @staticmethod
    def failing(pr_id, *runs):
        return node(id=pr_id, statusCheckRollup=rollup("FAILURE", runs or [("CANCELLED", 1), ("SUCCESS", 1)]))

    @staticmethod
    def page(*checks, after=None):
        return {"state": "FAILURE", "contexts": {
            "nodes": list(checks), "pageInfo": {"hasNextPage": bool(after), "endCursor": after}}}

    FIXED = run("CANCELLED", 1), run("SUCCESS", 2)

    def states(self, nodes, query):
        d.fetch_checks(nodes, query)
        return [d.ci_status(n)["state"] for n in nodes]

    def test_reads_only_failed(self):
        query = mock.Mock(return_value={"A": self.page(*self.FIXED)})
        ok = node(id="B", statusCheckRollup=rollup("SUCCESS", [("SUCCESS", 1), ("CANCELLED", 0)]))
        self.assertEqual(self.states([ok, node(id="C")], query), ["success", "none"])
        query.assert_not_called()
        # 同じ PR が複数の検索で見つかっても、1回だけ読む
        self.assertEqual(self.states([self.failing("A"), ok, self.failing("A")], query), ["success"] * 3)
        query.assert_called_once_with(["A"], None)

    def test_chunks(self):
        query = mock.Mock(side_effect=lambda ids, cursor: {i: self.page(*self.FIXED) for i in ids})
        nodes = [self.failing(str(i)) for i in range(d.CHECKS_SIZE + 1)]
        self.assertEqual(set(self.states(nodes, query)), {"success"})
        self.assertEqual(sorted(len(c[0][0]) for c in query.call_args_list), [1, d.CHECKS_SIZE])

    def test_pages(self):
        pages = {None: {"A": self.page(self.FIXED[0], after="c"), "B": self.page(*self.FIXED)},
                 "c": {"A": self.page(self.FIXED[1])}}
        query = mock.Mock(side_effect=lambda ids, cursor: pages[cursor])
        self.assertEqual(self.states([self.failing("A"), self.failing("B")], query), ["success"] * 2)
        self.assertEqual(query.call_args_list, [mock.call(["A", "B"], None), mock.call(["A"], "c")])

    def test_too_many_pages(self):
        query = mock.Mock(side_effect=lambda ids, cursor: {i: self.page(*self.FIXED, after=i == "A" and "c") for i in ids})
        self.assertEqual(self.states([self.failing("A"), self.failing("B")], query), ["failure", "success"])

    def test_unreadable(self):
        """内訳を読めなければ、集計のまま残す。"""
        def second_page(ids, cursor):
            if cursor:
                raise d.GhError("offline")
            return {"A": self.page(*self.FIXED, after="c")}
        for query in (second_page, mock.Mock(side_effect=d.GhError("rate_limit")), mock.Mock(side_effect=KeyError),
                      mock.Mock(return_value={}), mock.Mock(return_value={"A": self.page(None)})):
            self.assertEqual(self.states([self.failing("A")], query), ["failure"])

    def test_one_unreadable_pr(self):
        """読めない PR があっても、同じ回に読んだほかの PR は判定する。"""
        def query(ids, cursor):
            if cursor:
                raise d.GhError("offline")
            return {"A": self.page(*self.FIXED, after="c"), "B": self.page(*self.FIXED)}
        self.assertEqual(self.states([self.failing("A"), self.failing("B")], query), ["failure", "success"])

    def test_both_routes(self):
        checks = mock.Mock(side_effect=lambda ids, cursor: {i: self.page(*self.FIXED) for i in ids})
        groups, _ = d.fetch_all(lambda q, c: ("me", Fetch.page([self.failing("A")]), False), checks)
        self.assertEqual(d.merge_groups(groups)[0]["ci"]["state"], "success")
        self.assertEqual(checks.call_count, 1)
        hidden = dict(self.failing("B"), **pending())
        group = d.fetch_pending("example-org", set(), lambda q, c: ("me", Fetch.page([hidden]), False),
                                lambda ids: ([hidden], False), checks)
        self.assertEqual(d.ci_status(group["nodes"][0])["state"], "success")
        for query in (d.QUERY, d.NODES_QUERY):
            self.assertIn(" id number ", query)

    def test_gh(self):
        body = json.dumps({"data": {"nodes": [None, {"id": "A", "statusCheckRollup": self.page()},
                                              {"id": "B", "statusCheckRollup": None}]}})
        with tempfile.TemporaryDirectory() as root:
            gh, log = os.path.join(root, "gh"), os.path.join(root, "log")
            for code in (0, 1):
                with open(gh, "w") as f:
                    f.write("#!/bin/sh\nprintf '%%s\\n' \"$@\" > %s\necho '%s'\nexit %d" % (log, body, code))
                os.chmod(gh, 0o755)
                with mock.patch.dict(os.environ, PR_DASH_GH=gh):
                    if code:   # 部分エラー
                        self.assertRaises(d.GhError, d.run_gh_checks, ["A"], None)
                    else:
                        self.assertEqual(d.run_gh_checks(["A", "B"], "c"), {"A": self.page()})
                        with open(log) as f:
                            self.assertEqual(f.read().splitlines()[-6:],
                                             ["-f", "ids[]=A", "-f", "ids[]=B", "-f", "endCursor=c"])


class Lane(unittest.TestCase):
    def check(self, want, **over):
        self.assertEqual(own(node(**over))["lane"], want)

    def test_lanes(self):
        asked = {"reviewRequests": requests("bob")}
        self.check("waiting", **asked)
        self.check("stale", updatedAt="2020-01-01T00:00:00Z", mergeable="CONFLICTING")
        self.check("approved", reviewDecision="APPROVED")
        self.check("waiting", reviewDecision="APPROVED", statusCheckRollup=rollup("PENDING"))
        self.check("fix", reviewDecision="APPROVED", statusCheckRollup=rollup("FAILURE"))
        self.check("fix", reviewDecision="APPROVED", mergeable="CONFLICTING")
        self.check("fix", reviewDecision="APPROVED", reviewThreads=THREAD)
        self.check("fix", reviewDecision="CHANGES_REQUESTED", **asked)
        self.check("draft", isDraft=True, reviewDecision="CHANGES_REQUESTED", **asked)

    def test_reviewer_not_set(self):
        def reviewed(login, kind="User"):
            return {"nodes": [{"state": "COMMENTED", "author": {"login": login, "__typename": kind}}]}
        self.check("unassigned")
        self.check("unassigned", reviewDecision="REVIEW_REQUIRED")
        self.check("unassigned", statusCheckRollup=rollup("PENDING"))
        # レビューを提出した人は、依頼から外れる
        self.check("waiting", latestReviews=reviewed("bob"))
        self.check("waiting", reviewDecision="REVIEW_REQUIRED", latestOpinionatedReviews={
            "nodes": [{"state": "APPROVED", "author": {"login": "bob"}}]})
        # 自分の返信や、自動でレビューする bot は、レビュアーに数えない
        self.check("unassigned", latestReviews=reviewed("me"))
        self.check("unassigned", latestReviews=reviewed("copilot", "Bot"))
        bot = {"requestedReviewer": {"__typename": "Bot"}}
        self.check("unassigned", reviewRequests={"totalCount": 1, "nodes": [bot]})
        self.check("waiting", reviewRequests=requests(None))   # チーム宛て

    def test_answered(self):
        # 変更依頼に対応して、もう一度レビューを頼んだ
        asked = {"reviewDecision": "CHANGES_REQUESTED", "reviewThreads": THREAD,
                 "latestOpinionatedReviews": {"nodes": [
                     {"state": "CHANGES_REQUESTED", "author": {"login": "bob"}}]}}
        self.check("waiting", reviewRequests=requests("bob"), **asked)
        self.check("fix", reviewRequests=requests("carol"), **asked)
        self.check("fix", reviewRequests=requests("bob"), mergeable="CONFLICTING", **asked)

    def test_unresolved(self):
        pr = own(node(reviewThreads={
            "totalCount": 4, "nodes": [
                {"isResolved": True}, {"isResolved": False}, {"isResolved": False}]},
            reviews={"nodes": [{"comments": {"nodes": [   # 未送信の下書き
                {"replyTo": None}, {"replyTo": {"id": "x"}}]}}]}))
        self.assertEqual((pr["unresolved"], pr["unresolved_more"]), (1, True))


class Relations(unittest.TestCase):
    def test_relations(self):
        self.assertEqual(own(node())["relations"], ["author"])
        self.assertEqual(own(node(assignees={"nodes": [{"login": "me"}]}))["relations"],
                         ["author", "assignee"])
        self.assertEqual(others("requested", "assignee")["relations"], ["reviewer", "assignee"])
        self.assertEqual(others("reviewed")["relations"], ["reviewer"])
        self.assertEqual(others("assignee")["author"], "alice")

    def test_deleted_author(self):
        pr = d.normalize_pr(node(author=None), "me", {"requested"})
        self.assertEqual((pr["author"], pr["relations"]), ("ghost", ["reviewer"]))

    def test_requested(self):
        pr = others("requested", reviewRequests=requests("bob", "me"))
        self.assertEqual(pr["my_review"], {"state": "requested", "team": False, "again": False})
        pr = others("requested", reviewRequests=requests("bob", None))
        self.assertEqual(pr["my_review"], {"state": "requested", "team": True, "again": False})

    def test_requested_again(self):
        # 変更依頼のあとで、もう一度レビューを頼まれた
        pr = others("requested", "reviewed", reviewRequests=requests("me"),
                    viewerLatestReview={"state": "CHANGES_REQUESTED"})
        self.assertEqual(pr["my_review"], {"state": "requested", "team": False, "again": True})
        pr = others("requested", reviewRequests=requests("me"), viewerLatestReview={"state": "PENDING"})
        self.assertFalse(pr["my_review"]["again"])

    def test_reviewed(self):
        def state(opinion, latest):
            reviews = {"nodes": [{"state": "APPROVED", "author": {"login": "bob"}}] + (
                [{"state": opinion, "author": {"login": "me"}}] if opinion else [])}
            return others("reviewed", latestOpinionatedReviews=reviews,
                          viewerLatestReview={"state": latest})["my_review"]["state"]
        self.assertEqual(state("CHANGES_REQUESTED", "COMMENTED"), "changes_requested")
        self.assertEqual(state("APPROVED", "APPROVED"), "approved")
        self.assertEqual(state(None, "COMMENTED"), "commented")
        self.assertEqual(state("DISMISSED", "DISMISSED"), "dismissed")

    def test_not_reviewer(self):
        self.assertIsNone(own(node(reviewRequests=requests("bob")))["my_review"])
        self.assertIsNone(others("assignee")["my_review"])

    def test_lanes(self):
        def check(want, *found, **over):
            self.assertEqual(others(*found, **over)["lane"], want)
        def reviewed(state):
            return {"viewerLatestReview": {"state": state}}
        check("review", "requested")
        check("review", "requested", "reviewed", reviewRequests=requests("me"))   # 再依頼
        check("review", "requested", "assignee")
        check("assigned", "assignee")
        check("assigned", "reviewed", "assignee", **reviewed("APPROVED"))
        check("reviewed", "reviewed", **reviewed("APPROVED"))
        check("replied", "reviewed", **reviewed("CHANGES_REQUESTED"))
        check("replied", "reviewed", **reviewed("COMMENTED"))
        check("misc", "reviewed", **reviewed("DISMISSED"))
        # 他の人の PR の状態は、自分の番かどうかに関係しない
        check("reviewed", "reviewed", mergeable="CONFLICTING", **reviewed("APPROVED"))
        check("replied", "reviewed", reviewDecision="APPROVED", **reviewed("COMMENTED"))
        check("misc", "requested", isDraft=True)
        check("stale", "requested", updatedAt="2020-01-01T00:00:00Z")


def pending(**over):
    return {"reviews": {"nodes": [dict({"viewerDidAuthor": True, "comments": {"nodes": []}}, **over)]}}


OLD = {"updatedAt": "2020-01-01T00:00:00Z"}


class Pending(unittest.TestCase):
    def test_comes_first(self):
        for pr in (own(node(**pending())), own(node(isDraft=True, **pending())),
                   own(node(mergeable="CONFLICTING", **pending())), own(node(**OLD, **pending())),
                   own(node(reviewDecision="APPROVED", **pending())),
                   others("requested", **pending()), others("assignee", **pending()),
                   others("reviewed", viewerLatestReview={"state": "APPROVED"}, **pending()),
                   others("requested", isDraft=True, **pending()), others("requested", **OLD, **pending()),
                   others("pending:example-org", **pending())):
            self.assertEqual((pr["pending"], pr["lane"], pr["turn"]), (True, "pending", "me"))

    def test_not_mine(self):
        for over in ({}, {"reviews": {"nodes": []}}, pending(viewerDidAuthor=False)):
            pr = others("requested", **over)
            self.assertEqual((pr["pending"], pr["lane"]), (False, "review"))

    def test_relations(self):
        self.assertEqual(others("pending:example-org", **pending())["relations"], ["reviewer"])
        self.assertEqual(own(node(**pending()))["relations"], ["author"])
        # 自分の PR の検索だけが失敗したとき
        pr = d.normalize_pr(node(**pending()), "me", {"pending:example-org"})
        self.assertEqual(pr["relations"], ["author"])

    def test_my_review(self):
        latest = {"viewerLatestReview": {"state": "PENDING"}}
        self.assertIsNone(others("reviewed", **latest, **pending())["my_review"])
        done = {"nodes": [{"state": "COMMENTED", "author": {"login": "me"}}]}
        pr = others("reviewed", latestReviews=done, **latest, **pending())
        self.assertEqual(pr["my_review"]["state"], "commented")

    def test_draft_badge(self):
        self.assertEqual(others("requested", isDraft=True, **pending())["tones"]["draft"], "other")

    def test_organizations(self):
        def by(kind, login):
            return node(repository={"nameWithOwner": login + "/r", "owner": {"__typename": kind, "login": login}})
        nodes = [by("Organization", "example-org"), by("User", "alice"), by("Organization", "example-org"), node()]
        self.assertEqual(d.organizations({"author": {"nodes": nodes}}), ["example-org"])
        self.assertIn("owner { __typename login }", d.QUERY)

    def scan(self, light, details, known=(), errors=False):
        asked = []

        def query(terms, cursor):
            asked.append((terms, cursor))
            return "me", Fetch.page(light[cursor], "c" if cursor is None and "c" in light else None), errors
        group = d.fetch_pending("example-org", set(known), query, details)
        return group, asked

    @staticmethod
    def light(number, **over):
        n = {"id": "PR_%d" % number, "number": number, "url": "u%d" % number}
        n.update(pending() if not over else over)
        return n

    def test_scan(self):
        details = mock.Mock(side_effect=lambda ids: ([node(**pending()) for _ in ids], False))
        group, asked = self.scan({None: [self.light(1), self.light(2, reviews={"nodes": []})],
                                  "c": [self.light(3), self.light(4)]}, details, known=["u3"])
        self.assertEqual(asked, [("archived:false org:example-org", None),
                                 ("archived:false org:example-org", "c")])
        details.assert_called_once_with(["PR_1", "PR_4"])
        self.assertEqual((len(group["nodes"]), group["partial"], group["viewer"]), (2, False, "me"))

    def test_scan_finds_nothing(self):
        details = mock.Mock()
        group, _ = self.scan({None: [self.light(1, reviews={"nodes": []})]}, details)
        details.assert_not_called()
        self.assertEqual((group["nodes"], group["partial"]), ([], False))

    def test_scan_is_partial(self):
        gone = mock.Mock(return_value=([None, node()], False))   # 閉じた PR と、送信が済んだ PR
        group, _ = self.scan({None: [self.light(1), self.light(2)]}, gone)
        self.assertEqual((group["nodes"], group["partial"]), ([], True))
        self.assertTrue(self.scan({None: []}, gone, errors=True)[0]["partial"])

    def test_gh_commands(self):
        with tempfile.TemporaryDirectory() as root:
            gh, log = os.path.join(root, "gh"), os.path.join(root, "log")
            with open(gh, "w") as f:
                f.write("#!/bin/sh\nprintf '%%s\\n' \"$@\" > %s\necho '{\"data\":{\"nodes\":[null]}}'" % log)
            os.chmod(gh, 0o755)
            with mock.patch.dict(os.environ, PR_DASH_GH=gh):
                self.assertEqual(d.run_gh_nodes(["A", "B"]), ([None], False))
            with open(log) as f:
                self.assertEqual(f.read().splitlines()[-4:], ["-f", "ids[]=A", "-f", "ids[]=B"])


class Merged(unittest.TestCase):
    def merged(self, login="alice", at=1, **over):
        return node(mergedAt=days_ago(at), author={"login": login}, **over)

    def test_not_my_turn(self):
        """作業が残っているように見える PR でも、マージされていれば、どの作業にも数えない。"""
        for login in ("me", "alice"):
            pr = d.normalize_merged(self.merged(
                login, isDraft=True, updatedAt=days_ago(40), reviewDecision="CHANGES_REQUESTED"), "me")
            self.assertEqual((pr["lane"], pr["turn"]), ("merged_author" if login == "me" else "merged_reviewer", "merged"))
            self.assertEqual((pr["pending"], pr["requested"], pr["draft"], pr["conflict"], pr["unresolved"], pr["my_review"]),
                             (False, False, False, False, 0, None))
            self.assertEqual(set(pr["tones"].values()), {"other"})
        self.assertEqual(d.lane(dict(pr, pending=True)), "merged_reviewer")

    def test_relations(self):
        assigned = {"assignees": {"nodes": [{"login": "me"}]}}
        for raw, want in (
                (self.merged("me"), ["author"]),
                (self.merged("me", viewerLatestReview={"state": "COMMENTED"}, **assigned), ["author", "assignee"]),
                (self.merged(**assigned), ["assignee"]),
                (self.merged(viewerLatestReview={"state": "APPROVED"}, **assigned), ["reviewer", "assignee"]),
                (self.merged(viewerLatestReview={"state": "PENDING"}), ["reviewer"]),
                (self.merged(), ["reviewer"])):   # レビューを依頼されたまま、マージされた
            self.assertEqual(d.normalize_merged(raw, "me")["relations"], want)

    def test_lanes(self):
        """複数の関係があるときは、作成、レビュー、アサインの順。"""
        assigned = {"assignees": {"nodes": [{"login": "me"}]}}
        for raw, want in (
                (self.merged("me"), "merged_author"),
                (self.merged("me", viewerLatestReview={"state": "COMMENTED"}, **assigned), "merged_author"),
                (self.merged(viewerLatestReview={"state": "APPROVED"}, **assigned), "merged_reviewer"),
                (self.merged(), "merged_reviewer"),
                (self.merged(**assigned), "merged_assignee")):
            pr = d.normalize_merged(raw, "me")
            self.assertEqual((pr["lane"], pr["turn"]), (want, "merged"))

    def test_my_review(self):
        pr = d.normalize_merged(self.merged(viewerLatestReview={"state": "APPROVED"}), "me")
        self.assertEqual(pr["my_review"]["state"], "approved")
        # 承認したあとに、送信していない下書きが残っている
        mine = {"nodes": [{"state": "APPROVED", "author": {"login": "me"}}]}
        pr = d.normalize_merged(self.merged(viewerLatestReview={"state": "PENDING"}, latestReviews=mine,
                                            latestOpinionatedReviews=mine), "me")
        self.assertEqual((pr["my_review"]["state"], pr["pending"]), ("approved", False))

    def test_seven_days(self):
        at = 1767225600   # 2026-01-01T00:00:00Z
        for passed, expired in ((0, False), (7 * 86400 - 1, False), (7 * 86400, False), (7 * 86400 + 1, True)):
            with mock.patch.object(d.time, "time", return_value=at + passed):
                self.assertEqual(d.is_expired({"merged_at": "2026-01-01T00:00:00Z"}), expired, passed)
        self.assertFalse(d.is_expired(own(node(updatedAt=days_ago(40)))))   # open の PR は消さない

    def test_order(self):
        def numbered(number, at, **over):
            return self.merged(at=at, number=number, url="u%d" % number, **over)
        bot = numbered(1, 1)
        bot["author"] = {"login": "renovate", "__typename": "Bot"}
        # 更新日時ではなく、マージの日時で並べる
        group = dict(NO_PRS, nodes=[bot, numbered(2, 3), numbered(3, 2, updatedAt=days_ago(5)), numbered(4, 2)])
        prs = d.add_merged([own(node(updatedAt=days_ago(60))), own(node(url="u4", number=4))], group)
        self.assertEqual([(p["number"], p["turn"]) for p in prs],
                         [(1, "other"), (3, "merged"), (4, "merged"), (2, "merged"), (1, "merged")])

    def test_query(self):
        for _, _, terms in d.SEARCHES:   # 対象は、open の一覧と同じ
            self.assertIn(terms.split()[0], d.MERGED_TERMS)
        self.assertIn("type: ISSUE_ADVANCED", d.MERGED_QUERY)   # ISSUE では OR が効かず、0件になる
        body = {"viewer": {"login": "me"}, "search": Fetch.page([self.merged()])}
        with mock.patch.object(d, "gh_graphql", side_effect=lambda q, f, pick: (pick(body), False)) as gh, \
                mock.patch.object(d.time, "time", return_value=1767225600):
            self.assertEqual(len(d.fetch_merged()["nodes"]), 1)
        gh.assert_called_once_with(d.MERGED_QUERY, [
            "q=is:pr is:merged merged:>=2025-12-25T00:00:00Z sort:updated-desc " + d.MERGED_TERMS], mock.ANY)


PAGE_ID = "0123456789abcdef0123456789abcdef"


def linkback(title="設計メモ", url="https://app.notion.com/p/memo-%s?pvs=8&n=github_linkback" % PAGE_ID,
             login="notion-workspace", kind="Bot"):
    return {"author": {"__typename": kind, "login": login}, "body": '<a href="%s">%s</a>' % (url, title)}


def comments(*nodes, more=None, number=1):
    return {"id": "PR_%d" % number, "url": "u%d" % number, "comments": {
        "pageInfo": {"hasNextPage": bool(more), "endCursor": more}, "nodes": list(nodes)}}


class Notion(unittest.TestCase):
    def test_page(self):
        for url in ("https://app.notion.com/p/memo-" + PAGE_ID, "https://www.notion.so/" + PAGE_ID,
                    "https://app.notion.com/p/%E8%A8%AD-" + PAGE_ID):
            for query in ("", "?pvs=8&n=github_linkback", "?pvs=8&amp;n=github_linkback"):
                self.assertEqual(d.notion_page(linkback(url=url + query)), (PAGE_ID, {"title": "設計メモ", "url": url}))
        # タグに見える文字列も、画面では文字のまま出す
        self.assertEqual(d.notion_page(linkback("a &amp; <b>&lt;i&gt;</b>"))[1]["title"], "a & <b><i></b>")
        self.assertEqual(d.notion_page(linkback(" "))[1]["title"], "無題")
        self.assertIsNotNone(d.notion_page(dict(linkback(), lastEditedAt="2026-01-01T00:00:00Z", editor=linkback()["author"])))

    def test_not_a_page(self):
        for bad in (linkback(login="alice", kind="User"), linkback(kind="User"), linkback(login="other-app"),
                    {"author": None, "body": linkback()["body"]}, dict(linkback(), body=None),
                    dict(linkback(), body="見てください " + linkback()["body"]),
                    dict(linkback(), body=linkback()["body"] * 2),
                    dict(linkback(), lastEditedAt="2026-01-01T00:00:00Z", editor={"__typename": "User", "login": "notion-workspace"}),
                    dict(linkback(), lastEditedAt="2026-01-01T00:00:00Z", editor=None)):   # 書き換えた人が退会した
            self.assertIsNone(d.notion_page(bad), bad)
        for url in ("http://app.notion.com/", "https://evil.example/", "https://app.notion.com.evil.example/",
                    "https://app.notion.com@evil.example/", "https://evil@app.notion.com/", "https://app.notion.com:1/",
                    "javascript:alert(1)//app.notion.com/", "//app.notion.com/", "https://[app.notion.com/",
                    "https://app.notion.com/p/a b", "https://app.notion.com/p/\\"):
            self.assertIsNone(d.notion_page(linkback(url=url + PAGE_ID)), url)
        self.assertIsNone(d.notion_page(linkback(url="https://app.notion.com/p/memo")))

    def test_fetch(self):
        other = "https://app.notion.com/p/" + "f" * 32
        query = mock.Mock(side_effect=lambda ids, cursor: {
            None: [comments(linkback("古い題名"), linkback("別のページ", other), {"author": None, "body": "x"}, more="c1"),
                   comments(number=2), None],
            "c1": [comments(linkback("新しい題名"))]}[cursor])
        self.assertEqual(d.fetch_notion(["PR_1", "PR_2", "PR_3"], query), {
            "u1": [{"id": PAGE_ID, "title": "新しい題名", "url": "https://app.notion.com/p/memo-" + PAGE_ID},
                   {"id": "f" * 32, "title": "別のページ", "url": other}],
            "u2": []})   # 3 は読めなかった
        self.assertEqual(query.mock_calls, [mock.call(["PR_1", "PR_2", "PR_3"], None), mock.call(["PR_1"], "c1")])

    def test_limits(self):
        query = mock.Mock(return_value=[])
        d.fetch_notion([str(i) for i in range(d.NOTION_SIZE + 1)], query)
        self.assertEqual(sorted(len(c.args[0]) for c in query.mock_calls), [1, d.NOTION_SIZE])
        d.fetch_notion([], query)
        self.assertEqual(query.call_count, 2)
        query = mock.Mock(return_value=[comments(linkback(), more="c")])   # 終わりのないコメント
        self.assertEqual(len(d.fetch_notion(["PR_1"], query)["u1"]), 1)
        self.assertEqual(query.call_count, d.NOTION_PAGES)

    def test_split(self):
        """読めない PR が1つあっても、ほかの PR は読む。"""
        def query(ids, cursor):
            calls.append(ids)
            if 3 in ids:
                raise d.GhError(kind)
            return [comments(number=i) for i in ids]
        for kind, want in (("other", {"u1", "u2", "u4", "u5"}), ("rate_limit", set()), ("offline", set())):
            calls = []
            self.assertEqual(set(d.fetch_notion([1, 2, 3, 4, 5], query)), want)
            self.assertEqual(len(calls) > 1, kind == "other")   # 分けても読めないなら、繰り返さない

    def test_deadline(self):
        query = mock.Mock(return_value=[comments(more="c")])
        with mock.patch.object(d.time, "monotonic", side_effect=[0, 1, d.CHECKS_TIMEOUT_SEC + 1]):
            self.assertEqual(d.fetch_notion(["PR_1"], query), {})
        self.assertEqual(query.call_count, 1)

    def test_unreadable(self):
        # 途中のページを読めなければ、欠けた結果を返さない
        query = mock.Mock(side_effect=[[comments(linkback(), more="c"), comments(number=2)], d.GhError("offline")])
        self.assertEqual(d.fetch_notion(["PR_1", "PR_2"], query), {"u2": []})
        self.assertEqual(d.fetch_notion(["PR_1"], mock.Mock(side_effect=d.GhError("offline"))), {})

    def test_gh_command(self):
        with mock.patch.object(d, "gh_graphql", side_effect=lambda q, f, pick, t: (pick({"nodes": [None]}), False)) as gh:
            self.assertEqual(d.run_gh_notion(["a", "b"], "c"), [None])
        gh.assert_called_once_with(d.NOTION_QUERY, ["ids[]=a", "ids[]=b", "endCursor=c"], mock.ANY, d.CHECKS_TIMEOUT_SEC)
        with mock.patch.object(d, "gh_graphql", return_value=([comments()], True)), self.assertRaises(d.GhError):
            d.run_gh_notion(["a"], None)   # 欠けがあるかもしれない
        for query in (d.PR_FIELDS, d.MERGED_QUERY):   # コメントを読む対象の ID
            self.assertRegex(query, r"\bid number\b")


class Tones(unittest.TestCase):
    BROKEN = {"reviewDecision": "CHANGES_REQUESTED", "mergeable": "CONFLICTING",
              "statusCheckRollup": rollup("FAILURE"), "reviewThreads": THREAD}

    def check(self, pr, turn, **want):
        self.assertEqual(pr["turn"], turn)
        self.assertEqual({k: pr["tones"][k] for k in want}, want)

    def test_author_side_work(self):
        def all_are(tone):
            return dict.fromkeys(("review", "ci", "conflict", "unresolved"), tone)
        self.check(own(node(**self.BROKEN)), "me", **all_are("me"))
        self.check(others("requested", **self.BROKEN), "me", my_review="me", **all_are("other"))
        self.check(others("assignee", **self.BROKEN), "me", **all_are("me"))
        self.check(own(node(updatedAt="2020-01-01T00:00:00Z", **self.BROKEN)), "other", **all_are("other"))

    def test_own(self):
        ok = {"statusCheckRollup": rollup("SUCCESS")}
        self.check(own(node(**ok)), "me", review="me", ci="done")
        self.check(own(node(reviewRequests=requests("bob"), **ok)), "others", review="others", ci="done")
        self.check(own(node(reviewDecision="APPROVED", **ok)), "done", review="done", ci="done")
        self.check(own(node(isDraft=True)), "me", review="other", draft="me")

    def test_others(self):
        self.check(others("requested", statusCheckRollup=rollup("SUCCESS"), reviewDecision="APPROVED"),
                   "me", my_review="me", review="other", ci="other")
        for state, tone in (("APPROVED", "done"), ("CHANGES_REQUESTED", "others"), ("COMMENTED", "others")):
            self.check(others("reviewed", viewerLatestReview={"state": state}), tone, my_review=tone)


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
    pr = own(node())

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
        pr = own(node(headRepository={"nameWithOwner": "me/r"}))
        self.assertTrue(d.is_linked(session(writtenBranches=["/f\0feat/x"]), pr, {"/f": "me/r"}.get))
        # fork から出した PR に、base 側の同名ブランチの作業を紐づけない
        self.assertFalse(d.is_linked(session(writtenBranches=["/o/r\0feat/x"]), pr, REPOS.get))
        gone = own(node(headRepository=None))
        self.assertFalse(d.is_linked(session(writtenBranches=["/x\0feat/x"]), gone, REPOS.get))

    def test_others_pr_needs_written_branch(self):
        pr = others("requested")
        def linked(**over):
            return d.is_linked(session(**over), pr, REPOS.get)
        # レビューのためにブランチを手元に出しただけのセッション
        self.assertFalse(linked(branch="feat/x", cwd="/o/r"))
        self.assertFalse(linked(workedBranches=["feat/x"], prs=[entry()]))
        self.assertTrue(linked(writtenBranches=["/o/r\0feat/x"]))
        # フォルダが消えていて、リポジトリを確かめられない
        self.assertFalse(linked(writtenBranches=["/gone\0feat/x"], prs=[entry()]))
        # fork が削除されていて、ブランチのリポジトリがわからない
        pr = others("requested", headRepository=None)
        self.assertFalse(linked(writtenBranches=["/o/r\0feat/x"]))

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
    def page(nodes, cursor=None, count=0):
        return {"issueCount": count, "nodes": nodes,
                "pageInfo": {"hasNextPage": bool(cursor), "endCursor": cursor}}

    def search(self, pages, errors=False):
        return d.fetch_search("x", lambda terms, cursor: ("me", pages[cursor], errors))

    def test_pages(self):
        n2 = node(number=2, url="https://github.com/o/r/pull/2")
        group = self.search({None: self.page([node()], "c"), "c": self.page([n2])})
        self.assertEqual(([n["number"] for n in group["nodes"]], group["partial"]), ([1, 2], False))

    def test_partial(self):
        self.assertTrue(self.search({None: self.page([node()])}, errors=True)["partial"])
        self.assertTrue(self.search({None: self.page([None, node()])})["partial"])
        self.assertTrue(self.search({None: self.page([node()], count=1001)})["partial"])
        self.assertTrue(self.search({None: self.page([], "c"), "c": self.page([], "c")})["partial"])
        self.assertFalse(self.search({None: self.page([])})["partial"])

    def test_all_searches_are_merged(self):
        a = node(author={"login": "alice"})
        b = node(number=2, url="https://github.com/o/r/pull/2")
        hits = {"author:@me": [b], "review-requested:@me -author:@me": [a],
                "reviewed-by:@me -author:@me": [a], "assignee:@me -author:@me": [a]}
        groups, failures = d.fetch_all(lambda q, c: ("me", self.page(hits[q]), False))
        prs = {p["number"]: p for p in d.merge_groups(groups)}
        self.assertEqual((len(prs), failures), (2, {}))
        self.assertEqual(prs[1]["relations"], ["reviewer", "assignee"])
        self.assertEqual(prs[2]["relations"], ["author"])

    def test_people_come_before_bots(self):
        bot = node(author={"login": "renovate", "__typename": "Bot"})
        person = node(number=2, url="https://github.com/o/r/pull/2", updatedAt="2026-01-01T00:00:00Z",
                      author={"login": "alice", "__typename": "User"})
        group = {"viewer": "me", "nodes": [bot, person], "partial": False, "at": 1}
        self.assertEqual([p["author"] for p in d.merge_groups({"requested": group})],
                         ["alice", "renovate"])

    def test_duplicate_pages_make_one_row(self):
        group = {"viewer": "me", "nodes": [node(), node()], "partial": False, "at": 1}
        self.assertEqual(len(d.merge_groups({"author": group})), 1)

    def test_one_search_fails(self):
        def query(q, c):
            if q.startswith("assignee"):
                raise d.GhError("rate_limit")
            if q.startswith("reviewed"):
                raise KeyError("x")
            return "me", self.page([]), False
        groups, failures = d.fetch_all(query)
        self.assertEqual(sorted(groups), ["author", "requested"])
        self.assertEqual(failures, {"assignee": "rate_limit", "reviewed": "other"})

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
                return d.fetch_search("author:@me")

    def test_gh_process(self):
        body = json.dumps({"data": {"viewer": {"login": "me"}, "search": self.page([node()])}})
        self.assertEqual(len(self.run_fake_gh("echo '%s'" % body)["nodes"]), 1)
        self.assertEqual(self.run_fake_gh("echo '%s'; exit 1" % body)["partial"], True)
        for script, want in (("exit 4", "auth"), ("echo '{\"data\":null}'; exit 1", "other"),
                             ("echo not-json", "other")):
            with self.assertRaises(d.GhError) as e:
                self.run_fake_gh(script)
            self.assertEqual(e.exception.kind, want)

    def test_gh_missing(self):
        with mock.patch.dict(os.environ, PR_DASH_GH="/nonexistent/gh"):
            with self.assertRaises(d.GhError) as e:
                d.fetch_search("author:@me")
        self.assertEqual(e.exception.kind, "gh_missing")


class Cache(unittest.TestCase):
    def settle(self, cache, **kw):
        cache.snapshot(**kw)
        for _ in range(200):
            snap = cache.snapshot()
            if not snap["refreshing"] and not snap["scanning"]:
                return snap
            time.sleep(0.01)
        self.fail("refresh did not finish")

    @staticmethod
    def group(*nodes, partial=False):
        return {"viewer": "me", "nodes": list(nodes), "partial": partial, "at": time.time()}

    def full(self, **over):
        return dict({k: self.group() for k, _, _ in d.SEARCHES}, **over)

    def test_error_keeps_previous_list(self):
        fetch = mock.Mock(side_effect=[(self.full(author=self.group(node())), {}),
                                       ({}, {"author": "offline"}), KeyError("x")])
        cache = new_cache(fetch)
        self.assertEqual(len(self.settle(cache)["prs"]), 1)
        for kind in ("offline", "other"):
            snap = self.settle(cache, force=True)
            self.assertEqual((len(snap["prs"]), snap["error"]["kind"]), (1, kind))

    def test_failed_search_is_reported(self):
        n2 = node(number=2, url="https://github.com/o/r/pull/2", author={"login": "alice"})
        first = self.full(requested=self.group(n2, partial=True))
        del first["assignee"]
        second = self.full()
        del second["requested"]
        fetch = mock.Mock(side_effect=[(first, {"assignee": "offline"}),
                                       (second, {"requested": "rate_limit"}), (self.full(), {})])
        cache = new_cache(fetch)
        def summary(snap):
            return [(p["label"], p["kind"], p["previous"]) for p in snap["problems"]]
        snap = self.settle(cache)
        self.assertIsNone(snap["error"])
        self.assertEqual(summary(snap), [("レビューを依頼されたPR", "partial", False),
                                         ("アサインされたPR", "failed", False)])
        snap = self.settle(cache, force=True)   # 失敗した検索は、前回の結果を残す
        self.assertEqual(summary(snap), [("レビューを依頼されたPR", "failed", True)])
        self.assertEqual([p["number"] for p in snap["prs"]], [2])
        snap = self.settle(cache, force=True)
        self.assertEqual((snap["problems"], snap["prs"]), ([], []))

    def test_partial_then_failed(self):
        second = self.full()
        del second["requested"]
        fetch = mock.Mock(side_effect=[(self.full(requested=self.group(partial=True)), {}),
                                       (second, {"requested": "offline"}),
                                       ({}, {"author": "offline"})])
        cache = new_cache(fetch)
        self.settle(cache)
        for _ in range(2):   # すべて失敗しても、欠けの情報は残る
            snap = self.settle(cache, force=True)
            problem = snap["problems"][0]
            self.assertEqual((problem["kind"], problem["previous"], problem["partial"]),
                             ("failed", True, True))

    def test_account_switch_drops_previous(self):
        second = {k: dict(g, viewer="you") for k, g in self.full().items() if k != "author"}
        fetch = mock.Mock(side_effect=[(self.full(author=self.group(node())), {}),
                                       (second, {"author": "offline"})])
        cache = new_cache(fetch)
        self.settle(cache)
        snap = self.settle(cache, force=True)
        self.assertEqual((snap["prs"], snap["problems"][0]["previous"]), ([], False))

    def test_pending(self):
        org = {"nameWithOwner": "example-org/r", "owner": {"__typename": "Organization", "login": "example-org"}}
        main = node(repository=org)
        hidden = node(number=2, url="https://github.com/example-org/r/pull/2", repository=org,
                      author={"login": "alice"}, **pending())
        started, gate = threading.Event(), threading.Event()
        results = [self.group(hidden), d.GhError("rate_limit"), KeyError("x"),
                   self.group(partial=True), self.group()]

        def fetch_pending(org, known):
            self.assertEqual((org, known), ("example-org", {main["url"]}))
            started.set()
            gate.wait(5)
            result = results.pop(0)
            if isinstance(result, Exception):
                raise result
            return result
        fetch = mock.Mock(return_value=(self.full(author=self.group(main)), {}))
        cache = new_cache(fetch, fetch_pending)
        cache.snapshot()
        self.assertTrue(started.wait(5))
        # ふつうの一覧は、補助の取得を待たずに出す
        self.until(lambda: not cache.snapshot()["refreshing"])
        snap = cache.snapshot()
        self.assertEqual(([p["number"] for p in snap["prs"]], snap["scanning"], snap["scanned"]), ([1], True, False))
        gate.set()
        snap = self.settle(cache)
        self.assertEqual({p["number"]: p["lane"] for p in snap["prs"]}, {1: "unassigned", 2: "pending"})
        self.assertEqual(snap["problems"], [])
        for message in ("rate_limit", "other"):   # 失敗したら、前回の結果を残す
            snap = self.settle(cache, force=True)
            self.assertEqual((len(snap["prs"]), snap["error"]), (2, None))
            self.assertEqual([(p["label"], p["kind"], p["previous"], p["message"]) for p in snap["problems"]],
                             [("submit待ちのPR(example-org)", "failed", True, d.GhError.MESSAGES[message])])
        snap = self.settle(cache, force=True)   # 送信が済んだ
        self.assertEqual((len(snap["prs"]), snap["problems"][0]["kind"]), (1, "partial"))
        snap = self.settle(cache, force=True)
        self.assertEqual((snap["problems"], snap["scanned"], results), ([], True, []))

    def until(self, condition):
        for _ in range(500):
            if condition():
                return
            time.sleep(0.01)
        self.fail("timeout")

    def test_refresh_during_scan(self):
        """補助の取得が遅くても、一覧は更新できる。その間の補助の取得は、1回にまとめる。"""
        org = {"nameWithOwner": "example-org/r", "owner": {"__typename": "Organization", "login": "example-org"}}
        started, gate = threading.Event(), threading.Event()

        def slow(org, known):
            started.set()
            gate.wait(10)
            return self.group()
        scan = mock.Mock(side_effect=slow)
        fetch = mock.Mock(side_effect=lambda: (self.full(author=self.group(
            node(number=fetch.call_count, repository=org))), {}))
        cache = new_cache(fetch, scan)
        cache.snapshot()
        self.assertTrue(started.wait(5))
        for n in (2, 3, 4):
            self.until(lambda: not cache.snapshot()["refreshing"])
            cache.snapshot(force=True)
            self.until(lambda: cache.snapshot()["prs"][0]["number"] == n)
        self.assertEqual(scan.call_count, 1)
        gate.set()
        self.assertEqual(self.settle(cache)["prs"][0]["number"], 4)
        self.assertEqual((fetch.call_count, scan.call_count), (4, 2))

    def test_account_switch_during_scan(self):
        org = {"nameWithOwner": "example-org/r", "owner": {"__typename": "Organization", "login": "example-org"}}
        hidden = node(number=2, url="https://github.com/example-org/r/pull/2", repository=org, **pending())
        cache = new_cache(mock.Mock(return_value=(self.full(author=self.group(node(repository=org))), {})),
                          mock.Mock(return_value=dict(self.group(hidden), viewer="you")))
        self.assertEqual([p["number"] for p in self.settle(cache)["prs"]], [1])

    def test_pending_without_organization(self):
        fetch_pending = mock.Mock()
        cache = new_cache(mock.Mock(return_value=(self.full(author=self.group(node())), {})), fetch_pending)
        self.settle(cache)
        fetch_pending.assert_not_called()
        cache = new_cache(mock.Mock(return_value=({}, {"author": "offline"})), fetch_pending)
        self.settle(cache)
        fetch_pending.assert_not_called()

    def test_merged(self):
        merged = node(number=2, url="https://github.com/o/r/pull/2", mergedAt=days_ago(6))
        bad = [self.group({"url": "x"})] + [   # 想定外の応答
            self.group(node(number=3, url="u3", mergedAt=at)) for at in (None, 1, "2026-12-08T00:00:00.000Z")]
        fetch_merged = mock.Mock(side_effect=[
            self.group(merged), d.GhError("rate_limit"), KeyError("x"), *bad, self.group(partial=True), self.group()])
        fetch = mock.Mock(return_value=(self.full(author=self.group(node())), {}))
        cache = new_cache(fetch, fetch_merged=fetch_merged)

        def summary(snap):
            # マージ済みの取得に失敗しても、警告もエラーも出さない
            self.assertEqual((snap["problems"], snap["error"]), ([], None))
            return [p["number"] for p in snap["prs"]], snap["merged_problem"]
        self.assertEqual(summary(self.settle(cache)), ([1, 2], False))
        for _ in range(6):   # 失敗したら、前回の結果を残す
            self.assertEqual(summary(self.settle(cache, force=True)), ([1, 2], True))
        with mock.patch.object(d.time, "time", return_value=time.time() + 2 * 86400):
            self.assertEqual(summary(cache.snapshot()), ([1], True))   # 取得し直さなくても、7日で消える
        self.assertEqual(summary(self.settle(cache, force=True)), ([1], True))
        self.assertEqual(summary(self.settle(cache, force=True)), ([1], False))

    def test_merged_fails_at_first(self):
        fetch = mock.Mock(return_value=(self.full(author=self.group(node())), {}))
        snap = self.settle(new_cache(fetch, fetch_merged=mock.Mock(side_effect=d.GhError("offline"))))
        self.assertEqual((len(snap["prs"]), snap["problems"], snap["merged_problem"]), (1, [], True))

    def test_slow_merged(self):
        """マージ済みの取得が遅くても、一覧と submit待ちは、待たずに出す。"""
        org = {"nameWithOwner": "example-org/r", "owner": {"__typename": "Organization", "login": "example-org"}}
        hidden = node(number=2, url="https://github.com/example-org/r/pull/2", repository=org,
                      author={"login": "alice"}, **pending())
        gate = threading.Event()
        self.addCleanup(gate.set)
        fetch = mock.Mock(return_value=(self.full(author=self.group(node(repository=org))), {}))
        cache = new_cache(fetch, lambda org, known: self.group(hidden), lambda: gate.wait(30) and self.group())
        cache.snapshot()
        self.until(lambda: cache.snapshot()["scanned"])
        self.assertFalse(gate.is_set())
        self.assertEqual({p["lane"] for p in cache.snapshot()["prs"]}, {"unassigned", "pending"})
        gate.set()
        self.settle(cache)

    def test_notion(self):
        page = {"id": PAGE_ID, "title": "設計メモ", "url": "https://app.notion.com/p/" + PAGE_ID}
        first, merged = node(id="PR_1"), node(id="PR_2", number=2, url="u2", mergedAt=days_ago(1))
        results = [{first["url"]: [page], "u2": []}, {"u2": [page]}, d.GhError("offline"),
                   {first["url"]: [], "u2": [page]}]
        started, gate = threading.Event(), threading.Event()
        self.addCleanup(gate.set)

        orders = []

        def fetch_notion(ids):
            orders.append(ids)
            started.set()
            gate.wait(10)
            result = results.pop(0)
            if isinstance(result, Exception):
                raise result
            return result
        cache = new_cache(mock.Mock(return_value=(self.full(author=self.group(first)), {})),
                          fetch_merged=lambda: self.group(merged), fetch_notion=fetch_notion)
        cache.snapshot()
        self.assertTrue(started.wait(5))
        snap = cache.snapshot()   # Notion を待たずに一覧を出す
        self.assertEqual(([p["notion"] for p in snap["prs"]], snap["scanned"], snap["notion_problem"]),
                         ([[], []], True, False))
        gate.set()
        for want, problem in (([[page], []], False), ([[page], [page]], True),   # 読めなければ、前回の結果を残す
                              ([[page], [page]], True), ([[], [page]], False)):
            snap = self.settle(cache, force=snap["fetched_at"] and not snap["scanning"])
            self.assertEqual(([p["notion"] for p in snap["prs"]], snap["notion_problem"]), (want, problem))
            self.assertEqual((snap["problems"], snap["error"]), ([], None))
        self.assertEqual(results, [])
        self.assertEqual({tuple(sorted(ids)) for ids in orders}, {("PR_1", "PR_2")})

    def test_notion_order(self):
        """読めない PR と一緒に読む PR を、毎回変える。"""
        nodes = [node(id="PR_%d" % i, number=i, url="u%d" % i) for i in range(50)]
        fetch_notion = mock.Mock(return_value={})
        cache = new_cache(mock.Mock(return_value=(self.full(author=self.group(*nodes)), {})), fetch_notion=fetch_notion)
        self.settle(cache)
        self.settle(cache, force=True)
        first, second = (c.args[0] for c in fetch_notion.mock_calls)
        self.assertEqual(sorted(first), sorted(second))
        self.assertNotEqual(first, second)

    def test_notion_unexpected(self):
        """想定外の応答でも、次に探すのを止めない。"""
        fetch = mock.Mock(return_value=(self.full(author=self.group(node(id="PR_1"))), {}))
        fetch_notion = mock.Mock(side_effect=[None, KeyError("x"), {node()["url"]: []}])
        cache = new_cache(fetch, fetch_notion=fetch_notion)
        for problem in (True, True, False):
            snap = self.settle(cache, force=True)
            self.assertEqual((len(snap["prs"]), snap["notion_problem"], snap["error"]), (1, problem, None))

    def test_notion_problem_without_pages(self):
        """Notion を使っていない人には、一部を読めなかっただけでは知らせない。"""
        nodes = [node(id="PR_%d" % i, number=i, url="u%d" % i) for i in (1, 2)]
        fetch = mock.Mock(return_value=(self.full(author=self.group(*nodes)), {}))
        for pages, problem in (({"u1": [], "u2": []}, False), ({"u1": []}, False), ({}, True)):
            snap = self.settle(new_cache(fetch, fetch_notion=lambda ids: pages))
            self.assertEqual(snap["notion_problem"], problem)
        self.assertFalse(self.settle(new_cache(mock.Mock(return_value=(self.full(), {}))))["notion_problem"])   # PR がない

    def test_account_switch_drops_merged(self):
        merged = dict(self.group(node(mergedAt=days_ago(1))), viewer="you")
        cache = new_cache(mock.Mock(return_value=(self.full(), {})), fetch_merged=lambda: merged)
        self.assertEqual(self.settle(cache)["prs"], [])

    def test_reviewed_after_stale_request(self):
        asked = node(author={"login": "alice"}, reviewRequests=requests("me"))
        done = node(author={"login": "alice"}, viewerLatestReview={"state": "APPROVED"})
        groups = {"requested": dict(self.group(asked), at=1), "reviewed": dict(self.group(done), at=2)}
        self.assertEqual(d.merge_groups(groups)[0]["my_review"]["state"], "approved")

    def test_no_fetch_by_time(self):
        fetch = mock.Mock(return_value=(self.full(), {}))
        cache = new_cache(fetch)
        self.settle(cache)
        with mock.patch.object(d.time, "monotonic", return_value=time.monotonic() + 86400):
            for _ in range(3):
                self.settle(cache)
            self.assertEqual(fetch.call_count, 1)   # 時間が経っても、自動では取得しない
        self.settle(cache, force=True)
        self.settle(cache, force=True)   # 続けて押しても、無視しない
        self.assertEqual(fetch.call_count, 3)

    def test_no_retry_until_forced(self):
        fetch = mock.Mock(side_effect=[({}, {"author": "auth"}), (self.full(), {})])
        cache = new_cache(fetch)
        for _ in range(3):
            snap = self.settle(cache)
            self.assertEqual((snap["prs"], snap["error"]["kind"]), (None, "auth"))
        self.assertEqual(fetch.call_count, 1)
        snap = self.settle(cache, force=True)
        self.assertEqual((snap["prs"], snap["error"]), ([], None))

    def test_force_while_running(self):
        entered, gate = threading.Event(), threading.Event()

        def slow():
            entered.set()
            gate.wait(5)
            return self.full(), {}
        fetch = mock.Mock(side_effect=slow)
        cache = new_cache(fetch)
        for _ in range(3):
            self.assertTrue(cache.snapshot(force=True)["refreshing"])
        self.assertTrue(entered.wait(5))
        self.assertEqual(fetch.call_count, 1)   # 並行しては取得しない
        gate.set()
        self.settle(cache)
        self.assertEqual(fetch.call_count, 2)   # 取得中に押された分は、終わってから1回にまとめる

    def test_broken_result_while_redo(self):
        """取得中に更新が押され、その取得の結果が壊れていても、取得中のまま止まらない。"""
        for broken in (({"author": self.group()}, {}), ({}, {}), ({}, {"author": "unknown"})):
            entered, gate = threading.Event(), threading.Event()

            def slow():
                entered.set()
                gate.wait(5)
                return broken if fetch.call_count == 1 else (self.full(), {})
            fetch = mock.Mock(side_effect=slow)
            cache = new_cache(fetch)
            cache.snapshot()
            self.assertTrue(entered.wait(5))
            cache.snapshot(force=True)
            gate.set()
            snap = self.settle(cache)
            self.assertEqual((snap["prs"], snap["error"], fetch.call_count), ([], None, 2))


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
        pr = own(node())
        alerts = d.notifications.Alerts()
        alerts.add("通知", "o/r #1", "t", pr["url"])
        snap = {"prs": [pr], "problems": [], "fetched_at": 1, "error": None, "refreshing": False}
        with mock.patch.object(d.CACHE, "snapshot", return_value=snap), \
                mock.patch.object(d, "ALERTS", alerts), \
                mock.patch.object(d, "load_sessions", return_value=[session(prs=[entry(own=True)])]):
            status, body = self.req("GET", "/api/prs", {"X-PR-Dashboard": "1"})
        self.assertEqual(status, 200)
        self.assertEqual([a["title"] for a in json.loads(body)["alerts"]], ["通知"])
        self.assertEqual(json.loads(body)["prs"][0]["sessions"],
                         [{"id": "local_a-1", "title": "s", "archived": False}])

    def test_api_needs_header(self):
        """別サイトのページからは、再取得を起こせず、データも得られない。"""
        with mock.patch.object(d.CACHE, "snapshot") as snapshot:
            for path in ("/api/prs", "/api/prs?force=1"):
                status, body = self.req("GET", path)
                # prs などは、まだデータのない 0.1.0 の画面が止まらないための値
                self.assertEqual((status, json.loads(body)), (200, {
                    "version": d.VERSION, "prs": None, "problems": [], "error": None}))
            snapshot.assert_not_called()

    def test_broken_surrogate_in_title(self):
        snap = {"prs": [own(node())]}
        bad = session(title="x\ud83d", prs=[entry(own=True)])
        with mock.patch.object(d.CACHE, "snapshot", return_value=snap), \
                mock.patch.object(d, "load_sessions", return_value=[bad]):
            self.assertEqual(self.req("GET", "/api/prs", {"X-PR-Dashboard": "1"})[0], 200)

    def test_archived_session_is_opened_with_app_link(self):
        with mock.patch.object(d, "load_sessions", return_value=[session(isArchived=True)]), \
                mock.patch.object(d, "open_session", return_value=True) as opened:
            self.assertEqual(self.req("POST", "/api/sessions/local_a-1/open",
                                      {"X-PR-Dashboard": "1"})[0], 200)
            opened.assert_called_once_with("local_a-1", True)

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
            opened.assert_called_once_with("local_a-1", False)

    def test_open_command(self):
        with mock.patch.object(d.subprocess, "run") as run:
            run.return_value.returncode = 0
            d.open_session("local_a-1")
            self.assertEqual(run.call_args[0][0],
                             ["/usr/bin/open", "claude://code/continue?session=local_a-1"])
            d.open_session("local_a-1", True)
            self.assertEqual(run.call_args[0][0],
                             ["/usr/bin/open", "claude://claude.ai/epitaxy/local_a-1"])


if __name__ == "__main__":
    unittest.main()
