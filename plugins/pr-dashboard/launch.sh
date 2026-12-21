#!/bin/bash
# PR ダッシュボードを起動する(SessionStart フックから呼ばれる)。
# 稼働中なら何もしない。--open を付けると、稼働中でもウィンドウを開く。
DIR="$(cd "$(dirname "$0")" && pwd)"
PY="$(command -v python3 || echo /usr/bin/python3)"
"$PY" "$DIR/pr_dashboard.py" --launch "$@" >/dev/null 2>&1 </dev/null
exit 0
