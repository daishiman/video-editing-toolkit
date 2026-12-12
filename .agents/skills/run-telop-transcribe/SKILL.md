---
name: run-telop-transcribe
description: 撮影した動画や音声を文字起こしして、Premiere Pro に読み込むテロップ（SRT・XML）を作りたいとき、話者ごとに分けたテロップをチャンネルの校正ルールに沿って整えたいときに使う。台本の執筆や動画の要約、Premiere 以外の編集ソフト向けの書き出しには使わない。
---

# run-telop-transcribe

動画の音声を whisper.cpp で文字に起こし、チャンネルの校正ルールを当て、LLM が文脈で直したうえで、
Premiere Pro に読み込めるテロップを書き出す。文字起こしから書き出しまで、このスキル1つで完結する。

## 進め方の方針（速さが最優先）

編集の仕事を止めないことがいちばん大事。品質はルールとスクリプトで底上げし、人や LLM の確認を何度も回さない。

- **コマンドは 2 回だけ。** `pipeline.py prepare` → LLM の校正（1 回）→ `pipeline.py finish`。1段ずつの手順は、止まったときに読む参考。
- **校正は 1 回で通す。** 全文を読み直さない。review.md に出た候補と、聞き取りに自信がない文字だけを見る。
- **迷ったら既定で決めて先へ進む。** ルールの note にある「基本」の扱い、無ければ原文に近いほうを選ぶ。作業中に人へ質問しない。
- **確認はスクリプトが最後に 1 回だけ行う。** finish が監査・組版・書き出し・検査を続けて行う。
  直すのは NG が出た箇所だけ。注意と印（long・fast・wide）は直しに戻らず、最後の報告で人に渡す。

## 出力契約

作業フォルダ `work/<案件ID>/telop/`（以下 `DIR`）に次ができていれば完了。

| ファイル | 中身 |
|---|---|
| `DIR/export/<名前>.srt` | 全テロップ（確認用） |
| `DIR/export/<名前>_kobayashi.srt`、`_staff.srt` | 話者ごとの SRT。Premiere のキャプショントラックに1本ずつ読み込む（おすすめ） |
| `DIR/export/<名前>.xml` | Premiere 用 XML（FCP7 xmeml v4）。V2＝kobayashi、V3＝staff のテキストクリップ（予備の手段） |
| `DIR/proofread.tsv` | LLM が校正した本文（人が見直すときの正） |
| `DIR/telops.txt` | 組んだテロップの一覧（目で確かめる用） |

`check_output.py` が「結果: OK」を出していること。確定版は人が見てから `deliverables/<案件ID>/` に写す（このスキルは写さない）。

## してはいけないこと

- **要約しない。** 話した言葉を短くまとめ直さない。直すのは聞き違い・表記・フィラー・語順の崩れだけ。
- **proofread.tsv を上書きしない。** LLM や人が直した結果が消える。`apply_rules.py --force` は作り直すと決めたときだけ。
- **draft.tsv の行数と id を変えない。** 消す行は text を空にする。行を足さない。
- **素材と成果物を git に入れない。** 動画・音声・`work/`・`deliverables/`・`private/` は .gitignore 済み。コミットは頼まれたときだけ。
- **サンドボックスの中で `--install` を実行しない。** ネットワークが使えずに失敗する。ターミナルで実行してもらう。
- **長い音声を Gemini などの LLM に直接渡して文字起こしさせない。** 時刻が崩れ、無断で要約される（references/engine-choice.md）。
- **rules/ のファイルを場当たりで書き換えない。** 足すときは1行足して `validate_rules.py` を通す。

## フォルダ構成

