#!/usr/bin/env python3
"""自分が作成・レビュー・担当する、open と最近マージされた PR を一覧するローカルダッシュボード(標準ライブラリのみ、Python 3.9 以降)。

GitHub は gh CLI のログインを使って読むだけで、書き込みはしない。
"""
import datetime
import html
import http.client
import json
import os
import random
import re
import shutil
import socket
import socketserver
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import notifications

HOME = os.path.expanduser("~")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PORT = int(os.environ.get("PR_DASH_PORT") or "8788")
URL = "http://127.0.0.1:%d/" % PORT
SESSIONS_DIR = os.environ.get("PR_DASH_SESSIONS_DIR") or os.path.join(
    HOME, "Library", "Application Support", "Claude", "claude-code-sessions")
STALE_DAYS = 30       # これより長く更新がない PR は、一覧の最後に回す
MERGED_DAYS = 7       # マージされた PR を、一覧の一番下に残す日数
POKE_MIN_SEC = 10     # イベントによる取得の最短間隔
BACK_MIN_SEC = 30     # 画面に戻ったときに、前回の取得からこれだけたっていれば取得する
POKE_AGAIN_SEC = 20   # GitHub の検索や CI に反映されるのを待って、もう一度取得するまでの時間
GH_TIMEOUT_SEC = 40
CHECKS_TIMEOUT_SEC = 15   # 1回の待ち時間と、新たに読み始めるのをやめるまでの時間。CI の内訳や Notion のリンクが読めなくても一覧は出せるので、長くは待たない
CHECKS_SIZE = 10      # CI の内訳を、1回に読む PR の数。多いと GitHub 側で時間切れになる
CHECKS_PAGES = 10     # CI の内訳を読むページ数の上限(1ページ100件)
NOTION_SIZE = 20      # Notion のリンクを、1回に探す PR の数。本文を読むので、多いと GitHub 側で時間切れになる
NOTION_PAGES = 5      # Notion のリンクを探すコメントのページ数の上限(1ページ100件)
PAGE_SIZE = 50
MAX_PAGES = 20        # GitHub の検索が返す上限(1000件)に合わせる
SESSION_ID_RE = re.compile(r"local_[A-Za-z0-9-]{1,64}")

# (キー, 画面での呼び名, 検索条件)。自分の PR は author の検索だけで受け持ち、重ねて取得しない。
# レビューを提出すると review-requested から外れるので、reviewed-by でも探す。
# review-requested:@me には、所属チーム宛ての依頼も含まれる。
SEARCHES = (
    ("author", "自分が作成したPR", "author:@me"),
    ("requested", "レビューを依頼されたPR", "review-requested:@me -author:@me"),
    ("reviewed", "レビューしたPR", "reviewed-by:@me -author:@me"),
    ("assignee", "アサインされたPR", "assignee:@me -author:@me"),
)
SEARCH_LIMIT = 1000   # GitHub の検索が返す上限

# スレッドごとにコメントを取ると、1ページ50ポイントを超える(上限は毎時5000)。
# 下書きのコメントは、自分の PENDING のレビューから数える
PR_FIELDS = """
      id number title url isDraft updatedAt headRefName mergeable
      repository { nameWithOwner owner { __typename login } }
      headRepository { nameWithOwner }
      author { login __typename }
      assignees(first: 20) { nodes { login } }
      labels(first: 100) { nodes { name } }
      totalCommentsCount
      reviewDecision
      latestOpinionatedReviews(first: 50) { nodes { state author { login } } }
      latestReviews(first: 50) { nodes { state author { login __typename } } }
      viewerLatestReview { state }
      reviewRequests(first: 50) { totalCount nodes { requestedReviewer { __typename ... on User { login } } } }
      reviewThreads(first: 100) { totalCount nodes { isResolved } }
      reviews(states: [PENDING], first: 1) { nodes {
        viewerDidAuthor
        comments(first: 100) { nodes { replyTo { id } } }
      } }
      statusCheckRollup { state contexts(first: 1) {
        checkRunCountsByState { state count }
        statusContextCountsByState { state count }
      } }
"""
QUERY = """
query($q: String!, $endCursor: String) {
  viewer { login }
  search(type: ISSUE, first: %d, after: $endCursor, query: $q) {
    issueCount
    pageInfo { hasNextPage endCursor }
    nodes { ... on PullRequest { %s } }
  }
}
""" % (PAGE_SIZE, PR_FIELDS)

# Pending のレビューがある PR を、Organization から探すクエリ(Pending を探す検索条件はない)。
# 件数が多いので、判定に要るものだけを読む。issueCount を読まないのは、
# 1000件を超える Organization で、欠けがあるという警告を出し続けないため
SCAN_QUERY = """
query($q: String!, $endCursor: String) {
  viewer { login }
  search(type: ISSUE, first: 100, after: $endCursor, query: $q) {
    pageInfo { hasNextPage endCursor }
    nodes { ... on PullRequest {
      id number url
      reviews(states: [PENDING], first: 1) { nodes { viewerDidAuthor } }
    } }
  }
}
"""
NODES_QUERY = "query($ids: [ID!]!) { nodes(ids: $ids) { ... on PullRequest { %s } } }" % PR_FIELDS

# マージ済みの PR。1回で読めるように、SEARCHES のどれかに当てはまるものを OR で探す。
# ISSUE_ADVANCED でないと、OR と括弧が効かず、エラーもなく0件になる。
# CI、指摘、レビュー依頼などの、これからの作業にかかわるものは読まない
MERGED_TERMS = "(author:@me OR review-requested:@me OR reviewed-by:@me OR assignee:@me)"
MERGED_QUERY = """
query($q: String!, $endCursor: String) {
  viewer { login }
  search(type: ISSUE_ADVANCED, first: 100, after: $endCursor, query: $q) {
    issueCount
    pageInfo { hasNextPage endCursor }
    nodes { ... on PullRequest {
      id number title url isDraft updatedAt mergedAt headRefName
      repository { nameWithOwner }
      headRepository { nameWithOwner }
      author { login __typename }
      assignees(first: 20) { nodes { login } }
      labels(first: 100) { nodes { name } }
      totalCommentsCount
      reviewDecision
      latestOpinionatedReviews(first: 50) { nodes { state author { login } } }
      latestReviews(first: 50) { nodes { state author { login __typename } } }
      viewerLatestReview { state }
    } }
  }
}
"""

# CI の内訳。1つの PR の2ページ目から先も、このクエリで読む
CHECKS_QUERY = """
query($ids: [ID!]!, $endCursor: String) { nodes(ids: $ids) { ... on PullRequest {
  id
  statusCheckRollup { state contexts(first: 100, after: $endCursor) {
    pageInfo { hasNextPage endCursor }
    nodes {
      ... on CheckRun { name status conclusion startedAt checkSuite {
        databaseId app { databaseId } workflowRun { event workflow { databaseId } }
      } }
      ... on StatusContext { state }
    }
  } }
} } }
"""

# PR のコメント。Notion のリンクを探すために読む
NOTION_QUERY = """
query($ids: [ID!]!, $endCursor: String) { nodes(ids: $ids) { ... on PullRequest {
  id url
  comments(first: 100, after: $endCursor) {
    pageInfo { hasNextPage endCursor }
    nodes { author { __typename login } editor { __typename login } lastEditedAt body }
  }
} } }
"""


