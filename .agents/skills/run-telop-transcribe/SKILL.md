---
name: run-telop-transcribe
description: 撮影した動画や音声を文字起こしして、Premiere Pro に読み込むテロップ（SRT・XML）を作りたいとき、話者ごとに分けたテロップをチャンネルの校正ルールに沿って整えたいときに使う。台本の執筆や動画の要約、Premiere 以外の編集ソフト向けの書き出しには使わない。
---

# run-telop-transcribe

動画の音声を whisper.cpp で文字に起こし、チャンネルの校正ルールを当て、LLM が文脈で直したうえで、
Premiere Pro に読み込めるテロップを書き出す。文字起こしから書き出しまで、このスキル1つで完結する。

## 進め方の方針（速さと、使う量を抑えることが最優先）

編集の仕事を止めないこと、エージェントの利用量を抑えることを優先する。
品質はルールとスクリプトで底上げし、LLM には文脈を読まないと決められないことだけをさせる。

- **コマンドは 2 回だけ。** `pipeline.py prepare` → LLM の校正（1 回）→ `pipeline.py finish`。
- **読むのは次の 4 つだけ。** この SKILL.md、references/proofread-guide.md、作業フォルダの `project.md` と `review.md`。
  transcript.json・draft.tsv・proofread.json・proofread.tsv・telops.txt・SRT・XML・rules/ の CSV と JSON・scripts/ のソースは開かない。
  要る数字と NG の箇所はコマンドの表示に出る。ルールの意味は review.md の末尾にある。
  ナレッジ（knowledge/ の learning.json など）も開かない。過去の回の直しは、当たった所だけが review.md に L… の候補で出る。
- **書くのは直す行だけ。** `edits.tsv` に `id<タブ>直した本文` で書く。下書きの全行を書き写さない。
- **待つときは 1 回で待つ。** prepare は 15 分の音声で 3 分ほどかかる。終わるまで待つ設定で 1 回だけ実行し、途中で様子を何度も見ない。
- **迷ったら既定で決めて先へ進む。** ルールの説明にある「基本」、無ければ下書きのまま。作業中に人へ質問しない。迷った箇所は最後の報告に書く。
- **確認はスクリプトが最後に 1 回だけ行う。** finish の NG だけを直す。注意と印（long・fast・wide）は直さずに報告で人に渡す。

止まったときは references/steps.md（1 段ずつの手順と、つまずきやすい点）を読む。いつもの流れでは読まない。

## 出力契約

作業フォルダ `work/<案件ID>/telop/`（以下 `DIR`）に次ができていれば完了。

| ファイル | 中身 |
|---|---|
| `DIR/export/<名前>.srt` | 全テロップ（確認用） |
| `DIR/export/<名前>_kobayashi.srt`、`_staff.srt` | 話者ごとの SRT。発話のある話者分を、Premiere のキャプショントラックに1本ずつ読み込む |
| `DIR/export/<名前>.xml` | FCP7 xmeml v4。読み込み用シーケンスの V2 に小林さん、V3 にスタッフのテキストクリップ |
| `DIR/edits.tsv` | LLM の校正（直した行だけ）。人が直すときもここに書く |
| `DIR/proofread.tsv` | edits.tsv を下書きに当てた本文（finish が毎回作り直す） |
| `DIR/telops.txt` | 組んだテロップの一覧（人が目で確かめる用） |
| `DIR/listen.md` | 聞き取りに自信がない行の一覧（時刻つき。書き換えた行が先頭）。人が聞き直す所 |

`check_output.py` の「結果: OK」でファイルの構造と内容の整合を確認する。Premiere での見た目と音声との同期は編集時に確認し、確定版を `deliverables/<案件ID>/` に写す。
finish は最後に校正の直しを学習する。検証だけの実行では `finish --no-learn` を使う。

## してはいけないこと

- **要約しない。カットしない。** 話した言葉を短くまとめ直さない。編集者が完成版で切る場面・言い直し・撮影中の掛け声も起こす。
  直すのは聞き違い・表記・フィラー・語順の崩れだけ。消してよいのはケバ（えー・あの など）と相槌だけ。
