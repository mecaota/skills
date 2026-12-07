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

# コマンドの区切りをまたがないように、[^|;&\n] で探す
CHANGES = re.compile(
    r"\bgit\b[^|;&\n]*\spush\b"
    r"|\bgh\b[^|;&\n]*\spr\s+(?:create|new|edit|merge|close|reopen|ready|review|comment"
    r"|update-branch|revert)\b"
    r"|\bgh\b[^|;&\n]*\srun\s+(?:rerun|cancel)\b"
    # URL の & や改行を含むことがあるので、gh api だけは区切りを見ない(余分な再取得は許す)
    r"|\bgh\s+api\b[\s\S]*\s(?:-X[\s=]*|--method[\s=]+)[\"']?(?:POST|PUT|PATCH|DELETE)\b"
    # -f などを付けると、gh は POST にする。graphql では読み取りにも付くので、下で mutation を探す
    r"|\bgh\s+api\b(?!\s+graphql\b)[\s\S]*\s(?:-f|--field\b|--raw-field\b|--input\b)"
    r"|\bgh\s+api\s+graphql\b[\s\S]*\bmutation\b", re.I)


def should_refresh(event):
    name = event.get("hook_event_name")
    if name == "UserPromptSubmit":   # デスクトップアプリの Auto-fix の知らせ
        return event.get("prompt", "").lstrip().startswith("<ci-monitor-event")
    if name not in ("PostToolUse", "PostToolUseFailure"):
        return False
    if event.get("tool_name") != "Bash":
        return True   # PR を変える MCP のツール。hooks.json の matcher で絞ってある
    # 失敗したコマンドでも、その前半の push は済んでいることがある
    return bool(CHANGES.search(event["tool_input"]["command"].replace("\\\n", " ")))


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
