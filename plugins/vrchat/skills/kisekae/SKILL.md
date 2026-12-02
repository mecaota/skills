---
name: kisekae
description: BOOTH Library Manager に追加された VRChat 向けの衣装(unitypackage)を、起動中の Unity プロジェクトにインポートし、アバターのヒエラルキーに配置して Modular Avatar で着せるスキル。色違いがあれば全色を配置し、色ごとにスクショを撮ってユーザーに選ばせる。他の素体用の衣装は、素体間のスケール対応表で倍率を掛けて流用する。「服を着せて」「BOOTH の新しい服を入れて」「kisekae」「着せ替えして」などの依頼で使う。
version: 2
---

# 着せ替え (kisekae)

BOOTH Library Manager に追加された衣装を Unity に取り込み、アバターに着せる。
色違いは全部並べて、色ごとのスクショからユーザーに選んでもらう。

## 引数

| 引数 | 既定 | 内容 |
|---|---|---|
| project | 作業ディレクトリ | Unity プロジェクトのパス |
| avatar | (聞く) | シーン上のアバターのルート名、または素体の prefab |
| base | avatar から推測 | 素体の名前(例: Plum)。衣装の prefab パスの照合に使う |
| days | 7 | BOOTH Library Manager の何日前までを「最近」とみなすか |

## 同梱物

- `scripts/scan_booth.py`: 最近の BOOTH アイテムと、中の unitypackage の prefab 一覧を JSON で出す
- `scripts/list_upkg.py`: unitypackage 1つの中身(パス)を一覧する
- `scripts/contact_sheet.py`: 色ごとのスクショを、衣装ごとに番号付きの比較画像1枚にまとめる(Pillow が要る)
- `references/scale-tables.md`: 素体間のスケール対応表
- `unity/snippets/screenshots.cs`: 色ごとのスクショを撮る C#(uloop の execute-dynamic-code 用)
- `unity/snippets/blendshape_sync_audit.cs`: 素体と同名のシェイプキーの同期漏れを調べ、Blendshape Sync を足す C#(同上)
- `unity/KisekaeBridge.cs` と `scripts/bridge.py`: MCP も uloop も無いときの予備の受け口

Python は `python -I` で実行する(ダウンロードしたファイルと同じ場所のモジュールを読まないため)。Pillow が無ければ、ユーザーの環境を汚さないよう `uv run --no-project --with pillow python -I ...` で動かす。
以下、`$S` はこのスキルのディレクトリを指す。

## 手順

### 1. 衣装を探す

```
python -I $S/scripts/scan_booth.py --days 7 --avatar <base> --project <project>
```

各アイテムを次のどれかに分ける。

- **素体対応の衣装**: `avatarPrefabs` が空でない。そのまま着せる対象
- **他の素体用の衣装**: 衣装らしい prefab はあるが、素体名が合わない(例: Plum に対し Lime 用だけ)
- **衣装以外**: ワールド用の小物、ギミック、食べ物など
- **マテリアルパック**: 同じ作者の衣装の色違い(`_Materialpack_...`, `..._Material`)。本体と組みにする

`alreadyInProject` が埋まっているものは取り込み済みの可能性が高い。readme(`readmes`)に前提ツール(lilToon、UnlitWF、MA、AAO など)が書かれていれば読み、プロジェクトに入っているか確かめる。

判断がつかないもの、他の素体用の衣装は、AskUserQuestion でユーザーに聞く。
他の素体用を着せる場合、`references/scale-tables.md` の倍率を使う。表に無い組み合わせは、素体間のスケールの対応表をユーザーからもらって表に追記し、それに従う(推測で合わせない)。
同じパッケージが `xxx (1)` として再ダウンロードされていることがある。scan_booth.py は新しい方を採る。

### 2. Unity の操作手段を選ぶ

ユーザーが Unity を触っている最中(プラグインの追加中など)は、操作を送らずに待つ。Unity のウィンドウ名が `Compiling Scripts` や `Reloading Domain` の間は応答しないので、ウィンドウ名が `<プロジェクト名> - <シーン名> - ...` に戻って30秒ほど落ち着くまで、バックグラウンドの待機ループで待つ。

使える手段を確かめ、用途で使い分ける。

| 手段 | 確かめ方 | 向いている用途 |
|---|---|---|
| **uloop**(Unity CLI Loop) | プロジェクトに `.claude/skills/uloop-*` があるか、`uloop status` | **主力**。`uloop execute-dynamic-code --code-file <cs>` で任意の C# を実行できる。MA などパッケージの型を直接呼べ、リフレクションも使える |
| **Unity 公式 MCP**(AI Assistant の relay) | ToolSearch で `unity-mcp` | インポートの開始、シーンの状態確認などの軽い操作 |
| **CoplayDev の MCP**(MCP for Unity) | ToolSearch で `mcpforunity` / `manage_gameobject` | ヒエラルキーの取得、オブジェクトの操作 |
| **Unity CLI** | Unity 6 以降で Pipeline パッケージが入っていれば `unity status` | `unity command` |
| **KisekaeBridge** | 上のどれも無いとき(Unity 2022.3 で MCP が無いなど) | 「付録: KisekaeBridge」を見る |