```
run-telop-transcribe/
├── SKILL.md                 この手順書
├── README.md                人向けの導入手順（Antigravity への置き方と初回の準備）
├── config/engines.json      whisper のモデル台帳・既定モデル・初期プロンプトの書き出し
├── rules/                   校正とテロップのルール（データ。スクリプトはここを読む）
│   ├── index.json           目次・優先順位・当てる順番・列の意味
│   ├── misconversion.csv    聞き違い・同音異義語（M）
│   ├── notation.csv         表記統一・伏字（N）
│   ├── colloquial.csv       口語のスリム化・助詞（C）
│   ├── fillers.csv          フィラー・口癖（F）
│   ├── grammar.json         い抜き・ら抜き（G）と LLM が守る文法
│   ├── format.json          句読点・記号・数字（FM）
│   ├── protect.csv          消してはいけない語尾・口癖（P）
│   ├── glossary.csv         固有名詞（prompt=yes は文字起こしの初期プロンプトに入る）
│   ├── layout.json          1行の文字数・行数・表示時間
│   ├── speakers.json        話者と判定のしきい値
│   └── styles.json          話者ごとのトラックと XML の見た目
├── scripts/                 実行するもの（Python 標準ライブラリのみ。話者分けだけ numpy。入口の bootstrap.sh / .ps1 は例外）
│                            rule_evidence.py・bench_cer.py は保守用（いつもの流れでは使わない）
├── references/              判断に迷ったときに読む資料
└── examples/09-before-after.md  サンプル案件で最後まで通した記録
```

ルールの mode は3種類。**auto** はスクリプトが置き換える、**review** は候補だけ出して LLM が決める、
**protect** は減ったら警告する。

## 工程

スクリプトはワークツリーの最上位から `python3 .agents/skills/run-telop-transcribe/scripts/<名前>.py` で呼ぶ。
以下では `S=.agents/skills/run-telop-transcribe/scripts` と書く。どのスクリプトも `--help` で詳細が出る。
スキルをグローバル（`~/.gemini/config/skills/`）に置いたときは、`S` をそこの `run-telop-transcribe/scripts` に読み替える。

### いつもの流れ（これだけで終わる）

```bash
python3 $S/pipeline.py prepare 素材.mp4 --dir work/<案件ID>/telop --reference 撮影素材.MP4 --prompt-file work/<案件ID>/telop/terms.txt
# ← ここで LLM が校正する（手順 6 を 1 回だけ）
python3 $S/pipeline.py finish --dir work/<案件ID>/telop
```

- prepare の前にするのは、手順 2 の素材選びと terms.txt だけ。環境の確認は prepare が自分で行う（足りなければ手順 1）。
- finish は auto ルールの当て忘れを自動で直す（`check_proofread --fix`）。NG で止まったら、表示された箇所だけ直して finish をもう 1 回。
- 終わったら、出力のパスと「人に見てほしいもの」（finish の注意、telops.txt の印、手順 6 で迷った箇所）を短く報告して、手順 11 を案内する。

### 1段ずつの手順（止まったときの参考）

### 1. 環境を確かめる

```bash
sh $S/bootstrap.sh --check --with-speakers   # Windows: powershell -ExecutionPolicy Bypass -File $S\bootstrap.ps1 -Check -WithSpeakers
```

- exit 0 なら次へ。撮影素材が無く話者分けをしない回は `--with-speakers` を外す（numpy が無くても通る）。
- exit 1 なら、足りないものが表示される。ユーザーに**ターミナルで**次を実行してもらう（`!` を頭に付けてもよい）。
  足りないものだけを入れる。パスワードを聞かれることがあるので、エージェントの裏の実行では進まない。
  - macOS / Linux: `sh .agents/skills/run-telop-transcribe/scripts/bootstrap.sh`
  - Windows: `powershell -ExecutionPolicy Bypass -File .agents\skills\run-telop-transcribe\scripts\bootstrap.ps1`
- bootstrap が入れる順: Homebrew（macOS で無いとき。公式インストーラー）→ Python 3.9 以上 → numpy →
  ffmpeg と whisper-cli（macOS は brew、Windows は winget と公式リリース、Linux は apt-get と公式リリース）→ モデル（約 1.6GB）。
- 「手順書の python3 は ○○ に読み替えて」と出たら、以降の `python3` をその Python に置き換える。
- 配る処理は Python だけ、という規約の例外が bootstrap の 2 本。Python が無いと Python で自分を入れられないため。

### 2. 素材と作業フォルダを決める

- 文字起こしの入力は、編集で使う音（Main_cam や書き出した音声）。テロップの時刻はこの音に合わせる。
- 話者を分けるには、L/R に別々のマイクが入った**撮影素材**（カメラの元ファイル）を `--reference` に渡す。
  Main_cam は左右が同じ音なので、それ自体では話者を分けられない。
