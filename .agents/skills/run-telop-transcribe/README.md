# run-telop-transcribe を Antigravity（または Gemini CLI）に入れる

動画の音声を文字に起こし、チャンネルの校正ルールで整えて、Premiere Pro に読み込むテロップ（SRT・XML）を作るスキルです。
この README は**人が読むための導入手順**です。エージェントが読む手順書は `SKILL.md` です。

所要時間の目安は、初回が 15〜30 分です（モデルなど約 1.6GB をダウンロードするため）。2 回目からはすぐに使えます。
Gemini CLI で使うときは、手順 1・2・4 の代わりに「Gemini CLI で使う」の節を見てください（手順 3 は同じです）。

## 1. 置き場所を決める

Antigravity は、決まったフォルダーにあるスキルを自動で読み込みます（[公式ドキュメント](https://antigravity.google/docs/skills)）。

| 置き方 | 置く場所 | 向いている場合 |
|---|---|---|
| **ワークスペースに置く（おすすめ）** | `<作業フォルダー>/.agents/skills/run-telop-transcribe/` | 案件の作業フォルダーと一緒に管理する。手順書のコマンドがそのまま使える |
| すべてのワークスペースで使う | macOS・Linux: `~/.gemini/config/skills/run-telop-transcribe/`<br>Windows: `%USERPROFILE%\.gemini\config\skills\run-telop-transcribe\` | どのフォルダーを開いても使いたい |

- **フォルダー名は必ず `run-telop-transcribe` にしてください。** スキルの名前と同じにしておく必要があります。
- このリポジトリをそのまま開いて使う場合は、もう `.agents/skills/run-telop-transcribe/` にあるので、置く作業はいりません。手順 2 に進んでください。

## 2. フォルダーをコピーする

`run-telop-transcribe` フォルダーを丸ごとコピーします。中の `__pycache__` フォルダーは無くてもかまいません。

**macOS・Linux（ターミナル）**

```sh
# ワークスペースに置く場合（<作業フォルダー> は自分のフォルダーに置き換える）
mkdir -p "<作業フォルダー>/.agents/skills"
cp -R run-telop-transcribe "<作業フォルダー>/.agents/skills/"

# すべてのワークスペースで使う場合
mkdir -p ~/.gemini/config/skills
cp -R run-telop-transcribe ~/.gemini/config/skills/
```

**Windows（PowerShell）**

```powershell
# ワークスペースに置く場合
New-Item -ItemType Directory -Force "<作業フォルダー>\.agents\skills" | Out-Null
Copy-Item -Recurse run-telop-transcribe "<作業フォルダー>\.agents\skills\"

# すべてのワークスペースで使う場合
New-Item -ItemType Directory -Force "$env:USERPROFILE\.gemini\config\skills" | Out-Null
Copy-Item -Recurse run-telop-transcribe "$env:USERPROFILE\.gemini\config\skills\"
```

エクスプローラーや Finder でコピーしてもかまいません。`.agents` や `.gemini` は隠しフォルダーなので、表示されないときは次の操作で表示します。

- macOS: Finder で `⌘ + Shift + .`
- Windows: エクスプローラーの「表示」→「隠しファイル」

## 3. 文字起こしに使う道具を入れる（初回だけ）

Python・ffmpeg・whisper（文字起こしのエンジン）と、そのモデルを入れます。足りないものだけを入れ、すでにあるものはそのまま使います。
Homebrew や Python が無いパソコンでも、この手順で入ります。

**Antigravity の中ではなく、パソコンのターミナルで実行してください。** Antigravity の中では、ダウンロードが止められたりパスワードを入力できなかったりして、途中で止まります。

ワークスペースに置いた場合は、作業フォルダーで次を実行します。

```sh
# macOS・Linux
sh .agents/skills/run-telop-transcribe/scripts/bootstrap.sh
```

```powershell
# Windows
powershell -ExecutionPolicy Bypass -File .agents\skills\run-telop-transcribe\scripts\bootstrap.ps1
```

すべてのワークスペース用に置いた場合は、パスの `.agents/skills` を `~/.gemini/config/skills`（Windows は `$env:USERPROFILE\.gemini\config\skills`）に読み替えます。

- 途中で Mac のパスワードを聞かれることがあります（Homebrew を入れるとき）。
- 最後に「→ 準備できています」と出れば完了です。各項目の頭に `[OK ]` が付き、足りないものには `[NG ]` が付きます。
- 入ったものがあるか確かめるだけのときは、末尾に `--check` を付けます（Windows は `-Check`）。何もインストールしません。
- 話者を分ける機能（L/R が分かれた撮影素材から話者を判定する）も使うなら、`--with-speakers`（Windows は `-WithSpeakers`）を付けます。

入る場所は次のとおりです。

| もの | 場所 |
|---|---|
| ffmpeg・whisper-cli | macOS は Homebrew。Windows と Linux は `~/.telop-skill/tools/` |
| numpy（話者を分けるときだけ使う） | Python に入れられないときは `~/.telop-skill/venv/` |
| whisper のモデル（約 1.6GB） | `~/.whisper-models/`（環境変数 `TELOP_MODELS_DIR` で変えられる） |

## 4. 読み込まれたか確かめる

- **IDE**: エージェントのサイドパネルの「Customizations」メニューに `run-telop-transcribe` が出ていれば読み込まれています。
- **App**: メッセージ欄に `/run-telop-transcribe` と打って、候補に出れば読み込まれています。
- **CLI**: 起動したままスキルを置いたときは `/skills reload` を実行するか、新しい会話を始めます。

出てこないときは、次の 3 つを確かめてください。

- フォルダー名が `run-telop-transcribe` になっているか。
- その中に `SKILL.md` が直接入っているか（`run-telop-transcribe/run-telop-transcribe/SKILL.md` のように二重になっていないか）。
- 作業フォルダーを開き直したか。

## Gemini CLI で使う

Gemini CLI もこのスキルをそのまま読めます（同じ `SKILL.md` の形式）。手順書もスクリプトも共通です。

- **版を確かめる。** スキルの機能は v0.23 で入り、v0.26 以降が勧められています。`gemini --version` が古いときは、
  入れたときと同じ方法で更新します（npm で入れた場合は `npm install -g @google/gemini-cli@latest`）。
- **置き場所。** 同じ階層に両方あるときは `.agents/skills/` が優先されます。

| 置き方 | 置く場所 |
|---|---|
| ワークスペースに置く（おすすめ。Antigravity と共用できる） | `<作業フォルダー>/.agents/skills/run-telop-transcribe/`（または `.gemini/skills/`） |
| すべてのワークスペースで使う | `~/.gemini/skills/run-telop-transcribe/`（または `~/.agents/skills/`） |

- このリポジトリをそのまま開くなら、もう `.agents/skills/` にあるので置く作業はいりません。
- 別の場所にあるフォルダーをつなぐだけなら `gemini skills link <フォルダー> --scope user`（作業フォルダーだけなら `--scope workspace`）。
- **確かめる。** 会話の中で `/skills list`（ターミナルでは `gemini skills list`）。起動したまま置いたときは `/skills reload`。
- **使う。** 「この動画からテロップを作って」と頼むと、スキルを使ってよいか（`activate_skill`）を聞かれるので許可します。
- 手順 3（道具を入れる）は Antigravity と同じです。Gemini CLI のサンドボックスの中ではなく、ターミナルで実行してください。
- 公式の案内では、Gemini CLI は 2026 年 6 月 18 日に Antigravity CLI へ置き換えられました。これから入れるなら Antigravity をおすすめします。
- 出典: [Gemini CLI の Skills](https://geminicli.com/docs/cli/skills/)、[変更履歴](https://geminicli.com/docs/changelogs/)。
  この手順は、手元の Gemini CLI（0.19.1。スキル機能が入る前の版）では実際に試していません。

## 5. 使う

Antigravity の会話で、スキル名と素材を伝えます。

```
/run-telop-transcribe 案件 12 のテロップを作って。
素材は 文字起こし用のサンプルデータ/12_xxx/Main_cam.mp4、撮影素材は 12_xxx/A057C100.MP4、台本は 12_xxx/台本.pdf
```

`/` を付けずに「この動画からテロップを作って」と頼んでも、たいていはこのスキルが選ばれます。

**伝えると精度が上がるもの**

| 伝えるもの | 効果 |
|---|---|
| 編集で使う音（Main_cam など） | テロップの時刻がこの音に合わせて決まる（必須） |
| 撮影素材（カメラの元ファイル） | 左右のマイクの違いから、話者（小林さん・合いの手）を分けられる |
| 台本や企画書 | 固有名詞を拾って、聞き違いが減る |
| いつもと違う構成（ゲストがいる、演者 1 人、この回だけ残す言葉、縦型など） | 回ごとの上書き（`override/`）を置いてから進める |

**流れ**

- エージェントは次の 3 つを続けて進めます。
  1. 文字起こしから下書きまで
  2. 校正（1 回）
  3. 書き出しと検査
- 途中で端末コマンドの実行の許可を求められたら、許可してください。
- 15 分の動画なら、文字起こしは数分で終わります。
- できたものは `work/<案件ID>/telop/export/` に入ります。読み込み方は `references/premiere-import.md` にあります。
  - 話者ごとの SRT（おすすめ）
  - XML（予備）
- 話した言葉は**カットせずにすべて**起こします（切るのは編集）。聞き取りに自信がない所は `listen.md` に時刻つきで並ぶので、そこだけ聞き直してください。
- 校正の結果は `edits.tsv`（直した行だけ）に入ります。人が直すときもここに書き、エージェントに「finish をもう一度」と頼みます。
- Antigravity・Gemini CLI の利用上限を使い切らないよう、エージェントが読むのは作業表（`review.md`）だけ、書くのは直した行だけにしてあります。
  完成テロップとの比較やスキルの改善は、テロップ作りとは別の会話で頼むと、会話が長くならずに済みます。

**動画ごとに構成が違うとき**

校正のルール（`rules/`）は、小林さんと合いの手の 2 人で話す横長の本編に合わせた既定値です。
回によって違う所は `rules/` を書き換えず、作業フォルダーに差分だけを置きます。詳しくは `references/per-video.md`。

| 置くもの | 中身 |
|---|---|
| `work/<案件ID>/telop/project.md` | その回の構成メモ（出演者、予告・章・告知の位置、この回だけ残すもの）。最初の実行で、ひな形が自動で置かれます |
| `work/<案件ID>/telop/override/` | その回だけのルール。`rules/` と同じ名前のファイルに、違う行だけを書きます。例は `assets/override-examples/` |

エージェントには「ゲスト回なので、ゲストの○○さんを話者に足して」のように伝えれば、`override/` を作ってから進めます。

**同じ直しを毎回しなくて済むように（ナレッジ）**

直した内容はスキルの `knowledge/` に溜まり、次の回から自動で当たります。詳しくは `references/knowledge.md`。

- 校正の直しは、毎回の最後に自動で学びます。何度も同じように直されたものは自動で直るようになり、直されないものは外れます。
- 漢字の違いもそろえます。たとえば「渡辺」と直すと、渡邊・渡邉や、読みが同じ・近い書き方にも候補が出ます。
- 完成テロップや人が直した SRT からも学べます。エージェントに「完成テロップから学ばせて」と頼むか、次を実行します。

  ```sh
  python3 .agents/skills/run-telop-transcribe/scripts/learn.py observe --dir work/<案件ID>/telop --fixed 完成テロップ.txt
  ```

- 人名や用語を先に教えるときは `learn.py term 渡辺`、学んだものを見るときは `learn.py list` か `knowledge/knowledge.md`。
- サンプルの 09・10・11 から学んだものが、初めから入っています。
- `knowledge/` にはテロップの一部（直した所の前後や、編集でカットした文）が入ります。リポジトリを公開するときは入れるかを決めてください。
  入れたくないときは、環境変数 `TELOP_KNOWLEDGE_DIR` でリポジトリの外のフォルダーを指定します。

## 更新と削除

- **更新**: 新しい `run-telop-transcribe` フォルダーで丸ごと置き換えます。**先に `knowledge/` の写しを取り、置き換えた後で戻してください**（学んだ直しが消えないように）。`rules/` を自分で直していたら、それも同じようにします（回ごとの `override/` は作業フォルダーにあるので影響を受けません）。`~/.telop-skill/` とモデルはそのまま使えます。
- **削除**: スキルのフォルダーを消します。道具も要らなければ、`~/.telop-skill/` と `~/.whisper-models/` を消します。Homebrew で入れた ffmpeg と whisper-cpp は、`brew uninstall ffmpeg whisper-cpp` で消せます。

## うまくいかないとき

| 症状 | 対処 |
|---|---|
| 手順 3 が途中で止まる | ネットワークにつながるか確かめ、もう一度実行する（入ったものは飛ばす） |
| Windows で「スクリプトの実行が無効」と出る | コマンドの頭の `powershell -ExecutionPolicy Bypass -File` を付け忘れていないか確かめる |
| Antigravity の中で「足りないものがある」と止まる | 手順 3 をターミナルで実行してから、会話を続ける |
| Premiere で文字が化ける | エージェントに「SRT を utf-8-bom で書き出し直して」と頼む |
| テロップが語の途中で切れる・少し早く出る | `bootstrap.sh --check` の `vad-tool` が OK か確かめる。無ければ `brew reinstall whisper-cpp` |
| 「override に rules/ に無いファイルがあります」と止まる | `override/` のファイル名の綴りを `rules/` と同じにする |
| 「edits.tsv: 2 列になっていない」と止まる | 表示された行を `id<タブ>本文` の形に直す。行ごと消すなら本文に `<削除>` |
| 1 回の実行で Antigravity・Gemini CLI の利用上限に当たる | エージェントが下書きや rules/・knowledge/ のファイル、スクリプトのソースを開いていないか会話を見る。開いていたら「SKILL.md の読むものだけで進めて」と伝える |
| 学んだ直しが間違って当たる | `learn.py find 語` で id を見て、`learn.py set <id> off` で外す（自動で当てたものが 2 回戻されると、自動で外れます） |
| 「読みで照らすルールは、pykakasi が無いので使わない」と出る | 手順 3 をもう一度実行する（pykakasi が入る）。入れなくても、ほかの直しは効きます |
| Gemini CLI で `/skills` が無い | 版が古い。v0.26 以降に更新する |

Windows と Linux の自動インストールは、まだ実機で試していません。初回は表示をよく見て、止まったら表示された内容をエージェントに伝えてください。
