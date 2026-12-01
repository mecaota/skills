---
name: code-review-pr
description: 公式プラグインの code-review(code-review:code-review)の結果を、インラインコメント付きの GitHub レビューとして PR に置くスキル。オプション submit で、置いたレビューをどう扱うかを指定する(draft / comment / verdict)。既定は draft で、下書き(Pending)のまま置き、送信はユーザーが GitHub UI で行う。comment と verdict は、確認のうえ送信までする。「code-review の結果を PR にインラインで置いて」「公式の code-review で PR をレビューして下書きにして」「/code-review:code-review を PR に投稿して」「code-review-pr」「code-review して approve まで判定して送って」などの依頼で使う。
version: 1
---

# code-review の結果を PR のレビューとして置く (code-review-pr)

## 目的

公式プラグイン code-review のコマンド `code-review:code-review` を呼び、その指摘を、対象 PR へのインラインコメント付きレビューとして GitHub に置く。このスキルは code-review のラッパーで、自分ではコードを調べて新しい指摘を作らない。やるのは、code-review が出した指摘を差分の行に紐づけ、レビューの形に整えて置くことだけ。

指摘の内容(何が問題か・修正案)は、code-review の出力から取り、作り足さない。行番号と path は、diff と該当ファイルを読んで特定してよい。特定できなければ、`line` や `path` を省く。

## 前提

- code-review プラグイン(`code-review@claude-plugins-official`)が導入済みで、`code-review:code-review` を呼べること。呼べないときは、代わりのレビューをせずに止める。ユーザーには `/plugin install code-review@claude-plugins-official` で導入するよう伝える。
- `gh auth status` が通っていて、対象 PR を読めること。
- python3 が使えること(同梱スクリプトは標準ライブラリだけで動く)。
- gh のバージョンが 2.48 以上であること(`gh api --slurp` を使うため)。
- サンドボックスで gh のネットワーク接続が失敗する環境では、gh と post_review.py をサンドボックス外で実行する。

## オプション

指定方法は、スキルの引数(例: `submit=verdict`)か、自然言語(「判定して送って」「下書きで置いて」)。読み取れない場合や曖昧な場合は既定値を使い、使った値を開始時に宣言する(例: 「submit=draft で進めます」)。

### submit: 置いたレビューをどう扱うか

| 値 | 内容 |
|---|---|
| `draft`(既定) | Pending レビューとして置き、送信しない。送信はユーザーが GitHub UI の「Finish your review」で行う |
| `comment` | Pending で置いたあと、確認を取って COMMENT として送信する |
| `verdict` | Pending で置いたあと、確認を取って判定して送信する。code-review の検証を通った指摘が0件なら APPROVE、1件以上なら REQUEST_CHANGES。差分外に回した指摘も件数に含める |

- 送信系(`comment` / `verdict`)は、その起動でユーザーが明示したときだけ有効にする。前の依頼の指定は引き継がない。
- どのモードでも、まず Pending を作る。送信の直前には、必ず AskUserQuestion で確認する。
- `verdict` の限界: code-review はバグと CLAUDE.md 違反だけを高精度で拾う設計で、設計の妥当性やテストの十分さは見ない。「指摘0件」は、それらまで保証したという意味ではない。APPROVE はその前提を踏まえて、ユーザーが承認したときだけ送る。
- AskUserQuestion が使えないとき(`claude -p` やサブエージェントからの呼び出しなど)は、送信も Pending の削除もしない。Pending のまま止めて、その旨を報告する。

## 手順

### 1. 対象 PR を決める

- 引数が PR 番号なら、現在のリポジトリの PR とする。URL なら、URL から owner/repo と番号を取る。
- 引数がなければ、現在のブランチの PR を使う(`gh pr view --json number,url`)。
- owner/repo は、URL か現在のリポジトリ(`gh repo view --json nameWithOwner`)から取得する。PR が見つからなければ処理を止めて、ユーザーに確認する。
- code-review を呼ぶ前に、`gh pr view <N> -R <owner/repo> --json headRefOid` で head SHA を記録する。以降の手順で `<head SHA>` と書いたものは、この値を指す。

### 2. code-review を呼ぶ

Skill ツールで、プラグイン修飾名 `code-review:code-review` を、引数に PR(番号か URL)だけを渡して呼ぶ。

- `--comment` は絶対に付けない。付けると code-review 自身が単発のインラインコメントを投稿し、このスキルのレビューと二重になる。
- 同名のビルトインのスキル `code-review` とは別物。必ず `code-review:code-review` を指定する。
- code-review の手順7にある「stop here」と「Do not post any GitHub comments.」は、どちらも code-review の範囲の話(原文のまま引用)。投稿はこのスキルが手順5以降で行う。このスキルはそこから次の手順へ進む。
- `code-review:code-review` を呼べないときは、前提のとおり止める。

