# 動画ごとの構成に合わせる（project.md と override/）

rules/ は、09・10・11（小林さんとカメラマンの 2 人、15 分前後の横長の本編）で測った**既定値**。
出演者や構成が違う回は、rules/ を書き換えずに、その回の作業フォルダ（DIR）で差分だけを足す。

| 置き場所 | 中身 | 誰が読む |
|---|---|---|
| `DIR/project.md` | この回の文脈。出演者、どこが何の部分か、この回だけ残すもの、聞き直してほしい所 | 校正の前に LLM |
| `DIR/override/` | この回の規則。rules/ と**同じファイル名**で、**違う所だけ**を書く | pipeline.py（全段） |
| `DIR/rules_merged/` | rules/ に override/ を重ねた結果。prepare と finish のたびに作り直す。手で直さない | 全スクリプト |

- project.md は prepare が無ければひな形（assets/project-template.md）を置く。埋めるために作業を止めない。
- override/ が無い回は、何もしなくてよい（rules/ をそのまま使う）。
- 重ねた内容は prepare と finish の頭（`== rules ==`）に 1 行ずつ出る。そのあと validate_rules が通らなければ止まる。
- 同じ種類の回がまた来たら、override/ を `assets/override-examples/<種類>/` に写して使い回す。
  3 回続けて同じ上書きをしたら、rules/ の既定を直す候補（`rule_evidence.py` で数えてから）。

## 重ね方の決まり

| ファイル | 重ね方 |
|---|---|
| CSV（misconversion・notation・colloquial・fillers・protect） | `id` が同じ行は置き換え、無い id は末尾に足す。`mode` を `off` にした行は、その id の既定を外す |
| glossary.csv | `term` が同じ行は置き換え、無い語は足す。`kind` を `off` にすると外す |
| JSON（speakers・styles・layout・format・grammar・index） | 書いたキーだけが変わる（辞書は深く重ねる）。`rules` の配列は id ごとに置き換え・追加・`"mode": "off"` で削除 |

- 列の見出しは rules/ と同じにする。書かない列は空になる（置き換えた行は、その行を丸ごと書く）。
- `$comment` など `$` で始まるキーは重ねない（override 側のメモとして書いてよい）。
- rules/ に無いファイル名は止まる（綴りの間違いを黙って無視しないため）。
- 当てる順番は rules/index.json の apply_order のまま。足した行は、そのファイルの最後に当たる。

## 構成ごとの例

### 用語・固有名詞が多い回（いちばん多い）

台本の固有名詞は、これまでどおり `DIR/terms.txt` に書けば文字起こしの初期プロンプトに入る。
聞き違いの直し方まで決めたい語は override/ に書く。

`override/misconversion.csv`:

```csv
id,from,to,match,mode,scope,note,source
M901,ホワイトハウス,ホワイトハウジング,literal,auto,any,この回の会社名（台本）,skill
```

この回だけの id は 900 番台にすると、既定の id と重ならない。

### ゲストがいる回（話者が 3 人）

`assets/override-examples/guest/` を `DIR/override/` に写し、名前とスタイル名を直す。

- speakers.json に `guest` が足され、校正で `guest` が使える。書き出しに `_guest.srt` が増え、XML は V4 に入る。
- label_speakers（L/R の音量で分ける）は 2 人までしか分けられない。ゲストの発言は校正で
  speaker 列を `guest` にするか、1 行の途中なら `｜@guest 本文` と書く。
- ゲストのマイクが R でカメラマンが話さない回は、`"roles": {"sub": "guest"}` にすると R が guest になる。

### 演者 1 人の回（合いの手なし）

撮影素材を `--reference` に渡さない（話者分けを飛ばす）。全部 kobayashi のトラックに入る。
override は要らない。

### 冒頭に予告（本編の切り抜き）がある回

文字起こしの入力に予告が入っているなら、そのまま起こす。本編と同じ言葉が 2 回出ても、両方残す（削らない）。
project.md の構成表に予告の時刻を書いておくと、校正で「同じ話が 2 回ある」と迷わない。

### 章題（扉絵）を読み上げる回

読み上げは staff。表記は台本の見出しどおり（要件 PDF）。台本の見出しを project.md に写しておき、
校正のときにその表記に合わせる。扉絵そのもの（C01_door）は自動では作らない。

### この回だけ、既定と違う残し方をする

編集者や依頼者から「この回は語りかけの『ね』を残す」などと言われたときは、ルールの mode を変える。

`override/fillers.csv`（`assets/override-examples/keep-ne/` と同じ）:

```csv
id,from,to,match,mode,scope,note,source
F18,(?<!今日は)(?<=は)ね(?=[、。 ]|$),,regex,review,any,この回は残すか文脈で決める,skill
F20,,,literal,off,any,この回は「ただね」を消さない,skill
```

### テロップの形が違う回（縦型のショートなど）

1 行の文字数や表示時間は layout.json の数値だけを書く。**数値は 09〜11 の横長の本編で測ったもの**なので、
形が違う回は、完成版を 1 本もらってから `compare_final.py` で比べて決める。

`override/layout.json`（例。測っていない数値なので、完成版と比べてから直す）:

```json
{"line_chars_max": 12, "line_chars_hard_max": 14}
```

## してはいけないこと

- **rules/ を直接書き換えて、その回に合わせない。** 次の回の既定が変わってしまう。
- **rules_merged/ を手で直さない。** 次の prepare・finish で上書きされる。直すのは override/。
- **override で「話した言葉を消す」ルールを足さない。** 文字起こしはカットしない。消してよいのはケバと相槌だけ。
