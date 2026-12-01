#!/usr/bin/env python3
"""GitHub PR に、インラインコメント付きの Pending レビューを作り、必要なら送信する。

サブコマンド:
  create  Pending レビューを作成して検証する(`event` は決して送らない)。--dry-run あり
  submit  自分の Pending レビューを COMMENT / APPROVE / REQUEST_CHANGES で送信する

create の入力 JSON:
  {"body": "...", "comments": [{"path": "a.py", "line": 12, "side": "RIGHT", "body": "..."}]}
  差分外の行や、line / path が無いコメントは、本文の「### 差分外の指摘」に自動で移す。

終了コード: 0 成功 / 1 gh や想定外のエラー / 2 引数・入力エラー /
  3 既存の Pending があり中断 / 4 作成したが検証に失敗 / 5 submit の事前検証で拒否 /
  6 code-review が見た head と PR の現在の head が違い中断
"""
import argparse
import json
import os
import re
import subprocess
import sys

FOOTER_SEP = "\n---\n"
OUT_OF_DIFF_HEADING = "### 差分外の指摘"
CHECKED_HEADING = "### 確認した観点"
EVENTS = ("COMMENT", "APPROVE", "REQUEST_CHANGES")
OWN_PR_BLOCKED = ("APPROVE", "REQUEST_CHANGES")
HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
NO_PROGRESS = "状態: 何も作成していません"


class InputError(Exception):
    """引数や入力ファイルの誤り(終了コード 2)。"""


class Progress:
    """どこまで進んだか(作成・削除・バックアップ)を、例外に添えて報告するための記録。"""

    def __init__(self):
        self.created = None
        self.deleted = []
        self.backups = []
        self.note = None

    def describe(self):
        parts = []
        if self.deleted:
            parts.append("Pending id=%s を削除済み" % ",".join(map(str, self.deleted)))
        if self.backups:
            parts.append("バックアップ: %s" % ", ".join(self.backups))
        if self.created:
            parts.append("Pending id=%s を作成済み" % self.created)
        if self.note:
            parts.append(self.note)
        return "状態: " + ("、".join(parts) if parts else "何も作成していません")


def with_progress(func):
    """func(a, progress) の例外に、進捗の説明(.progress)を付けて投げ直す。"""

    def run(a):
        progress = Progress()
        try:
            return func(a, progress)
        except Exception as e:
            if not isinstance(e, InputError):
                e.progress = progress.describe()
            raise

    return run


def login_of(review):
    return (review.get("user") or {}).get("login")


def gh(*args, input_text=None):
    r = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8", input=input_text)
    if r.returncode != 0:
        raise RuntimeError("gh %s failed:\n%s" % (" ".join(args), r.stderr.strip() or r.stdout.strip()))
    return r.stdout


def gh_json(*args, input_text=None):
    out = gh(*args, input_text=input_text)
    return json.loads(out) if out.strip() else None


def gh_list(path):
    """一覧 API を全ページ取得して1つのリストにする。"""
    path += ("&" if "?" in path else "?") + "per_page=100"
    pages = gh_json("api", "--paginate", "--slurp", path) or []
    return [item for page in pages for item in (page if isinstance(page, list) else [page])]


def gh_diff(repo, number):
    """PR の差分を、色なしの UTF-8 テキストで返す。"""
    r = subprocess.run(["gh", "pr", "diff", str(number), "-R", repo, "--color=never"], capture_output=True)
    if r.returncode != 0:
        raise RuntimeError("gh pr diff failed:\n%s" % r.stderr.decode("utf-8", errors="replace").strip())
    return r.stdout.decode("utf-8", errors="replace")


_ESC = {"n": 10, "t": 9, "r": 13, "a": 7, "b": 8, "f": 12, "v": 11, "\\": 92, '"': 34}


