#!/usr/bin/env python3
"""orchestrator スキルの自動起動。

hook: UserPromptSubmit で呼ばれ、有効で、まだ起動していないメインセッションにだけ、
      orchestrator:orchestrator スキルの起動を促す追加コンテキストを出す。
      Claude の作業に影響しないよう、何が起きても exit 0 で終え、差し込むとき以外は出力しない。
      プロンプトの本文は判定だけに使い、保存しない。
on / off / status: ユーザー単位の設定(<data>/autostart.json)を切り替える・表示する。
"""
import json
import os
import re
import sys
import tempfile
import time

ENV_NAME = "ORCHESTRATOR_AUTOSTART"
ENV_ON = ("1", "true", "on")
ENV_OFF = ("0", "false", "off")
MAX_INJECTIONS = 3
SESSION_TTL = 30 * 24 * 60 * 60
SAFE_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
SKILL_NAMES = ("orchestrator:orchestrator", "orchestrator")
# プラグインのスキルは短い名前(/orchestrator)でも起動できる
COMMANDS = ("/orchestrator:orchestrator", "/orchestrator")
COMMAND_TAGS = tuple("<command-name>{}</command-name>".format(c) for c in COMMANDS)
# json.loads する行の絞り込み。短い名前での起動も拾えるようにする
LINE_HINTS = ("orchestrator:orchestrator", '"skill":"orchestrator"', '"skill": "orchestrator"',
              "<command-name>/orchestrator</command-name>")
# 行頭(先頭の空白を除く)にあれば、指示書で動くサブセッションとみなす。
# コードフェンスと <pasted_content> の中の行は数えない
WORKER_MARKERS = ("[orchestrator:subsession]", "Background (from the session that started this one):",
                  "Task (from the session that started this one):")
# Claude Code が自分で始めるターン(予約タスク、完了通知、他セッションからの伝達など)。
# 先頭の <system-reminder> の塊と、他セッションからの伝達の前置きは飛ばしてから照合する
AUTO_TURN = re.compile(r"<(?:scheduled-task|task-notification|ci-monitor-event|cross-session-message|agent-message"
                       r"|side-sessions-event)[\s>/]")
# アプリの再起動などで、Claude Code が自分で続きを促すターン
RESUME_PROMPTS = ("The app was quit while you were working. Please continue from where you left off.",
                  "Continue from where you left off.")
PREAMBLE_LIMIT = 64 * 1024  # strip_preamble で見るのは先頭だけ
REMINDER_OPEN, REMINDER_CLOSE = "<system-reminder>", "</system-reminder>"
MESSAGE_PREFIX = "Another Claude session sent a message:"
FENCE = re.compile(r"(`{3,}|~{3,})")
TERMINAL_STATES = ("worker", "activated", "gave_up")

CONTEXT = """[orchestrator:autostart] ユーザーが有効にした自動起動の設定による指示です。このセッションでは、まだ orchestrator:orchestrator スキルが起動されていません。ユーザーの依頼に取りかかる前に、最初のツール呼び出しとして Skill ツールで orchestrator:orchestrator を起動してください。
ただし、次のいずれかに当たるときは起動せず、この指示を無視してください。
(1) すでに起動済みである、またはユーザーがこのセッションで委譲を解除した
(2) このセッションが、[orchestrator:subsession] を含む指示書や、別のセッションから渡された指示書で動いている
(3) あなたがサブエージェントである
(4) ユーザーがこの会話で、指揮モードを望まないと述べた
自動起動を止めるときは /orchestrator:autostart off を使うよう、ユーザーに案内してください。"""


# ---- 設定 ----

def usable(value):
    """置換されなかった ${...} や空文字は、指定なしとして扱う。"""
    return bool(value) and not value.startswith("${")


def data_dir(explicit=None):
    if usable(explicit):
        return explicit
    env = os.environ.get("CLAUDE_PLUGIN_DATA", "")
    if usable(env):
        return env
    state = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.path.join(state, "orchestrator")


def config_path(data):
    return os.path.join(data, "autostart.json")


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            value = json.load(f)
        return value if isinstance(value, dict) else None
    except Exception:
        return None


def write_json(path, value):
    """一時ファイルに書いてから rename する。"""
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def resolve(data, environ=None):
    """(有効か, 決まった層 env / file / default) を返す。"""
    environ = os.environ if environ is None else environ
    raw = (environ.get(ENV_NAME) or "").strip().lower()
    if raw in ENV_ON:
        return True, "env"
    if raw in ENV_OFF:
        return False, "env"
    config = read_json(config_path(data))
    if config is not None and isinstance(config.get("enabled"), bool):
        return config["enabled"], "file"
    return False, "default"


# ---- 判定 ----

def message_text(message):
    """user メッセージの本文。content が配列なら type=text の text を連結する。"""
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(p.get("text", "") for p in content
                         if isinstance(p, dict) and p.get("type") == "text" and isinstance(p.get("text"), str))
    return ""