### 3. 早期終了と「指摘0件」を区別する

「指摘0件」とみなすのは、code-review の手順7の定型文「No issues found. Checked for bugs and CLAUDE.md compliance.」が出たときだけ。

指摘の一覧も定型文も出ずに終わったときは、エラーも含めてすべて早期終了として扱う。たとえば、PR が closed または draft の場合、レビュー不要と判断された場合、Claude が既にコメント済みの場合などが該当する。これらは「指摘0件」ではない。何も投稿せず、APPROVE もせず、理由を報告して終わる。

前回このスキルで置いたレビューやコメントがあると、code-review の「Claude が既にコメント済み」の判定で早期終了することがある。早期終了したときは、報告でその可能性にも触れる。

### 4. 指摘を差分の行に紐づける

`gh pr diff <N> -R <owner/repo>` は1回だけ読み、次を決める。行番号は、手順1で記録した head SHA のものとして扱う。

- `path`: リポジトリ相対パス
- `line`: head 側の行番号。削除行に付けるときは `side: LEFT` と base 側の行番号
- `side`: 既定は `RIGHT`
- 複数行なら `start_line`(`start_line < line`、同じ hunk の中)

指摘ごとに、`<head SHA>` の該当ファイルの該当行を読み、指摘の内容と合っているかを確かめる。`<path>` に空白や日本語を含むときは、URL エンコードする。例:

```bash
gh api -H "Accept: application/vnd.github.raw" "repos/<owner>/<repo>/contents/<path>?ref=<head SHA>"
```

- code-review の指摘は、行を特定できなくても必ず `comments` に入れる。特定できないものは `line` や `path` を省く。スクリプトが本文の「差分外の指摘」に載せる。
- 差分に含まれない行(未変更のファイル、hunk の外)にインラインを付けると 422 になる。スクリプトが検証して、本文に自動で移す。
- 本文に `### 差分外の指摘` の見出しを自分で書かない。スクリプトが差し込む。

### 5. レビュー JSON を作り、Pending を作成する

scratchpad に `review-<owner>-<repo>-<PR番号>.json` を作る(形式は下記。リポジトリを含めて、他の PR のファイルと衝突しないようにする)。まず `--dry-run` する。

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/post_review.py create \
  --repo <owner/repo> --pr <N> --input <scratchpad>/review-<owner>-<repo>-<N>.json \
  --expect-head <head SHA> --dry-run
```

`moved_count` が `findings_total` の半分以上のときは、行番号が違う可能性があるので、指摘を見直す。問題なければ `--dry-run` を外して実行する。出力の `verified` が true で、`inline_posted` が `inline_count` と一致し、`state` が PENDING であることを確かめる。

- 入力 JSON の `event` は無視される。作成時に `event` は送らない。
- 指摘が0件のときは、`comments` を空にして、本文だけの Pending レビューにする。
- `--expect-head` は、手順1で記録した head SHA。PR の現在の head と違えば、何も投稿・削除せずに終了コード6で中断する(dry-run でも同じ)。Pending の `commit_id` は、この値になる。

終了コードごとの対処は次のとおり。

| 終了コード | 意味 | 対処 |
|---|---|---|
| 0 | 成功 | 次へ進む |
| 1 | gh や想定外のエラー | 原因を報告する。むやみに再実行しない。再実行すると、自分が作った Pending にぶつかって終了コード3になる |
| 2 | 引数・入力エラー(入力ファイルがない、JSON が壊れている、line が数値でない、body が空など) | 引数や入力 JSON を直して再実行する |
| 3 | 自分の Pending が既にあり、中断した | AskUserQuestion で、出力の `existing_pending_comments`(既存 Pending のコメント件数)と、「削除は取り消せない(ローカルにバックアップを保存する)」ことを示し、置き換えるかを確認する。確認には、既存 Pending の id と、バックアップの保存先(入力ファイルと同じフォルダの `pending-backup-<PR>-<id>.json`)も示す。置き換えるときだけ、確認で示した id を `--replace-pending --expect-pending-id <id>`(複数あれば繰り返す)で渡して再実行する。実際の id と一致しなければ、スクリプトは削除せずに終了コード3を返す |
| 4 | 作成したが検証に失敗した(Pending は残っている) | 送信せずに報告する |
| 5 | submit の事前検証で拒否された | 手順6を参照 |
| 6 | code-review が見た head と PR の現在の head が違う | code-review の実行中に push された。報告して止める。必要ならやり直す |

バックアップの注意点は次のとおり。

- 置き換えるときに保存されるのは、既存 Pending の本文とコメント。Pending のコメントは、line が null で position しかない場合がある。
- 復元は自動ではない。必要なら、ユーザーが保存された内容を見て、手で戻す。

### 6. 送信する(`comment` / `verdict` のときだけ)

`draft` はここで終わる。`comment` / `verdict` のときは、まず次を確かめる。

- 送信種別は、`comment` なら COMMENT。`verdict` なら、create の出力の `verdict_event` を使う(指摘0件で APPROVE、1件以上で REQUEST_CHANGES)。
- code-review が出した検証済みの指摘の件数と、create の出力の `findings_total` が一致すること。一致しなければ送信せず、Pending のまま報告する。

そのうえで、送信の直前に AskUserQuestion で確認する。確認の文面には次を含める。

- 送信種別、指摘件数(インラインと差分外)、Files changed の URL
- 送信後は API でも UI でも削除できないこと
- APPROVE のときは、verdict の限界(バグと CLAUDE.md 準拠しか見ていないこと)

選択肢は「送信する(推奨)」と「Pending のまま止める」。

ただし、自分が作成した PR(出力の `pr_author` が `viewer` と同じ)では、GitHub の制約で APPROVE を送れない。公式ドキュメントに「Pull request authors cannot approve their own pull requests.」とある(https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/reviewing-changes-in-pull-requests/reviewing-proposed-changes-in-a-pull-request)。REQUEST_CHANGES は公式ドキュメントに記載がないが、拒否される前提で扱う。`verdict` で自分の PR のときは、選択肢を「COMMENT として送信」と「Pending のまま止める」にする。

承認されたときだけ、送信する。

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/post_review.py submit \
  --repo <owner/repo> --pr <N> --review-id <review_id> --event <COMMENT|APPROVE|REQUEST_CHANGES>
```