# ------------------------------------------------------------ ステータス判定


def review_state(node):
    """changes_requested / approved / review_required / commented / none を返す。

    reviewDecision は、レビューを必須にしていないリポジトリでは null になる。
    そのときは、レビュアーごとの最新の意見と、レビュー依頼の有無から決める。
    """
    decision = node.get("reviewDecision")
    if decision:
        return decision.lower()
    states = {r.get("state") for r in _nodes(node.get("latestOpinionatedReviews"))}
    if "CHANGES_REQUESTED" in states:
        return "changes_requested"
    if "APPROVED" in states:
        return "approved"
    if (node.get("reviewRequests") or {}).get("totalCount"):
        return "review_required"
    author = _login(node.get("author"))
    if any(r.get("state") == "COMMENTED" and _login(r.get("author")) != author
           for r in _nodes(node.get("latestReviews"))):
        return "commented"
    return "none"


_CI_STATES = {"SUCCESS": "success", "FAILURE": "failure", "ERROR": "failure",
              "PENDING": "running", "EXPECTED": "running"}
_CHECK_FAILED = {"FAILURE", "ERROR", "TIMED_OUT", "CANCELLED",
                 "ACTION_REQUIRED", "STARTUP_FAILURE"}
_CHECK_RUNNING = {"PENDING", "EXPECTED", "QUEUED", "IN_PROGRESS", "WAITING",
                  "REQUESTED"}
_CHECK_PASSED = {"SUCCESS", "NEUTRAL", "SKIPPED"}


def latest_checks(checks):
    """やり直しで置き換わった古いチェックを除く。

    GitHub は、同じコミットで同じワークフローが2回動くと、古いほうの結果も残し、
    キャンセルされていれば全体を失敗とする。そこで、アプリ、ワークフロー、イベント、
    名前が同じなら、最後に始まった check suite のものだけを使う。1つの suite の中では、GitHub が
    再実行前の結果を除いている。同じ名前が残っていれば、別のジョブなので、すべて使う。

    マトリックスの展開前にキャンセルされたジョブは、やり直しと名前が変わる。そこで、
    ワークフローが動き直していれば、古いキャンセルは名前によらず除く。
    """
    def workflow(check):
        suite = check["checkSuite"]
        run = suite.get("workflowRun")
        return ((suite.get("app") or {}).get("databaseId"),
                (run["workflow"]["databaseId"], run["event"]) if run else None)

    def started(check):
        # ほぼ同時に作られた suite では、ID の順と動いた順が食い違うので、開始時刻で比べる
        at = check["startedAt"] or ("" if check["conclusion"] else "9")   # 始まる前なら、最新とみなす
        return at, check["checkSuite"]["databaseId"]

    def newest(runs, key):
        found = {}
        for run in runs:
            found[key(run)] = max(found.get(key(run), ("", 0)), started(run))
        return lambda run: found[key(run)][1] == run["checkSuite"]["databaseId"]

    runs = [c for c in checks if "checkSuite" in c]
    # 先に名前で選ぶと、選んだキャンセルをあとで除いたときに、そのチェックの結果がなくなる
    in_newest = newest(runs, workflow)
    runs = [r for r in runs if r["conclusion"] != "CANCELLED" or not workflow(r)[1] or in_newest(r)]
    is_latest = newest(runs, lambda r: (workflow(r), r["name"]))
    return [c for c in checks if "checkSuite" not in c] + [r for r in runs if is_latest(r)]


def settle_checks(state, checks):
    """全体の結果 state を、置き換わった古いチェックを除いて決め直す。statusCheckRollup の形で返す。"""
    latest = latest_checks(checks)
    states = [c["state"] if "state" in c else c["conclusion"] or c["status"] for c in latest]
    if len(latest) < len(checks):
        if any(s in _CHECK_FAILED for s in states):
            state = "FAILURE"
        elif any(s in _CHECK_RUNNING for s in states):
            state = "PENDING"
        elif all(s in _CHECK_PASSED for s in states):
            state = "SUCCESS"
    return {"state": state, "contexts": {
        "checkRunCountsByState": [{"state": s, "count": 1} for s in states]}}


def has_failed_checks(node):
    contexts = (node.get("statusCheckRollup") or {}).get("contexts") or {}
    return any(row.get("count") and row.get("state") in _CHECK_FAILED
               for row in contexts.get("checkRunCountsByState") or [])


def ci_status(node):
    """CI の全体の結果と、チェックの内訳を返す。"""
    rollup = node.get("statusCheckRollup")
    if not rollup:
        return {"state": "none", "total": 0, "failed": 0, "running": 0}
    contexts = rollup.get("contexts") or {}
    total = failed = running = 0
    for key in ("checkRunCountsByState", "statusContextCountsByState"):
        for row in contexts.get(key) or []:
            count = row.get("count") or 0
            total += count
            if row.get("state") in _CHECK_FAILED:
                failed += count
            elif row.get("state") in _CHECK_RUNNING:
                running += count
    return {"state": _CI_STATES.get(rollup.get("state"), "unknown"),
            "total": total, "failed": failed, "running": running}


def _older(at, days):
    then = datetime.datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ")
    return datetime.datetime.utcfromtimestamp(time.time()) - then > datetime.timedelta(days=days)


def is_stale(updated_at):
    return _older(updated_at, STALE_DAYS)


def is_expired(pr):
    """マージから日数がたち、一覧から消す PR か。"""
    return bool(pr.get("merged_at")) and _older(pr["merged_at"], MERGED_DAYS)


def has_pending(node):
    """自分のレビューが、送信されずに下書き(Pending)で残っているか。"""
    return any(r.get("viewerDidAuthor") for r in _nodes(node.get("reviews")))


def my_review(node, viewer, found):
    """自分が reviewer の PR での、自分のレビューの状況。reviewer でなければ None。"""
    latest = (node.get("viewerLatestReview") or {}).get("state")
    if "requested" in found:
        personal = any(_login(r.get("requestedReviewer")) == viewer
                       for r in _nodes(node.get("reviewRequests")))
        return {"state": "requested", "team": not personal,
                "again": "reviewed" in found or latest not in (None, "PENDING")}
    if "reviewed" not in found:
        return None
    # 承認や変更依頼のあとにコメントしても、意見は変わらない
    opinion = next((r.get("state") for r in _nodes(node.get("latestOpinionatedReviews"))
                    if _login(r.get("author")) == viewer), None)
    if not opinion and latest == "PENDING" and not any(
            _login(r.get("author")) == viewer for r in _nodes(node.get("latestReviews"))):
        return None   # 下書きだけで、まだ何も送信していない
    state = (opinion or latest or "").lower()
    if state not in ("approved", "changes_requested", "dismissed"):
        state = "commented"
    return {"state": state, "team": False, "again": False}


def _is_bot(actor):
    return (actor or {}).get("__typename") == "Bot"


