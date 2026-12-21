#!/usr/bin/env python3
"""Claude が PR を変えたとき、ダッシュボードに再取得を頼むフック。

Claude の作業に影響しないよう、何が起きても出力なしで正常終了する。
入力(コマンドやプロンプト)は判定だけに使い、保存も送信もしない。
"""
import http.client
import json
import os
import re
import sys

# サブコマンドの前に書けるオプション(-C /a や -R o/r など)
OPTIONS = r"(?:\s+-[^\s|;&]+(?:\s+[^\s|;&-][^\s|;&]*)?)*\s+"
CHANGES = re.compile((
    # git stash push や git commit -m "... push" を拾わないよう、サブコマンドの位置だけを見る
    r"\bgit{o}(?:push|send-pack|subtree{o}push)\b"
    r"|\bgh{o}(?:"
    r"pr{o}(?:create|new|edit|merge|close|reopen|ready|review|comment|update-branch|revert)"
    r"|issue{o}(?:edit|close|reopen|comment)"   # PR の番号を渡すと、PR が変わる
    r"|run{o}(?:rerun|cancel|delete)|workflow{o}run|label{o}(?:edit|delete)"
    r"|repo\s+(?:sync|archive|unarchive|delete|rename)|agent-task\s+create"
    r"|stack\s+(?:push|submit|sync|merge|link|unstack)"
    r"|auth\s+(?:switch|login|logout))(?![\w-])"
    # 下書きのレビューを置くスクリプト。中で gh を呼ぶので、コマンドからは gh が見えない
    r"|\bpython[\d.]*(?:\s+-\w+)*\s+(?:[^\s|;&]*/)?(?!test_)\w*pending_review\.py\b"
    r"(?![^|;&\n]*\s--dry-run\b)").replace("{o}", OPTIONS))
QUOTED = re.compile(r"""\\.|"((?:\\.|[^"\\])*)"|'([^']*)'|\$\(([^()]*)\)""", re.S)
GH_API = re.compile(r"gh\s+api\b([^|;&\n)]*)")
METHOD = re.compile(r"\s(?:-[a-z]*X[\s=]*|--method[\s=]+)([A-Za-z]+)")
FIELDS = re.compile(r"\s(?:-i?[fF]|--field\b|--raw-field\b|--input\b)")


def flatten(command, depth=4):
    """引用と $(...) を1語に置き換えたコマンドと、その中身(bash -c の引数など)を順に返す。"""
    inner = []

    def replace(m):
        text = next((g for g in m.groups() if g is not None), None)
        if text is None or not (m.group(3) is not None or re.search(r"[\s|;&]", text)):
            return "_" if text is None else text
        inner.append(text)
        return "_"

    yield re.sub(r"\d?>&\d", "", QUOTED.sub(replace, command))
    if depth:
        for text in inner:
            yield from flatten(text, depth - 1)


def writes_by_api(args, whole):
    """gh api の引数(args)が、読み取り以外か。whole はコマンドの全体。"""
    if re.search(r"\sgraphql\b", args):
        # graphql はいつも POST なので、内容で見分ける。変数やヒアドキュメントに書くこともある。
        # 内容がファイルにあってわからなければ、変更とみなす
        return bool(re.search(r"\bmutation\b", whole)
                    or (re.search(r"query=@|\s--input\b", args)
                        and not re.search(r"<<(?!<)", whole)))
    method = METHOD.search(args)
    # メソッドを書かずに -f などを付けると、gh は POST にする
    return method.group(1).upper() != "GET" if method else bool(FIELDS.search(args))


def changes_pr(command):
    command = command.replace("\\\n", " ")
    if CHANGES.search(command) or any(CHANGES.search(text) for text in flatten(command)):
        return True
    # ヒアドキュメントやコメントの ' で引用の対応がずれないよう、gh api から後ろだけを見る
    for m in re.finditer(r"\bgh\s+api\b", command):
        args = GH_API.match(next(flatten(command[m.start():m.start() + 20000]))).group(1)
        if writes_by_api(args, command):
            return True
    return False


def should_refresh(event):
    name = event.get("hook_event_name")
    if name == "UserPromptSubmit":   # デスクトップアプリの Auto-fix の知らせ
        return event.get("prompt", "").lstrip().startswith("<ci-monitor-event")
    if name not in ("PostToolUse", "PostToolUseFailure"):
        return False
    if not re.search(r"^(?:Bash|Monitor)$|__(?:run_in_terminal|start_process)$",
                     event["tool_name"]):
        return True   # PR を変える MCP のツール。hooks.json の matcher で絞ってある
    # 失敗したコマンドでも、その前半の push は済んでいることがある
    return changes_pr(event["tool_input"]["command"])


def main():
    if not should_refresh(json.load(sys.stdin)):
        return
    port = int(os.environ.get("PR_DASH_PORT") or "8788")
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    conn.request("POST", "/api/refresh", headers={"X-PR-Dashboard": "1"})
    conn.getresponse()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
