# 1 段ずつの手順と、つまずきやすい点

SKILL.md の「いつもの流れ」（prepare → 校正 → finish）が止まったときに読む。いつもの流れでは読まなくてよい。
スクリプトはワークツリーの最上位から呼ぶ。`S=.agents/skills/run-telop-transcribe/scripts`。どのスクリプトも `--help` で詳細が出る。

## 1. 環境を確かめる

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

## 2. 素材と作業フォルダを決める

- 文字起こしの入力は、編集で使う音（Main_cam や書き出した音声）。テロップの時刻はこの音に合わせる。
- 話者を分けるには、L/R に別々のマイクが入った**撮影素材**（カメラの元ファイル）を `--reference` に渡す。
  Main_cam は左右が同じ音なので、それ自体では話者を分けられない。
- 台本や企画書があれば、固有名詞（人名・地名・会社名・専門用語）を拾って `DIR/terms.txt` に書く。
  空白か読点で区切る。glossary.csv にある語は書かなくてよい。20語程度まで（多すぎると過学習する）。
- 出演者や構成がいつもと違う回（ゲストがいる、演者 1 人、この回だけ「ね」を残す、縦型など）は、
  references/per-video.md を読んで `DIR/override/` を置く。違わなければ何もしない。
- 台本や依頼で分かる構成（章題、予告、告知、伏字）は `DIR/project.md` に書く（prepare がひな形を置く。空でも進める）。

## 3. 文字起こし

```bash
python3 $S/transcribe.py 素材.mp4 --out-dir DIR --prompt-file DIR/terms.txt
```

- 既定モデルは large-v3-turbo（無料で使えるものを比べて最良。references/engine-choice.md）。
- 出力は `DIR/transcript.json`（区間・単語・時刻・確信度）。15 分の音声で 1 分半ほどかかる（M1 Pro）。
- 時刻は VAD の区間表（`DIR/vad_segments.json`、whisper-vad-speech-segments で作る）で元の時刻に戻す。
  whisper.cpp の `--vad` は無音を詰めた時刻のまま文字の時刻を返すため（直さないと最大 20 秒以上早く出る）。
- **聞き漏れの起こし直し。** VAD が「話している」としたのに文字が 1.2 秒以上ない所を、VAD なしでもう一度起こして足す
  （`DIR/refill/`、flags に `refill`）。それでも拾えない短い句は残る（10 で約 100 字）。完成版と比べて足りなければ人が足す。
- 一部だけ試すときは `--start 秒 --duration 秒`。区間の分け方だけ直すときは `--reparse`（whisper を回し直さない）。

## 4. 話者を付ける

```bash
python3 $S/label_speakers.py DIR/transcript.json --reference 撮影素材.MP4
```

- 区間ごとに L/R の音量差と相関を測り、kobayashi・staff・unknown を付ける。主話者のチャンネルは自動で決まる。
- 撮影素材が無ければ飛ばす。そのときは手順 6 で文脈から話者を決める（質問・相槌は staff）。
- unknown は書き出しで kobayashi のトラックに入る。校正のときに分かるものだけ直せばよい。

## 5. ルールを当てて下書きを作る

```bash
python3 $S/apply_rules.py DIR/transcript.json
```

- auto のルールを当てた `DIR/draft.tsv`（列は `id`、`speaker`、`text`。スクリプトが読む）と、
  校正の作業表 `DIR/review.md`（全行の本文と、行ごとの確認すること）、時刻を持つ `DIR/proofread.json` ができる。
- `DIR/edits.tsv` か `DIR/proofread.tsv` が既にあると exit 2 で止まる（校正の結果を守るため）。
- 当てるのは rules/ に、学んだ直し（knowledge/rules/learned.csv）と `DIR/override/` を重ねたもの（`DIR/rules_merged/`）。
  重ねた内訳は最初に表示される。rules/ だけで当てたいときは `--rules-dir .agents/skills/run-telop-transcribe/rules`。

## 6. LLM が校正する

SKILL.md の「校正」と references/proofread-guide.md のとおり。読むのは `DIR/project.md` と `DIR/review.md` だけで、
直す行だけを `DIR/edits.tsv` に `id<タブ>直した本文` で書く。

## 7. 校正を監査する

```bash
python3 $S/check_proofread.py DIR
```

- `DIR/edits.tsv` があれば、毎回それを draft.tsv に当てて `DIR/proofread.tsv` を作り直してから監査する。
  edits.tsv が無いとき（人が proofread.tsv を手で作った）は、proofread.tsv をそのまま監査する。
- auto ルールの当て忘れは `--fix` で自動で直る（finish は最初から付けて呼ぶ）。
- それ以外の NG（edits.tsv の形、draft に無い id、使えない話者 id、句読点や全角スペースの残り）は、
  表示された id の行だけ edits.tsv で直す。