def has_requests(node):
    """人かチームに、レビューを依頼しているか。"""
    requests = node.get("reviewRequests") or {}
    bots = sum(1 for r in _nodes(requests) if _is_bot(r.get("requestedReviewer")))
    return (requests.get("totalCount") or 0) > bots


def has_reviewer(node):
    """レビュアーが決まっているか。

    レビューを提出した人は依頼から外れるので、提出済みのレビューも見る。
    自動でレビューする bot は、承認を待つ相手ではないので数えない。
    """
    author = _login(node.get("author"))
    return has_requests(node) or any(
        _login(r.get("author")) != author and not _is_bot(r.get("author"))
        for key in ("latestReviews", "latestOpinionatedReviews") for r in _nodes(node.get(key)))


def is_answered(node):
    """変更を依頼した人の全員に、もう一度レビューを依頼しているか。"""
    asked = {_login(r.get("author")) for r in _nodes(node.get("latestOpinionatedReviews"))
             if r.get("state") == "CHANGES_REQUESTED"}
    pending = {_login(r.get("requestedReviewer"))
               for r in _nodes(node.get("reviewRequests"))} - {None}
    return bool(asked) and asked <= pending


# 区分ごとの、次に動く人: me(自分) / others(他の人) / done(マージ待ち) / other(その他) / merged(マージ済み)
TURNS = {
    "pending": "me", "fix": "me", "review": "me", "assigned": "me", "unassigned": "me", "draft": "me",
    "waiting": "others", "replied": "others",
    "approved": "done", "reviewed": "done",
    "misc": "other", "stale": "other",
    "merged_author": "merged", "merged_reviewer": "merged", "merged_assignee": "merged",
}


def lane(pr):
    """一覧の区分(TURNS のキー)。"""
    if pr.get("merged_at"):
        # 複数の関係に当てはまるときは、作成、レビュー、アサインの順に決める(open の PR の区分と同じ順)
        for relation in ("author", "reviewer", "assignee"):
            if relation in pr["relations"]:
                return "merged_" + relation
        return "merged_author"   # 関係がなければ、自分の検索で見つかった PR ではない。通常は起きない
    # 次の行動が決まっていて、ほかの誰も気づけない。下書きを書いても PR の更新日時は変わらないので、
    # しばらく更新がない PR でも埋もれさせない
    if pr["pending"]:
        return "pending"
    if is_stale(pr["updated_at"]):
        return "stale"
    if "author" not in pr["relations"]:
        if pr["draft"]:
            return "misc"
        review = (pr["my_review"] or {}).get("state")
        if review == "requested":
            return "review"
        if "assignee" in pr["relations"]:
            return "assigned"
        return {"approved": "reviewed", "changes_requested": "replied",
                "commented": "replied"}.get(review, "misc")
    if pr["draft"]:
        return "draft"
    if needs_fix(pr):
        return "fix"
    if pr["review"] != "approved" and not pr["has_reviewer"]:
        return "unassigned"
    if pr["review"] != "approved" or pr["ci"]["state"] == "running":
        return "waiting"
    return "approved"


def needs_fix(pr):
    """PR に、作成者の対応が要るか。変更依頼に対応して再依頼したあとは、レビュアーの番とみなす。"""
    return bool(pr["ci"]["state"] == "failure" or pr["conflict"]
                or (not pr["answered"]
                    and (pr["review"] == "changes_requested" or pr["unresolved"])))


def tones(pr):
    """バッジごとの、次に動く人。値は TURNS と同じ。"""
    keys = ("review", "my_review", "ci", "conflict", "unresolved", "draft")
    if pr["turn"] in ("other", "merged"):
        return dict.fromkeys(keys, "other")
    mine = "author" in pr["relations"]
    # 作成者の対応が要ることは、自分の PR とアサインされた PR では自分の作業になる。
    # それ以外では other にする。others の緑にすると、「失敗」を成功と読み違えやすい
    owner = "me" if mine or "assignee" in pr["relations"] else "other"
    reply = "others" if owner == "me" and pr["answered"] else owner
    if pr["review"] == "changes_requested":
        review = reply
    elif not mine:
        review = "other"   # 他の人どうしのレビュー
    elif pr["review"] == "approved":
        review = "done"
    elif pr["has_reviewer"]:
        review = "others"
    else:
        review = "other" if pr["draft"] else "me"
    return {
        "review": review,
        "my_review": {"requested": "me", "approved": "done", "changes_requested": "others",
                      "commented": "others"}.get((pr["my_review"] or {}).get("state"), "other"),
        "ci": {"failure": owner, "running": "others" if owner == "me" else "other",
               "success": "done" if owner == "me" else "other"}.get(pr["ci"]["state"], "other"),
        "conflict": owner,
        "unresolved": reply,
        "draft": "me" if mine else "other",
    }


def normalize_pr(node, viewer, found):
    """found は、この PR が見つかった検索(SEARCHES のキー)の集合。"""
    threads = node.get("reviewThreads") or {}
    thread_nodes = _nodes(threads)
    author = _login(node.get("author"))
    assignees = {_login(a) for a in _nodes(node.get("assignees"))}
    relations = []
    if "author" in found or (viewer and author == viewer):
        relations.append("author")
    pending = has_pending(node)
    if found & {"requested", "reviewed"} or (pending and "author" not in relations):
        relations.append("reviewer")
    if "assignee" in found or viewer in assignees:
        relations.append("assignee")
    pr = {
        "repo": node["repository"]["nameWithOwner"],
        "head_repo": (node.get("headRepository") or {}).get("nameWithOwner"),
        "number": node["number"],
        "title": node["title"],
        "url": node["url"],
        "branch": node["headRefName"],
        "author": author or "ghost",   # 退会したユーザーは、GitHub でも ghost と表示される
        "bot": (node.get("author") or {}).get("__typename") == "Bot",
        "dependencies": any((x.get("name") or "").lower() == "dependencies"
                            for x in _nodes(node.get("labels"))),
        "relations": relations,
        "my_review": my_review(node, viewer, found),
        "pending": pending,
        "draft": bool(node["isDraft"]),
        "updated_at": node["updatedAt"],
        "comments": node.get("totalCommentsCount") or 0,
        "unresolved": max(0, sum(1 for t in thread_nodes if not t.get("isResolved"))
                          - _pending_threads(node)),
        "unresolved_more": (threads.get("totalCount") or 0) > len(thread_nodes),
        "review": review_state(node),
        "requested": has_requests(node),
        "has_reviewer": has_reviewer(node),
        "answered": is_answered(node),
        "ci": ci_status(node),
        "conflict": node.get("mergeable") == "CONFLICTING",
    }
    return classify(pr)


def normalize_merged(node, viewer):
    """マージ済みの PR。どの条件で見つかったかは検索の結果からわからないので、PR の内容から決める。"""
    _older(node["mergedAt"], 0)   # 読めない日時なら、一覧に入れる前に失敗させる
    found = set()
    if _login(node.get("author")) != viewer:
        if (node.get("viewerLatestReview") or {}).get("state") not in (None, "PENDING") or any(
                _login(r.get("author")) == viewer for r in _nodes(node.get("latestReviews"))):
            found.add("reviewed")
        elif viewer not in {_login(a) for a in _nodes(node.get("assignees"))}:
            found.add("requested")   # 残る条件は、レビューの依頼だけ
    pr = dict(normalize_pr(node, viewer, found), merged_at=node["mergedAt"], draft=False)
    if "requested" in found:
        pr["my_review"] = None   # マージされたので、もうレビューは要らない
    return classify(pr)