def _unquote(s):
    """git のクォート(両端の " と 8進エスケープ)を外して UTF-8 の文字列に戻す。"""
    inner = s[1:-1] if len(s) > 1 and s.endswith('"') else s[1:]
    out = bytearray()
    i = 0
    while i < len(inner):
        ch = inner[i]
        if ch == "\\" and i + 1 < len(inner):
            m = re.match(r"[0-7]{1,3}", inner[i + 1:])
            if m:
                out.append(int(m.group(0), 8) & 0xFF)
                i += 1 + len(m.group(0))
                continue
            if inner[i + 1] in _ESC:
                out.append(_ESC[inner[i + 1]])
                i += 2
                continue
        out.extend(ch.encode("utf-8"))
        i += 1
    return out.decode("utf-8", errors="replace")


def _diff_path(s):
    s = s.rstrip("\t")
    if s == "/dev/null":
        return None
    if s.startswith('"'):
        s = _unquote(s)
    return s[2:] if s[:2] in ("a/", "b/") else s


def parse_diff(text):
    """unified diff を {path: {"RIGHT": {新側の行: hunk_id}, "LEFT": {旧側の行: hunk_id}}} にする。"""
    files = {}
    cur = None
    old_path = None
    hid = 0
    rem_old = rem_new = old_ln = new_ln = 0
    rows = text.split("\n")
    if rows[-1] == "":  # 末尾の改行が作る空要素を除く
        rows.pop()
    for raw in rows:
        line = raw[:-1] if raw.endswith("\r") else raw
        if line.startswith("diff --git "):  # ファイルの区切り。開いている hunk も閉じる
            cur = old_path = None
            rem_old = rem_new = 0
            continue
        if HUNK_RE.match(line):  # 行数が合わない hunk を、次の hunk ヘッダで閉じる
            rem_old = rem_new = 0
        if rem_old > 0 or rem_new > 0:
            if line.startswith("\\"):
                continue
            c = line[:1]
            if c == "+":
                cur["RIGHT"][new_ln] = hid
                new_ln += 1
                rem_new -= 1
            elif c == "-":
                cur["LEFT"][old_ln] = hid
                old_ln += 1
                rem_old -= 1
            else:
                cur["RIGHT"][new_ln] = hid
                cur["LEFT"][old_ln] = hid
                new_ln += 1
                old_ln += 1
                rem_new -= 1
                rem_old -= 1
            continue
        if line.startswith("--- "):
            old_path = _diff_path(line[4:])
        elif line.startswith("+++ "):
            key = _diff_path(line[4:]) or old_path
            cur = files.setdefault(key, {"RIGHT": {}, "LEFT": {}}) if key else None
        else:
            m = HUNK_RE.match(line)
            if m and cur is not None:
                old_ln, new_ln = int(m.group(1)), int(m.group(3))
                rem_old = int(m.group(2)) if m.group(2) is not None else 1
                rem_new = int(m.group(4)) if m.group(4) is not None else 1
                hid += 1
    return files


def _hunk_of(files, path, line, side):
    return files.get(path, {}).get(side, {}).get(line)


def split_comments(files, comments):
    """コメントを(インラインに載せられるもの, 本文に回すもの)に分ける。"""
    inline, moved = [], []
    for c in comments:
        path, line = c.get("path"), c.get("line")
        if not path or line is None:
            moved.append(c)
            continue
        line = int(line)
        side = str(c.get("side") or "RIGHT").upper()
        hunk = _hunk_of(files, path, line, side)
        ok = hunk is not None
        entry = {"path": path, "line": line, "side": side, "body": c.get("body", "")}
        if ok and c.get("start_line") is not None:
            start_side = str(c.get("start_side") or side).upper()
            start_line = int(c["start_line"])
            ok = start_line < line and start_side == side and _hunk_of(files, path, start_line, start_side) == hunk
            entry["start_line"] = start_line
            entry["start_side"] = start_side
        (inline if ok else moved).append(entry if ok else c)
    return inline, moved


def moved_heading(c):
    """本文に回した指摘の見出し。"""
    path, line = c.get("path"), c.get("line")
    if not path:
        return "#### (場所を特定できなかった指摘)"
    if line is None:
        return "#### `%s`(行は特定できず)" % path
    start = c.get("start_line")
    loc = "%s:%s-%s" % (path, start, line) if start is not None else "%s:%s" % (path, line)
    suffix = "(削除側)" if str(c.get("side") or "RIGHT").upper() == "LEFT" else ""
    return "#### `%s`%s" % (loc, suffix)


