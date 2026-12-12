# run-telop-transcribe を Antigravity に入れる

動画の音声を文字に起こし、チャンネルの校正ルールで整えて、Premiere Pro に読み込むテロップ（SRT・XML）を作るスキルです。
この README は**人が読むための導入手順**です。エージェントが読む手順書は `SKILL.md` です。

所要時間の目安は、初回が 15〜30 分です（モデルなど約 1.6GB をダウンロードするため）。2 回目からはすぐに使えます。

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

## 更新と削除

- **更新**: 新しい `run-telop-transcribe` フォルダーで丸ごと置き換えます。`rules/` を自分で直していたら、先に写しを取っておき、置き換えた後で戻します。`~/.telop-skill/` とモデルはそのまま使えます。
- **削除**: スキルのフォルダーを消します。道具も要らなければ、`~/.telop-skill/` と `~/.whisper-models/` を消します。Homebrew で入れた ffmpeg と whisper-cpp は、`brew uninstall ffmpeg whisper-cpp` で消せます。

## うまくいかないとき

| 症状 | 対処 |
|---|---|
| 手順 3 が途中で止まる | ネットワークにつながるか確かめ、もう一度実行する（入ったものは飛ばす） |
| Windows で「スクリプトの実行が無効」と出る | コマンドの頭の `powershell -ExecutionPolicy Bypass -File` を付け忘れていないか確かめる |
| Antigravity の中で「足りないものがある」と止まる | 手順 3 をターミナルで実行してから、会話を続ける |
| Premiere で文字が化ける | エージェントに「SRT を utf-8-bom で書き出し直して」と頼む |

Windows と Linux の自動インストールは、まだ実機で試していません。初回は表示をよく見て、止まったら表示された内容をエージェントに伝えてください。