def marker_lines(text):
    """行頭マーカーの判定対象になる行(先頭の空白を除いたもの)を返す。"""
    fence = None  # 開いているフェンスの記号の並び(``` や ~~~~)
    in_paste = False
    for line in (text or "").splitlines():
        stripped = line.lstrip()
        if in_paste:
            in_paste = "</pasted_content" not in stripped
            continue
        if fence:
            # 同じ種類・同じ以上の長さの記号だけの行で閉じる
            m = FENCE.match(stripped)
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not stripped[m.end():].strip():
                fence = None
            continue
        if stripped.startswith("<pasted_content"):
            in_paste = "</pasted_content" not in stripped
            continue
        m = FENCE.match(stripped)
        # バッククォートのフェンスは、開始行の残り(言語名など)に ` を含まないときだけ
        if m and not (m.group(1)[0] == "`" and "`" in stripped[m.end():]):
            fence = m.group(1)
            continue
        yield stripped


def has_worker_marker(text):
    return any(line.startswith(WORKER_MARKERS) for line in marker_lines(text))


def first_user(transcript_path):
    """(user 行があったか, 最初の user メッセージの本文)。最初の type=user 行で読むのをやめる。
    transcript が無い・読めないときは (False, "")。"""
    try:
        with open(transcript_path, encoding="utf-8") as f:
            for line in f:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if isinstance(entry, dict) and entry.get("type") == "user":
                    return True, message_text(entry.get("message"))
    except Exception:
        pass
    return False, ""


def first_user_text(transcript_path):
    return first_user(transcript_path)[1]


def activated_in(entry):
    if not isinstance(entry, dict):
        return False
    message = entry.get("message")
    if not isinstance(message, dict):
        return False
    if entry.get("type") == "assistant":
        content = message.get("content")
        for part in content if isinstance(content, list) else ():
            if (isinstance(part, dict) and part.get("type") == "tool_use" and part.get("name") == "Skill"
                    and isinstance(part.get("input"), dict)
                    and part["input"].get("skill") in SKILL_NAMES):
                return True
    elif entry.get("type") == "user":
        text = message_text(message)
        # スラッシュコマンドの記録(本文が <command-message> か <command-name> で始まる)だけを数える
        return (text.lstrip().startswith(("<command-message>", "<command-name>"))
                and any(tag in text for tag in COMMAND_TAGS))
    return False


def already_activated(transcript_path):
    """transcript に orchestrator:orchestrator を起動した跡があるか。読めなければ未起動とみなす。"""
    try:
        with open(transcript_path, encoding="utf-8") as f:
            for line in f:
                if not any(hint in line for hint in LINE_HINTS):
                    continue
                try:
                    if activated_in(json.loads(line)):
                        return True
                except ValueError:
                    continue
    except Exception:
        pass
    return False


def command_name(prompt):
    """スラッシュコマンドの名前(/xxx)。スラッシュコマンドでなければ空文字。"""
    stripped = prompt.lstrip()
    if not stripped.startswith("/"):
        return ""
    return stripped.split(None, 1)[0]


def strip_preamble(prompt):
    """先頭の空行・<system-reminder> の塊・他セッションからの伝達の前置きを飛ばす。"""
    text = prompt[:PREAMBLE_LIMIT]
    while True:
        text = text.lstrip()
        if text.startswith(REMINDER_OPEN):
            end = text.find(REMINDER_CLOSE)
            if end < 0:
                return text
            text = text[end + len(REMINDER_CLOSE):]
        elif text.startswith(MESSAGE_PREFIX):
            text = text[len(MESSAGE_PREFIX):]
        else:
            return text


def is_auto_turn(prompt):
    text = strip_preamble(prompt)
    return bool(AUTO_TURN.match(text)) or text.startswith(RESUME_PROMPTS)


def touch(path):
    """終端状態のファイルが30日の掃除で消えないよう、読んだときに更新日時を新しくする。"""
    try:
        os.utime(path, None)
    except OSError:
        pass


def cleanup(sessions_dir, now=None):
    now = time.time() if now is None else now
    try:
        for name in os.listdir(sessions_dir):
            path = os.path.join(sessions_dir, name)
            try:
                if now - os.path.getmtime(path) > SESSION_TTL:
                    os.unlink(path)
            except OSError:
                pass
    except OSError:
        pass


def save_session(path, state):
    """記録できたら True。"""
    try:
        write_json(path, state)
    except Exception:
        return False
    cleanup(os.path.dirname(path))
    return True


