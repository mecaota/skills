# skills
いい感じになったスキルをここに置いておく

## 収録スキル

| スキル | 概要 |
|---|---|
| retrospective | 作業後に、モデル・effort とサブエージェントの使い方、コードの変更や PR があればコードレビューが適切だったかを振り返り、教訓をログに記録する。ログをもとに、CLAUDE.md に入れるべき教訓を claude-md-management プラグインに渡して反映を任せ、繰り返される依頼のスキル化を提案する |
| japanese-review | 日本語で書いた文書を、Antigravity(gemini MCP)→ gemini-api → セルフレビューの順で校正する |
| orchestrator | メインセッションを自分では作業しない指揮塔(管理職)にして、サブセッションとサブエージェントに下請けに出す。どこまで任せるかをオプションで指定できる。自動起動(既定はオフ。`/orchestrator:autostart` で切り替え)にも対応する |
| code-review-pr | 公式プラグイン code-review(`code-review:code-review`)の結果を、インラインコメント付きの GitHub レビューとして PR に置く。既定は下書き(Pending)で、オプションを指定すれば、確認のうえ送信もできる |
| pr-dashboard | 自分が作成した PR、レビュー担当の PR、アサインされた PR(いずれも open と、マージから7日以内のもの)を一覧するローカルダッシュボード。レビュー状態・CI・コメント数と、対応する Claude セッションと Notion のページへのリンクを表示する |
| vrchat (kisekae) | BOOTH Library Manager に追加された衣装を Unity にインポートし、アバターに配置して Modular Avatar の Setup Outfit で着せる。色違いは全色並べ、色ごとのスクショからユーザーに選ばせる |

## インストール

Claude Code で次を実行します。

```
/plugin marketplace add mecaota/skills
/plugin install retrospective@mecaota-skills
/plugin install japanese-review@mecaota-skills
/plugin install orchestrator@mecaota-skills
/plugin install code-review-pr@mecaota-skills
/plugin install pr-dashboard@mecaota-skills
/plugin install vrchat@mecaota-skills
```

retrospective は、Anthropic 公式マーケットプレイス(claude-plugins-official)の claude-md-management プラグインに依存します。先に claude-plugins-official をマーケットプレイスとして追加しておいてください(必要なら claude-md-management も入れます)。依存が入らないと、retrospective 自体が読み込まれません。

```
/plugin marketplace add anthropics/claude-plugins-official
/plugin install claude-md-management@claude-plugins-official
```

以前の版の retrospective から更新する場合、依存を自動で入れない古い Claude Code では、更新の前に claude-md-management を入れておいてください。

## retrospective の使い方

次のように話しかけると起動します。

- 「振り返って」
- 「過去30日を振り返って」
- 「アーカイブ済セッションだけ振り返って」
- 「振り返ったらアーカイブして」
- 「このセッションを振り返って local_…」

オプションは次の4つです。

| オプション | 既定 | 内容 |
|---|---|---|
| days | 0 | 0 は現在のセッションのみ。N(1以上)は直近 N 日間に活動があった全セッション |
| archived_only | オフ | オンにするとアーカイブ済セッションだけが対象 |
| auto_archive | オフ | オンにすると、振り返りとログへの記録が終わった後に対象のセッションをアーカイブする。days=0 なら現在のセッション、days が 1 以上なら振り返った各セッション |
| session | なし | `session=<local_…ID>` で指定したセッションだけが対象(カンマ区切りで複数可)。現在のセッションは含めず、`days` と `archived_only` は無視 |

`days` を 1 以上にする場合と、`archived_only`・`auto_archive`・`session` を使う場合は、Claude デスクトップアプリなどが提供するセッション管理ツール(`mcp__ccd_session_mgmt__*`)が必要です。使えない環境では、現在の会話だけを振り返り、アーカイブは行いません。

`auto_archive` の動作は次のとおりです。

