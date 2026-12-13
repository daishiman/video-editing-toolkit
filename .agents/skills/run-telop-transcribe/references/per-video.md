# 動画ごとの構成に合わせる（project.md と override/）

rules/ は、09・10・11（小林さんとカメラマンの 2 人、15 分前後の横長の本編）で測った**既定値**。
出演者や構成が違う回は、rules/ を書き換えずに、その回の作業フォルダ（DIR）で差分だけを足す。

| 置き場所 | 中身 | 誰が読む |
|---|---|---|
| `DIR/project.md` | この回の文脈。出演者、どこが何の部分か、この回だけ残すもの、聞き直してほしい所 | 案件の情報が必要なときに参照 |
| `DIR/override/` | この回の規則。rules/ と**同じファイル名**で、**違う所だけ**を書く | 下書きの生成・更新時 |
| `DIR/rules_merged/` | 既定規則に学習結果と override/ を重ねた作業用の規則 | 規則を重ねる工程で生成 |
| `DIR/rules_snapshot/` | 下書きの生成時に使った規則 | `finish` と個別の校正監査・組版・書き出し・出力検査 |

- `project.md` が無い場合、`prepare` は [ひな形](../assets/project-template.md) を置く。
- 案件固有の変更がある場合に `override/` を用意する。共通規則と学習結果は通常どおり使われる。
- `prepare` は重ねた内容を開始時（`== rules ==`）に表示する。下書きの作成後に override/ を変更した場合は、`finish --refresh-rules` で下書きと保存済み規則を更新し、校正を当て直す。保存済み規則が無い旧作業先では、`finish` が現在の規則を重ねる。
- `check_proofread.py`、`compose_telops.py`、`export_telops.py`、`check_output.py` を個別に実行するときは、`--rules-dir` の明示指定、作業先に保存された規則、スキルの共通規則の順で探す。
- 同じ種類の回がまた来たら、override/ を `assets/override-examples/<種類>/` に写して使い回す。
  3 回続けて同じ上書きをしたら、rules/ の既定を直す候補（`rule_evidence.py` で数えてから）。

## 重ね方の決まり

| ファイル | 重ね方 |
|---|---|
| CSV（misconversion・notation・colloquial・fillers・protect・learned） | `id` が同じ行は置き換え、無い id は末尾に足す。`mode` を `off` にした行は、その id の規則を外す |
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

- speakers.json に `guest` が足され、校正で `guest` が使える。公開先にゲストの表示名を含む SRT が増え、XML は V4 に入る。
- label_speakers（L/R の音量で分ける）は 2 人までしか分けられない。ゲストの発言は校正で
  本文の頭に `@guest 本文`、1 行の途中なら `｜@guest 本文` と書く。
- ゲストのマイクが R でカメラマンが話さない回は、`"roles": {"sub": "guest"}` にすると R が guest になる。

### 演者 1 人の回（合いの手なし）

撮影素材を `--reference` に渡さない（話者分けを飛ばす）。全部 kobayashi のトラックに入る。
override は要らない。

### 冒頭に予告（本編の切り抜き）がある回

文字起こしの入力に予告が入っているなら、そのまま起こす。本編と同じ言葉が 2 回出ても、両方残す（削らない）。
project.md に予告の時刻を書いておくと、校正で「同じ話が 2 回ある」と迷わない。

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

実際に使うシーケンスとテキストボックスの寸法を `override/styles.json` に書く。次は縦長で、幅を画面の90%、高さを16%使う例。
フレームレートは書き出し契約の29.97fpsを使う。

```json
{
  "frame": {"width": 1080, "height": 1920},
  "xml_text": {"size_px_1080": 56, "center_px": [540, 1600], "box_width_ratio": 0.90, "box_height_ratio": 0.16}
}
```

文字サイズは画面高に応じて `size_px_1080 × 画面高 ÷ 1080`。有効幅を文字サイズで割り、小数点以下を切り捨てると全角換算の上限になる。行送りは文字サイズに `line_height_em`（既定1.2）を掛け、高さを行送りで割ると入る行数が分かる。1枚の行数は `layout.json` の `lines_max` で1行か2行に制限できる。

`override/layout.json` の `line_chars_max` で読みやすさの目安を変更できる。編集の指定で物理上限より狭くする場合は `line_chars_hard_max` を設定する。全角1・半角0.5での見積もりなので、SRT適用後に文字間隔、縁取り、余白も含めて画面上で確認する。

## してはいけないこと

- **rules/ を直接書き換えて、その回に合わせない。** 次の回の既定が変わってしまう。
- この回の規則は override/ で編集する。rules_merged/ と rules_snapshot/ はスクリプトが生成する。
- **override で「話した言葉を消す」ルールを足さない。** 文字起こしはカットしない。消してよいのはケバと相槌だけ。
