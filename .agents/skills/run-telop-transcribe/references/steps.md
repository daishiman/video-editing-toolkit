# 1 段ずつの手順と、つまずきやすい点

SKILL.md の「いつもの流れ」（prepare → 校正 → finish）が止まったときに読む。いつもの流れでは読まなくてよい。
スクリプトはワークツリーの最上位から呼ぶ。`S=.agents/skills/run-telop-transcribe/scripts`。どのスクリプトも `--help` で詳細が出る。

## 1. 環境を確かめる

```bash
sh $S/bootstrap.sh --check --with-speakers   # Windows: powershell -ExecutionPolicy Bypass -File $S\bootstrap.ps1 -Check -WithSpeakers
```

- exit 0 なら次へ。撮影素材が無く話者分けをしない回は `--with-speakers` を外す（numpy が無くても通る）。
- exit 1 なら不足した項目を確認し、[初回の準備](../README.md#初回の準備)の手順をパソコンのターミナルで実行する。
- 「手順書の python3 は ○○ に読み替えて」と出たら、以降の `python3` をその Python に置き換える。

## 2. 素材と作業フォルダを決める

- 文字起こしの入力は、編集で使う音（Main_cam や書き出した音声）。テロップの時刻はこの音に合わせる。
- 話者を分けるには、L/R に別々のマイクが入った**撮影素材**（カメラの元ファイル）を `--reference` に渡す。
  Main_cam は左右が同じ音なので、それ自体では話者を分けられない。
- 台本や企画書があれば、固有名詞（人名・地名・会社名・専門用語）を拾って `DIR/terms.txt` に書く。
  空白か読点で区切る。glossary.csv にある語は書かなくてよい。20語程度まで（多すぎると過学習する）。
- 出演者や構成がいつもと違う回（ゲストがいる、演者 1 人、この回だけ「ね」を残す、縦型など）は、
  references/per-video.md を読んで `DIR/override/` を置く。違わなければ何もしない。
- 章題、予告、告知、伏字と公開時の表示文言は `DIR/project.md` に書く。依頼者から共有された PR 表記や確認箇所は編集時に参照する。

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
- `rules/` → 学んだ直し → `DIR/override/` の順で重ねる。下書きで使った規則を `DIR/rules_snapshot/` に保存し、finish でも使う。
  `rules/` だけで当てたいときは `--rules-dir .agents/skills/run-telop-transcribe/rules`。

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
- それ以外の NG（edits.tsv の形、draft に無い id、使えない話者 id、句読点や全角スペースの残り、保護語を含む発話の行削除）は、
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
python3 $S/check_output.py DIR/export --telops DIR/telops.json --rules-dir DIR/rules_snapshot
```

「結果: OK」でファイル構造と、全員分・話者別の SRT と XML の整合を確認できる。注意は報告に添える。
`--name` や `--offset-sec` を付けて書き出した場合は、同じ引数を検査にも渡す。

## 11. Premiere に読み込む

[Premiere Pro への読み込み](premiere-import.md) を参照する。キャプションで編集する場合は話者ごとの SRT、テキストクリップを使う場合は XML を選ぶ。

## 12. 直しを学ぶ

finish の最後に校正の変更を学ぶ。人が直した版を登録する手順は [ナレッジ](knowledge.md#5-コマンド) を参照する。

## 保守と検証

1. 作業を `work/` の検証用フォルダーに分ける。基準の 09・10・11 を同じ入力条件で通し、`finish --no-learn` で書き出す。評価時に完成版由来の学習結果を除外する場合は、専用の空の `TELOP_KNOWLEDGE_DIR` を指定する。
2. `compare_final.py` で生成結果と同じ案件の完成テロップを比較する。本文の一致、テロップの切れ目・改行、未分類の長い差を読む。完成版のハイライト、見出し、カットに起因する差は、音声と編集内容で確かめる。
3. 案件固有の差は `DIR/override/` に置く。人が確認した表記・言い回しは [ナレッジ](knowledge.md) へ登録する。共通規則にする根拠があれば、付録・要件PDFの [対応表](source-prompt.md) と照らし、該当する `rules/` の行を更新する。既存行と同じ条件を持つルールは統合する。`rule_evidence.py` は3本の完成版で語が残った例と消えた例を確認する補助に使える。
4. `validate_rules.py` を通し、既存の `transcript.json` に変更を当てる。`finish --refresh-rules --no-learn` で下書きとルールのスナップショットを作り直し、既存の `edits.tsv` を当てる。変更後の `review.md` を確認し、3本の出力検査と比較をもう一度行う。

`DIR` を検証用作業フォルダー、`FIXED` をその案件の完成テロップのパスに設定する。

```bash
python3 "$S/validate_rules.py"
python3 "$S/pipeline.py" finish --dir "$DIR" --refresh-rules --no-learn
python3 "$S/compare_final.py" "$DIR/telops.txt" "$FIXED" --md "$DIR/compare.md"
```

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
- **テロップが語の途中で切れる・早く出る。** whisper-vad-speech-segments が無いと、音量から推定する代わりの方法で時刻を戻す。
  brew の whisper-cpp に入っているので、`bootstrap.sh --check` で見つからなければ入れ直す。
- **学んだ直しが間違って当たる。** `learn.py find 語` で id を見て `learn.py set <id> off`。learning.json は手で直さない（次の observe で上書きされる）。
- **時刻の基準。** 時刻は文字起こしに使った素材の先頭を 0 秒とする。Premiere では**カットする前の**素材に合わせて置く。
  フレームは 29.97fps（1001/30000）前提。だんだんずれるときは premiere-import.md を見る。
