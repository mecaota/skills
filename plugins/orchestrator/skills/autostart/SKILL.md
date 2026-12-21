---
name: autostart
description: orchestrator スキルの自動起動(ユーザー入力時に、まだ起動していないメインセッションへ起動を促す hook)のオンオフを切り替え、状態を確かめるスキル。引数は on / off / status(省略時は status)。「指揮塔の自動起動をオンにして」「orchestrator を毎回自動で起動して」「自動起動を止めて」「autostart off」「自動起動の状態を見せて」などの依頼で使う。
argument-hint: "[on|off|status]"
version: 1
---

# 自動起動の切り替え (autostart)

orchestrator スキルの自動起動を、オン・オフ・状態確認する。設定はユーザー単位で、プラグインのデータディレクトリの `autostart.json` に保存される。

## 手順

1. 引数から操作を決める。`on`、`off`、`status` のどれか。引数がなければ `status`。自然言語なら意図で読む(「オンにして」は `on`、「止めて」は `off`、「状態は?」は `status`)。読み取れなければ `status` にする
2. Bash で次を実行する。

   ```
   /usr/bin/env python3 "${CLAUDE_PLUGIN_ROOT}/scripts/autostart.py" <on|off|status> --data "${CLAUDE_PLUGIN_DATA}"
   ```

   - 上のコマンドの `${CLAUDE_PLUGIN_DATA}` が実際のパスに置き換わっておらず、空や `${CLAUDE_PLUGIN_DATA}` のままの文字列なら、`--data` とその値を付けずに実行する
   - `python3` は `/usr/bin/env python3` のまま実行する(シェルの関数やエイリアスを経由させない)
   - サンドボックスで書き込みが拒否されたら、そのコマンドだけをサンドボックスの外で再実行する。権限の確認はアプリに任せる
3. 出力を、そのままユーザーに伝える。出力に、環境変数 `ORCHESTRATOR_AUTOSTART` が優先されているとあれば、状態ファイルの値より環境変数が優先されること、変えるにはその環境変数を外すか変える必要があることも伝える

## 優先順位

1. 環境変数 `ORCHESTRATOR_AUTOSTART`(`1` `true` `on` で強制オン、`0` `false` `off` で強制オフ。大文字小文字は問わない。それ以外の値は無視)
2. 状態ファイル(このスキルの `on` / `off` で書く)
3. 既定(オフ)

## 禁止事項

- 状態ファイルを手で編集しない。必ずスクリプトを通す
- settings.json や CLAUDE.md は書き換えない。プロジェクト単位で強制したいユーザーには、そのプロジェクトの `.claude/settings.json` の `env` に `ORCHESTRATOR_AUTOSTART` を書く方法を案内するだけにとどめる
- このスキルは、orchestrator スキルそのものを起動しない
