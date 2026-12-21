"""GitHub の通知を見張り、PR に動きがあれば知らせる。

通知は読むだけで、既読にはしない。
"""
import collections
import datetime
import json
import re
import subprocess
import threading
import time

POLL_SEC = 60            # X-Poll-Interval がないときの間隔。これより短くはしない
MAX_BACKOFF_SEC = 900
MAX_WAIT_SEC = 3600      # レート制限の解除を待つ上限
GRACE_SEC = 300          # 通知が前後して届いても拾えるようにする幅
MAX_BANNERS = 3          # 一度に出す通知。これより多ければ1つにまとめる
MAX_ALERTS = 20          # 画面に渡すために持っておく通知
GH_TIMEOUT_SEC = 40
PATH = "/notifications?per_page=50"   # ETag が変わらないよう、いつも同じ URL で読む

# reason は「起きたこと」ではなく「自分に届いた理由」。レビュー依頼のあとの push でも
# review_requested のままなので、「依頼された」とは言い切らない
LABELS = {
    "review_requested": "レビュー担当の PR に動きがあります",
    "assign": "アサインされた PR に動きがあります",
    "author": "自分の PR に動きがあります",
    "comment": "コメントした PR に動きがあります",
    "mention": "メンションされた PR に動きがあります",
    "team_mention": "チームがメンションされた PR に動きがあります",
}
UNRELATED = {"Issue", "Release", "Discussion", "Commit", "RepositoryInvitation",
             "RepositoryVulnerabilityAlert", "RepositoryDependabotAlertsThread",
             "RepositoryAdvisory"}
PR_URL_RE = re.compile(r"https://api\.github\.com/(repos/([\w.-]+/[\w.-]+)/pulls/(\d+))", re.ASCII)


def clean(text):
    """制御文字(表示の向きを変える文字を含む)を除き、短くする。"""
    return "".join(c if c.isprintable() else " " for c in text)[:120]


