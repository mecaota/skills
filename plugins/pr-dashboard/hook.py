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

ARG = r"""(?:"[^"]*"|'[^']*'|[^\s"'|;&]+)"""
REPO = r"(?:\s+(?:-R|--repo)\s+%s|\s+-[^\s|;&]+)*\s+" % ARG   # サブコマンドの前に書ける -R o/r など
CHANGES = re.compile(
    # git stash push や git commit -m "... push" を拾わないよう、サブコマンドの位置だけを見る
    r"\bgit(?:\s+(?:-[Cc]|--git-dir|--work-tree|--namespace)\s+" + ARG + r"|\s+-[^\s|;&]+)*"
    r"\s+(?:push|send-pack|subtree\s+push)\b"
    r"|\bgh" + REPO + r"(?:"
    r"pr" + REPO + r"(?:create|new|edit|merge|close|reopen|ready|review|comment|update-branch|revert)"
    # PR の番号を渡すと、issue のコマンドでも PR が変わる
    r"|issue" + REPO + r"(?:edit|close|reopen|comment)"
    r"|run" + REPO + r"(?:rerun|cancel|delete)|workflow" + REPO + r"run"
    r"|label" + REPO + r"(?:edit|delete)|repo\s+(?:sync|archive|unarchive|delete|rename)"
    r"|agent-task\s+create|stack\s+(?:push|submit|sync|merge|link|unstack)"
    r"|auth\s+(?:switch|login|logout))(?![\w-])")
# gh api の引数。引用符の中を除き、コマンドの区切り(| ; & 改行)で終わる
GH_API = re.compile(r"""\bgh\s+api\b((?:"(?:\\.|[^"\\])*"|'[^']*'|\\.|[^|;&\n"'\\])*)""", re.S)
METHOD = re.compile(r"\s(?:-[a-z]*X[\s=]*|--method[\s=]+)[\"']?([A-Za-z]+)")
FIELDS = re.compile(r"\s(?:-i?[fF]|--field\b|--raw-field\b|--input\b)")
# 内容がファイルにあって、読み取りか変更かがわからない graphql
UNSEEN = re.compile(r"\s[\"']?query=@|\s--input\b")


def writes_by_api(command):
    """gh api で、読み取り以外をしているか。"""
    for m in GH_API.finditer(command):
        # 空白を含む引用(本文や jq の式)は、オプションと読み違えるので除く
        args = re.sub(r""""[^"]*\s[^"]*"|'[^']*\s[^']*'""", "", m.group(1))
        if re.search(r"\s[\"']?graphql\b", args):
            # graphql はいつも POST なので、内容で見分ける。変数やヒアドキュメントに書くこともある
            if re.search(r"\bmutation\b", command) or (UNSEEN.search(args) and "<<" not in command):
                return True
            continue
        method = METHOD.search(args)
        # メソッドを書かずに -f などを付けると、gh は POST にする
        if method.group(1).upper() != "GET" if method else FIELDS.search(args):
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
    command = event["tool_input"]["command"].replace("\\\n", " ")
    return bool(CHANGES.search(command)) or writes_by_api(command)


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
