#!/usr/bin/env python3
"""scripts/autostart.py(自動起動の hook と切り替え)のテスト。"""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SCRIPT = os.path.join(ROOT, "scripts", "autostart.py")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import autostart as a  # noqa: E402


def user(content):
    return {"type": "user", "message": {"role": "user", "content": content}}


def skill_use(name="orchestrator:orchestrator"):
    return {"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "text", "text": "起動します"},
        {"type": "tool_use", "id": "toolu_x", "name": "Skill", "input": {"skill": name}}]}}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(dir=os.environ.get("TMPDIR"))
        self.data = os.path.join(self.tmp, "data")
        self.transcript = os.path.join(self.tmp, "t.jsonl")
        self.env = {k: v for k, v in os.environ.items() if k != a.ENV_NAME}
        self.env["CLAUDE_PLUGIN_DATA"] = self.data

    def tearDown(self):
        for root, dirs, _ in os.walk(self.tmp):
            for d in dirs:
                os.chmod(os.path.join(root, d), 0o755)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def enable(self, enabled=True):
        a.write_json(a.config_path(self.data), {"enabled": enabled})

    def write_transcript(self, *entries):
        with open(self.transcript, "w", encoding="utf-8") as f:
            for e in entries:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")

    def payload(self, prompt="バグを直して", **extra):
        p = {"session_id": "s-1", "transcript_path": self.transcript, "cwd": self.tmp,
             "hook_event_name": "UserPromptSubmit", "prompt": prompt}
        p.update(extra)
        return p

    def decide(self, prompt="バグを直して", **extra):
        return a.decide(self.payload(prompt, **extra), self.data, self.env)

    def session_state(self, sid="s-1"):
        return a.read_json(os.path.join(self.data, "sessions", sid + ".json"))

    def run_hook(self, stdin, env=None):
        r = subprocess.run([sys.executable, SCRIPT, "hook"], input=stdin.encode("utf-8"),
                           capture_output=True, env=env or self.env, timeout=10)
        return subprocess.CompletedProcess(r.args, r.returncode, r.stdout.decode("utf-8"), r.stderr.decode("utf-8"))

    def run_cli(self, *args, env=None):
        return subprocess.run([sys.executable, SCRIPT] + list(args), capture_output=True,
                              text=True, env=env or self.env, timeout=10)


class Enabled(Base):
    def test_default_off(self):
        self.assertIsNone(self.decide())
        self.assertEqual(a.resolve(self.data, self.env), (False, "default"))

    def test_file_on(self):
        self.enable()
        self.assertEqual(self.decide(), a.CONTEXT)
        self.assertEqual(self.session_state(), {"state": "pending", "injections": 1})

    def test_env_off_beats_file_on(self):
        self.enable()
        for value in ("0", "false", "OFF"):
            self.env[a.ENV_NAME] = value
            self.assertEqual(a.resolve(self.data, self.env), (False, "env"))
            self.assertIsNone(self.decide())

    def test_env_on_without_file(self):
        for value in ("1", "TRUE", "on"):
            self.env[a.ENV_NAME] = value
            self.assertEqual(a.resolve(self.data, self.env), (True, "env"))
        self.assertEqual(self.decide(), a.CONTEXT)

    def test_env_other_values_ignored(self):
        self.enable()
        self.env[a.ENV_NAME] = "yes"
        self.assertEqual(a.resolve(self.data, self.env), (True, "file"))