- 注意（保護語が減った、大きく変わった、unknown のまま、確信度の低い文字を書き換えた）は直さずに報告へ回す。
  「大きく変わった」は要約していないかの目安。「確信度の低い文字を書き換えた」は推測で直していないかの目安。
- 聞き取りに自信がない行を `DIR/listen.md` に時刻つきで書く（書き換えた行が先頭）。人が聞き直すときに使う。

## 8. テロップに組む

```bash
python3 $S/compose_telops.py DIR
```

- 1行 16 字目安（最大 19）、2行まで、表示 0.6 秒以上の規則で組み、`DIR/telops.json` と `telops.txt` を作る。
- 印 `long`（長すぎる）・`fast`（速すぎて読めない）・`wide`（はみ出す）は NG ではない。直しに戻らず、そのまま人に見てもらう。
  （人から頼まれたときだけ、edits.tsv のその行に `｜` を足して分ける。）
- 校正の前に形だけ見たいときは `--draft`（draft.tsv で組む）。

## 9. 書き出す

```bash
python3 $S/export_telops.py DIR [--name 名前] [--offset-sec 秒] [--encoding utf-8|utf-8-bom|utf-16]
```

- シーケンスの頭に素材が無い区間があるときは、その秒数を `--offset-sec` で足す。
- 既定は UTF-8（BOM なし）。Premiere で文字化けしたときだけ `utf-8-bom`、それでも化けたら `utf-16` で書き直す。
- SRT のミリ秒は切り上げて書く（Premiere が切り捨てで読んでも同じフレームに入る）。

## 10. 書き出しを検査する

```bash
python3 $S/check_output.py DIR/export
```

「結果: OK」なら完了。注意だけなら完了として報告に書く。NG（時刻の重なり、句読点の残り、XML の形、
SRT と XML の食い違い、本文の「&」、空行の連続など）が出たときだけ、その行を edits.tsv で直して finish をもう 1 回。

## 11. Premiere に読み込む

references/premiere-import.md の手順をユーザーに案内する。SRT を話者ごとにキャプショントラックへ読み込むのが基本。
XML はキャプションが使えないときの予備。

## 12. 直しを学ぶ（finish が自動で行う）

```bash
python3 $S/learn.py observe --dir DIR                      # 校正の直し
python3 $S/learn.py observe --dir DIR --fixed 完成テロップ.txt  # 人が直した版（SRT・TSV も可）
```

- 1 本 1 秒ほど。前と同じ入力なら「飛ばしました」と出て何もしない（学び直すなら `--force`）。
- 失敗しても finish は止まらない。テロップはできているので、学ぶのは次の回でもよい。
- 仕組み・状態の条件・引き方・外し方は references/knowledge.md。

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
- **直すのは edits.tsv。** proofread.tsv は finish のたびに edits.tsv から作り直される。人が直すときも edits.tsv に書く。
  edits.tsv を消すと校正が消える。apply_rules と prepare は、edits.tsv があると止まる。
- **合いの手の取りこぼし。** whisper は短い相槌（「恐ろしいですね」など）を拾わないことがある。完成版と比べて足りなければ、
  人が Premiere で足す。
- **完成テロップが増えたら** `python3 $S/compare_final.py DIR/telops.txt 完成テロップ.txt` で、作ったテロップとの差（本文の一致率、
  2 行の割合、切れ目、編集者が置き換え・消し・足した語）を見る。そのうえで
  `python3 $S/rule_evidence.py 文字起こし用のサンプルデータ` で、ルールごとに編集者が消したか残したかを数え、
  auto・review・protect の見直しに使う（保守の作業。案件のたびには回さない）。
  完成テロップは編集でカットした後のものなので、**消えている文は「起こさなくてよい」証拠にしない**（文字起こしはカットしない）。
- **テロップが語の途中で切れる・早く出る。** whisper-vad-speech-segments が無いと、音量から推定する代わりの方法で時刻を戻す。
  brew の whisper-cpp に入っているので、`bootstrap.sh --check` で見つからなければ入れ直す。
- **ルールを直したら** `python3 $S/validate_rules.py` を通す。id の重複、正規表現の誤り、mode の綴りを検査する。
- **学んだ直しが間違って当たる。** `learn.py find 語` で id を見て `learn.py set <id> off`。learning.json は手で直さない（次の observe で上書きされる）。
- **スキルを丸ごと置き換えると、学んだ直しが消える。** 先に knowledge/ を写しておくか、`TELOP_KNOWLEDGE_DIR` でスキルの外に置く。
- **時刻の基準。** 時刻は文字起こしに使った素材の先頭を 0 秒とする。Premiere では**カットする前の**素材に合わせて置く。
  フレームは 29.97fps（1001/30000）前提。だんだんずれるときは premiere-import.md を見る。
