---
name: kisekae
description: BOOTH Library Manager に追加された VRChat 向けの衣装(unitypackage)を、起動中の Unity プロジェクトにインポートし、アバターのヒエラルキーに配置して Modular Avatar で着せるスキル。色違いがあれば全色を配置し、色ごとにスクショを撮ってユーザーに選ばせる。他の素体用の衣装は、素体間のスケール対応表で倍率を掛けて流用する。「服を着せて」「BOOTH の新しい服を入れて」「kisekae」「着せ替えして」などの依頼で使う。
version: 5
---

# 着せ替え (kisekae)

BOOTH Library Manager に追加された衣装を Unity に取り込み、アバターに着せる。
色違いは全部並べて、色ごとのスクショからユーザーに選んでもらう。
どの素体のプロジェクトでも同じ手順で使う。素体ごとの違いは、プロジェクトの中の `.claude/kisekae/` に書いておき、そこから読む。

## 引数

| 引数 | 既定 | 内容 |
|---|---|---|
| project | 作業ディレクトリ | Unity プロジェクトのパス |
| avatar | `avatar.md` から | 着せる素体。プロジェクトに素体が複数あれば聞く |
| days | 7 | BOOTH Library Manager の何日前までを「最近」とみなすか |

## 同梱物

| ファイル | 内容 |
|---|---|
| `scripts/scan_booth.py` | 最近の BOOTH アイテムと、中の unitypackage の prefab 一覧を JSON で出す |
| `scripts/list_upkg.py` | unitypackage 1つの中身(パス)を一覧する |
| `scripts/contact_sheet.py` | 色ごとのスクショを、衣装ごとに番号付きの比較画像1枚にまとめる(Pillow が要る) |
| `references/avatars.md` | 素体の知識の記録(`avatar.md`)の雛形と、各項目の調べ方 |
| `references/scale-tables.md` | 素体間のスケール対応表の雛形 |
| `unity/snippets/ma_census.cs` | 素体のメッシュ、ボーン、シェイプキー、既存の服の MA の使い方を集計する(読むだけ。初回の記録に使う) |
| `unity/snippets/place_outfits.cs` | 服を色違いごとに置いて着せる |
| `unity/snippets/blendshape_sync_audit.cs` | 服の MA の参照のずれと、素体と同名のシェイプキーの同期漏れを調べて直す |
| `unity/snippets/bone_match_audit.cs` | 服のボーンが素体のボーンと正しく対応しているかを調べる(読むだけ) |
| `unity/snippets/screenshots.cs` | 色違いを1色ずつ正面から撮る |
| `unity/snippets/save_variants.cs` | 着せ替え後のアバターを Prefab Variant として保存する |
| `unity/KisekaeBridge.cs`、`scripts/bridge.py` | MCP も uloop も無いときの予備の受け口 |

`unity/snippets/*.cs` は uloop の `execute-dynamic-code` で実行する C# で、冒頭の `// ==== CONFIG ====` だけを書き換えて使う。スキルの中のファイルは直接書き換えず、スクラッチパッドにコピーしてから書き換える。
服を自動で見つけるスニペット(`bone_match_audit.cs`、`blendshape_sync_audit.cs`、`screenshots.cs`)は、「素体の prefab の直下に無く、Merge Armature を持つ子」を服とみなす。CONFIG の `BASE_PREFAB` に `avatar.md` の「素体の prefab」を書いておく(着せ替え後に Prefab Variant として保存したアバターでも、素体の部品を服と取り違えない)。

Python は `python -I` で実行する(ダウンロードしたファイルと同じ場所のモジュールを読まないため)。Pillow が無ければ、ユーザーの環境を汚さないよう `uv run --no-project --with pillow python -I ...` で動かす。
以下、`$S` はこのスキルのディレクトリ、`$P` は Unity プロジェクトのディレクトリを指す。

## 手順

### 0. 素体の知識(初回は記録、2回目以降は参照)