def classify(pr):
    """次に動く人を決める。最後の更新からの日数でも変わるので、画面に渡すたびに決め直す。"""
    pr = dict(pr, problem=needs_fix(pr), lane=lane(pr))
    pr["turn"] = TURNS[pr["lane"]]
    pr["tones"] = tones(pr)
    return pr


def _pending_threads(node):
    """自分がまだ送信していない下書きのレビューで、新しく始めたスレッドの数。"""
    return sum(1 for review in _nodes(node.get("reviews"))
               for c in _nodes(review.get("comments")) if not c.get("replyTo"))


def _login(actor):
    return (actor or {}).get("login")


def _nodes(connection):
    return [n for n in (connection or {}).get("nodes") or [] if n]


# ------------------------------------------------------------ GitHub の読み取り


class GhError(Exception):
    MESSAGES = {
        "gh_missing": "gh CLI が見つかりません。インストールしてから更新してください。",
        "auth": "GitHub にログインしていません。ターミナルで gh auth login を実行してください。",
        "offline": "GitHub に接続できません。ネットワークを確認してください。",
        "rate_limit": "GitHub API の利用上限に達しました。しばらく待ってから更新してください。",
        "other": "GitHub からの取得に失敗しました。ターミナルで gh auth status を確認してください。",
    }

    def __init__(self, kind):
        super().__init__(kind)
        self.kind = kind

    def as_dict(self):
        return {"kind": self.kind, "message": self.MESSAGES[self.kind]}


def find_gh():
    override = os.environ.get("PR_DASH_GH")
    if override:
        return override
    found = shutil.which("gh")
    if found:
        return found
    # フックから起動すると、PATH に Homebrew が入っていないことがある
    for path in ("/opt/homebrew/bin/gh", "/usr/local/bin/gh"):
        if os.access(path, os.X_OK):
            return path
    return None


def gh_env():
    return dict(os.environ, GH_PROMPT_DISABLED="1", NO_COLOR="1", GH_NO_UPDATE_NOTIFIER="1")


def gh_get(path, etag):
    gh = find_gh()
    return notifications.gh_get(gh, gh_env(), path, etag) if gh else (None, {}, "")


def classify_gh_error(code, stderr):
    """gh の失敗を分類する。stderr は判定だけに使い、画面やログには出さない。"""
    text = stderr.lower()
    if code == 4 or "http 401" in text or "bad credentials" in text:
        return "auth"
    if "rate limit" in text:
        return "rate_limit"
    if re.search(r"error connecting to|tls:|x509|dial tcp|no such host|"
                 r"connection (refused|reset)|timeout|network is unreachable", text):
        return "offline"
    return "other"


def gh_graphql(query, fields, pick, timeout=GH_TIMEOUT_SEC):
    """クエリの結果から pick で取り出した値と、部分エラーがあったかを返す。"""
    gh = find_gh()
    if not gh:
        raise GhError("gh_missing")
    cmd = [gh, "api", "graphql", "--hostname", "github.com", "-f", "query=" + query]
    for field in fields:
        cmd += ["-f", field]
    try:
        p = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True,
                           timeout=timeout, env=gh_env())
    except FileNotFoundError:
        raise GhError("gh_missing")
    except subprocess.TimeoutExpired:
        raise GhError("offline")
    except OSError:
        raise GhError("other")
    try:
        value = pick(json.loads(p.stdout.decode("utf-8"))["data"])
    except (ValueError, KeyError, TypeError):
        raise GhError(classify_gh_error(
            p.returncode, p.stderr.decode("utf-8", "replace")))
    # GraphQL の部分エラー(一部の組織が見えないなど)では、data があっても終了コードは 0 にならない
    return value, p.returncode != 0


def run_gh_query(terms, cursor, query=QUERY, state="is:open"):
    def pick(data):
        search = data["search"]
        search["nodes"], search["pageInfo"]["hasNextPage"]
        return data["viewer"]["login"], search

    fields = ["q=is:pr %s sort:updated-desc %s" % (state, terms)]
    if cursor:
        fields.append("endCursor=" + cursor)
    (viewer, search), had_errors = gh_graphql(query, fields, pick)
    return viewer, search, had_errors


def run_gh_scan(terms, cursor):
    return run_gh_query(terms, cursor, SCAN_QUERY)


def run_gh_merged(terms, cursor):
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - MERGED_DAYS * 86400))
    return run_gh_query(terms, cursor, MERGED_QUERY, "is:merged merged:>=" + since)


def run_gh_nodes(ids):
    return gh_graphql(NODES_QUERY, ["ids[]=" + i for i in ids], lambda data: list(data["nodes"]))


def run_gh_checks(ids, cursor):
    """PR ごとの CI の内訳の1ページを、{id: statusCheckRollup} で返す。"""
    fields = ["ids[]=" + i for i in ids]
    if cursor:
        fields.append("endCursor=" + cursor)
    nodes, had_errors = gh_graphql(CHECKS_QUERY, fields, lambda data: list(data["nodes"]), CHECKS_TIMEOUT_SEC)
    if had_errors:   # 欠けた内訳で判定すると、失敗を見落とすことがある
        raise GhError("other")
    return {n["id"]: n["statusCheckRollup"] for n in nodes if n and n.get("statusCheckRollup")}


def fetch_checks(nodes, query=run_gh_checks):
    """失敗したチェックのある PR だけ、CI の内訳を読み、やり直しで置き換わったものを除く。

    集計では、失敗がやり直しの前のものかがわからない。内訳を読めなければ、集計のまま残す。
    """
    failed = {}
    for node in nodes:
        if has_failed_checks(node):
            failed.setdefault(node.get("id"), []).append(node)

    deadline = time.monotonic() + CHECKS_TIMEOUT_SEC

    def ask(ids, cursor):
        if time.monotonic() > deadline:
            raise GhError("offline")
        return query(ids, cursor)

    def read(pr_id, rollup):
        page, checks = rollup["contexts"], []
        for _ in range(CHECKS_PAGES):
            checks += page["nodes"]
            if not page["pageInfo"]["hasNextPage"]:
                break
            page = ask([pr_id], page["pageInfo"]["endCursor"])[pr_id]["contexts"]
        else:
            return
        settled = settle_checks(rollup["state"], checks)
        for node in failed[pr_id]:
            node["statusCheckRollup"] = settled

    def one(ids):
        try:
            rollups = ask(ids, None)
        except Exception:   # 想定外の応答でも、ふつうの一覧は生かす
            return
        for pr_id, rollup in rollups.items():
            try:
                read(pr_id, rollup)
            except Exception:
                pass

    ids = list(failed)
    if ids:
        with ThreadPoolExecutor(len(SEARCHES)) as pool:
            list(pool.map(one, [ids[i:i + CHECKS_SIZE] for i in range(0, len(ids), CHECKS_SIZE)]))


