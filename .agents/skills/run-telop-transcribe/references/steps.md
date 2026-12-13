# 1 段ずつの手順と、つまずきやすい点

[通常の実行](../SKILL.md#実行) で止まった工程を調べるときや、個別に試すときに使う。
スクリプトはワークツリーの最上位から呼ぶ。`S=.agents/skills/run-telop-transcribe/scripts`。どのスクリプトも `--help` で詳細が出る。

## 1. 環境を確かめる

```bash
sh $S/bootstrap.sh --check --with-speakers   # Windows: powershell -ExecutionPolicy Bypass -File $S\bootstrap.ps1 -Check -WithSpeakers
```

- exit 0 なら次へ。撮影素材が無く話者分けをしない回は `--with-speakers` を外す（numpy が無くても通る）。
- exit 1 なら不足した項目を確認し、[初回の準備](../README.md#初回の準備)に沿ってアプリのAIに導入を依頼する。
- 「手順書の python3 は ○○ に読み替えて」と出たら、以降の `python3` をその Python に置き換える。

## 2. 素材と作業フォルダーを決める

- 文字起こしの入力は、編集で使う音（Main_cam や書き出した音声）。テロップの時刻はこの音に合わせる。
- 以下の `DIR` はスキルの作業フォルダーを指す。既定の場所は [出力契約](../SKILL.md#出力契約) を参照する。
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
- 下書きで使った規則は `DIR/rules_snapshot/` に保存され、後続の工程でも使う。規則の重ね方、個別実行時の優先順位、規則の更新は [案件ごとの設定](per-video.md) を参照する。

## 6. LLM が校正する

作業表 `DIR/review.md` から校正する。必要な資料と本文の書き方は [校正](../SKILL.md#校正)、判断例は [校正の判断例](proofread-guide.md) を参照する。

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
- 聞き直し一覧 `DIR/listen.md` に、任意の `聞き直しメモ.md`、当事者・数値などを変更した箇所、確信度が低い行をまとめる。

## 8. テロップに組む

```bash
python3 $S/compose_telops.py DIR
```

- `styles.json` の表示ボックスと文字サイズから、1行の字数と1枚の行数を計算する。既定は 1920×1080、ボックス 1248×216 px、文字サイズ 64 px で、全角換算で1行19字・1枚2行まで。1行16字と表示時間0.6秒を読みやすさの目安にする。計算結果は確認結果に出る。[画面や文字サイズを変える回](per-video.md#テロップの形が違う回縦型のショートなど)
- 自動組版では、校正の空白・文節・発話の間を使って行を分ける。同じ枚の行数に収まらない場合は、意味の切れ目を優先して次の枚に送る。上限を超える分割不能な語には幅の注意を付ける。校正の `↵` は同じ枚の改行、`｜` は次の枚にする。
- 短い表示、開始フレームの調整、長さ・速さ・幅の注意は最終の [確認結果](../SKILL.md#出力契約) にまとめる。語を残したまま素材の終端に収められない場合は、該当IDを表示して止める。
  原因が意味の切れ目なら該当行の `｜`・`↵` を調整できる。文字時刻が同じ位置に集中していれば、素材の該当区間を確認する。
- 校正の前に形だけ見たいときは `--draft`（draft.tsv で組む）。
- **組版参照。** 同じ素材の `Main_cam.txt` や、確認済みの表示のまとまりがある場合は、作業先の `組版参照.txt` にUTF-8で1枚の候補を1行ずつ置く。確認済みの枚内改行は行の途中に `↵` を1個書く。本文が対応し、話者、禁則、幅、表示時間を保てる箇所に切れ目だけを反映する。校正表の明示指定を優先する。
- 自動組版には同梱の文節モデルを使う。参照ファイルの有無にかかわらず組版を実行できる。
- 表示改行を確認した発話用SRTがある場合は、作業先に `改行参照.srt` として置く。対応する発話の前後が一致したところで、既に決まった字幕の内側に改行だけを反映する。参照の時刻は使わず、校正表と `組版参照.txt` の明示改行を優先する。
- 同じ組版を再現するときは、素材と文字時刻、`edits.tsv`、`rules_snapshot/` と、使用した参照ファイルを同じ版で残して `finish` する。参照ファイルの採用枚数とSHA-256は確認結果に出る。

## 9. 検査用に書き出す

```bash
python3 $S/export_telops.py DIR [--name 名前] [--offset-sec 秒] [--encoding utf-8|utf-8-bom|utf-16]
```

- シーケンスの頭に素材が無い区間があるときは、その秒数を `--offset-sec` で足す。
- 既定は UTF-8（BOM なし）。Premiere で文字化けしたときだけ `utf-8-bom`、それでも化けたら `utf-16` で書き直す。
- SRT のミリ秒は切り上げて書く（Premiere が切り捨てで読んでも同じフレームに入る）。

## 10. 書き出しを検査する

```bash
python3 $S/check_output.py DIR/export --telops DIR/telops.json
```

「結果: OK」でファイル構造と、全員分・話者別の SRT と XML の整合を確認できる。注意は報告に添える。
`--name` や `--offset-sec` を付けて書き出した場合は、同じ引数を検査にも渡す。
`--telops` を指定した場合はそのファイルの親フォルダーを、指定しない場合は `DIR/export` の親フォルダーを作業先として規則を探す。
`pipeline.py finish --dir DIR` は、検査に続けて [出力契約](../SKILL.md#出力契約) に従ってファイルを配置する。

## 11. Premiere に読み込む

[Premiere Pro への読み込み](premiere-import.md) を参照する。キャプションで編集する場合は話者ごとの SRT、テキストクリップを使う場合は XML を選ぶ。

## 12. 直しを学ぶ

finish の最後に校正の変更を学ぶ。人が直した版を登録する手順は [ナレッジ](knowledge.md#5-コマンド) を参照する。

## 保守と検証

スキルを変更したら、次の回帰検査で校正・組版・両形式・公開の境界を一度に確認する。仮の入力を使うので動画やモデルを用意する必要はない。

 `python3 "$S/check_workflow.py"`

本文や組版に影響する変更では、次の手順を使って同じ入力条件で比べる。

1. 変更の影響が出る素材や校正データを選び、検証専用の作業先を `finish --dir DIR --no-learn --no-publish` で指定する。共通の組版規則は 09・10・11 のような複数の完成例で差を測れる。完成版由来の学習結果を除く評価では、下書きの生成前に専用の空の `TELOP_KNOWLEDGE_DIR` を指定する。
   - 校正を独立に繰り返す検証では、試行ごとに空の作業先と学習先を用意し、`prepare 素材 --dir DIR` から始める。CLIを比べる場合は別々の tmux セッションで、各試行を履歴なしの会話として起動する。依頼文、素材、話者設定、文字起こしモデル、スキルの版をそろえ、使用モデルと実行ログを試行先に残す。生成側にはその試行の `review.md` と当回の原音・提供資料を渡し、採点用の完成テロップ、対象案件の比較例、過去の校正は全試行の出力確定後に参照する。
   - 試行間ではまず `draft.tsv` を比べ、必要に応じて `transcript.json` の文字時刻も照合する。次に素材時刻を手がかりに同じ発話を対応づけ、`telops.json` で本文、話者、表示の開始・終了フレーム、枚内改行、枚の切れ目を比べる。
2. `compare_final.py` で生成結果と同じ案件の完成テロップを比較する。入力は時刻付き TXT、SRT、対応する xmeml v4 XML。チャンネルの完成TXTでは `--channel-final` で装飾候補を発話の集計から外す。分類を修正するにはレポートの完成側の枚番号を使って `--keep-cue 番号` または `--exclude-cue 番号` を指定する。本文、テロップの切れ目と改行、両方の時刻を添えた長い差を読む。完成版のカットや補足は、同じ場面の音声や編集前文字起こしと照らす。
3. 評価対象に応じて条件をそろえる。完成版に近い本文を評価するときは、完成側と同じ編集段階の音声を使う。組版は同じ本文で比べると、校正による差と区別できる。完成TXTの空白に行内の間と改行が混在する場合は、完成SRT・XMLまたは完成画面の改行を使う。
4. 案件固有の差は `DIR/override/` に置く。人が確認した表記・言い回しは [ナレッジ](knowledge.md) へ登録する。共通規則にする根拠があれば、付録・要件PDFの [対応表](source-prompt.md) と照らし、該当する `rules/` の行を更新する。既存行と同じ条件を持つルールは統合する。`rule_evidence.py` は3本の完成版で語が残った例と消えた例を確認する補助に使える。
5. `validate_rules.py` を通し、既存の `transcript.json` に変更を当てる。`finish --refresh-rules --no-learn --no-publish` で下書きとルールのスナップショットを作り直し、既存の `edits.tsv` を当てる。変更後の出力と対象箇所を確かめる。

`DIR` を検証用作業フォルダー、`FIXED` をその案件の完成テロップのパスに設定する。

```bash
python3 "$S/validate_rules.py"
python3 "$S/pipeline.py" finish --dir "$DIR" --refresh-rules --no-learn --no-publish
python3 "$S/compare_final.py" "$DIR/telops.txt" "$FIXED" --channel-final --md "$DIR/compare.md"
```

## つまずきやすい点

- **python3 が Rosetta で動いている。** この Mac の python3 は miniconda の x86_64。Homebrew は `/opt/homebrew/bin/brew` で直接呼ぶ。
  whisper-cli は arm64 版が入っていて、python から呼ぶぶんには問題ない。
- **ネットワーク。** アプリ内の実行環境で依存関係やモデルを取得できない場合は、[初回の準備](../README.md#初回の準備)に沿って、パソコン側のターミナルで実行するコマンドをAIに確認する。
- **スキルが自分で入れたものは `~/.telop-skill/` にある。** pip を拒む Python（Homebrew・Debian）のときの numpy は `venv/`、
  Windows と Linux の whisper-cli は `tools/`。どのスクリプトも自動でここを探す（scripts/envpaths.py）。
  Windows と Linux の自動導入は、手元の Mac では実機で確かめていない。初回は表示をよく見る。
- **L/R の割り当ては素材ごとに違う。** 09 は L が小林さん、11 は逆だった。label_speakers は話す量の多いほうを主話者にするので、
  インタビュー役が長く話す回だけは結果を見て確かめる。
- **用語集の過学習。** 初期プロンプトに入れた語が、言っていない所に出てくることがある。terms.txt は絞る。
  プロンプトを入れると句読点が付き、区間が長くなる（スクリプトが文末で分け直している）。
- **直すのは edits.tsv。** finish は edits.tsv があれば proofread.tsv を作り直す。人が直すときも edits.tsv に書き、後で下書きへ当て直せるように保管する。apply_rules と prepare は校正済みの作業先を保護する。
- **合いの手の取りこぼし。** whisper は短い相槌（「恐ろしいですね」など）を拾わないことがある。完成版と比べて足りなければ、
  人が Premiere で足す。
- **テロップが語の途中で切れる・早く出る。** whisper-vad-speech-segments が無いと、音量から推定する代わりの方法で時刻を戻す。
  brew の whisper-cpp に入っているので、`bootstrap.sh --check` で見つからなければ入れ直す。
- **学んだ直しが間違って当たる。** `learn.py find 語` で id を見て `learn.py set <id> off`。learning.json は手で直さない（次の observe で上書きされる）。
- **時刻の基準。** 時刻は文字起こしに使った素材の先頭を 0 秒とする。Premiere では**カットする前の**素材に合わせて置く。
  フレームは 29.97fps（1001/30000）前提。だんだんずれるときは premiere-import.md を見る。