起動したら、まず `$P/.claude/kisekae/avatar.md` があるかを見る。

#### 初回(`avatar.md` が無い)

このプロジェクトで初めての起動として、素体のドメイン知識を調べて記録してから、着せ替えに進む。

1. ユーザーに、初回なので素体の知識を記録してから進めることを一言伝える。
2. Unity の操作手段を選ぶ(手順 2)。
3. `ma_census.cs` を実行し、`references/avatars.md` の雛形と調べ方に従って、`$P/.claude/kisekae/avatar.md` を書く。
   - メッシュ: 体のメッシュ(大文字・小文字まで正確に)、顔、髪、素体付属の部品
   - ボーン: アーマチュアと Hips の名前、主なボーンのパス、Humanoid 以外のボーン(胸、しっぽ、耳、髪)
   - 体のメッシュのシェイプキー: 全部をグループごとに。素体で 0 でない値(胸の大きさなど)
   - 既存の服の MA の流儀: 体を隠すシェイプキー、同期しているシェイプキー、胸の貫通対策、ヒール
   - シーンの運用: 服ごとにアバターを複製するか、名前の付け方、オフにするもの、ユーザーの呼び方
4. 素体名、共通素体、判断がつかない項目は、ユーザーに確かめる。
5. 既存の服に `blendshape_sync_audit.cs` を APPLY = false で実行し、参照のずれや同期漏れがあれば「注意」に書く(直すかはユーザーに聞く)。
6. 書いた `avatar.md` の要点をユーザーに見せる。

スケール対応表は、他の素体用の衣装を流用するときに要る。無ければ、ユーザーに対応表(素体の配布ページや説明画像など)をもらって、`references/scale-tables.md` の雛形で `$P/.claude/kisekae/scale-tables.md` に書く。推測で倍率を決めない。

#### 2回目以降(`avatar.md` がある)

- `avatar.md` と `scale-tables.md` を読み、そこに書いてある知識で作業する。`ma_census.cs` で調べ直さない。
- 書いてあることと Unity の実物が食い違ったとき(素体の prefab が無い、体のメッシュの名前が違うなど)だけ、その項目を調べ直して直す。
- 作業で新しくわかったこと(未導入の前提ツール、参照のずれ、新しい流儀、新しい素体の倍率など)は、最後に追記する。

### 1. 衣装を探す

```
python -I $S/scripts/scan_booth.py --days 7 --avatar <素体名> --project $P
```

各アイテムを次のどれかに分ける。

- **素体対応の衣装**: `avatarPrefabs` が空でない。そのまま着せる対象
- **他の素体用の衣装**: 衣装らしい prefab はあるが、素体名が合わない(共通素体の別アバター用など)
- **衣装以外**: ワールド用の小物、ギミック、食べ物など
- **マテリアルパック**: 同じ作者の衣装の色違い(`_Materialpack_...`, `..._Material`)。本体と組みにする

`alreadyInProject` が埋まっているものは取り込み済みの可能性が高い。readme(`readmes`)に前提ツール(lilToon、UnlitWF、MA、AAO など)が書かれていれば読み、プロジェクトに入っているか確かめる。

判断がつかないもの、他の素体用の衣装は、AskUserQuestion でユーザーに聞く。
他の素体用を着せる場合は、`scale-tables.md` の倍率を使う。表に無い組み合わせは、ユーザーに聞いて表に追記する。
同じパッケージが `xxx (1)` として再ダウンロードされていることがある。scan_booth.py は新しい方を採る。

### 2. Unity の操作手段を選ぶ

ユーザーが Unity を触っている最中(プラグインの追加中など)は、操作を送らずに待つ。Unity のウィンドウ名が `Compiling Scripts` や `Reloading Domain` の間は応答しないので、ウィンドウ名が `<プロジェクト名> - <シーン名> - ...` に戻って30秒ほど落ち着くまで、バックグラウンドの待機ループで待つ。