セッションの途中で MCP を登録した場合は読み込まれないので、ユーザーにセッションを開き直してもらう。

#### 手段ごとの注意

- **Unity 公式 MCP の `Unity_RunCommand`**
  - `System.Reflection` は使えない。Modular Avatar のアセンブリも参照できない(`nadena` が見つからない)。
  - `EditorApplication.ExecuteMenuItem("GameObject/Modular Avatar/Setup Outfit")` は、選択中のオブジェクトがメニューに渡らず、**エラーも出さずに何もしない**。Setup Outfit は uloop で呼ぶ。
  - `AssetDatabase.DeleteAsset` など、Unity 側で確認が要る操作は「User interactions are not supported」で失敗する。アセットの削除はユーザーに頼むか、自分で置いたファイルに限ってファイルとして消す。
  - コンパイル中・再読み込み中は「Unity not detected」になる。送った命令は実行されていないので、落ち着いてから送り直してよい。
- **uloop**
  - PowerShell では `--code` の引用符が崩れやすいので、C# はスクラッチパッドのファイルに書いて `--code-file` で渡す。
  - 結果は JSON。`python -I -c` で `Success`、`ErrorMessage`、`Result`、`CompilationErrors` を取り出して読む。
  - 再読み込み直後は「runtime was disposed」になる。少し待って送り直す。
  - Setup Outfit は `nadena.dev.modular_avatar.core.editor.SetupOutfit.SetupOutfitUI(go)` を直接呼ぶ。
- **インポート**: `AssetDatabase.ImportPackage(path, false)` は非同期で、すぐ戻る。複数をまとめて呼べば順に処理される。終わったかは、各パッケージの最上位フォルダーがファイルシステムに現れるかで確かめる。スクリプト入りのパッケージがあると、その後にコンパイルが何回か走る。

### 3. インポートの後の確認

- 各フォルダーの prefab とマテリアルを一覧する。
- マテリアルのシェーダーを集計し、`Hidden/InternalErrorShader` だけを壊れたものとして数える。lilToon のアウトライン版などは `Hidden/lilToon...` という名前なので、`Hidden/` だけで判定しない。
- 壊れたシェーダーがあれば、readme の前提ツール(UnlitWF など)が入っていないのが原因のことが多い。ユーザーに伝える。

### 4. 配置して着せる

まずシーンの運用を見る。アバターを服ごとに複製して `<アバター名>_<服名>` を並べている(素体の prefab を元に、服ごとにアバターを分けている)シーンでは、それに合わせる。

- 素体の prefab から `<アバター名>_<服名>` を新しく作り、既存の服入りのアバターと同じく、下着などのオン・オフも揃える。その中に全色を置く。素体そのものには服を入れない。
- ユーザーが指定した名前のオブジェクトがシーンに無いときは、近い名前のアバター(例: `_plum` に対して `Plum_`)を探し、どれのことか判断がつかなければ聞く。

服の置き方:

- 色違いの prefab がある衣装: 全色を置く。名前は `<衣装名>_<色>`。最初の1色だけオン、残りはオフ。
- 色違いがマテリアルだけの衣装: 本体を色の数だけ置き、Renderer のマテリアル名を調べて、色ごとに差し替える(同じ名前のスロットを、色のフォルダーの同名マテリアルに)。
- **Modular Avatar が設定済みの服(`ModularAvatarMergeArmature` を持つ)には、Setup Outfit をしない。** `_MA` 版の prefab があれば、それを使う。ボーン名が独自(`Armature.<服名>`、`Hips(<服名>)` など)の服は、素の版だと Setup Outfit が失敗しやすい。
- MA が無い服だけ Setup Outfit を実行し、実行後に `ModularAvatarMergeArmature` が付いたかを確かめる。
- 服のルートに `VRCAvatarDescriptor` や `PipelineManager` が付いていると(服がアバターとして書き出されている)、Setup Outfit が「アバターの入れ子」として拒否する。外してから実行する。
- prefab のルートには、作者が素体間の倍率を入れていることがある(例: Lime 用の FBX を流用した Plum 用 prefab が 0.9425)。素体対応の prefab の倍率はそのままにする。
- 他の素体用の衣装は、`references/scale-tables.md` の倍率をルートに掛けてから Setup Outfit を実行する。
- 胸の大きさなど体型違いの prefab がある場合は、どれにするかユーザーに聞く。
- **素体のシェイプキーを直接書き換えない。** 服側に MA Shape Changer があればそれに任せる。readme や prefab 内のメモ(「Please set the body shapekey ... to 100」のような名前の空オブジェクト)にある指定も、まず服の Shape Changer に入っていないか確かめる。
- 参照が切れたマテリアル(Renderer のマテリアルが null)は、同じ服の別の色を手本に、その色のフォルダーの同名マテリアルを、シーン上のインスタンスに割り当てる。prefab アセットは書き換えない。

