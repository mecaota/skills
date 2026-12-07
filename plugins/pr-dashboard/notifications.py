"""GitHub の通知を見張り、PR に動きがあれば知らせる。

通知は読むだけで、既読にはしない。
"""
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
MAX_BANNERS = 3          # 一度に出す macOS の通知。これより多ければ1枚にまとめる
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
PR_URL_RE = re.compile(r"https://api\.github\.com/(repos/([\w.-]+/[\w.-]+)/pulls/(\d+))")

# 外部から来る文字列は、スクリプトに連結せず引数で渡す。
# 1番目は固定の文言にする(「-」で始まると、osascript のオプションと解釈されるため)
BANNER_SCRIPT = """on run argv
display notification (item 3 of argv) with title (item 1 of argv) subtitle (item 2 of argv)
end run"""


def clean(text):
    """制御文字(表示の向きを変える文字を含む)を除き、短くする。"""
    return "".join(c if c.isprintable() else " " for c in text)[:120]


def show_banner(title, subtitle, body):
    try:
        subprocess.run(["/usr/bin/osascript", "-e", BANNER_SCRIPT,
                        clean(title), clean(subtitle), clean(body)],
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        pass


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

    def __init__(self, get, on_change, banner=show_banner, banners=True):
        self._get = get
        self._on_change = on_change
        self._banner = banner
        self._banners = banners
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
        # CheckSuite は、自分が動かした CI の完了
        if any(i["subject"]["type"] in ("PullRequest", "CheckSuite") for i in fresh):
            self._on_change()
        if not self._banners:
            return
        rows = []
        self._asking = True
        for item in fresh:
            m = PR_URL_RE.fullmatch(item["subject"].get("url") or "")
            label = LABELS.get(item["reason"])
            if m and label and not self._is_bot(m.group(1)):
                rows.append((label, "%s #%s" % m.group(2, 3), item["subject"]["title"]))
        if len(rows) > MAX_BANNERS:
            rows = [("%d 件の PR に動きがあります" % len(rows), "",
                     "、".join(where for _, where, _ in rows))]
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