使える手段を確かめ、用途で使い分ける。

| 手段 | 確かめ方 | 向いている用途 |
|---|---|---|
| **uloop**(Unity CLI Loop) | プロジェクトに `.claude/skills/uloop-*` があるか、`uloop status` | **主力**。`uloop execute-dynamic-code --code-file <cs>` で任意の C# を実行できる。MA などパッケージの型を直接呼べ、リフレクションも使える。`unity/snippets/*.cs` はこれで動かす |
| **Unity 公式 MCP**(AI Assistant の relay) | ToolSearch で `unity-mcp` | インポートの開始、シーンの状態確認などの軽い操作 |
| **CoplayDev の MCP**(MCP for Unity) | ToolSearch で `mcpforunity` / `manage_gameobject` | ヒエラルキーの取得、オブジェクトの操作 |
| **Unity CLI** | Unity 6 以降で Pipeline パッケージが入っていれば `unity status` | `unity command` |
| **KisekaeBridge** | 上のどれも無いとき(Unity 2022.3 で MCP が無いなど) | 「付録: KisekaeBridge」を見る |

セッションの途中で MCP を登録した場合は読み込まれないので、ユーザーにセッションを開き直してもらう。

#### 手段ごとの注意

- **uloop**
  - PowerShell では `--code` の引用符が崩れやすいので、C# はファイルに書いて `--code-file` で渡す。
  - 結果は JSON。`python -I -c` で `Success`、`ErrorMessage`、`Result`、`CompilationErrors` を取り出して読む。
  - スニペットの中で変数名 `ct` を使わない(uloop が CancellationToken に使っていて、コンパイルエラーになる)。
  - 再読み込み直後は「runtime was disposed」になる。少し待って送り直す。
- **Unity 公式 MCP の `Unity_RunCommand`**
  - `System.Reflection` は使えない。Modular Avatar のアセンブリも参照できない。
  - `EditorApplication.ExecuteMenuItem("GameObject/Modular Avatar/Setup Outfit")` は、選択中のオブジェクトがメニューに渡らず、**エラーも出さずに何もしない**。Setup Outfit は uloop で呼ぶ。
  - `AssetDatabase.DeleteAsset` など、Unity 側で確認が要る操作は「User interactions are not supported」で失敗する。
  - コンパイル中・再読み込み中は「Unity not detected」になる。送った命令は実行されていないので、落ち着いてから送り直してよい。
- **インポート**: `AssetDatabase.ImportPackage(path, false)` は非同期で、すぐ戻る。複数をまとめて呼べば順に処理される。終わったかは、各パッケージの最上位フォルダーがファイルシステムに現れるかで確かめる。スクリプト入りのパッケージがあると、その後にコンパイルが何回か走る。

### 3. インポートの後の確認

- 各フォルダーの prefab とマテリアルを一覧し、色違いの持ち方(色ごとの prefab か、マテリアルだけか)を調べる。
- マテリアルのシェーダーを集計し、`Hidden/InternalErrorShader` だけを壊れたものとして数える。lilToon のアウトライン版などは `Hidden/lilToon...` という名前なので、`Hidden/` だけで判定しない。
- 壊れたシェーダーがあれば、readme の前提ツール(UnlitWF など)が入っていないのが原因のことが多い。ユーザーに伝え、`avatar.md` の「未導入の前提ツール」に書く。

### 4. 配置して着せる

`avatar.md` の「シーンの運用」に合わせる。

- 服ごとにアバターを複製する運用なら、素体の prefab から `<アバター名>_<服名>` のような名前で新しく作り、「複製時にオフにするもの」をオフにして、その中に全色を置く。素体そのものには服を入れない。
- 1体に服を足していく運用なら、そのアバターに直接置く。
- ユーザーが指定した名前のオブジェクトがシーンに無いときは、`avatar.md` の呼び方の対応や近い名前のアバターを探し、判断がつかなければ聞く。