class Guards(Base):
    def setUp(self):
        super().setUp()
        self.enable()

    def test_subagent(self):
        self.assertIsNone(self.decide(agent_id="agent-1"))
        self.assertIsNone(self.decide(agent_type="Explore"))
        self.assertIsNone(self.session_state())

    def test_unsafe_session_id(self):
        self.assertIsNone(a.decide(self.payload(session_id="../x"), self.data, self.env))
        self.assertIsNone(a.decide(self.payload(session_id=None), self.data, self.env))

    def test_subsession_marker_in_prompt(self):
        self.assertIsNone(self.decide("[orchestrator:subsession]\n## JOB\n実装する"))
        self.assertEqual(self.session_state(), {"state": "worker"})
        # 2通目はマーカーなしでも差し込まない
        self.assertIsNone(self.decide("続けて"))

    def test_task_marker(self):
        self.write_transcript(user("<system-reminder>\nx\n</system-reminder>\n\n"
                                   "Task (from the session that started this one):\n実装する"))
        self.assertIsNone(self.decide())
        self.assertEqual(self.session_state(), {"state": "worker"})

    def test_inline_backticks_not_fence(self):
        # ```x``` のように開始行に ` が続く行はフェンスの開始ではない
        self.assertIsNone(self.decide("```x``` を参照\n[orchestrator:subsession]"))

    def test_marker_with_leading_spaces(self):
        self.assertIsNone(self.decide("前置き\n   [orchestrator:subsession]\n- ..."))

    def test_background_in_first_transcript_message(self):
        self.write_transcript(
            {"type": "queue-operation"},
            user("<system-reminder>\nWorktree name: x\n</system-reminder>\n\n"
                 "Background (from the session that started this one):\n経緯"),
            user("次の発言"))
        self.assertIsNone(self.decide("つづき"))
        self.assertEqual(self.session_state(), {"state": "worker"})

    def test_background_in_list_content(self):
        self.write_transcript(user([{"type": "text", "text": "Background (from the session that started this one):\nx"}]))
        self.assertIsNone(self.decide())

    def test_background_recorded_after_first_hook(self):
        # 初回の hook 時点では transcript が未記録で pending になる
        self.write_transcript()
        self.assertEqual(self.decide("経緯を受けて作業して"), a.CONTEXT)
        self.assertEqual(self.session_state()["state"], "pending")
        # 2回目の時点で最初の user メッセージに行頭 Background 行がある
        self.write_transcript(user("Background (from the session that started this one):\n経緯"))
        self.assertIsNone(self.decide("続けて"))
        self.assertEqual(self.session_state(), {"state": "worker"})
        self.assertIsNone(self.decide("さらに続けて"))

    def test_later_prompt_marker_ignored_when_pending(self):
        self.write_transcript(user("普通の依頼"))
        self.assertEqual(self.decide(), a.CONTEXT)
        # 2通目以降の prompt の行頭マーカーは判定に使わない
        self.assertEqual(self.decide("[orchestrator:subsession]\nの意味は?"), a.CONTEXT)
        self.assertEqual(self.session_state()["state"], "pending")

    def test_first_user_text_stops_at_first_user(self):
        with open(self.transcript, "w") as f:
            f.write(json.dumps({"type": "summary"}) + "\n")
            f.write(json.dumps(user("最初")) + "\n")
            f.write("{broken\n")
        self.assertEqual(a.first_user_text(self.transcript), "最初")

    def test_marker_mid_line_still_injects(self):
        self.write_transcript(user("マーカー [orchestrator:subsession] について教えて"))
        self.assertEqual(self.decide("指示書に Background (from the session that started this one): と書くとどうなる?"),
                         a.CONTEXT)

    def test_marker_only_in_later_message_injects(self):
        self.write_transcript(user("普通の依頼"), user("[orchestrator:subsession]"))
        self.assertEqual(self.decide(), a.CONTEXT)

    def test_skill_tool_use(self):
        self.write_transcript(user("普通の依頼"), skill_use())
        self.assertIsNone(self.decide())
        self.assertEqual(self.session_state(), {"state": "activated"})

    def test_skill_tool_use_short_name(self):
        self.write_transcript(user("普通の依頼"), skill_use("orchestrator"))
        self.assertIsNone(self.decide())

    def test_other_skill_not_activation(self):
        self.write_transcript(user("orchestrator:orchestrator について"), skill_use("orchestrator:autostart"))
        self.assertEqual(self.decide(), a.CONTEXT)

    def test_slash_command_in_transcript(self):
        self.write_transcript(user("<command-name>/orchestrator:orchestrator</command-name>\n<command-args></command-args>"))
        self.assertIsNone(self.decide())

    def test_orchestrator_command_prompt(self):
        self.assertIsNone(self.decide("  /orchestrator:orchestrator scope=heavy"))
        self.assertEqual(self.session_state(), {"state": "activated"})

    def test_short_command_prompt(self):
        self.assertIsNone(self.decide("/orchestrator scope=heavy"))
        self.assertEqual(self.session_state(), {"state": "activated"})

    def test_short_command_alone(self):
        self.assertIsNone(self.decide("/orchestrator"))
        self.assertEqual(self.session_state(), {"state": "activated"})

    def test_short_autostart_command(self):
        for prompt in ("/autostart", "/autostart off"):
            self.assertIsNone(self.decide(prompt))
        self.assertIsNone(self.session_state())

    def test_similar_commands_not_matched(self):
        # /orchestrators や /autostarter は別のコマンド
        self.assertEqual(self.decide("/orchestrators"), a.CONTEXT)
        self.assertEqual(self.decide("/autostarter"), a.CONTEXT)

    def test_short_command_in_transcript(self):
        self.write_transcript(user("<command-message>orchestrator</command-message>\n"
                                   "<command-name>/orchestrator</command-name>"))
        self.assertIsNone(self.decide())
        self.assertEqual(self.session_state(), {"state": "activated"})

    def test_auto_turns(self):
        for prompt in ('<scheduled-task name="x">毎朝の確認</scheduled-task>',
                       "<task-notification>\n<task-id>1</task-id>",
                       "  <ci-monitor-event>failed</ci-monitor-event>",
                       '<cross-session-message from="local_1">続き</cross-session-message>',
                       "<cross-session-message>続き",
                       '<agent-message from="a">done</agent-message>'):
            self.assertIsNone(self.decide(prompt), prompt)
        self.assertIsNone(self.session_state())  # 回数も状態も変えない
        self.assertEqual(self.decide(), a.CONTEXT)
        self.assertEqual(self.session_state(), {"state": "pending", "injections": 1})
        self.assertIsNone(self.decide("<task-notification>x"))
        self.assertEqual(self.session_state(), {"state": "pending", "injections": 1})

    def test_auto_turns_real_format(self):
        # 実際の transcript にある形: 他セッションからの伝達の前置き、<system-reminder> の塊
        for prompt in ('Another Claude session sent a message:\n<agent-message from="local_1">完了</agent-message>',
                       'Another Claude session sent a message:\n\n<cross-session-message from="x">続き',
                       '<system-reminder>\nLinked sessions now: a = local_1\n</system-reminder>\n'
                       '<cross-session-message from="x">続き</cross-session-message>',
                       '<system-reminder>\n"Auto-fix pull requests" is enabled ... wake you with a `<ci-monitor-event>`\n'
                       '</system-reminder>\n<system-reminder>\nx\n</system-reminder>\n\n<ci-monitor-event>\nCI failed'):
            self.assertIsNone(self.decide(prompt), prompt)
        self.assertIsNone(self.session_state())

    def test_side_sessions_event(self):
        prompt = ("<system-reminder>The session local_1 (impl) finished a turn. Read it with list_events.</system-reminder>\n"
                  '<side-sessions-event session="local_1">finished</side-sessions-event>')
        self.assertIsNone(self.decide(prompt))
        self.assertIsNone(self.session_state())

    def test_resume_prompts(self):
        for prompt in ("The app was quit while you were working. Please continue from where you left off.",
                       "<system-reminder>\nx\n</system-reminder>\nContinue from where you left off."):
            self.assertIsNone(self.decide(prompt), prompt)
        self.assertIsNone(self.session_state())

    def test_long_preamble_limited(self):
        prompt = "<system-reminder>x</system-reminder>\n" * 5000 + "<task-notification>x"
        self.assertGreater(len(prompt), a.PREAMBLE_LIMIT)
        self.assertEqual(self.decide(prompt), a.CONTEXT)  # 先頭 64KB を超えた先は見ない

    def test_preamble_then_user_text_injects(self):
        self.assertEqual(self.decide("<system-reminder>\nx\n</system-reminder>\nバグを直して"), a.CONTEXT)
        self.assertEqual(self.decide("<system-reminder>\n閉じていない <task-notification>"), a.CONTEXT)

    def test_auto_turn_worker_check(self):
        self.write_transcript(user("Background (from the session that started this one):\n経緯"))
        self.assertIsNone(self.decide("<cross-session-message>続き"))
        self.assertEqual(self.session_state(), {"state": "worker"})

    def test_tag_mid_prompt_is_user_turn(self):
        self.assertEqual(self.decide("この <task-notification> は何?"), a.CONTEXT)

    def test_marker_after_autostart_command(self):
        # /orchestrator:autostart on の後の入力は最初の入力ではないので、prompt のマーカーでは worker にしない
        self.enable(False)
        self.write_transcript(user("<command-message>orchestrator:autostart</command-message>\n"
                                   "<command-name>/orchestrator:autostart</command-name>\n<command-args>on</command-args>"))
        self.assertIsNone(self.decide("/orchestrator:autostart on"))
        self.enable(True)
        self.assertEqual(self.decide("[orchestrator:subsession]\nの意味は?"), a.CONTEXT)
        self.assertEqual(self.session_state()["state"], "pending")

    def test_marker_after_enabling_without_state(self):
        # 無効の間の会話があり、有効化後の最初の hook で状態ファイルが無い場合
        self.write_transcript(user("普通の依頼"), user("<command-name>/orchestrator:autostart</command-name>"))
        self.assertIsNone(self.session_state())
        self.assertEqual(self.decide("[orchestrator:subsession]\nの意味は?"), a.CONTEXT)

    def test_marker_in_tilde_fence_ignored(self):
        self.assertEqual(self.decide("直して\n~~~\n[orchestrator:subsession]\n~~~"), a.CONTEXT)

    def test_fence_closed_only_by_same_kind(self):
        # ``` の中の ~~~ や短い記号では閉じない
        self.assertEqual(self.decide("````\n~~~\n```\n[orchestrator:subsession]\n````"), a.CONTEXT)
        self.assertIsNone(a.decide(self.payload("````\nx\n`````\n[orchestrator:subsession]", session_id="s-2"),
                                   self.data, self.env))

    def test_command_tag_not_at_start(self):
        self.write_transcript(user("ログに <command-name>/orchestrator</command-name> とあった"))
        self.assertEqual(self.decide(), a.CONTEXT)

    def test_terminal_state_touched(self):
        path = os.path.join(self.data, "sessions", "s-1.json")
        a.write_json(path, {"state": "gave_up", "injections": 3})
        os.utime(path, (0, 0))
        self.assertIsNone(self.decide())
        self.assertGreater(os.path.getmtime(path), 0)
        a.cleanup(os.path.dirname(path))
        self.assertTrue(os.path.exists(path))

    def test_bool_injections_reset(self):
        a.write_json(os.path.join(self.data, "sessions", "s-1.json"), {"state": "pending", "injections": True})
        self.assertEqual(self.decide(), a.CONTEXT)
        self.assertEqual(self.session_state(), {"state": "pending", "injections": 1})

    def test_marker_in_code_fence_ignored(self):
        self.assertEqual(self.decide("この指示書を直して\n```\n[orchestrator:subsession]\n## JOB\n```"), a.CONTEXT)

    def test_marker_after_code_fence_counts(self):
        self.assertIsNone(self.decide("```\nx\n```\n[orchestrator:subsession]"))

    def test_marker_in_pasted_content_ignored(self):
        self.write_transcript(user('<pasted_content id="1">\nBackground (from the session that started this one):\nx\n'
                                   '</pasted_content>\nこれを読んで'))
        self.assertEqual(self.decide(), a.CONTEXT)

    def test_archive_heading_alone_not_worker(self):
        self.assertEqual(self.decide("## 完了時の自己アーカイブ\n- の節を直して"), a.CONTEXT)

    def test_archive_heading_with_background(self):
        self.write_transcript(user("Background (from the session that started this one):\n経緯\n\n"
                                   "## 完了時の自己アーカイブ\n- ..."))
        self.assertIsNone(self.decide())

    def test_other_orchestrator_command(self):
        self.assertIsNone(self.decide("/orchestrator:autostart off"))
        self.assertIsNone(self.session_state())
        self.assertEqual(self.decide(), a.CONTEXT)

    def test_gives_up_after_three(self):
        results = [self.decide() for _ in range(5)]
        self.assertEqual(results, [a.CONTEXT] * 3 + [None, None])
        self.assertEqual(self.session_state()["state"], "gave_up")

    def test_missing_transcript(self):
        self.assertEqual(a.decide(self.payload(transcript_path=os.path.join(self.tmp, "none.jsonl")),
                                  self.data, self.env), a.CONTEXT)

    def test_broken_transcript_lines(self):
        with open(self.transcript, "w") as f:
            f.write("{broken orchestrator:orchestrator\nnot json\n")
        self.assertEqual(self.decide(), a.CONTEXT)

    def test_cleanup_old_sessions(self):
        sessions = os.path.join(self.data, "sessions")
        old = os.path.join(sessions, "old.json")
        a.write_json(old, {"state": "worker"})
        os.utime(old, (0, 0))
        self.decide()
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(os.path.join(sessions, "s-1.json")))