- 振り返りが途中で失敗したときや、ログへの記録に失敗したときは、アーカイブしません。
- `archived_only` と組み合わせた場合、対象はすでにアーカイブ済なので何もしません。
- 作業中のセッションと、未コミットの変更があるセッションはアーカイブしません。アーカイブすると worktree も片付けられるためです。
- 現在のセッションは、報告を出し終えてから最後にアーカイブします。アーカイブすると会話はそこで終わります。設定の変更や、スキル化の問い合わせ、claude-md-management による CLAUDE.md への反映など、承認を待っている提案があるときは、現在のセッションはアーカイブしません。
- `session` を指定した場合は、指定したセッションも現在のセッションもアーカイブしません。

`session` は、orchestrator のアーカイブ前フックから使うことを想定しています。

```
before_archive="retrospective:retrospective session={session_id}"
```

こう指定すると、orchestrator は対象のサブセッションをアーカイブする前に、メインセッションでこのスキルを実行します。`{session_id}` は対象サブセッションの `local_…` ID に置き換えられます。retrospective は対象のセッションにメッセージを送らず、アーカイブもしません。アーカイブは、orchestrator の合図を受けたサブセッション自身(または orchestrator)が行います。

## japanese-review の使い方

PRの Description、リリースノート、メモなど、日本語の文書を書き終えたときに起動します。「日本語をレビューして」「校正して」と話しかけても使えます。

- 外部レビュアーは `gemini` MCP の `ask`(Antigravity)、`gemini-api` CLI の順に試し、どちらも使えなければセルフレビューにします。
- 事前に、`gemini` MCP(Antigravity CLI `agy` を呼ぶもの)と `gemini-api` CLI の、少なくとも一方を使える状態にしておいてください。プラグインの依存では外部のMCPやCLIを宣言できないため、このプラグインは同梱も自動インストールもしません。起動時に使える手段を確認し、使えないものは飛ばします。
- 文法・表現の指摘は反映し、数値や挙動など事実を変える指摘は元の事実と照らして判断します。

## orchestrator の使い方

起動したあとのセッションは、自分では作業せず、指揮塔として仕事を下請けに出します。次のように話しかけると起動します。

- 「指揮塔になって、各タスクをサブセッションに分けて」
- 「全部サブエージェントに任せて」
- 「重い作業だけ委譲して」
- 「委譲をやめて」(解除)

主なオプションは次の5つです(このほか、役ごとのモデルも指定できます)。既定は `scope=all`、`via=auto`、`session_per_task=true`、`self_archive=true` で、メインはいっさい作業をしません(`before_archive` のスキルの実行を除く)。

| オプション | 値 | 内容 |
|---|---|---|
| scope | `all`(既定) | すべての作業を委譲する |
| | `heavy` | 重い作業だけ委譲する。1行レベルの修正や単発の読み取りはメインが行う |
| | `changes` | ブランチや PR に変更が残る作業だけ委譲する。調べ物はメインが行う |
| via | `auto`(既定) | 調べ物はサブエージェント、変更が残る作業はサブセッション、文脈を持つ既存セッションの続きはそのセッションへ伝達する |
| | `sessions` | サブセッションと既存セッションへの伝達だけを使う |
| | `agents` | サブエージェントだけで完結させる |
| session_per_task | `true`(既定) | 独立したタスクごとにサブセッションを1つ起動し、タスクの中の作業はそのサブセッションがサブエージェントに委譲する。`via=agents` のときやサブセッションの機能がない環境では `false` として扱う |
| | `false` | タスクごとの起動はせず、`via` の規則で使い分ける |
| self_archive | `true`(既定) | 作業を終えたサブセッションが、メインの合図を受けて自分自身をアーカイブする。`via=agents` のとき、サブセッションの機能がない環境、サブエージェントには適用しない |
| | `false` | 自己アーカイブはしない。完了したサブセッションは、メインがユーザーの同意を得てからアーカイブする |
| before_archive | なし(既定) | サブセッションをアーカイブする前に、メインが実行するスキルと引数。複数のときは `before_archive=` を繰り返し、書いた順に実行する。引数の `{session_id}` は対象サブセッションの ID に置き換わる。例: `before_archive="retrospective:retrospective session={session_id}"` |