def merge_moved_into_body(body, moved):
    """本文に回した指摘を、「確認した観点」の直前(無ければ署名フッターの前)に差し込む。"""
    if not moved:
        return body
    section = [OUT_OF_DIFF_HEADING, "(差分に含まれない行や、行を特定できない指摘は、インラインではなくここに記載)", ""]
    for c in moved:
        section += [moved_heading(c), str(c.get("body", "")).strip(), ""]
    block = "\n".join(section).rstrip()
    body = body or ""
    m = re.search(r"(?m)^" + re.escape(CHECKED_HEADING), body)
    if m:
        idx = m.start()
        return body[:idx].rstrip() + "\n\n" + block + "\n\n" + body[idx:]
    idx = body.rfind(FOOTER_SEP)
    if idx != -1 and len(body) - idx < 400:
        return body[:idx].rstrip() + "\n\n" + block + "\n" + body[idx:]
    return body.rstrip() + "\n\n" + block + "\n"


def strip_event(data):
    """入力 JSON から event を取り除く。(取り除いた後のデータ, event があったか) を返す。"""
    data = dict(data)
    had = bool(data.pop("event", None))
    return data, had


def build_create_payload(head_sha, body, inline):
    """Pending 作成用ペイロード。event を含めない(含めると送信されてしまう)。"""
    return {"commit_id": head_sha, "body": body, "comments": inline}


def decide_verdict(total_findings):
    return "APPROVE" if total_findings == 0 else "REQUEST_CHANGES"


def build_submit_payload(event, body):
    return {"event": event, "body": body}


def check_submittable(review, viewer, pr_author, event, head_sha=None, comment_count=0):
    """送信してよいかを検証する。だめなら ValueError。警告のリストを返す。"""
    warnings = []
    if event not in EVENTS:
        raise ValueError("event は %s のいずれかです: %s" % ("/".join(EVENTS), event))
    if review.get("state") != "PENDING":
        raise ValueError("レビュー %s は PENDING ではありません (state=%s)" % (review.get("id"), review.get("state")))
    if login_of(review) != viewer:
        raise ValueError("レビュー %s は %s のものではありません" % (review.get("id"), viewer))
    if pr_author == viewer and event in OWN_PR_BLOCKED:
        raise ValueError("自分の PR には %s で送信できません。COMMENT にしてください" % event)
    if event == "APPROVE":
        if comment_count > 0:
            raise ValueError("インラインコメントが %d 件あるレビューは APPROVE で送信できません" % comment_count)
        if OUT_OF_DIFF_HEADING in (review.get("body") or ""):
            raise ValueError("本文に「差分外の指摘」があるレビューは APPROVE で送信できません")
    if head_sha and review.get("commit_id") != head_sha:
        msg = "レビューの commit_id (%s) が PR の現在の head (%s) と違います" % (review.get("commit_id"), head_sha)
        if event == "APPROVE":
            raise ValueError(msg)
        warnings.append(msg)
    return warnings


