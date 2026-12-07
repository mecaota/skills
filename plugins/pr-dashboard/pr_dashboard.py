#!/usr/bin/env python3
"""自分の open PR を一覧するローカルダッシュボード(標準ライブラリのみ、Python 3.9 以降)。

GitHub は gh CLI のログインを使って読むだけで、書き込みはしない。
"""
import datetime
import http.client
import json
import os
import re
import shutil
import socket
import socketserver
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

HOME = os.path.expanduser("~")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PORT = int(os.environ.get("PR_DASH_PORT") or "8788")
URL = "http://127.0.0.1:%d/" % PORT
SESSIONS_DIR = os.environ.get("PR_DASH_SESSIONS_DIR") or os.path.join(
    HOME, "Library", "Application Support", "Claude", "claude-code-sessions")
STALE_DAYS = 30       # これより長く更新がない PR は、一覧の最後に回す
REFRESH_SEC = 60      # 画面が開いている間、GitHub を読み直す間隔
MIN_REFRESH_SEC = 5   # 手動更新の最短間隔
GH_TIMEOUT_SEC = 40
PAGE_SIZE = 50
MAX_PAGES = 20        # GitHub の検索が返す上限(1000件)に合わせる
SESSION_ID_RE = re.compile(r"local_[A-Za-z0-9-]{1,64}")

QUERY = """
query($endCursor: String) {
  search(type: ISSUE, first: %d, after: $endCursor,
         query: "is:pr is:open author:@me sort:updated-desc") {
    issueCount
    pageInfo { hasNextPage endCursor }
    nodes { ... on PullRequest {
      number title url isDraft updatedAt headRefName mergeable
      repository { nameWithOwner }
      headRepository { nameWithOwner }
      totalCommentsCount
      reviewDecision
      author { login }
      latestOpinionatedReviews(first: 50) { nodes { state } }
      latestReviews(first: 50) { nodes { state author { login } } }
      reviewRequests { totalCount }
      reviewThreads(first: 100) { totalCount nodes {
        isResolved comments(first: 1) { nodes { state } }
      } }
      statusCheckRollup { state contexts(first: 1) {
        checkRunCountsByState { state count }
        statusContextCountsByState { state count }
      } }
    } }
  }
}
""" % PAGE_SIZE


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
    me = (node.get("author") or {}).get("login")
    if any(r.get("state") == "COMMENTED" and (r.get("author") or {}).get("login") != me
           for r in _nodes(node.get("latestReviews"))):
        return "commented"
    return "none"


_CI_STATES = {"SUCCESS": "success", "FAILURE": "failure", "ERROR": "failure",
              "PENDING": "running", "EXPECTED": "running"}
_CHECK_FAILED = {"FAILURE", "ERROR", "TIMED_OUT", "CANCELLED",
                 "ACTION_REQUIRED", "STARTUP_FAILURE"}
_CHECK_RUNNING = {"PENDING", "EXPECTED", "QUEUED", "IN_PROGRESS", "WAITING",
                  "REQUESTED"}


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


def is_stale(updated_at):
    updated = datetime.datetime.strptime(updated_at, "%Y-%m-%dT%H:%M:%SZ")
    return datetime.datetime.utcnow() - updated > datetime.timedelta(days=STALE_DAYS)


def lane(pr):
    """一覧の区分。stale / draft / fix(対応が要る) / approved / waiting / idle(依頼なし)。"""
    if is_stale(pr["updated_at"]):
        return "stale"
    if pr["draft"]:
        return "draft"
    if (pr["review"] == "changes_requested" or pr["ci"]["state"] == "failure"
            or pr["conflict"]):
        return "fix"
    if pr["review"] == "approved":
        return "approved"
    return "waiting" if pr["requested"] else "idle"


def normalize_pr(node):
    threads = node.get("reviewThreads") or {}
    thread_nodes = _nodes(threads)
    pr = {
        "repo": node["repository"]["nameWithOwner"],
        "head_repo": (node.get("headRepository") or {}).get("nameWithOwner"),
        "number": node["number"],
        "title": node["title"],
        "url": node["url"],
        "branch": node["headRefName"],
        "draft": bool(node["isDraft"]),
        "updated_at": node["updatedAt"],
        "comments": node.get("totalCommentsCount") or 0,
        "unresolved": sum(1 for t in thread_nodes if not t.get("isResolved") and not _pending(t)),
        "unresolved_more": (threads.get("totalCount") or 0) > len(thread_nodes),
        "review": review_state(node),
        "requested": bool((node.get("reviewRequests") or {}).get("totalCount")),
        "ci": ci_status(node),
        "conflict": node.get("mergeable") == "CONFLICTING",
    }
    pr["lane"] = lane(pr)
    return pr


def _pending(thread):
    """自分がまだ送信していない、下書きのレビューコメントか。"""
    return any(c.get("state") == "PENDING" for c in _nodes(thread.get("comments")))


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