def fetch_search(terms, query=run_gh_query):
    """1つの検索の結果をすべて取得する。partial は、一部の PR が欠けているか。"""
    nodes, cursor, partial, viewer = [], None, False, None
    for _ in range(MAX_PAGES):
        viewer, search, had_errors = query(terms, cursor)
        partial = partial or had_errors or (search.get("issueCount") or 0) > SEARCH_LIMIT
        for node in search["nodes"] or []:
            if node and node.get("number"):
                nodes.append(node)
            else:
                partial = True
        if not search["pageInfo"]["hasNextPage"]:
            break
        cursor = search["pageInfo"]["endCursor"]
    else:
        partial = True
    return {"viewer": viewer, "nodes": nodes, "partial": partial, "at": time.time()}


def fetch_all(query=run_gh_query, checks=run_gh_checks):
    """({検索のキー: 結果}, {検索のキー: 失敗の種類}) を返す。"""
    def one(item):
        try:
            return item[0], fetch_search(item[2], query), None
        except GhError as e:
            return item[0], None, e.kind
        except Exception:   # 想定外の応答でも、ほかの検索の結果は生かす
            return item[0], None, "other"

    groups, failures = {}, {}
    with ThreadPoolExecutor(len(SEARCHES)) as pool:
        for key, group, kind in pool.map(one, SEARCHES):
            if kind:
                failures[key] = kind
            else:
                groups[key] = group
    fetch_checks([n for g in groups.values() for n in g["nodes"]], checks)
    return groups, failures


def organizations(groups):
    """取得した PR のリポジトリを持つ Organization。"""
    owners = [n["repository"].get("owner") or {} for g in groups.values() for n in g["nodes"]]
    return sorted({o["login"] for o in owners if o.get("__typename") == "Organization"})


def fetch_pending(org, known, scan=run_gh_scan, details=run_gh_nodes, checks=run_gh_checks):
    """Organization の open PR から、自分の Pending のレビューがあるものを取得する。

    known は、すでに取得していて、読み直さなくてよい PR の URL。
    """
    # アーカイブされたリポジトリでは、レビューを送信できない
    group = fetch_search("archived:false org:" + org, scan)
    ids = [n["id"] for n in group["nodes"] if has_pending(n) and n["url"] not in known]
    group["nodes"] = []
    for i in range(0, len(ids), PAGE_SIZE):
        nodes, had_errors = details(ids[i:i + PAGE_SIZE])
        group["partial"] = group["partial"] or had_errors or not all(nodes)
        group["nodes"] += [n for n in nodes if n and has_pending(n)]
    fetch_checks(group["nodes"], checks)
    return group


def fetch_merged(query=run_gh_merged):
    return fetch_search(MERGED_TERMS, query)


# Notion の GitHub 連携は、PR とページがつながると、ページへのリンクだけを書いたコメントを PR に付ける
NOTION_BOT = {"__typename": "Bot", "login": "notion-workspace"}
NOTION_HOSTS = ("app.notion.com", "www.notion.so")
_NOTION_COMMENT = re.compile(r'<a href="([^"]+)">((?:(?!</a>).)*)</a>', re.S)
_NOTION_PATH = re.compile(r"/[\w%./~-]*?([0-9a-f]{32})", re.A)


def notion_page(comment):
    """Notion の連携が付けたコメントなら、(ページの ID, {"title", "url"}) を返す。"""
    if comment.get("author") != NOTION_BOT:
        return None   # 誰でも同じ形のコメントを書けるので、連携のものだけを使う
    if comment.get("lastEditedAt") and comment.get("editor") != NOTION_BOT:
        return None   # リポジトリに書き込める人は、連携のコメントも書き換えられる
    link = _NOTION_COMMENT.fullmatch((comment.get("body") or "").strip())
    if not link:
        return None
    try:
        parts = urlsplit(html.unescape(link.group(1)))
    except ValueError:
        return None
    path = _NOTION_PATH.fullmatch(parts.path)
    if parts.scheme != "https" or parts.netloc not in NOTION_HOSTS or not path:
        return None
    return path.group(1), {"title": html.unescape(link.group(2)).strip() or "無題",
                           "url": "https://%s%s" % (parts.netloc, parts.path)}


def run_gh_notion(ids, cursor):
    """コメントの1ページを、PR ごとに返す。"""
    fields = ["ids[]=" + i for i in ids]
    if cursor:
        fields.append("endCursor=" + cursor)
    nodes, had_errors = gh_graphql(NOTION_QUERY, fields, lambda data: list(data["nodes"]), CHECKS_TIMEOUT_SEC)
    if had_errors:   # 欠けたコメントで、前回のリンクを消さない
        raise GhError("other")
    return nodes


def fetch_notion(ids, query=run_gh_notion):
    """PR につながる Notion のページを、{PR の URL: ページの一覧} で返す。

    読めなかった PR は含めない。
    """
    pages = {}
    deadline = time.monotonic() + CHECKS_TIMEOUT_SEC

    def ask(ids, cursor):
        if time.monotonic() > deadline:
            raise GhError("offline")
        return query(ids, cursor)

    def read(node):
        found, comments = {}, node["comments"]
        for page in range(1, NOTION_PAGES + 1):
            found.update(p for p in map(notion_page, _nodes(comments)) if p)
            if not comments["pageInfo"]["hasNextPage"] or page == NOTION_PAGES:
                break
            comments = ask([node["id"]], comments["pageInfo"]["endCursor"])[0]["comments"]
        pages[node["url"]] = [dict(p, id=i) for i, p in found.items()]

    def one(chunk):
        try:
            nodes = ask(chunk, None)
        except Exception as e:   # 想定外の応答でも、読めた PR の結果は生かす
            # 読めない PR が混ざっているだけなら、分ければほかの PR は読める
            if len(chunk) > 1 and getattr(e, "kind", "other") == "other":
                half = len(chunk) // 2
                one(chunk[:half])
                one(chunk[half:])
            return
        for node in nodes:
            try:
                read(node)
            except Exception:
                pass

    if ids:
        with ThreadPoolExecutor(len(SEARCHES)) as pool:
            list(pool.map(one, [ids[i:i + NOTION_SIZE] for i in range(0, len(ids), NOTION_SIZE)]))
    return pages


def merge_groups(groups):
    """検索の結果を、PR ごとに1件にまとめる。"""
    found, nodes = {}, {}
    # 同じ PR が複数の検索にあれば、新しく取得したほうの内容を使う
    for key, group in sorted(groups.items(), key=lambda item: item[1]["at"]):
        for node in group["nodes"]:
            found.setdefault(node["url"], set()).add(key)
            nodes[node["url"]] = (node, group["viewer"])
    for url, (node, _) in nodes.items():
        # 依頼の検索だけ前回の結果が残っているとき、レビューを終えた PR を「依頼中」に戻さない
        if "reviewed" in found[url] and not (node.get("reviewRequests") or {}).get("totalCount"):
            found[url].discard("requested")
    prs = [normalize_pr(node, viewer, found[url]) for url, (node, viewer) in nodes.items()]
    return newest_first(prs, "updated_at")


def newest_first(prs, key):
    prs = sorted(prs, key=lambda pr: pr[key], reverse=True)
    return sorted(prs, key=lambda pr: pr["bot"])   # 人の PR が、bot の大量の PR に埋もれないようにする