`place_outfits.cs` の CONFIG に、素体の prefab、オフにするもの、服ごとの (アバター名, 倍率, 色の一覧) を書く。まず `DRY_RUN = true` でパスの間違いが無いか確かめ、`false` にして実行する。このスニペットは次を行う。

- 色違いの prefab がある衣装: 全色を置く。名前は `<衣装名>_<色>`。最初の1色だけオン、残りはオフ。
- 色違いがマテリアルだけの衣装: 同じ prefab を色の数だけ置き、`swaps` で、置換元のマテリアル名を色ごとのマテリアルに差し替える。
- **Modular Avatar が設定済みの服(`ModularAvatarMergeArmature` を持つ)には、Setup Outfit をしない。** MA が無い服だけ、Setup Outfit を実行する。
- 服のルートに `VRCAvatarDescriptor` や `PipelineManager` が付いていると(服がアバターとして書き出されている)、Setup Outfit が「アバターの入れ子」として拒否するので、外してから実行する。
- 他の素体用の衣装は、`scale-tables.md` の倍率をルートに掛けてから Setup Outfit を実行する。
- 結果に `NULL MATERIAL SLOTS` が出たら、マテリアル参照が切れている。同じ服の別の色を手本に、その色のマテリアルフォルダーの同名マテリアルを、シーン上のインスタンスに割り当てる(prefab アセットは書き換えない)。

置き方の判断:

- `_MA` 版の prefab があれば、それを使う。ボーン名が独自(`Armature.<服名>`、`Hips(<服名>)` など)の服は、素の版だと Setup Outfit が失敗しやすい。
- prefab のルートには、作者が素体間の倍率を入れていることがある(他の素体用の FBX を流用した prefab など)。素体対応の prefab の倍率はそのままにする。
- 胸の大きさなど体型違いの prefab がある場合は、どれにするかユーザーに聞く。
- **素体のシェイプキーを直接書き換えない。** 服側に MA Shape Changer があればそれに任せる。readme や prefab 内のメモ(「Please set the body shapekey ... to 100」のような名前の空オブジェクト)にある指定も、まず服の Shape Changer に入っていないか確かめる。

#### ボーンの照合(初回は必ず行う)

このプロジェクトで初めて Blendshape Sync を使うとき(`avatar.md` の「ボーン照合」が未確認のとき)は、同期の確認の前に、`bone_match_audit.cs` で服のボーンが素体のボーンと対応しているかを確かめる。Blendshape Sync や Shape Changer が正しくても、ボーンの対応がずれていると、服が体に追従せず、貫通や浮きが出るため。2回目以降も、他の素体用の服を流用したときや、見た目がおかしいときは実行する。

報告の読み方:

- `UNRESOLVED mergeTarget`: Merge Armature の統合先が素体に無い。必ず直す。
- `major N/M`: 素体の主な Humanoid ボーンのうち、服側に対応があった数。服が覆う範囲より少なければ、対応がずれている疑い(上半身だけの服なら、脚が無くてよい)。
- `SUSPECT`: 区切りや大文字・小文字、Left/Right と L/R の違いを無視すると素体のボーンと同じ名前なのに、対応しなかったボーン。命名や階層の違い。そのボーンにメッシュのウェイトが乗っていれば、直す必要がある(ウェイトが乗っていない残りのボーンなら、害は無い)。
- `OFFSET`: 対応したボーンどうしの位置のずれ。倍率の間違いや、ポーズの違いの疑い。ハイヒール用の靴などで、脚先だけ数 cm ずれるのは想定どおりのことがある。
- `outfit-only`: 服独自のボーン(揺れもの、アクセサリーなど)。対応しないのが正常。

確かめた結果(問題なし、または見つけた問題と対処)を、`avatar.md` の「ボーン照合」に記録する。

#### MA の参照と、素体と同名のシェイプキーの同期(必ず行う)

服を置いたら、`blendshape_sync_audit.cs` で次を調べる。