class Alerts:
    """画面に出してもらう通知を、新しいものだけ持つ。

    id は作った時刻(ミリ秒)で、必ず増える。画面は、どこまで出したかをこれで覚えるので、
    サーバーが再起動して一覧が空になっても、同じ番号を使い回すことはない。
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._items = collections.deque(maxlen=MAX_ALERTS)

    def add(self, title, where, text, url):
        """url は、クリックで開く PR。None なら、ダッシュボードを前面に出す。"""
        with self._lock:
            last = self._items[-1]["id"] if self._items else 0
            self._items.append({"id": max(int(time.time() * 1000), last + 1), "title": title,
                                "body": clean(where) + "\n" + clean(text) if where else clean(text),
                                "url": url})

    def list(self):
        with self._lock:
            return list(self._items)


def parse_response(raw):
    """gh api -i の出力を (ステータス, ヘッダー, 本文) に分ける。応答がなければステータスは None。"""
    head, _, body = raw.decode("utf-8", "replace").replace("\r\n", "\n").partition("\n\n")
    lines = head.split("\n")
    m = re.match(r"HTTP/\S+ (\d{3})\b", lines[0])
    if not m:
        return None, {}, ""
    headers = {}
    for line in lines[1:]:
        name, _, value = line.partition(":")
        headers[name.strip().lower()] = value.strip()
    return int(m.group(1)), headers, body


def gh_get(gh, env, path, etag=None):
    """gh で GET する。304 でも gh の終了コードは 1 なので、終了コードは見ない。"""
    cmd = [gh, "api", "-i", "--hostname", "github.com", "--method", "GET", path]
    if etag:
        cmd += ["-H", "If-None-Match: " + etag]
    try:
        p = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True,
                           timeout=GH_TIMEOUT_SEC, env=env)
    except (OSError, subprocess.SubprocessError):
        return None, {}, ""
    return parse_response(p.stdout)


def _number(value, default=0):
    return int(value) if value and re.fullmatch(r"\d{1,12}", value) else default


def _time(text):
    return datetime.datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")


class Watcher:
    """get(path, etag) で GitHub を読み、動きがあれば on_change() と banner() を呼ぶ。

    起動して最初に読んだ通知は、既存のものとして覚えるだけにする。このため、状態を
    保存しなくても、再起動で同じ通知を出すことはない。
    """

    def __init__(self, get, on_change, banner):
        self._get = get
        self._on_change = on_change
        self._banner = banner
        self._etag = None
        self._seen = None      # {スレッドの id: 更新日時}
        self._newest = datetime.datetime.min
        self._errors = 0
        self._bots = {}        # PR のパス -> 作成者が bot か
        self._asking = True    # この回で、PR の作成者をまだ問い合わせてよいか

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            try:
                wait = self.poll()
            except Exception:   # 想定外の応答でも、見張りを止めない
                wait = MAX_BACKOFF_SEC
            time.sleep(wait)

    def poll(self):
        """通知を1回確かめ、次に確かめるまでの秒数を返す。"""
        status, headers, body = self._get(PATH, self._etag)
        interval = max(POLL_SEC, _number(headers.get("x-poll-interval")))
        if status is None:   # オフラインや未ログイン。戻ったらすぐ気づけるよう、間隔は延ばさない
            return interval
        if status not in (200, 304):
            self._errors += 1
            waits = [interval, min(POLL_SEC * 2 ** min(self._errors, 10), MAX_BACKOFF_SEC),
                     _number(headers.get("retry-after"))]
            if headers.get("x-ratelimit-remaining") == "0":
                waits.append(int(_number(headers.get("x-ratelimit-reset")) - time.time()) + 1)
            return min(max(waits), MAX_WAIT_SEC)
        if status == 200:
            fresh = self._take_new(json.loads(body))
            self._etag = headers.get("etag")
            self._announce(fresh)
        self._errors = 0
        return interval

    def _take_new(self, items):
        first = self._seen is None
        seen = {} if first else self._seen
        floor = self._newest
        if floor > datetime.datetime.min:
            floor -= datetime.timedelta(seconds=GRACE_SEC)
        fresh = []
        for item in items:
            at = _time(item["updated_at"])
            # 既読が進むと、古い通知が1ページ目に上がってくる。それは新着として扱わない
            if not first and at > seen.get(item["id"], floor):
                fresh.append(item)
            seen[item["id"]] = at
            self._newest = max(self._newest, at)
        self._seen = seen
        return fresh

    def _announce(self, fresh):
        # PullRequest や CheckSuite(CI の完了)など。種類の一覧は公開されていないので、
        # PR と関係がないとわかるもの以外は、すべて一覧に反映する
        if any(i["subject"]["type"] not in UNRELATED for i in fresh):
            self._on_change()
        rows = []
        self._asking = True
        for item in fresh:
            m = PR_URL_RE.fullmatch(item["subject"].get("url") or "")
            label = LABELS.get(item["reason"])
            if m and label and not self._is_bot(m.group(1)):
                rows.append((label, "%s #%s" % m.group(2, 3), item["subject"]["title"],
                             "https://github.com/%s/pull/%s" % m.group(2, 3)))
        if len(rows) > MAX_BANNERS:
            rows = [("%d 件の PR に動きがあります" % len(rows), "",
                     "、".join(row[1] for row in rows), None)]
        for row in rows:
            self._banner(*row)

    def _is_bot(self, path):
        """PR の作成者が bot か。わからなければ、知らせそびれないよう bot でないとみなす。"""
        if path not in self._bots:
            if not self._asking:
                return False
            status, _, body = self._get(path, None)
            if status != 200:
                self._asking = False   # オフラインや制限中に、問い合わせを続けない
                return False
            self._bots[path] = (json.loads(body).get("user") or {}).get("type") == "Bot"
        return self._bots[path]