def add_merged(prs, group):
    """open の一覧 prs のあとに、マージ済みの PR を並べる。"""
    merged = {n["url"]: normalize_merged(n, group["viewer"]) for n in group["nodes"]}
    # マージは取り消せないので、open の検索の結果が古くても、マージ済みのほうが正しい
    return [pr for pr in prs if pr["url"] not in merged] + newest_first(merged.values(), "merged_at")


class PrCache:
    """GitHub の結果を持ち、必要なときに裏で1本だけ読み直す。時間が経っただけでは読み直さない。"""

    def __init__(self, fetch=fetch_all, fetch_pending=fetch_pending, fetch_merged=fetch_merged,
                 fetch_notion=fetch_notion):
        self._fetch = fetch
        self._fetch_pending = fetch_pending
        self._fetch_merged = fetch_merged
        self._fetch_notion = fetch_notion
        self._lock = threading.Lock()
        self._poked = threading.Condition(self._lock)
        self._soon = self._again = None   # イベントによる取得の予定(すぐ / 反映を待って)
        self._poking = False
        self._running = False
        self._redo = False    # 取得中に更新ボタンが押されたか
        self._shown = False   # 画面に一度でも渡したか
        self._tried_at = None
        self._groups = {}
        self._pending = {}    # Organization -> fetch_pending の結果
        self._pending_problems = []
        self._merged = None   # fetch_merged の結果
        self._merged_problem = False   # マージ済みの PR に、欠けや失敗があるか
        self._notion = {}      # PR の URL -> つながる Notion のページ
        self._notion_problem = False   # Notion のページに、読めなかったものがあると知らせるか
        self._scanning = self._scanned = False   # 探しているか / 一度でも探し終えたか
        self._scan_next = None   # 次に探すときに、読み直さなくてよい PR の URL
        self._prs = None
        self._problems = []
        self._fetched_at = None
        self._error = None

    def snapshot(self, force=False, back=False):
        """今の結果を返す。GitHub を読むのは、起動後の最初の表示、更新ボタン(force)、
        画面に戻ってきたとき(back)だけ。back では、取得したばかりなら読まない。

        失敗しても自動ではやり直さない。画面に理由を出し、更新ボタンに任せる。
        """
        with self._lock:
            # 画面を開く前にイベントで取得していても、古いことがあるので、最初の表示では取得する
            wanted = force or not self._shown or (back and (
                self._tried_at is None or time.monotonic() - self._tried_at >= BACK_MIN_SEC))
            self._shown = True
            if force and self._running:
                self._redo = True   # 押す前に始まった取得には、最新の変化が入っていないことがある
            elif wanted and not self._running:
                self._running = True
                threading.Thread(target=self._refresh, daemon=True).start()
            prs = None if self._prs is None else [
                dict(classify(pr), notion=self._notion.get(pr["url"], []))
                for pr in self._prs if not is_expired(pr)]
            return {"prs": prs, "problems": self._problems + self._pending_problems,
                    "fetched_at": self._fetched_at, "error": self._error,
                    "refreshing": self._running, "merged_problem": self._merged_problem,
                    "notion_problem": self._notion_problem,
                    "scanning": self._scanning, "scanned": self._scanned}

    def poke(self):
        """PR が変わったという知らせを受ける。すぐ1回と、GitHub への反映を待ってもう1回取得する。

        続けて呼ばれたら、まとめて取得する。取得中に呼ばれたら、終わってから取得し直す。
        """
        with self._lock:
            now = time.monotonic()
            if self._soon is None:
                self._soon = now
            self._again = now + POKE_AGAIN_SEC
            self._poked.notify()
            if not self._poking:
                self._poking = True
                threading.Thread(target=self._serve_pokes, daemon=True).start()

    def _serve_pokes(self):
        while True:
            with self._lock:
                due = [t for t in (self._soon, self._again) if t is not None]
                if not due:
                    self._poking = False
                    return
                now = time.monotonic()
                at = min(due)
                if self._tried_at is not None:
                    at = max(at, self._tried_at + POKE_MIN_SEC)
                if self._running or at > now:
                    self._poked.wait(max(at - now, 0.5) if self._running else at - now)
                    continue
                self._soon = None
                if self._again is not None and self._again <= now:
                    self._again = None
                self._running = True
            self._refresh()

    def _refresh(self):
        while self._refresh_once():
            pass

    def _refresh_once(self):
        """1回取得する。続けてもう1回取得するなら True を返す。"""
        # 想定外の応答で例外が出ても、取得中のまま止まらないよう、計算はすべて try の中で済ませる
        try:
            groups, failures = self._fetch()
            # 失敗した検索は、前回の結果を残す(gh のアカウントを切り替えたときを除く)
            viewers = {g["viewer"] for g in groups.values()}
            merged = {k: g for k, g in self._groups.items() if g["viewer"] in viewers}
            merged.update(groups)
            problems = search_problems(merged, groups, failures) if groups else []
            # 1つも取得できなかったときだけ、全体の失敗にする
            error = None if groups else GhError(next(iter(failures.values()))).as_dict()
            if not error:
                known = {n["url"] for g in groups.values() for n in g["nodes"]}
                with self._lock:
                    self._show(merged, self._pending)
                    self._problems = problems
                    self._fetched_at = time.time()
                    self._scan_next = known
                    if not self._scanning:
                        self._scanning = True
                        threading.Thread(target=self._serve_scans, daemon=True).start()
        except Exception:   # 想定外の応答でも、画面を「読み込み中」のまま止めない
            error = GhError("other").as_dict()
        with self._lock:
            redo = self._running = self._redo
            self._redo = False
            self._tried_at = time.monotonic()
            self._error = error
            return redo

    def _show(self, groups, pending):
        """一覧を作り直す。ロックの中で呼ぶ。"""
        orgs = organizations(groups)
        viewers = {g["viewer"] for g in groups.values()}
        pending = {o: g for o, g in pending.items() if o in orgs and g["viewer"] in viewers}
        prs = merge_all(groups, pending)
        if self._merged and self._merged["viewer"] not in viewers:   # gh のアカウントを切り替えた
            self._merged = None
        if self._merged:
            prs = add_merged(prs, self._merged)
        self._groups, self._pending, self._prs = groups, pending, prs

    def _serve_scans(self):
        """取得のたびに1回、検索では見つからない Pending のレビューと、マージ済みの PR と、
        Notion のページを探す。

        遅くても一覧の更新を妨げないよう、取得とは別に行う。探している間に次の取得が
        終わったら、探し終えてから、まとめてもう1回探す。
        """
        while True:
            with self._lock:
                known, self._scan_next = self._scan_next, None
                if known is None:
                    self._scanning = False
                    return
                orgs = organizations(self._groups)
            try:
                self._scan(orgs, known)
            except Exception:   # 想定外の応答でも、ふつうの一覧は生かす
                pass
            with self._lock:
                self._scanned = True
            try:
                self._read_notion()
            except Exception:   # 想定外の応答でも、次に探すのを止めない
                with self._lock:
                    self._notion_problem = True

    def _scan(self, orgs, known):
        def one(org):
            try:
                return org, self._fetch_pending(org, known), None
            except GhError as e:
                return org, None, e.kind
            except Exception:
                return org, None, "other"

        with ThreadPoolExecutor(len(SEARCHES) + 1) as pool:
            pool.submit(self._read_merged)
            results = list(pool.map(one, orgs))
            with self._lock:   # マージ済みの PR を待たずに、submit待ちを出す
                self._show(self._groups, dict(self._pending, **{o: g for o, g, _ in results if g}))
                self._pending_problems = [
                    problem("submit待ちのPR(%s)" % org, self._pending.get(org), kind)
                    for org, group, kind in results if kind or group["partial"]]
                self._scanned = True


    def _read_merged(self):
        """マージ済みの PR を読む。失敗しても、警告は出さず、前回の結果を残す。"""
        before = self._merged
        try:
            group = self._fetch_merged()
            with self._lock:
                self._merged = group
                try:
                    self._show(self._groups, self._pending)
                except Exception:   # 想定外の応答で、ふつうの一覧まで作れなくしない
                    self._merged = before
                    raise
                self._merged_problem = group["partial"]
        except Exception:
            with self._lock:
                self._merged_problem = True

    def _read_notion(self):
        """一覧にある PR につながる Notion のページを読む。読めなかった PR は、前回の結果を残す。"""
        with self._lock:
            groups = [*self._groups.values(), *self._pending.values(), self._merged or {"nodes": []}]
            wanted = {n["url"]: n["id"] for g in groups for n in g["nodes"] if n.get("id")}
        # 一緒に読む PR と順番を毎回変え、読めない PR や時間切れの影響を、いつも同じ PR が受けないようにする
        ids = random.sample(list(wanted.values()), len(wanted))
        pages = self._fetch_notion(ids)
        with self._lock:
            self._notion = {url: p for url, p in {**self._notion, **pages}.items() if url in wanted}
            # ページが1つもなければ、Notion を使っていない人かもしれないので、1つも読めなかったときだけ知らせる
            self._notion_problem = not wanted.keys() <= pages.keys() and (not pages or any(self._notion.values()))