- **参照のずれ**: 服の Shape Changer / Blendshape Sync の参照先が、このアバターに実在するか。他の素体用の服では、体のメッシュ名の大文字・小文字が違う(`Body_Base` と `Body_base`、`body` と `Body` のような)ことがあり、MA は見つけられず、黙って効かない。大文字・小文字だけの違いは `fixable` として報告され、APPLY で直る。`broken` は手で確かめる。
- **同期漏れ**: 服の各メッシュのシェイプキーのうち、素体のメッシュと同名のもの(胸の大きさなど)が、参照の正しい Blendshape Sync か Shape Changer で扱われているか。

進め方:

- CONFIG の `BODY_MESHES` に、`avatar.md` の「体のメッシュ」を書く。
- まず `APPLY = false` で報告を見る。`missing=[シェイプキー<-同期元のメッシュ]` の同期元が体のメッシュになっているか確かめてから、`APPLY = true` で参照を直し、Blendshape Sync を足す。もう一度 false で実行して、残りが無いことを確かめる。
- 今回置いた服だけを対象にする。もともとあった服で見つかったずれは、直すかユーザーに聞く。
- Shape Changer が同じ名前の素体シェイプキーを扱っているもの(`coveredByShapeChanger`)には、足さない。
- 他の素体用の服を流用したときは、同期が抜けていることが多い(素体の胸の大きさなどを変えていると、貫通する)。

#### 体の貫通の対策(MA Shape Changer)

ユーザーから貫通(胸など)の指摘があれば、`avatar.md` の「体を隠すシェイプキー」「胸の貫通対策」に従って、服の該当メッシュの Shape Changer に足す。`avatar.md` に無ければ、`ma_census.cs` で既存の服の流儀を調べて、同じものを使う(調べた結果は `avatar.md` に書き足す)。

- Shape Changer の `m_shapes` に、`Object.referencePath = <体のメッシュ>`、`ShapeName`、`ChangeType = Set`(enum の 1)、`Value = 100` の要素を足す。体型違いのメッシュ(`_Big` など)にも同じように足す。
- Shape Changer や Blendshape Sync はビルド時(と NDMF プレビュー)に効くので、エディター上のカメラ撮影では効果を確かめにくい。素体のシェイプキーを撮影のために直接変えても、NDMF プレビューが描画を差し替えるので見た目が変わらないことがある。ユーザーに、Gesture Manager やアップロード後に確かめてもらう。

### 5. 色ごとのスクショ

`screenshots.cs` の CONFIG に、撮るアバターと色違いの子の接頭辞(空なら、後から足した服を自動で見つける)、出力先、撮影時にオフにするルートを書いて実行する。衣装ごとに1色だけをオンにして正面から撮り、他のアバターは撮影の間だけオフにして元に戻す。画角は頭と両手の位置から決まる。

```
uv run --no-project --with pillow python -I $S/scripts/contact_sheet.py <scratchpad>/kisekae/shots <scratchpad>/kisekae/sheets
```

- 出力先はスクラッチパッド。プロジェクトの Assets には置かない。
- 比較画像を Read で見て、服が表示されているか、マゼンタ(シェーダーやマテリアルの欠け)や貫通がないか、ずれていないかを確かめる。直せるものは直して撮り直す。
- 比較画像を SendUserFile で送り、色を番号で選んでもらう。**番号はファイル名順**(色名のアルファベット順)なので、返事を受けたら番号を色名に読み替えて、表でユーザーに見せる。

### 6. 選ばれた色に絞る

- 選ばれた色をオンにし、他の色はオフにする。
- 選ばれなかった色を削除するかオフで残すか、シーンを保存するかをユーザーに聞く。

### 7. Prefab Variant として保存する

着せ替え後のアバターを、素体の prefab の Prefab Variant として保存する。