動作は次のとおりです。

- 完了通知は要約にすぎないため、本文と成果物を読み、重要な主張は確かめてからユーザーに伝えます。
- 検証は、作業者とは別の新しいエージェントに任せます。
- `session_per_task=true` では、同じタスクの続き(訂正、次の段階)は、新しく起動せずそのタスクのサブセッションへ伝えます。
- 公開・送信・削除・本番反映・commit・push・PR作成は、ユーザーの承認を取ってから任せます。PR のマージは担当に任せず、ユーザーの承認を得てからメインが行います。

`self_archive=true` のときのアーカイブは、次の握手で進みます。

1. サブセッションは作業を終えると、1行目を `[orchestrator:archive-ready]` にした最終報告を出して待ちます。PR を作るタスクでは、PR がマージ可能な状態(CI があれば通った状態)になった時点で報告し、レビューとマージは待ちません。
2. メインは報告と成果物を確かめ、`before_archive` のスキル(振り返りなど)を実行してから、サブセッションに `[orchestrator:archive-go]` を送ります。スキルがユーザーへの問い合わせや承認待ちで止まったときは、それが済んでスキルが完了するまで合図を送りません。
3. サブセッションは、合図が親から届いたことを確かめ、未コミットの変更・未 push のコミット・承認待ちの事項・作業中の子セッションがなく、status が done であることを確かめてから、自分をアーカイブします。アーカイブすると worktree も片付けられます。
4. 確認で問題が見つかったときや、アーカイブが拒否されたときは、再試行せずにメインへ報告します。メインは、ユーザーの同意を得てからアーカイブする従来の手順に戻ります。

`self_archive=true` で起動したことを、このアーカイブへの同意として扱います。アプリがアーカイブのたびに承認を求める設定では、その承認に従います。「PR 全マージまでアーカイブしない」などと指定したセッションには、合図を送りません。`before_archive` に指定したスキルが入っていないときは、合図を送らずにユーザーへ伝えます。例の `session=` を使うには、このオプションに対応した版の retrospective が必要です。

サブセッションの機能(`start_session` など)は、Claude デスクトップアプリなどのセッション管理ツールがある環境で使えます。ない環境では、サブエージェントだけで進めます。

### 自動起動

有効にすると、まだ orchestrator を起動していないセッションで、ユーザーが入力したときに起動を促します(hook による追加コンテキスト。1セッションにつき最大3回)。回数を記録できない(データディレクトリに書けない)ときは、促しません。

- 有効化: `/orchestrator:autostart on`
- 無効化: `/orchestrator:autostart off`
- 確認: `/orchestrator:autostart status`
- 環境変数 `ORCHESTRATOR_AUTOSTART` に `1`(または `true` `on`)を入れると強制的にオン、`0`(または `false` `off`)で強制的にオフになり、上の設定より優先されます。プロジェクト単位で決めたいときは、そのプロジェクトの `.claude/settings.json` の `env` に書きます。

既定はオフです。プラグインを更新しただけで全セッションが指揮塔になり、サブセッションの大量起動やトークン消費を招くのを避けるためです。設定はプラグインのデータディレクトリに保存され、プラグインを更新しても保持されます。

orchestrator が起動したサブセッション(`start_session` の指示書の1行目が `[orchestrator:subsession]` のもの)、別のセッションから起動されたセッション、サブエージェント、`claude --agent` や settings の agent 指定などで既定のエージェントを使うセッションでは、自動起動しません。デスクトップアプリの予約タスクや、バックグラウンド作業の完了通知・他セッションからの伝達・子セッションのターン終了の知らせ・アプリ再起動後の続きの促しなど、Claude Code が自分で始めるターンも対象外です。ただし、セッション内の `/loop` や CronCreate・ScheduleWakeup による発火はユーザーの入力と区別できないため、未起動なら促されることがあります(最大3回)。