class HookProcess(Base):
    def test_off_no_output(self):
        r = self.run_hook(json.dumps(self.payload()))
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))

    def test_on_outputs_json(self):
        self.enable()
        r = self.run_hook(json.dumps(self.payload()))
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual(json.loads(r.stdout), {"hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit", "additionalContext": a.CONTEXT}})

    def test_subagent_no_output(self):
        self.enable()
        r = self.run_hook(json.dumps(self.payload(agent_id="a1", agent_type="worker")))
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_broken_stdin(self):
        self.enable()
        for stdin in ("", "{not json", "[1,2]", "null"):
            r = self.run_hook(stdin)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))

    def test_newline_session_id(self):
        self.enable()
        r = self.run_hook(json.dumps(self.payload(session_id="s-1\n")))
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_without_locale(self):
        env = {"PATH": "/usr/bin:/bin", "PYTHONIOENCODING": "ascii", "LC_ALL": "C",
               "CLAUDE_PLUGIN_DATA": self.data, a.ENV_NAME: "1"}
        r = self.run_hook(json.dumps(self.payload("日本語の依頼"), ensure_ascii=False), env=env)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"], a.CONTEXT)

    def test_closed_stdout(self):
        self.enable()
        # macOS の head は -c0 を受け付けないので、読まずに終わる true に渡して hook 側の終了コードを見る
        r = subprocess.run(["/bin/bash", "-c", '"$0" "$1" hook | true; echo "${PIPESTATUS[0]}"', sys.executable, SCRIPT],
                           input=json.dumps(self.payload()).encode(), capture_output=True, env=self.env, timeout=10)
        self.assertEqual((r.stdout.strip(), r.stderr), (b"0", b""))
        p = subprocess.Popen([sys.executable, SCRIPT, "hook"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, env=self.env)
        p.stdout.close()  # 読み手がいない
        _, err = p.communicate(json.dumps(self.payload(session_id="s-2")).encode(), timeout=10)
        self.assertEqual((p.returncode, err), (0, b""))

    def test_env_forces_on(self):
        self.env[a.ENV_NAME] = "1"
        r = self.run_hook(json.dumps(self.payload()))
        self.assertIn("additionalContext", r.stdout)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root は書き込み制限を受けない")
    def test_unwritable_data_dir(self):
        self.enable()
        os.chmod(self.data, stat.S_IRUSR | stat.S_IXUSR)
        r = self.run_hook(json.dumps(self.payload()))
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual(r.stdout, "")  # 記録できないと3回の上限が効かないので、差し込まない
        self.assertIsNone(self.session_state())

    def test_unusable_data_dir(self):
        blocker = os.path.join(self.tmp, "file")
        open(blocker, "w").close()
        env = dict(self.env, CLAUDE_PLUGIN_DATA=os.path.join(blocker, "data"), **{a.ENV_NAME: "on"})
        r = self.run_hook(json.dumps(self.payload()), env=env)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))