def write_backup(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _int_or_none(v):
    if v is None:
        return None
    if isinstance(v, bool):
        raise ValueError(v)
    return int(v)


def load_input(path):
    """入力 JSON を読んで検証する。誤りは InputError。"""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        raise InputError("入力ファイルを読めません (%s): %s" % (path, e))
    if not isinstance(data, dict) or not isinstance(data.get("comments") or [], list):
        raise InputError("入力 JSON は {\"body\": ..., \"comments\": [...]} の形にしてください")
    for i, c in enumerate(data.get("comments") or []):
        if not isinstance(c, dict):
            raise InputError("comments[%d] がオブジェクトではありません" % i)
        if not isinstance(c.get("body"), str) or not c["body"].strip():
            raise InputError("comments[%d] の body が空です" % i)
        for k in ("line", "start_line"):
            try:
                _int_or_none(c.get(k))
            except (TypeError, ValueError):
                raise InputError("comments[%d] の %s が数値ではありません: %r" % (i, k, c.get(k)))
    return data


def _head_changed(expected, actual):
    print("error: code-review が見た head (%s) と PR の現在の head (%s) が違います。何も投稿・削除していません。"
          % (expected, actual), file=sys.stderr)
    return 6


def _create(a, st):
    if a.replace_pending and a.expect_pending_ids is None:
        raise InputError("--replace-pending には --expect-pending-id <id> が必要です")
    data, had_event = strip_event(load_input(a.input))
    if had_event:
        print("warn: 入力の 'event' は無視します。create は Pending しか作りません。", file=sys.stderr)
    body = data.get("body") or ""
    comments = data.get("comments") or []

    base = "repos/%s/pulls/%d" % (a.repo, a.pr)
    viewer = gh("api", "user", "--jq", ".login").strip()
    pr = gh_json("api", base)
    head_sha = pr["head"]["sha"]
    if head_sha != a.expect_head:
        return _head_changed(a.expect_head, head_sha)
    pending = [r for r in gh_list(base + "/reviews") if login_of(r) == viewer and r["state"] == "PENDING"]
    pending_comments = {r["id"]: gh_list("%s/reviews/%d/comments" % (base, r["id"])) for r in pending}

    files = parse_diff(gh_diff(a.repo, a.pr))
    now_head = gh_json("api", base)["head"]["sha"]
    if now_head != a.expect_head:
        return _head_changed(a.expect_head, now_head)
    inline, moved = split_comments(files, comments)
    body = merge_moved_into_body(body, moved)
    total = len(inline) + len(moved)

    summary = {
        "repo": a.repo, "pr": a.pr, "viewer": viewer, "pr_author": pr["user"]["login"],
        "head_sha": head_sha,
        "existing_pending": [r["id"] for r in pending],
        "existing_pending_comments": {str(i): len(cs) for i, cs in pending_comments.items()},
        "inline_count": len(inline), "moved_count": len(moved),
        "findings_total": total, "verdict_event": decide_verdict(total),
        "inline": [{"path": c["path"], "line": c["line"], "side": c["side"]} for c in inline],
        "moved_to_body": [{"path": c.get("path"), "line": c.get("line"), "start_line": c.get("start_line"),
                           "side": str(c.get("side") or "RIGHT").upper()} for c in moved],
        "files_url": "https://github.com/%s/pull/%d/files" % (a.repo, a.pr),
        "dry_run": a.dry_run,
    }
    if a.dry_run:
        summary["body_chars"] = len(body)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    pending_ids = [r["id"] for r in pending]
    if a.replace_pending and set(a.expect_pending_ids) != set(pending_ids):
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        print("error: 既存の Pending の id (%s) が --expect-pending-id (%s) と一致しないため、削除しません。"
              % (pending_ids, a.expect_pending_ids), file=sys.stderr)
        return 3
    if pending and not a.replace_pending:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        print("error: %s の Pending レビューが既にあります (id=%s)。--replace-pending --expect-pending-id <id> で置き換えられます。"
              % (viewer, ",".join(map(str, pending_ids))), file=sys.stderr)
        return 3
    if pending:
        backup_dir = os.path.dirname(os.path.abspath(a.input))
        for r in pending:
            path = os.path.join(backup_dir, "pending-backup-%d-%d.json" % (a.pr, r["id"]))
            try:
                review = gh_json("api", "%s/reviews/%d" % (base, r["id"]))
                if not isinstance(review, dict):  # レビューでないものは保存しない
                    raise ValueError("取得したレビューが id=%r のものではありません(取得: %s)" % (r["id"], type(review).__name__))
                if review.get("id") != r["id"]:  # 別のレビューを保存しない
                    raise ValueError("取得したレビューが id=%r のものではありません(取得: id=%r)" % (r["id"], review.get("id")))
                write_backup(path, {"review": review, "comments": pending_comments[r["id"]]})
            except Exception as e:
                raise RuntimeError("既存 Pending のバックアップに失敗したため、削除していません: %s" % e)
            st.backups.append(path)
        for r in pending:
            gh("api", "-X", "DELETE", "%s/reviews/%d" % (base, r["id"]))
            st.deleted.append(r["id"])
        summary["deleted_pending"] = st.deleted
        summary["backups"] = st.backups

    try:
        created = gh_json(
            "api", "-X", "POST", base + "/reviews", "--input", "-",
            input_text=json.dumps(build_create_payload(head_sha, body, inline), ensure_ascii=False),
        )
    except Exception as e:
        if st.deleted:
            raise RuntimeError("Pending の作成に失敗しました (%s)。削除した Pending の内容(本文とコメント)を次に保存しました: %s"
                               % (e, ", ".join(st.backups)))
        raise
    rid = created["id"]
    st.created = rid
    posted = gh_list("%s/reviews/%d/comments" % (base, rid))
    summary.update({
        "review_id": rid, "state": created.get("state"), "html_url": created.get("html_url"),
        "inline_posted": len(posted),
        "verified": len(posted) == len(inline) and created.get("state") == "PENDING",
    })
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["verified"] else 4


def _submit(a, st):
    base = "repos/%s/pulls/%d" % (a.repo, a.pr)
    viewer = gh("api", "user", "--jq", ".login").strip()
    pr = gh_json("api", base)
    review = gh_json("api", "%s/reviews/%d" % (base, a.review_id))
    count = len(gh_list("%s/reviews/%d/comments" % (base, a.review_id)))
    try:
        warnings = check_submittable(review, viewer, pr["user"]["login"], a.event, pr["head"]["sha"], count)
    except ValueError as e:
        print("error: %s" % e, file=sys.stderr)
        return 5
    for w in warnings:
        print("warn: %s" % w, file=sys.stderr)
    try:
        done = gh_json(
            "api", "-X", "POST", "%s/reviews/%d/events" % (base, a.review_id), "--input", "-",
            input_text=json.dumps(build_submit_payload(a.event, review.get("body") or ""), ensure_ascii=False),
        )
    except Exception:
        st.note = "review_id=%d は送信前の Pending のままか、送信の成否が不明。GitHub UI で確かめる" % a.review_id
        raise
    print(json.dumps({
        "review_id": a.review_id, "event": a.event, "state": done.get("state"),
        "html_url": done.get("html_url"),
        "files_url": "https://github.com/%s/pull/%d/files" % (a.repo, a.pr),
    }, ensure_ascii=False, indent=2))
    return 0


cmd_create = with_progress(_create)
cmd_submit = with_progress(_submit)


def parse_args():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create", help="Pending レビューを作成する")
    c.add_argument("--repo", required=True, help="owner/repo")
    c.add_argument("--pr", required=True, type=int)
    c.add_argument("--input", required=True, help="review JSON (body + comments)")
    c.add_argument("--expect-head", required=True, help="code-review が見た head SHA。PR の現在の head と違えば中断(6)")
    c.add_argument("--dry-run", action="store_true", help="検証と整形だけ行い、投稿しない")
    c.add_argument("--replace-pending", action="store_true", help="自分の既存 Pending を保存してから削除し、作成する")
    c.add_argument("--expect-pending-id", dest="expect_pending_ids", action="append", type=int,
                   help="--replace-pending で削除してよい既存 Pending の id(複数可)。実際の id と完全一致したときだけ削除する")
    s = sub.add_parser("submit", help="自分の Pending レビューを送信する")
    s.add_argument("--repo", required=True)
    s.add_argument("--pr", required=True, type=int)
    s.add_argument("--review-id", required=True, type=int)
    s.add_argument("--event", required=True, choices=EVENTS)
    return ap.parse_args()


def main():
    a = parse_args()
    try:
        return cmd_create(a) if a.cmd == "create" else cmd_submit(a)
    except InputError as e:
        print("error: %s" % e, file=sys.stderr)
        return 2
    except Exception as e:
        print("error: %s" % e, file=sys.stderr)
        print(getattr(e, "progress", NO_PROGRESS), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