hook は `python3` で動きます。PATH に `python3` が必要です。

## code-review-pr の使い方

公式プラグイン code-review のコマンド `code-review:code-review` の結果を、インラインコメント付きの GitHub レビューとして PR に置きます。次のように話しかけると起動します。

- 「code-review の結果を PR にインラインで置いて」
- 「公式の code-review で PR をレビューして下書きにして」
- 「code-review して approve まで判定して送って」

事前に code-review プラグインを導入しておいてください。導入されていないときは、代わりのレビューはせずに止まります。

```
/plugin install code-review@claude-plugins-official
```

オプションは次の1つです。引数(`submit=verdict`)でも、自然言語でも指定できます。

| オプション | 既定 | 内容 |
|---|---|---|
| submit | `draft` | `draft`: Pending(下書き)で置き、送信しない。送信は GitHub UI で行う<br>`comment`: 確認のうえ COMMENT として送信する<br>`verdict`: 確認のうえ判定して送信する。指摘が0件なら APPROVE、1件以上なら REQUEST_CHANGES。差分外に回した指摘も件数に含める |

動作は次のとおりです。

- どのモードでも、まず Pending レビューを作ります。送信系(`comment` / `verdict`)は、その回の実行で明示したときだけ有効です。送信の直前には、種別・指摘件数・Files changed の URL を示して、ユーザーに確認します。
- 差分に含まれない行の指摘と、code-review が行を特定できなかった指摘は、捨てずに本文の「差分外の指摘」に載せます。
- 自分の Pending レビューが同じ PR にあるときは、既存のコメント件数を示し、置き換えるか中断するかを確認します。置き換える前に、既存の Pending の内容をローカルにバックアップします。
- Pending を作る前に、code-review が見たコミットが PR の現在の最新コミットと同じかを確かめます。違えば、何も投稿せずに中断します。
- 送信の直前に、レビューの対象コミットが古くないかも確かめます。古いときは、APPROVE だけ拒否します。COMMENT と REQUEST_CHANGES は、警告を出して続けます。なお、APPROVE は、インラインコメントや差分外の指摘が1件でもあると、コミットの新旧にかかわらず送れません。
- PR が closed・draft・レビュー不要・コメント済みで code-review が早期終了したときは、何も投稿せず、理由を報告します。
- 自分が作成した PR では、GitHub の制約で APPROVE を送れません(REQUEST_CHANGES も拒否される前提で扱います)。`verdict` のときは、COMMENT として送るか、Pending のまま止めるかを、ユーザーが選びます。
- 送信済みのレビューは、API でも UI でも削除できません。

`verdict` の判定には限界があります。code-review はバグと CLAUDE.md 違反だけを高精度で拾う設計で、設計の妥当性やテストの十分さは見ません。指摘が0件でも、それらまで保証したことにはなりません。

## pr-dashboard の使い方

インストール後、新しいセッションを開くと自動で起動します(稼働中なら何もしません)。手動では http://127.0.0.1:8788 で開けます。

macOS、Claude デスクトップアプリ、ログイン済みの GitHub CLI(`gh`)が必要です。表示の意味や、PR とセッションの対応づけは、[プラグインの README](plugins/pr-dashboard/README.md) を参照してください。

## 学習ログについて

- 振り返りで得た教訓は、あなたのマシン上の `~/.claude/retrospective/log.md` にだけ書き込みます。外部へは送信しません。
- エージェント定義の編集と、新しいスキルの作成は、内容を示したうえで、あなたが承認した場合にだけ行います。
- CLAUDE.md は retrospective からは直接編集しません。CLAUDE.md に入れるべき教訓は claude-md-management の `/revise-claude-md` に渡し、文案の提示・承認・書き込みはそちらに任せます。

## ライセンス

MIT