- 台本や企画書があれば、固有名詞（人名・地名・会社名・専門用語）を拾って `DIR/terms.txt` に書く。
  空白か読点で区切る。glossary.csv にある語は書かなくてよい。20語程度まで（多すぎると過学習する）。

### 3. 文字起こし

```bash
python3 $S/transcribe.py 素材.mp4 --out-dir DIR --prompt-file DIR/terms.txt
```

- 既定モデルは large-v3-turbo（無料で使えるものを比べて最良。references/engine-choice.md）。
- 出力は `DIR/transcript.json`（区間・単語・時刻・確信度）。15 分の音声で 1 分半ほどかかる（M1 Pro）。
- 一部だけ試すときは `--start 秒 --duration 秒`。区間の分け方だけ直すときは `--reparse`（whisper を回し直さない）。

### 4. 話者を付ける

```bash
python3 $S/label_speakers.py DIR/transcript.json --reference 撮影素材.MP4
```

- 区間ごとに L/R の音量差と相関を測り、kobayashi・staff・unknown を付ける。主話者のチャンネルは自動で決まる。
- 撮影素材が無ければ飛ばす。そのときは手順 6 で文脈から話者を決める（質問・相槌は staff）。
- unknown は書き出しで kobayashi のトラックに入る。校正のときに分かるものだけ直せばよい。

### 5. ルールを当てて下書きを作る

```bash
python3 $S/apply_rules.py DIR/transcript.json
```

- auto のルールを当てた `DIR/draft.tsv`（列は `id`、`speaker`、`text`）と、
  review の候補を並べた `DIR/review.md`、時刻を持つ `DIR/proofread.json` ができる。
- `DIR/proofread.tsv` が既にあると exit 2 で止まる（校正の結果を守るため）。

### 6. LLM が校正する

**校正の前に references/proofread-guide.md を読む。** 要点は次のとおり。

1. `draft.tsv` を `proofread.tsv` に写し、text 列だけを直す。行と id は変えない。消す行は text を空にする。
2. 句読点（、。）と全角スペースは入れない。**意味の切れ目に半角スペースを 1 つ**入れる（いちばん大事。テロップを区切る候補になる）。
3. 聞き違いを文脈で直す。前後の行を見て、話の筋が通るようにする。**要約はしない。**
4. review.md の候補を1件ずつ決める（当てる・当てない）。迷ったらルールの note の「基本」、無ければ原文に近いほうを残す。
5. protect の語（「〜だよね」など、話し手らしさの語尾）は消さない。
6. 語が行をまたいで切れていたら、隣の行へ移してよい。1行の中でテロップを分けたいところに `｜` を入れる。
   その部分だけ話者が違うときは `｜@staff 本文` と書く。
7. speaker 列の unknown を、分かる範囲で kobayashi か staff に直す。

頭から終わりまで 1 回で通す。見るのは review.md に挙がった行（候補・自信がない文字・印）が中心で、
それ以外の行は句読点を空白に変える程度でよい。迷った箇所は書き留めて最後の報告で人に渡し、作業は止めない。

### 7. 校正を監査する

```bash
python3 $S/check_proofread.py DIR
```

- auto ルールの当て忘れは `--fix` で自動で直る（finish は最初から付けて呼ぶ）。
- それ以外の NG（行数・id のずれ、列の数、使えない話者 id、句読点や全角スペースの残り）は、表示された行だけ直す。
- 注意（保護語が減った、大きく変わった、unknown のまま）は直さずに報告へ回す。「大きく変わった」は要約していないかの目安。

### 8. テロップに組む

```bash
python3 $S/compose_telops.py DIR
```

- 1行 16 字目安（最大 19）、2行まで、表示 0.6 秒以上の規則で組み、`DIR/telops.json` と `telops.txt` を作る。
- 印 `long`（長すぎる）・`fast`（速すぎて読めない）・`wide`（はみ出す）は NG ではない。直しに戻らず、そのまま人に見てもらう。
  （人から頼まれたときだけ、proofread.tsv に `｜` を足して分ける。）