- **聞き取れない語を推測で別の語にしない。** 決まらなければ下書きのまま残し、報告の「聞き直してほしい所」に時刻と一緒に書く。
- **既存の校正を保つ。** `edits.tsv` で使う ID は `review.md` にあるものに限る。発話の行数は校正で維持する。
- **素材と成果物を git に入れない。** 動画・音声・`work/`・`deliverables/`・`private/` は .gitignore 済み。コミットは頼まれたときだけ。
- **初回の導入はパソコンのターミナルで行う。** `--install` はネットワークを使用する。[導入手順](README.md)
- **長い音声を Gemini などの LLM に直接渡して文字起こしさせない。** 時刻が崩れ、無断で要約される（references/engine-choice.md）。
- **rules/ をその回に合わせて書き換えない。** 回ごとの違い（出演者・残し方・用語）は `DIR/override/` に書く
  （references/per-video.md）。rules/ を直すのは、どの回にも当てはまる改善だけ。直したら `validate_rules.py` を通す。

## フォルダ構成

```
run-telop-transcribe/
├── SKILL.md            この手順書
├── README.md           利用環境と初回の準備
├── config/             engines.json（whisper のモデル台帳・既定モデル）、learn-settings.json（直しを学ぶ条件）
├── rules/              校正とテロップのルール（データ。スクリプトが読む。LLM は開かない）
├── scripts/            実行するもの。入口は pipeline.py。learn.py は直しを学ぶ（yomi.py は異体字と読み）。
│                       compare_final.py・rule_evidence.py・bench_cer.py は保守用
├── knowledge/          学んだ直し（learn.py が書く。LLM は開かない。references/knowledge.md）
├── assets/             project.md のひな形と、回ごとの上書きの例（override-examples/）
├── references/         判断に迷ったとき・止まったときに読む資料
└── examples/           サンプル案件で最後まで通した記録
```

rules/ は 09〜11（小林さんとカメラマンの 2 人、横長の本編）で測った既定値。構成が違う回は、作業フォルダに
`project.md`（文脈。LLM が読む）と `override/`（規則。rules/ と同じ名前で違う所だけ）を置く。
ルールの mode は3種類。**auto** はスクリプトが置き換える、**review** は候補だけ出して LLM が決める、**protect** は減ったら警告する。
重ねる順は rules/ → 学んだ直し（knowledge/rules/learned.csv）→ override/。

## いつもの流れ

Antigravity・Claude Code・Codex・Grok Build・Gemini CLI で同じスクリプトを使う。ワークツリーの先頭から呼ぶ。別の場所に設置した場合は `S` を読み込まれたスキルの `scripts/` に読み替える。
Claude のチャットや Cowork で登録した場合も、実行には素材と Python・ffmpeg・whisper.cpp にアクセスできる端末が必要。
端末を使えない場合は、同じ作業フォルダーを Claude Desktop の「Code」タブなどのローカル実行環境で開くよう案内する。

```bash
S=.agents/skills/run-telop-transcribe/scripts
DIR=work/案件09/telop
python3 "$S/pipeline.py" prepare 素材.mp4 --dir "$DIR" --reference 撮影素材.MP4 --prompt-file "$DIR/terms.txt"
# ← ここで LLM が校正する（下の「校正」を 1 回だけ）
python3 "$S/pipeline.py" finish --dir "$DIR"
```

Windows では `S` と `DIR` を実際のパスに置き換え、端末で利用できる `python` を使う。

prepare の前にすることは 3 つだけ。

- 素材を決める。文字起こしの入力は編集で使う音（Main_cam や書き出した音声）。話者を分けるには、L/R に別々のマイクが入った
  撮影素材（カメラの元ファイル）を `--reference` に渡す。無ければ `--reference` を外す（話者は校正で文脈から決める）。
- 台本や企画書があれば、テキストに抜き出して一度だけ読み、固有名詞を 20 語ほどまで `DIR/terms.txt` に書く（空白区切り）。用語集が無ければ `--prompt-file` を外す。
  構成（章題・予告・告知・伏字）や依頼者から確定した公開時の表示文言が分かれば `DIR/project.md` に書く。prepare がひな形を置く。
- 出演者や構成がいつもと違う回（ゲスト・演者 1 人・この回だけ「ね」を残す・縦型など）だけ、
  references/per-video.md を読んで `DIR/override/` を置く。