def merge_all(groups, pending):
    # Organization の名前が、SEARCHES のキーと重ならないようにする
    return merge_groups(dict(groups, **{"pending:" + o: g for o, g in pending.items()}))


def problem(label, group, failure):
    """画面に出す、取得の問題。group は表示に使っている結果、failure は失敗の種類(なければ None)。"""
    return {"label": label, "kind": "failed" if failure else "partial",
            "previous": bool(failure and group),
            "partial": bool(group and group["partial"]),
            "message": GhError.MESSAGES[failure] if failure else ""}


def search_problems(merged, groups, failures):
    """取得できなかった検索の一覧。

    previous は前回の結果を表示しているか、partial はその結果に欠けがあるか。
    """
    problems = []
    for key, label, _ in SEARCHES:
        if key in failures:
            problems.append(problem(label, merged.get(key), failures[key]))
        elif groups[key]["partial"]:
            problems.append(problem(label, groups[key], None))
    return problems


# ------------------------------------------------------------ セッションとの対応づけ


_meta_cache = {}   # path -> (mtime_ns, session | None)
_repo_cache = {}   # folder -> (確認した時刻, "owner/name" | None)
REPO_CACHE_SEC = 600


def _list(value):
    return value if isinstance(value, list) else []


def _text(value):
    return value if isinstance(value, str) else ""


def parse_session(d):
    if not isinstance(d, dict) or not SESSION_ID_RE.fullmatch(_text(d.get("sessionId"))):
        return None
    written = []
    for item in _list(d.get("writtenBranches")):
        folder, sep, branch = _text(item).partition("\0")   # "フォルダ\0ブランチ"
        if sep and branch:
            written.append((folder, branch))
    active = d.get("lastActivityAt")
    return {
        "id": d["sessionId"],
        "title": _text(d.get("title")) or "(無題のセッション)",
        "archived": bool(d.get("isArchived")),
        "active": active if isinstance(active, (int, float)) else 0,
        "prs": [p for p in _list(d.get("prs")) if isinstance(p, dict)],
        "branch": _text(d.get("branch")),
        "folders": [f for f in (_text(d.get(k)) for k in
                                ("worktreePath", "cwd", "originCwd")) if f],
        "written": written,
        "worked": [b for b in _list(d.get("workedBranches")) if isinstance(b, str)],
    }


def load_sessions(root=None):
    sessions = []
    for base, _, files in os.walk(root or SESSIONS_DIR):
        for name in files:
            if not (name.startswith("local_") and name.endswith(".json")):
                continue
            path = os.path.join(base, name)
            try:
                mtime = os.stat(path).st_mtime_ns
                cached = _meta_cache.get(path)
                if not cached or cached[0] != mtime:
                    with open(path, encoding="utf-8") as f:
                        cached = (mtime, parse_session(json.load(f)))
                    _meta_cache[path] = cached
            except (OSError, ValueError, RecursionError):
                continue
            if cached[1]:
                sessions.append(cached[1])
    return sessions


def parse_remote(url):
    m = re.search(r"(?:^|[@/])(?:ssh\.)?github\.com(?:-[\w-]+)?(?::443)?[:/]+([^/\s:]+/[^/\s]+?)(?:\.git)?/?$", url.strip())
    return m.group(1).lower() if m else None


def repo_of_folder(folder):
    """フォルダの origin が指す GitHub リポジトリ(小文字の owner/name)。わからなければ None。"""
    cached = _repo_cache.get(folder)
    now = time.monotonic()
    if cached and now - cached[0] < REPO_CACHE_SEC:
        return cached[1]
    repo = None
    # 片付けられた worktree は、元のリポジトリで確かめる
    for path in (folder, folder.split("/.claude/worktrees/")[0]):
        if not os.path.isdir(path):
            continue
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        try:
            p = subprocess.run(["git", "-C", path, "config", "--get", "remote.origin.url"],
                               capture_output=True, timeout=5, env=env,
                               stdin=subprocess.DEVNULL)
            repo = parse_remote(p.stdout.decode("utf-8", "replace"))
        except (OSError, subprocess.TimeoutExpired):
            pass
        break
    _repo_cache[folder] = (now, repo)
    return repo


def is_linked(session, pr, repo_of=repo_of_folder):
    """セッションが PR を作った、または PR のブランチで作業したか。

    アプリの記録(prs)に載っているだけでは、PR を読んだだけのことがあるので足りない。
    """
    repo, branch = pr["repo"].lower(), pr["branch"]
    entry = next((e for e in session["prs"]
                  if _text(e.get("host") or "github.com").lower() == "github.com"
                  and _text(e.get("repo")).lower() == repo
                  and e.get("prNumber") == pr["number"]), None)
    if entry:
        if any(entry.get(k) for k in ("dismissed", "notOwnRead")):
            return False
        # inherited は fork 元から引き継いだ記録。fork 後の作業は、ブランチで確かめる
        if entry.get("own") is True and not entry.get("inherited"):
            return True

    # ブランチ名は別のリポジトリと重なりうるので、リポジトリも確かめる
    head = (pr.get("head_repo") or repo).lower()
    mine = "author" in pr["relations"]
    folders = [f for f, b in session["written"] if b == branch]
    # 他の人の PR は、レビューのために手元に出しただけのことがあるので、書き込みの記録だけを見る
    if mine and session["branch"] == branch:
        folders += session["folders"]
    # 他の人の fork が削除されていると、ブランチのリポジトリを確かめられない
    known = mine or pr.get("head_repo")
    if known and any(repo_of(f) == head for f in folders):
        return True
    # フォルダから確かめられないときは、アプリが記録したリポジトリと番号を根拠にする
    if mine and entry and not entry.get("onlySeen") and not entry.get("inherited"):
        if branch in session["worked"]:
            return True
        return bool(folders) and all(repo_of(f) is None for f in folders)
    return False


