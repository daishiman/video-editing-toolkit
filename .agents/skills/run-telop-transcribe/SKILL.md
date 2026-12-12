---
name: run-telop-transcribe
description: 撮影した動画や音声を文字起こしして、Premiere Pro に読み込むテロップ（SRT・XML）を作りたいとき、話者ごとに分けたテロップをチャンネルの校正ルールに沿って整えたいときに使う。台本の執筆や動画の要約、Premiere 以外の編集ソフト向けの書き出しには使わない。
---

# run-telop-transcribe

動画の音声を whisper.cpp で文字に起こし、チャンネルの校正ルールを当て、LLM が文脈で直したうえで、
Premiere Pro に読み込めるテロップを書き出す。文字起こしから書き出しまで、このスキル1つで完結する。

## 進め方の方針（速さと、使う量を抑えることが最優先）

編集の仕事を止めないこと、1 回の実行で使う量（Antigravity・Gemini CLI の利用上限）を抑えることがいちばん大事。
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
| `DIR/export/<名前>_kobayashi.srt`、`_staff.srt` | 話者ごとの SRT。Premiere のキャプショントラックに1本ずつ読み込む（おすすめ） |
| `DIR/export/<名前>.xml` | Premiere 用 XML（FCP7 xmeml v4）。V2＝kobayashi、V3＝staff のテキストクリップ（予備の手段） |
| `DIR/edits.tsv` | LLM の校正（直した行だけ）。人が直すときもここに書く |
| `DIR/proofread.tsv` | edits.tsv を下書きに当てた本文（finish が毎回作り直す） |
| `DIR/telops.txt` | 組んだテロップの一覧（人が目で確かめる用） |
| `DIR/listen.md` | 聞き取りに自信がない行の一覧（時刻つき。書き換えた行が先頭）。人が聞き直す所 |

`check_output.py` が「結果: OK」を出していること。確定版は人が見てから `deliverables/<案件ID>/` に写す（このスキルは写さない）。
finish は最後に校正の直しをナレッジ（`knowledge/`）に溜める。失敗しても警告だけで、テロップはできている。

## してはいけないこと

- **要約しない。カットしない。** 話した言葉を短くまとめ直さない。編集者が完成版で切る場面・言い直し・撮影中の掛け声も起こす。
  直すのは聞き違い・表記・フィラー・語順の崩れだけ。消してよいのはケバ（えー・あの など）と相槌だけ。
- **聞き取れない語を推測で別の語にしない。** 決まらなければ下書きのまま残し、報告の「聞き直してほしい所」に時刻と一緒に書く。
- **edits.tsv を消さない。行を足さない。** 校正の結果は edits.tsv にしか無い。id は review.md にあるものだけ。行ごと消すときは `<削除>`。
- **素材と成果物を git に入れない。** 動画・音声・`work/`・`deliverables/`・`private/` は .gitignore 済み。コミットは頼まれたときだけ。
- **サンドボックスの中で `--install` を実行しない。** ネットワークが使えずに失敗する。ターミナルで実行してもらう。
- **長い音声を Gemini などの LLM に直接渡して文字起こしさせない。** 時刻が崩れ、無断で要約される（references/engine-choice.md）。
- **rules/ をその回に合わせて書き換えない。** 回ごとの違い（出演者・残し方・用語）は `DIR/override/` に書く
  （references/per-video.md）。rules/ を直すのは、どの回にも当てはまる改善だけ。直したら `validate_rules.py` を通す。

## フォルダ構成

```
run-telop-transcribe/
├── SKILL.md            この手順書
├── README.md           人向けの導入手順（Antigravity への置き方と初回の準備）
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

スクリプトはワークツリーの最上位から呼ぶ。`S=.agents/skills/run-telop-transcribe/scripts`
（スキルを別の場所に置いたとき（Antigravity の `~/.gemini/config/skills/`、Gemini CLI の `~/.gemini/skills/`・`~/.agents/skills/`）は、
そこの `run-telop-transcribe/scripts`）。Antigravity でも Gemini CLI でも手順は同じ。

```bash
python3 $S/pipeline.py prepare 素材.mp4 --dir work/<案件ID>/telop --reference 撮影素材.MP4 --prompt-file work/<案件ID>/telop/terms.txt
# ← ここで LLM が校正する（下の「校正」を 1 回だけ）
python3 $S/pipeline.py finish --dir work/<案件ID>/telop
```

prepare の前にすることは 3 つだけ。

- 素材を決める。文字起こしの入力は編集で使う音（Main_cam や書き出した音声）。話者を分けるには、L/R に別々のマイクが入った
  撮影素材（カメラの元ファイル）を `--reference` に渡す。無ければ `--reference` を外す（話者は校正で文脈から決める）。
- 台本や企画書があれば、テキストに抜き出して一度だけ読み、固有名詞を 20 語ほどまで `DIR/terms.txt` に書く（空白区切り）。
  構成（章題・予告・告知・伏字）が分かれば `DIR/project.md` に書く（prepare がひな形を置く。空でも進める）。
- 出演者や構成がいつもと違う回（ゲスト・演者 1 人・この回だけ「ね」を残す・縦型など）だけ、
  references/per-video.md を読んで `DIR/override/` を置く。

環境の確認は prepare が自分で行う。足りないと表示されたら references/steps.md の手順 1。
finish は auto ルールの当て忘れを自動で直す。NG で止まったら、表示された id の行だけ edits.tsv で直して finish をもう 1 回。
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
- 行ごと消すのは、ケバと相槌だけの行。`<削除>` と書く。

## 完成テロップと比べるとき（頼まれたときだけ）

```bash
python3 $S/compare_final.py DIR/telops.txt 完成テロップ.txt --md DIR/compare.md
```

- 読むのはこの表示だけ。telops.txt・完成テロップ・SRT・XML を開いて自分で突き合わせない。python で別の集計を作らない。
- 直す先は表示の末尾の表で決める。どの回にも当てはまるずれだけ rules/ を直す（既にある行を直す。無ければ 1 行足す）。
  この回だけのずれは `DIR/override/`。直したら `python3 $S/validate_rules.py` を通す。
- 完成テロップは編集でカットした後のもの。**消えている文は「起こさなくてよい」証拠にしない。**
- 直した結果を確かめるのは 1 回だけ。文字起こしは回し直さず、`python3 $S/apply_rules.py DIR/transcript.json --force`
  → `pipeline.py finish --dir DIR` → compare_final をもう一度。edits.tsv はそのまま使える。
- 比べ終わったら、完成テロップとの差を学ばせる（1 本 1 秒ほど。次の回から当たる）。
  `python3 $S/learn.py observe --dir DIR --fixed 完成テロップ.txt`。rules/ を手で直すより先に、これで足りるかを見る。

## 直しを学ぶ（ナレッジ。いつもは何もしなくてよい）

同じ直しを毎回しなくて済むよう、直した差分を `knowledge/` に溜め、次の回の prepare から当てる（references/knowledge.md）。

- 校正の直しは finish が自動で学ぶ。人が直した版（完成テロップ・直した SRT）は上の `observe --fixed` で学ぶ。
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
| 依頼者の資料や公式ドキュメントの場所 | references/sources.md |
| 学んだ直しを引く・決める・仕組みを知りたい | references/knowledge.md |
| 最後まで通した実例を見たい | examples/09-before-after.md |