- 校正の前に形だけ見たいときは `--draft`（draft.tsv で組む）。

### 9. 書き出す

```bash
python3 $S/export_telops.py DIR [--name 名前] [--offset-sec 秒] [--encoding utf-8|utf-8-bom|utf-16]
```

- シーケンスの頭に素材が無い区間があるときは、その秒数を `--offset-sec` で足す。
- 既定は UTF-8（BOM なし）。Premiere で文字化けしたときだけ `utf-8-bom`、それでも化けたら `utf-16` で書き直す。
- SRT のミリ秒は切り上げて書く（Premiere が切り捨てで読んでも同じフレームに入る）。

### 10. 書き出しを検査する

```bash
python3 $S/check_output.py DIR/export
```

「結果: OK」なら完了。注意だけなら完了として報告に書く。NG（時刻の重なり、句読点の残り、XML の形、
SRT と XML の食い違い、本文の「&」、空行の連続など）が出たときだけ、その箇所を proofread.tsv で直して finish をもう 1 回。

### 11. Premiere に読み込む

references/premiere-import.md の手順をユーザーに案内する。SRT を話者ごとにキャプショントラックへ読み込むのが基本。
XML はキャプションが使えないときの予備。

## つまずきやすい点

- **python3 が Rosetta で動いている。** この Mac の python3 は miniconda の x86_64。Homebrew は `/opt/homebrew/bin/brew` で直接呼ぶ。
  whisper-cli は arm64 版が入っていて、python から呼ぶぶんには問題ない。
- **ネットワーク。** Antigravity のサンドボックスでは使えない。`--install` とモデルの取得はターミナルで行う。
- **スキルが自分で入れたものは `~/.telop-skill/` にある。** pip を拒む Python（Homebrew・Debian）のときの numpy は `venv/`、
  Windows と Linux の whisper-cli は `tools/`。どのスクリプトも自動でここを探す（scripts/envpaths.py）。
  Windows と Linux の自動導入は、手元の Mac では実機で確かめていない。初回は表示をよく見る。
- **L/R の割り当ては素材ごとに違う。** 09 は L が小林さん、11 は逆だった。label_speakers は話す量の多いほうを主話者にするので、
  インタビュー役が長く話す回だけは結果を見て確かめる。
- **用語集の過学習。** 初期プロンプトに入れた語が、言っていない所に出てくることがある。terms.txt は絞る。
  プロンプトを入れると句読点が付き、区間が長くなる（スクリプトが文末で分け直している）。
- **proofread.tsv の上書き。** apply_rules は止まるが、手で `draft.tsv` を写し直すと消える。写す前に有無を確かめる。
- **合いの手の取りこぼし。** whisper は短い相槌（「恐ろしいですね」など）を拾わないことがある。完成版と比べて足りなければ、
  人が Premiere で足す。
- **完成テロップが増えたら** `python3 $S/rule_evidence.py 文字起こし用のサンプルデータ` で、ルールごとに編集者が消したか残したかを数え、
  auto・review・protect の見直しに使う（保守の作業。案件のたびには回さない）。
- **ルールを直したら** `python3 $S/validate_rules.py` を通す。id の重複、正規表現の誤り、mode の綴りを検査する。
- **時刻の基準。** 時刻は文字起こしに使った素材の先頭を 0 秒とする。Premiere では**カットする前の**素材に合わせて置く。
  フレームは 29.97fps（1001/30000）前提。だんだんずれるときは premiere-import.md を見る。

## いつ references/ を読むか

| 場面 | 読むもの |
|---|---|
| 校正を始める前（必ず） | references/proofread-guide.md |
| Premiere に読み込む／読み込みがおかしい | references/premiere-import.md |
| モデルを変えたい・精度が悪い | references/engine-choice.md |
| 1行の文字数や表示時間の根拠を知りたい | references/measurements.md |
| 禁則・フィラー・字幕の外部の指針と、採った・採らなかった理由 | references/telop-rules-research.md |
| 元の文字起こし用プロンプトのどの指示がどこに入ったか | references/source-prompt.md |
| 依頼者の資料や公式ドキュメントの場所 | references/sources.md |
| 最後まで通した実例を見たい | examples/09-before-after.md |