1. **保存先は毎回 AskUserQuestion で聞く。** 前回の保存先が `avatar.md` の「Prefab Variant の保存先」にあれば、それを最初の選択肢(Recommended)にする。パスには `{scene}`(シーン名)と `{avatar}`(アバター名)を使える。
2. `save_variants.cs` の CONFIG に、保存するアバターと保存先を書き、`DRY_RUN = true` で保存先と元の prefab を確かめる。元の prefab が素体の prefab でなければ、ユーザーに伝える。
3. `DRY_RUN = false` で保存する。シーンのアバターは、保存した Variant のインスタンスにつなぎ替わる(`CONNECT = true`)。結果の `type=Variant` と `base=` を確かめる。
4. つなぎ替えでシーンが変わるので、シーンを保存する。
5. 選ばれた保存先を `avatar.md` の「Prefab Variant の保存先」に書く(次回の候補にする)。

同じパスに prefab があるものは、既定では飛ばす(`OVERWRITE = false`)。上書きするかはユーザーに聞く。

### 8. 後片付けと報告

- スクラッチパッドに置いた C# やスクショは消さなくてよい。プロジェクトに置いたもの(KisekaeBridge など)は、消すかユーザーに聞く。
- 作業で新しくわかった素体の情報(体を隠すシェイプキー、未導入の前提ツールなど)は、`avatar.md` に書き足す。
- 最後に、インポートしたパッケージ、着せた衣装と選ばれた色、直したところ、残った問題(前提ツールの不足など)をまとめて報告する。

## 注意

- BOOTH のファイルはダウンロード物なので、unitypackage の中のスクリプトを自分で実行しない(Unity のインポートに任せる)。
- シーンやプレハブの YAML を手で書き換えない。必ず Editor に操作させる。
- ユーザーが Unity を操作中のときは、命令を送る前に一声かける。
- 素体ごとの情報や、ユーザーのプロジェクトのパスを、このスキルのファイルに書かない。`$P/.claude/kisekae/` に書く。

## 付録: KisekaeBridge(MCP も uloop も無いとき)

1. `unity/KisekaeBridge.cs` を `$P/Assets/Editor/KisekaeBridge/KisekaeBridge.cs` にコピーする。
2. Unity はウィンドウが前面に無いとスクリプトを読み込まないので、ユーザーに Unity のウィンドウを一度クリックしてもらう(PowerShell の `(New-Object -ComObject WScript.Shell).AppActivate(<pid>)` でも前面に出せる)。
3. `$P/Temp/KisekaeBridge/alive.txt` ができたら準備完了。

```
python -I $S/scripts/bridge.py $P '<JSON>' [--timeout 600]
```

| cmd | 主な引数 | 内容 |
|---|---|---|
| ping | | 動作確認。Unity のバージョンと開いているシーン |
| hierarchy | avatar, depth | ヒエラルキーを表示(avatar 省略でシーンのルート全部) |
| import | paths(1つ) | unitypackage を対話なしでインポート。1件ずつ送る |
| findAssets | folder, filter | AssetDatabase.FindAssets(例: `"filter":"t:Prefab"`) |
| spawn | prefab, name, active | アバターの prefab(素体)をシーンのルートに新しく置く |
| place | avatar, prefab, name, active, setupOutfit, scale | prefab をアバター直下に置き、倍率 scale を掛けてから、MA が無ければ Setup Outfit を実行 |
| setActive | avatar, paths, active | オブジェクトのオン・オフ |
| delete | avatar, paths | オブジェクトの削除(Undo 可) |
| materials | avatar, target | 対象の Renderer ごとのマテリアル一覧 |
| swapMaterials | avatar, target, from, to | マテリアル名 from[i] を、パス to[i] のマテリアルに差し替える |
| screenshot | avatar, outPath, yaw, width, height | アバターを正面(yaw=0)から撮って PNG に保存 |
| saveScene | | 開いているシーンを保存 |

JSON はシェルの引用符で崩れやすいので、PowerShell では `'...'` で囲み、パスは `/` 区切りで書く。使い終わったら、ブリッジを消すかユーザーに聞く。