#### 素体と同名のシェイプキーの同期(必ず行う)

服を置いたら、`unity/snippets/blendshape_sync_audit.cs` で、服の各メッシュのシェイプキーのうち素体(`Body_base`)と同名のもの(`Breasts_small` など)が、Blendshape Sync か Shape Changer で扱われているかを調べる。

- まず `APPLY = false` で報告を見る。`missing` が空でない組み合わせがあれば、`APPLY = true` で Blendshape Sync を足し、もう一度 false で実行して残りが無いことを確かめる。
- Shape Changer が同じ名前の素体シェイプキーを扱っているもの(`coveredByShapeChanger`)は、足さない。
- 他の素体用の服を流用したときは、同期が抜けていることが多い(素体の `Breasts_small` などを変えていると、胸が貫通する)。

#### 体の貫通の対策(MA Shape Changer / Blendshape Sync)

ユーザーから貫通(乳首など)の指摘があれば、プロジェクト内の他の服で使われている MA コンポーネントの設定を調べ、同じ流儀で足す。

- シーン内の `ModularAvatarShapeChanger` と `ModularAvatarBlendshapeSync` を SerializedObject で全部書き出し、`ShapeName` を集計すると、その素体でよく使うシェイプキーがわかる(例: Plum 系なら `Chest_1_OFF` / `Chest_2_OFF` を `Set 100` で胸を隠す)。
- 服の該当メッシュの Shape Changer の `m_shapes` に、`Object.referencePath = Body_base`、`ShapeName`、`ChangeType = Set`(enum の 1)、`Value = 100` の要素を足す。体型違いのメッシュ(`_Big` など)にも同じように足す。
- Shape Changer や Blendshape Sync はビルド時(と NDMF プレビュー)に効くので、エディター上のカメラ撮影では効果を確かめにくい。ユーザーに、Gesture Manager やアップロード後に確かめてもらう。

### 5. 色ごとのスクショ

`unity/snippets/screenshots.cs` の `targets` と `outDir` を書き換えて、uloop で実行する。衣装ごとに、1色だけをオンにして正面から撮り、他のアバターは撮影の間だけオフにして元に戻す。

```
uloop execute-dynamic-code --code-file <scratchpad>/kisekae/screenshots.cs
uv run --no-project --with pillow python -I $S/scripts/contact_sheet.py <scratchpad>/kisekae/shots <scratchpad>/kisekae/sheets
```

- 出力先はスクラッチパッド。プロジェクトの Assets には置かない。
- 比較画像を Read で見て、服が表示されているか、マゼンタ(シェーダーやマテリアルの欠け)や貫通がないか、ずれていないかを確かめる。直せるものは直して撮り直す。
- 比較画像を SendUserFile で送り、色を番号で選んでもらう。**番号はファイル名順**(色名のアルファベット順)なので、返事を受けたら番号を色名に読み替えて、表でユーザーに見せる。

### 6. 選ばれた色に絞る

- 選ばれた色をオンにし、他の色はオフにする。
- 選ばれなかった色を削除するかオフで残すか、シーンを保存するかをユーザーに聞く。

### 7. 後片付けと報告

- スクラッチパッドに置いた C# やスクショは消さなくてよい。プロジェクトに置いたもの(KisekaeBridge など)は、消すかユーザーに聞く。
- 最後に、インポートしたパッケージ、着せた衣装と選ばれた色、直したところ、残った問題(前提ツールの不足など)をまとめて報告する。

## 注意

- BOOTH のファイルはダウンロード物なので、unitypackage の中のスクリプトを自分で実行しない(Unity のインポートに任せる)。
- シーンやプレハブの YAML を手で書き換えない。必ず Editor に操作させる。
- ユーザーが Unity を操作中のときは、命令を送る前に一声かける。

## 付録: KisekaeBridge(MCP も uloop も無いとき)

1. `unity/KisekaeBridge.cs` を `<project>/Assets/Editor/KisekaeBridge/KisekaeBridge.cs` にコピーする。
2. Unity はウィンドウが前面に無いとスクリプトを読み込まないので、ユーザーに Unity のウィンドウを一度クリックしてもらう(PowerShell の `(New-Object -ComObject WScript.Shell).AppActivate(<pid>)` でも前面に出せる)。
3. `<project>/Temp/KisekaeBridge/alive.txt` ができたら準備完了。

```
python -I $S/scripts/bridge.py <project> '<JSON>' [--timeout 600]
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