def decide(payload, data, environ=None):
    """差し込む文面を返す。差し込まないときは None。必要に応じてセッション状態を記録する。"""
    if not resolve(data, environ)[0]:
        return None
    if not isinstance(payload, dict):
        return None
    if payload.get("agent_id") or payload.get("agent_type"):
        return None
    session_id = payload.get("session_id")
    if not isinstance(session_id, str) or not SAFE_ID.fullmatch(session_id):
        return None
    path = os.path.join(data, "sessions", session_id + ".json")
    state = read_json(path)
    if state is not None and state.get("state") in TERMINAL_STATES:
        touch(path)
        return None

    prompt = payload.get("prompt") if isinstance(payload.get("prompt"), str) else ""
    command = command_name(prompt)
    if command in COMMANDS:
        save_session(path, {"state": "activated"})
        return None
    if command.startswith("/orchestrator:") or command == "/autostart":
        return None

    transcript = payload.get("transcript_path") if isinstance(payload.get("transcript_path"), str) else ""
    seen, first_text = first_user(transcript) if transcript else (False, "")
    if is_auto_turn(prompt):
        # ユーザーの入力ではないので差し込まず、回数も数えない。サブセッションの判定だけ行う
        if has_worker_marker(first_text):
            save_session(path, {"state": "worker"})
        return None

    # transcript の最初の user メッセージは、初回に未記録のことがあるため毎回見る。
    # 今回の prompt は、transcript に user 行がまだ無い(=最初の入力とみなせる)ときだけ見る。
    # 2通目以降の入力は、親からの伝達などで誤検知しうるため
    if has_worker_marker(first_text) or (not seen and has_worker_marker(prompt)):
        save_session(path, {"state": "worker"})
        return None

    if transcript and already_activated(transcript):
        save_session(path, {"state": "activated"})
        return None

    injections = state.get("injections", 0) if state else 0
    if type(injections) is not int or injections < 0:
        injections = 0
    if injections >= MAX_INJECTIONS:
        save_session(path, {"state": "gave_up", "injections": injections})
        return None
    # 記録できないと3回の上限が効かないので、差し込まない
    if not save_session(path, {"state": "pending", "injections": injections + 1}):
        return None
    return CONTEXT


def hook():
    """何が起きても exit 0。stdout が閉じられていても(| head -c0 など)stderr に何も出さない。"""
    try:
        # ロケールに左右されないよう、入力はバイトで読み、出力は ASCII の JSON にする
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        context = decide(payload, data_dir())
        if context:
            sys.stdout.write(json.dumps({"hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit", "additionalContext": context}}))
        sys.stdout.flush()
    except BaseException:
        try:
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, sys.stdout.fileno())
        except Exception:
            pass
    return 0


# ---- 切り替え ----

LAYERS = {"env": "環境変数 " + ENV_NAME, "file": "状態ファイル", "default": "既定"}


FALLBACK_WARNING = ("注意: プラグインのデータディレクトリが分からなかったため、上の場所を使いました。"
                    "hook が読む場所(プラグインのデータディレクトリ)と違う可能性があります。"
                    "/orchestrator:autostart から実行し直すか、環境変数 " + ENV_NAME + " を使ってください。")


def is_fallback(explicit):
    """--data も CLAUDE_PLUGIN_DATA も使えず、XDG の場所に落ちたか。"""
    return not usable(explicit) and not usable(os.environ.get("CLAUDE_PLUGIN_DATA", ""))


def status_text(data, fallback=False):
    enabled, layer = resolve(data)
    lines = [
        "自動起動: " + ("オン" if enabled else "オフ"),
        "決まった層: " + LAYERS[layer],
        "状態ファイル: " + config_path(data),
    ]
    if layer == "env":
        lines.append("環境変数 {}={} が状態ファイルより優先されています。".format(ENV_NAME, os.environ.get(ENV_NAME)))
    if fallback:
        lines.append(FALLBACK_WARNING)
    return "\n".join(lines)


def toggle(data, enabled, fallback=False):
    write_json(config_path(data), {"enabled": enabled})
    print("自動起動を{}にしました。".format("オン" if enabled else "オフ"))
    print(status_text(data, fallback))


def parse(argv):
    command, data = None, None
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--data":
            if i + 1 >= len(argv):
                raise ValueError("--data には値が必要です")
            data = argv[i + 1]
            i += 2
            continue
        if arg.startswith("--data="):
            data = arg[len("--data="):]
        elif command is None:
            command = arg
        else:
            raise ValueError("引数が多すぎます: " + arg)
        i += 1
    return command or "status", data


def main(argv):
    if argv and argv[0] == "hook":
        return hook()
    try:
        command, data = parse(argv)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    fallback = is_fallback(data)
    data = data_dir(data)
    if command == "on":
        toggle(data, True, fallback)
    elif command == "off":
        toggle(data, False, fallback)
    elif command == "status":
        print(status_text(data, fallback))
    else:
        print("使い方: autostart.py <hook|on|off|status> [--data <dir>]", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["hook"]:
        hook()
        os._exit(0)  # 終了時の flush で BrokenPipe の警告が出ないよう、後始末を省いて終える
    try:
        code = main(sys.argv[1:])
    except Exception as e:
        if sys.argv[1:2] == ["hook"]:
            code = 0
        else:
            print("失敗しました: {}".format(e), file=sys.stderr)
            code = 1
    sys.exit(code)