環境の確認は prepare が自分で行う。足りないと表示されたら references/steps.md の手順 1。
finish は下書き作成時のルールを使い、auto ルールの当て忘れを直す。NG で止まったら指摘箇所を修正し、finish をもう1回実行する。
終わったら、出力のパスと「人に見てほしいもの」（finish の注意、telops.txt の印、校正で迷った箇所、listen.md）を短く報告し、
references/premiere-import.md の読み込み方を案内する。

## 校正（LLM の仕事。1 回で通す）

最初に references/proofread-guide.md を 1 回読む。そのうえで `DIR/project.md` と `DIR/review.md` を頭から 1 回読み、
直す行だけを `DIR/edits.tsv` に書く。

```
id	text
6	昔から 借金は怖いからやめたほうがいい
7	@staff 少ないほうがいいし できるだけ借りたものは 早く返したほうがいいみたいに 育ってきたんですけれども
52	<削除>
```

- 1 行目は `id<タブ>text`。2 列目は**直した後の本文の全体**（直した語だけではない）。直さない行は書かない。
- 本文に句読点（、。）と全角スペースは入れない。**空白は下書きのまま**（行と枚は compose が決める。空白を直すためだけに行を書かない）。
- review.md の「←」の後（候補・自信がない文字・印）を 1 件ずつ決める。印の無い行は、話の筋が通らない所だけ直す。
- 話者を変えるときは本文の頭に `@staff ` など。1 行の途中で話者が替わるときは `｜@staff 本文`。テロップを必ず分けたい所は `｜`。
- 行ごと消すのは、ケバと相槌だけの行。`<削除>` と書く。保護語を含む発話を行ごと消すと検査で止まる。

## 完成テロップと比べるとき（頼まれたときだけ）

```bash
python3 "$S/compare_final.py" "$DIR/telops.txt" 完成テロップ.txt --md "$DIR/compare.md"
```

時刻付き TXT・SRT・このスキルと互換の xmeml v4 XML を両方の引数に使える。比較では本文・テロップの枚・改行の位置を確認する。
完成版には本編のカットや見出しの追加も含まれる。長い差は音声や編集内容を確認し、発話を削る判断に使わない。
共通ルールを改善するときは [保守と検証](references/steps.md#保守と検証) を使う。

## 直しを学ぶ（ナレッジ。いつもは何もしなくてよい）

同じ直しを毎回しなくて済むよう、直した差分を `knowledge/` に溜め、次の回の prepare から当てる（references/knowledge.md）。

- 校正の直しは finish が自動で学ぶ。人が直した TXT・SRT・対応する XML は `learn.py observe --dir DIR --fixed ファイル` で学ぶ。同じ案件の改訂は同じ `--video` を使う。
- 学んだ直しは、何度も同じように直されると review（review.md に L… の候補）→ auto（自動）に上がる。直されないものは外れる。
- 表記の直し（新宅→信託）は、異体字（渡邊→渡辺）や読みが同じ・近い書き方にも候補として当たる。
- 人名や用語を先に教えるときは `python3 $S/learn.py term 渡辺`。引くときは `learn.py find 語`、外すときは `learn.py set L0003 off`。
- learning.json を手で直さない。LLM はナレッジのファイルを開かない（find の表示だけを読む）。

## いつ references/ を読むか

| 場面 | 読むもの |
|---|---|
| 校正を始める前（必ず） | references/proofread-guide.md と `DIR/project.md` |
| コマンドが止まった・1 段ずつ実行したい・つまずいた | references/steps.md |
| 出演者や構成がいつもと違う（ゲスト・演者 1 人・残し方・縦型） | references/per-video.md |
| Premiere に読み込む／読み込みがおかしい | references/premiere-import.md |
| モデルを変えたい・精度が悪い | references/engine-choice.md |
| 1行の文字数や表示時間の根拠を知りたい | references/measurements.md |
| 禁則・フィラー・字幕の外部の指針と、採った・採らなかった理由 | references/telop-rules-research.md |
| 元の文字起こし用プロンプトのどの指示がどこに入ったか | references/source-prompt.md |
| 完成版を比べる・共通ルールを見直す | [保守と検証](references/steps.md#保守と検証) |
| 依頼者の資料や公式ドキュメントの場所 | references/sources.md |
| 学んだ直しを引く・決める・仕組みを知りたい | references/knowledge.md |
| 最後まで通した実例を見たい | examples/09-before-after.md |