スクリプトは、そのレビューが自分の PENDING であることを確かめてから、`POST /repos/{owner}/{repo}/pulls/{n}/reviews/{review_id}/events` を呼ぶ。送信時の body には、Pending の本文をそのまま渡す(Pending の本文を保つため)。

- APPROVE は、次のいずれかに当てはまると、スクリプトが拒否する。インラインコメントが1件でもある。本文に「### 差分外の指摘」がある。レビューの `commit_id` が PR の現在の head と違う。
- COMMENT と REQUEST_CHANGES は、`commit_id` が古いと警告を出して続ける。
- 終了コード5(事前検証で拒否)のときは、理由を報告し、Pending のまま止める。
- ユーザーが送信を拒否したときも、Pending のまま残す。GitHub UI の「Finish your review」から送れることを伝える。

### 7. 報告する

次を出す。

- PR の URL と Files changed の URL
- インライン件数と差分外の件数
- 送信状態(Pending か、送信済みの種別)
- Pending の場合は、本人以外には見えておらず、GitHub UI の「Finish your review」から送れること
- 送信済みの場合は、そのレビューを API でも UI でも削除できないこと

## レビュー JSON の形式

```json
{
  "body": "レビュー本文(下の構成)",
  "comments": [
    {"path": "src/a.ts", "line": 12, "side": "RIGHT", "body": "**[must]** ..."},
    {"path": "src/b.ts", "start_line": 3, "line": 5, "side": "RIGHT", "body": "..."},
    {"path": "src/c.ts", "body": "**[must]** 行を特定できない指摘"}
  ]
}
```

## コメントの書き方

- 言語は日本語。
- インラインは `**[must]**` で始め、「何が問題か → どう壊れるか →(あれば)修正案」の順に書く。code-review は検証済みの高精度の指摘だけを出すので、ラベルは原則 `[must]`。
- CLAUDE.md 違反は、規則を原文のまま引用し、その CLAUDE.md へのリンクを付ける。
- suggestion ブロックとコードリンクの条件は、code-review の規約を引き継ぐ。
  - suggestion ブロックは、小さく閉じた修正で、適用するだけで指摘が完全に解消するときだけ付ける。後続の作業が必要なときや、6行以上の修正には付けない。
  - コードへのリンクは、完全な SHA を使い、`https://github.com/<owner>/<repo>/blob/<完全なSHA>/<path>#L<開始>-L<終了>` の形で書く。`$(git rev-parse HEAD)` のような式は展開されないので使わない。指摘の行の前後に1行以上の文脈を含める。
- worktree などのローカルの絶対パスは書かない。ファイル参照はリポジトリ相対パスにする。
- 本文の構成は次の順。
  1. `## レビュー結果(総合: Approve 相当 / Request changes 相当)` と1〜3行の結論
  2. `### PR概要(レビュアー理解)`
  3. `### 指摘(インラインに記載)`(見出しだけの一覧)
  4. `### 差分外の指摘`(スクリプトが自動で差し込む。自分では書かない)
  5. `### 確認した観点`(code-review が見たのはバグと CLAUDE.md への準拠であること、設計やテストの十分さは見ていないこと)
  6. 署名フッター
- 署名フッターは次のとおり。

```
---
🤖 Claude Code の code-review(code-review:code-review)の結果をもとに作成しました
```