def sessions_for(pr, sessions, repo_of=repo_of_folder):
    hits = [s for s in sessions if is_linked(s, pr, repo_of)]
    hits.sort(key=lambda s: (s["archived"], -s["active"]))
    return [{"id": s["id"], "title": s["title"], "archived": s["archived"]} for s in hits]


# ------------------------------------------------------------ HTTP


def _read(*parts):
    with open(os.path.join(BASE_DIR, *parts), "rb") as f:
        return f.read()


# プラグインの更新で元のフォルダが消えても動くよう、起動時に読み込んでおく
VERSION = json.loads(_read(".claude-plugin", "plugin.json").decode("utf-8"))["version"]
STATIC = {
    "/": (_read("static", "index.html"), "text/html; charset=utf-8"),
    "/app.js": (_read("static", "app.js"), "text/javascript; charset=utf-8"),
    "/style.css": (_read("static", "style.css"), "text/css; charset=utf-8"),
}
CACHE = PrCache()
ALERTS = notifications.Alerts()


def open_session(session_id, archived=False):
    # claude://code/continue はアーカイブ済みに対応していないので、アーカイブ済みはアプリの別のリンクで開く
    url = ("claude://claude.ai/epitaxy/" if archived else "claude://code/continue?session=") + session_id
    return subprocess.run(["/usr/bin/open", url], check=False, capture_output=True).returncode == 0


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code, body, ctype="text/plain; charset=utf-8"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; style-src 'self'; img-src data:; "
            "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def _host_ok(self):
        """DNS リバインディング対策。"""
        port = self.server.server_address[1]
        return (self.headers.get("Host") or "") in (
            "127.0.0.1:%d" % port, "localhost:%d" % port)

    def _own_page(self):
        """独自ヘッダーは、別サイトのページからは(プリフライトなしに)付けられない。"""
        return self.headers.get("X-PR-Dashboard") == "1"

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, "forbidden")
        parts = urlsplit(self.path)
        if parts.path in STATIC:
            body, ctype = STATIC[parts.path]
            return self._send(200, body, ctype)
        if parts.path == "/health":
            return self._send(200, "pr-dashboard " + VERSION)
        if parts.path == "/api/prs":
            # 別サイトのページから、GitHub の再取得を起こせないようにする。版だけは返し、
            # このヘッダーを付けない 0.1.0 の画面が、新しい版を読み込み直せるようにする
            if not self._own_page():
                return self._send(200, json.dumps({"version": VERSION, "prs": None,
                                                   "problems": [], "error": None}),
                                  "application/json; charset=utf-8")
            data = CACHE.snapshot(force=parts.query == "force=1",
                                  back=parts.query == "back=1")
            data["version"] = VERSION
            data["alerts"] = ALERTS.list()
            if data["prs"] is not None:
                sessions = load_sessions()
                data["prs"] = [dict(pr, sessions=sessions_for(pr, sessions))
                               for pr in data["prs"]]
            return self._send(200, json.dumps(data),
                              "application/json; charset=utf-8")
        return self._send(404, "not found")

    def do_POST(self):
        if not self._host_ok() or not self._own_page():
            return self._send(403, "forbidden")
        if self.path == "/api/quit":   # 新しい版の launch が、古い版を止めるときに使う
            self._send(200, "bye")
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return None
        if self.path == "/api/refresh":   # hook.py が、Claude が PR を変えたときに使う
            CACHE.poke()
            return self._send(202, "accepted")
        m = re.fullmatch(r"/api/sessions/(%s)/open" % SESSION_ID_RE.pattern, self.path)
        if not m:
            return self._send(404, "not found")
        # アプリが管理しているセッションだけを開く
        known = {s["id"]: s["archived"] for s in load_sessions()}
        if m.group(1) not in known:
            return self._send(403, "unknown session")
        if not open_session(m.group(1), known[m.group(1)]):
            return self._send(502, "open failed")
        return self._send(200, "ok")


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self):
        # HTTPServer.server_bind はホスト名の逆引きで待たされることがあるので通らない
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def open_window():
    p = subprocess.run(["/usr/bin/open", "-na", "Google Chrome", "--args", "--app=" + URL],
                       check=False, capture_output=True)
    if p.returncode != 0:
        subprocess.run(["/usr/bin/open", URL], check=False, capture_output=True)


def ask(method, path):
    """稼働中のサーバーに問い合わせる。応答がなければ空文字列。"""
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=2)
    try:
        conn.request(method, path, headers={"X-PR-Dashboard": "1"})
        return conn.getresponse().read().decode("utf-8", "replace")
    except (OSError, http.client.HTTPException):
        return ""
    finally:
        conn.close()


def running_version():
    """稼働中の pr-dashboard の版。動いていなければ None。"""
    name, _, version = ask("GET", "/health").partition(" ")
    return version if name == "pr-dashboard" else None


def port_in_use():
    try:
        socket.create_connection(("127.0.0.1", PORT), 1).close()
        return True
    except OSError:
        return False


def version_key(version):
    return tuple(int(n) for n in re.findall(r"\d+", version))


def launch(force_window):
    """動いていなければ起動する。自分より古い版が動いていれば入れ替える。"""
    running = running_version()
    # ウィンドウは、ポートの確保に成功したサーバー自身が開く(同時に起動しても1枚になる)
    args = ["--open"]
    if running is not None:
        if version_key(running) >= version_key(VERSION):
            if force_window:
                open_window()
            return
        ask("POST", "/api/quit")
        for _ in range(30):
            if running_version() is None:
                break
            time.sleep(0.1)
        if not force_window:   # 開いているウィンドウが、新しい版を読み込み直す
            args = []
    elif port_in_use():   # 別のアプリのポートを横取りしない
        return
    # フックの終了や、作業フォルダ(worktree など)の片付けに巻き込まれないよう切り離す
    subprocess.Popen([sys.executable, os.path.abspath(__file__)] + args, cwd=HOME,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


def main(argv):
    if "--launch" in argv:
        launch("--open" in argv)
        return 0
    try:
        server = Server(("127.0.0.1", PORT), Handler)
    except OSError as e:
        print("ポート %d で待ち受けられません: %s" % (PORT, e.strerror), file=sys.stderr)
        return 1
    notifications.Watcher(gh_get, CACHE.poke, ALERTS.add).start()
    if "--open" in argv:
        threading.Thread(target=open_window, daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