class Cli(Base):
    def test_on_off_status(self):
        r = self.run_cli("status")
        self.assertEqual(r.returncode, 0)
        self.assertIn("自動起動: オフ", r.stdout)
        self.assertIn("既定", r.stdout)
        self.assertIn(a.config_path(self.data), r.stdout)

        r = self.run_cli("on")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(a.read_json(a.config_path(self.data)), {"enabled": True})
        self.assertIn("自動起動: オン", r.stdout)
        self.assertIn("状態ファイル", r.stdout)

        r = self.run_cli("off")
        self.assertEqual(a.read_json(a.config_path(self.data)), {"enabled": False})
        self.assertIn("自動起動: オフ", r.stdout)
        self.assertEqual([n for n in os.listdir(self.data) if n.startswith(".tmp-")], [])

    def test_default_is_status(self):
        self.assertIn("自動起動: オフ", self.run_cli().stdout)

    def test_data_option(self):
        other = os.path.join(self.tmp, "other")
        self.run_cli("on", "--data", other)
        self.assertEqual(a.read_json(a.config_path(other)), {"enabled": True})
        self.assertFalse(os.path.exists(a.config_path(self.data)))
        self.run_cli("off", "--data=" + other)
        self.assertEqual(a.read_json(a.config_path(other)), {"enabled": False})

    def test_unexpanded_data_option_ignored(self):
        self.run_cli("on", "--data", "${CLAUDE_PLUGIN_DATA}")
        self.assertEqual(a.read_json(a.config_path(self.data)), {"enabled": True})

    def test_status_shows_env_layer(self):
        self.run_cli("on")
        env = dict(self.env, **{a.ENV_NAME: "0"})
        r = self.run_cli("status", env=env)
        self.assertIn("自動起動: オフ", r.stdout)
        self.assertIn("環境変数 ORCHESTRATOR_AUTOSTART", r.stdout)
        self.assertIn("優先", r.stdout)

    def test_xdg_fallback(self):
        env = dict(self.env, CLAUDE_PLUGIN_DATA="", XDG_STATE_HOME=os.path.join(self.tmp, "state"))
        r = self.run_cli("on", env=env)
        self.assertEqual(a.read_json(os.path.join(self.tmp, "state", "orchestrator", "autostart.json")),
                         {"enabled": True})
        self.assertIn(a.FALLBACK_WARNING, r.stdout)
        for args in (("status",), ("off", "--data", "${CLAUDE_PLUGIN_DATA}")):
            self.assertIn(a.FALLBACK_WARNING, self.run_cli(*args, env=env).stdout)

    def test_no_fallback_warning(self):
        self.assertNotIn(a.FALLBACK_WARNING, self.run_cli("status").stdout)  # CLAUDE_PLUGIN_DATA あり
        env = dict(self.env, CLAUDE_PLUGIN_DATA="")
        r = self.run_cli("on", "--data", os.path.join(self.tmp, "explicit"), env=env)
        self.assertNotIn(a.FALLBACK_WARNING, r.stdout)

    def test_unknown_command(self):
        r = self.run_cli("bogus")
        self.assertEqual(r.returncode, 2)


class HooksJson(unittest.TestCase):
    def test_registration(self):
        with open(os.path.join(ROOT, "hooks", "hooks.json"), encoding="utf-8") as f:
            config = json.load(f)
        self.assertEqual(list(config["hooks"]), ["UserPromptSubmit"])
        hook = config["hooks"]["UserPromptSubmit"][0]["hooks"][0]
        self.assertEqual(hook["type"], "command")
        self.assertNotIn("async", hook)
        self.assertEqual(hook["timeout"], 10)
        self.assertIn('"${CLAUDE_PLUGIN_ROOT}/scripts/autostart.py" hook', hook["command"])


if __name__ == "__main__":
    unittest.main()