def run_gh_query(cursor):
    gh = find_gh()
    if not gh:
        raise GhError("gh_missing")
    cmd = [gh, "api", "graphql", "--hostname", "github.com", "-f", "query=" + QUERY]
    if cursor:
        cmd += ["-f", "endCursor=" + cursor]
    env = dict(os.environ, GH_PROMPT_DISABLED="1", NO_COLOR="1",
               GH_NO_UPDATE_NOTIFIER="1")
    try:
        p = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True,
                           timeout=GH_TIMEOUT_SEC, env=env)
    except FileNotFoundError:
        raise GhError("gh_missing")
    except subprocess.TimeoutExpired:
        raise GhError("offline")
    except OSError:
        raise GhError("other")
    try:
        search = json.loads(p.stdout.decode("utf-8"))["data"]["search"]
        search["nodes"], search["pageInfo"]["hasNextPage"]
    except (ValueError, KeyError, TypeError):
        raise GhError(classify_gh_error(
            p.returncode, p.stderr.decode("utf-8", "replace")))
    # GraphQL の部分エラー(一部の組織が見えないなど)では、data があっても終了コードは 0 にならない
    return search, p.returncode != 0


def fetch_prs(query=run_gh_query):
    """(PRの一覧, 一部が欠けているか) を返す。"""
    prs, seen, cursor, partial = [], set(), None, False
    for _ in range(MAX_PAGES):
        search, had_errors = query(cursor)
        partial = partial or had_errors
        for node in search["nodes"] or []:
            if not node or not node.get("number"):
                partial = True
                continue
            pr = normalize_pr(node)
            if pr["url"] not in seen:   # ページをまたいで順序が動いたときの重複
                seen.add(pr["url"])
                prs.append(pr)
        if not search["pageInfo"]["hasNextPage"]:
            return prs, partial
        cursor = search["pageInfo"]["endCursor"]
    return prs, True


class PrCache:
    """GitHub の結果を持ち、古くなったら裏で1本だけ読み直す。"""

    def __init__(self, fetch=fetch_prs):
        self._fetch = fetch
        self._lock = threading.Lock()
        self._running = False
        self._tried_at = None
        self._prs = None
        self._partial = False
        self._fetched_at = None
        self._error = None

    def snapshot(self, force=False):
        with self._lock:
            age = None if self._tried_at is None else time.monotonic() - self._tried_at
            limit = MIN_REFRESH_SEC if force else REFRESH_SEC
            if not self._running and (age is None or age >= limit):
                self._running = True
                threading.Thread(target=self._refresh, daemon=True).start()
            return {"prs": self._prs, "partial": self._partial,
                    "fetched_at": self._fetched_at, "error": self._error,
                    "refreshing": self._running}

    def _refresh(self):
        prs = None
        partial = False
        try:
            prs, partial = self._fetch()
            error = None
        except GhError as e:
            error = e.as_dict()
        except Exception:   # 想定外の応答でも、画面を「読み込み中」のまま止めない
            error = GhError("other").as_dict()
        with self._lock:
            self._running = False
            self._tried_at = time.monotonic()
            self._error = error
            if error is None:   # 失敗したときは、前回の一覧を残す
                self._prs, self._partial = prs, partial
                self._fetched_at = time.time()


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
    folders = [f for f, b in session["written"] if b == branch]
    if session["branch"] == branch:
        folders += session["folders"]
    if any(repo_of(f) == head for f in folders):
        return True
    # フォルダから確かめられないときは、アプリが記録したリポジトリと番号を根拠にする
    if entry and not entry.get("onlySeen") and not entry.get("inherited"):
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


def open_session(session_id):
    return subprocess.run(
        ["/usr/bin/open", "claude://code/continue?session=" + session_id],
        check=False, capture_output=True).returncode == 0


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
            data = CACHE.snapshot(force=parts.query == "force=1")
            data["version"] = VERSION
            if data["prs"] is not None:
                sessions = load_sessions()
                data["prs"] = [dict(pr, sessions=sessions_for(pr, sessions))
                               for pr in data["prs"]]
            return self._send(200, json.dumps(data),
                              "application/json; charset=utf-8")
        return self._send(404, "not found")

    def do_POST(self):
        # 独自ヘッダーは別サイトのページからは(プリフライトなしに)付けられない
        if not self._host_ok() or self.headers.get("X-PR-Dashboard") != "1":
            return self._send(403, "forbidden")
        if self.path == "/api/quit":   # 新しい版の launch が、古い版を止めるときに使う
            self._send(200, "bye")
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return None
        m = re.fullmatch(r"/api/sessions/(%s)/open" % SESSION_ID_RE.pattern, self.path)
        if not m:
            return self._send(404, "not found")
        # アプリが管理しているセッションだけを開く。
        # アーカイブ済みは、アプリの claude://code/continue が対応していない
        if m.group(1) not in {s["id"] for s in load_sessions() if not s["archived"]}:
            return self._send(403, "unknown session")
        if not open_session(m.group(1)):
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
