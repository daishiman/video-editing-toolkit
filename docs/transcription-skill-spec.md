# 文字起こしテロップ スキル 情報整理・仕様

最終更新: 2026-12-12
状態: スキル本体を `.agents/skills/run-telop-transcribe/` に作った（手順は同フォルダの SKILL.md）。Premiere の実機での読み込み確認が残っている（11 章）。
この文書は作る前の調べものと判断の記録。スキルの使い方は SKILL.md を正とする。

---

## 1. 何を作るか

動画（または音声）を渡すと、テロップ案を作り、**SRT と XML** に書き出して Premiere Pro に読み込めるようにする。
これを **Google Antigravity のスキル**として動かす。スキルの設計ルールは **harness-creator** の規約を Antigravity 向けに置き換えて使う。

```
[1 素材の準備]  Main_cam.mp4 / Main_cam.mp3（話者分けをするなら撮影素材も）
      │  ffmpeg で音声を取り出す（16kHz・モノラル）
[2 文字起こし]  単語ごとの時刻つき → transcript.json
      │
[3 校正]        文字起こしプロンプトの4ステップ＋誤変換辞書（1ブロック=1行を守る）
      │
[4 テロップ化]  1行16字・最大2行で区切って改行、表示時間を割り当て、話者を付ける → telops.json
      │
[5 書き出し]    SRT（話者ごと）と XML（映像＋テロップ）→ 形式チェック → Premiere に読み込む
```

スキルの範囲外: ハイライトの選定、BGM・効果音、テロップの動き（アニメーション）、サムネイル。

---

## 2. 手元の資料

| 案件 | Vrew 文字起こし | 完成テロップ | 完成動画 | 台本 | Main_cam | 撮影素材 |
|---|---|---|---|---|---|---|
| 09 実家 | txt 438行 | **あり（373行）** | あり 1080p・865.87秒 | PDF | mp3 869.86秒 | 4K・1041.04秒 |
| 10 富裕層 | txt 386行 | なし | なし | docx / PDF | mp4・mp3（886.72秒 / 876.49秒） | 4K・1071.07秒 |
| 11 世界 | txt 517行 | なし | なし | docx / PDF | mp4・mp3（1265.83秒 / 1252.78秒） | 1487.49秒 |

共通資料: 文字起こし用プロンプト（PDF付録）、動画編集要件 PDF（10ページ）、手順.md、Premiere テンプレート（新プロマネテンプレ.prproj）。

- **正解データ（完成テロップ）は 09・10・11 の3本**（10・11 は後から入手し、サンプルデータのフォルダーに入れた。計 1,171 枚）。
- Main_cam.mp4 は 1920x1080・29.97fps（30000/1001）・AAC 2ch・48kHz。
- Vrew の txt は1行=1ブロックで、**時刻を持たない**。「カット」「✕」などの編集メモが混ざる（09 で25か所）。

---

## 3. テロップの数値ルール（09 の完成テロップを実測）

完成テロップ.txt の形式は `[mm:ss.cc - mm:ss.cc] 本文`。**本文中の半角スペースは画面上の改行**（動画のフレームで確認済み）。
文字幅は全角=1、半角=0.5 で数えた。対象はセリフ357件（番号付き6・扉絵4・ヘッダー4・ハイライト2は除く）。

| 項目 | 実測 | スキルの既定値（案） |
|---|---|---|
| 1表示行の文字数 | 中央値11・上位10%で15・上位5%で16・最大19 | **上限16**（17〜18は警告、19以上は分け直す） |
| 1テロップの行数 | 1行223件・2行132件・3行2件 | **最大2行** |
| 1テロップの総文字数 | 1行: 中央値12 / 2行: 中央値21・上位10%で25・最大30 | 上限32 |
| 表示時間 | 最短0.6秒・中央値1.96秒・上位10%で3.57秒 | 0.6秒以上 |
| 読む速さ | 中央値7.0字/秒・上位10%で10.3字/秒 | 10.5字/秒を超えたら警告 |
| つなぎ方 | 96.6% が前のテロップの終わりと隙間なく続く | 隙間なく続ける。長い間（例: 1秒超）だけ空ける |
| 時刻の精度 | 1/100秒で記録 | 29.97fps のフレーム境界に合わせる |

表記の実測: 句読点（、。）0件・全角スペース0件・「？」13件・伏字「◯」6件・4桁以上はカンマ付き・漢数字は「一人」だけ。

改行位置は文節の切れ目（要件 PDF の良い例「それではここで / 例示をしてみましょう」）。

### テロップの種類

| 種類 | 09 での例 | スキルでの扱い（案） |
|---|---|---|
| セリフ | 本編の発言（357件） | **主な対象** |
| 番号付き | ①〜⑥（赤い箱に黄色の明朝） | 任意: 発言から作る |
| ヘッダー | 「タイトル / 章名」、おまけには付けない | 任意: 台本の見出し（「1. 〇〇」）から作れる |
| 扉絵 | 章の切り替え | 任意: 台本の見出しから作れる |
| ハイライト | 0〜8.64秒 | 対象外（編集者が選ぶ） |

---

## 4. 校正ルール

出典: 文字起こし用プロンプト（PDF付録）、動画編集要件 PDF、09 の実測。

1. **行数を固定**: Vrew のブロック数を変えない。行数を守れば、直した文章を元の時刻に戻せる。
2. **耳と文脈で直す**: 要約しない。口癖（「〜じゃん？」「〜からね」「〜だよね」「なんだが」「オッケー 今日はね」「思いまーす」）は残す。連用形で止めない。助詞を補う。サ変動詞の「を」を抜く。
3. **機械的な置換**:
   - い抜き・ら抜きを直す。
   - 「要は」「やっぱ」と文中の「ね」「さ」「だな」を消す。
   - フィラー（まぁ、あのー、えーと、なんか、ちょっと、これ、この、もう、あとは）を消す。
   - 「〜というのは」→「〜は」。
   - 伏字（死ぬ→◯ぬ、ゴミ→◯ミ）。
   - 表記統一（いただく、もらう、ほうがいい、いく、わかりました、色々な、借入、入口、1つ目、一人、4桁以上はカンマ）。
   - 句読点は消す。疑問は全角「？」。区切りは半角スペース（行頭・行末は禁止）。
4. **最終照合**: 誤変換の辞書（実態→実体、一棟/一等、兄貴→アニキ、件目/軒目、受給→需給、対流→大流、個→戸、強度→許容度、加熱→過熱 など）。
5. **演者名**は「小林 大祐」。

### 実測で分かった削り方（Vrew → 完成テロップ、09）

| 語 | Vrew | 完成 | 残った割合 |
|---|---|---|---|
| やっぱ / やっぱり | 5 / 4 | 0 / 0 | 0% |
| 要は | 10 | 2 | 20% |
| もう | 5 | 1 | 20% |
| からね | 10 | 3 | 30% |
| これ / この | 12 / 18 | 7 / 13 | 58% / 72% |
| じゃん | 4 | 4 | 100% |
| カット（編集メモ） | 25 | 0 | 0% |

総文字数（空白を除く）は 6,435 → 5,644 で約12%減った。行数も 438 → 373 に減っている。
人の編集者は、プロンプトの「行数を固定」よりも踏み込んで、行をまとめたり削ったりしている。**スキルは「行数を固定して校正 → そのあとテロップ用に区切り直す」の2段に分ける**と、時刻を失わずに済む。

---

## 5. 話者の見分け方

- マスタースタイルは、小林さんが `A01_Kobayashi_dialogue`（白文字に紺の縁）、スタッフが `Z01_staff`（オレンジの縁）。
- 要件 PDF には「撮影素材の音声は L と R で話者が違う」とある。
- **実測: Main_cam（Vrew でカットしたもの）は左右がまったく同じ**（相関0.998〜1.000）で、話者の区別が消えている。
- **撮影素材（09 の A057C005）は左右が分かれている**（相関−0.003、L が強い区間73%・R が強い区間15%）。

話者分けの方法の候補:

| 方法 | 長所 | 短所 |
|---|---|---|
| A 撮影素材の L/R を使う | 確実 | 4K の大きな素材を読み、Main_cam と時刻を照合する手間がある |
| B 台本と文脈から推定する | 軽い | 台本にない相槌は外れやすい |
| C 話者分けをしない | 最も単純 | スタッフの色付けは編集者が手で行う |

---

## 6. 時刻の基準（音声の照合で確認）

09 の Main_cam.mp3 と完成動画の音声を、15秒ずつの区間に分けて照合した。

- **Main_cam の0秒は、完成動画の約20.2秒**にあたる（完成テロップの本編開始 20.12秒と一致）。その前はハイライトと OP。
- ずれは +20秒から −23秒へ少しずつ変わる。完成版は、Premiere 上で **Main_cam からさらに合計約43秒をカット**している。

したがって:

- スキルが出す時刻は **Main_cam の先頭を0秒**とする。シーケンスの途中に置く場合は、開始位置（オフセット）を引数で渡す。
- テロップは「Premiere でカットする前」に入れ、**映像と一緒にカットされる形（同じシーケンス・リップル削除）にするのが安全**。XML に映像クリップとテロップを一緒に入れる理由はここにある。

---

## 7. 出力形式: SRT と XML

### 7.1 SRT

- 文字コードは UTF-8。BOM の有無が Premiere でどう扱われるかは、実機で確認する。
- 番号、`HH:MM:SS,mmm --> HH:MM:SS,mmm`、本文（2行テロップは改行）、空行、の順に並べる。
- 時刻は 29.97fps のフレーム境界に合わせる（1フレーム = 1001/30000 秒）。
- **話者ごとに分ける**（`*_kobayashi.srt` / `*_staff.srt`）。キャプショントラックは1本につき1スタイルしか持てないため。
- Premiere での手順: 読み込み → キャプショントラックにトラックスタイル（A01 / Z01）を当てる → 必要なら「キャプションをグラフィックにアップグレード」でグラフィックに変える。グラフィックに変えても、トラックスタイルは引き継がれる。
- テンプレートのキャプショントラックは「1行最大40文字・最大24行」。スキルの上限（16字）はこれより厳しいので問題ない。

### 7.2 XML（FCP7 xmeml v4、Premiere で読み込める形式）

**決定: Premiere への読み込みは SRT を本命にし、XML は予備にする。** XML は案 C で毎回書き出すが、使うのは SRT が読み込めないときだけ。
SRT ならキャプショントラックにトラックスタイル（A01 / Z01）を1回当てるだけで全テロップに反映され、テキストパネルで直せる。
案 C の XML はマスタースタイルとつながらず、400 枚を超えるテロップに1枚ずつスタイルを当て直すことになる。
案 B は非公開形式の書き換えで壊れやすく、見本も要るので見送った。

| 案 | 中身 | 長所 | 短所・未確認 |
|---|---|---|---|
| **B（本命）** | Premiere のテキストツールと同じ種類（`GraphicAndType`）。Premiere から書き出した見本 XML の「Source Text」（base64 で包んだバイナリ）の文字部分だけを差し替える | 読み込むとスタイル付きで、編集できるテキストになる | 非公開形式の書き換えで壊れやすい。既存実装は長さ1バイトの書き換えだけ（UTF-8 で255バイト、日本語で約85字まで）。確認済みは Premiere 23.5 だけ |
| C（予備） | Apple 公開仕様の Text ジェネレーター（`str`・`fontname`・`fontsize`・`fontcolor`・`origin`） | 仕様が公開されていて作りやすい。Premiere 2026（v25.x）で読み込めた例がある | 縁取りなどの装飾やマスタースタイルとはつながらない見込み（未確認）。`&` が使えない |

実装では、XML に Main_cam の映像は入れず V1 を空けた（日本語を含むファイルパスで読み込みに失敗する例があるため）。V2 に小林さん、V3 に合いの手を置く。
テンプレートのトラック構成は V1 Main / V2 telop / V3 overlay / V4 header / V5・V6 header_text。

---

## 8. Antigravity のスキル仕様（公式ドキュメントで確認）

| 項目 | 内容 |
|---|---|
| 置き場所 | ワークスペース単位: `<workspace>/.agents/skills/<フォルダ>/SKILL.md`。グローバル単位: `~/.gemini/config/skills/<フォルダ>/`。旧パスの `.agent/skills` も読まれる |
| frontmatter | `description` が**必須**（何をするか・いつ使うか）。`name` は任意（既定はフォルダ名、小文字とハイフン） |
| 大きさの目安 | name は64字、description は1,024字、本文は500行未満。事前に読まれる本文は24,000バイトまで（超えた分は末尾から切られる）。1回の読み込みは800行または46,080バイトまで |
| 発火 | 毎ターン name と description だけが見えていて、関係があれば本文を読む（段階的な読み込み）。App では `/スキル名` で明示的に呼べる。CLI では各スキルがスラッシュコマンドになる |
| フォルダ | `references/`（必要なときに読む資料）、`scripts/`、`examples/`、`resources/`（ひな形・データ） |
| スクリプト | まず `--help` で実行させ、ソースは読ませずブラックボックスとして使う（公式の推奨） |
| 権限 | 端末コマンドは既定で確認を求められる。サンドボックスではネットワークに接続できない → pip install やモデルの取得は初回準備として別手順にする |
| 標準との関係 | Agent Skills のオープン標準（agentskills.io）を採用。Claude Code の `.claude/skills/` は探索パスに含まれない |
| メディア | App はファイルを添付できるが、約25MBを超える音声で失敗する報告がある（未解決）。Gemini に直接文字起こしさせる方法は、タイムスタンプの精度が保証されていない |

---

## 9. harness-creator の規約を Antigravity に当てはめる

| 規約 | harness-creator | Antigravity | 採用 |
|---|---|---|---|
| 名前 | kebab-case、prefix（run- / ref- / assign- / wrap- / delegate-）必須、60字以内、フォルダ名と一致 | 任意、小文字とハイフン、64字 | **prefix 付きで書き、フォルダ名と一致させる** |
| description | 日本語、「〜したいとき、〜したいときに使う」でトリガーちょうど2つ、動作の詳細は書かない | 必須。三人称で書き、使わない条件も書くよう推奨 | **日本語の2トリガー＋使わない条件1文**。日本語で発火するかは試験で確認 |
| 本文 | 300行以内、冒頭30行に「目的と出力契約」と禁則、「つまずきやすい点」の節 | 500行未満 | **harness-creator に従う**（Antigravity の制限にも収まる） |
| 段階的な読み込み | references/ と scripts/ は必要なときだけ読む | 同じ考え方 | 同じ |
| `allowed-tools`・`context: fork`・`disable-model-invocation`・`kind` | あり | 記載なし（効かない見込み） | **書かない**。種類は名前の prefix で表す |
| スクリプト | Python 標準ライブラリが基本、`.sh` で配らない、Node・jq・yq・PyYAML・requests は禁止 | Python・Bash・Node が使える | **Python 標準ライブラリ＋ffmpeg**。文字起こしエンジンだけ例外として扱う |
| OS 判定 | `platform` / `shutil.which` で判定し、判定できなければ尋ねる | 規定なし | harness-creator に従う（ffmpeg がなければ入れ方を案内） |
| 評価 | ルーブリック（100点満点で80点合格）、評価役は別コンテキスト | なし | 開発中に Claude Code 側で harness-creator の評価を通す |

---

## 10. スキル構成（作ったもの）

当初は3つのスキル（文字起こし・校正とテロップ化・書き出し）に分ける案だったが、**1つのスキルにまとめた**。
3つは必ず順に使い、途中のデータ（transcript.json → draft.tsv → proofread.tsv → telops.json）も共有するため、
分けると受け渡しの約束が増えるだけになる。責任の分け方は、スキルではなくスクリプトの単位で保つ。

```
.agents/skills/run-telop-transcribe/
├── SKILL.md                 手順書（目的と出力契約・禁止事項・工程・つまずきやすい点）
├── config/engines.json      whisper のモデル台帳。既定は large-v3-turbo
├── rules/                   校正とテロップのルール（データ。122 件：auto 70 / review 38 / protect 14）
│   ├── index.json           目次・優先順位・当てる順番
│   ├── misconversion.csv / notation.csv / colloquial.csv / fillers.csv / grammar.json / format.json / protect.csv
│   ├── glossary.csv         固有名詞（文字起こしの初期プロンプトにも入る）
│   └── layout.json / speakers.json / styles.json
├── scripts/
│   ├── bootstrap.sh / .ps1  入口。Homebrew（macOS）と Python が無ければ入れ、setup_env.py --install を呼ぶ
│   ├── setup_env.py         環境の確認と導入（numpy・ffmpeg・whisper-cli・モデル）
│   ├── envpaths.py          スキルが入れたものの置き場所（~/.telop-skill/）。PATH に無くても見つける
│   ├── transcribe.py        whisper.cpp で文字起こし → transcript.json
│   ├── label_speakers.py    撮影素材の L/R で話者を付ける
│   ├── apply_rules.py       auto を当て、review の候補を出す → draft.tsv・review.md
│   ├── check_proofread.py   LLM の校正（proofread.tsv）を監査する
│   ├── compose_telops.py    区切り・改行・表示時間 → telops.json
│   ├── export_telops.py     SRT（全員分・話者別）と XML を書く
│   ├── check_output.py      書き出しを検査する
│   ├── validate_rules.py    rules/ の検査
│   ├── rules_lib.py         共通の部品
│   └── pipeline.py          前半（prepare）と後半（finish）をまとめて実行する
├── references/              proofread-guide / premiere-import / engine-choice / measurements / source-prompt / sources
└── examples/09-before-after.md
```

- 文字起こし用プロンプト（PDF付録）の指示は、機械で当てられるものを rules/ のデータに、文脈が要るものを
  references/proofread-guide.md に分けた。対応表は references/source-prompt.md。
- 09 で最後まで通した結果: 268 区間 → テロップ 427 枚（kobayashi 378・staff 49）、check_output は OK。

### 中間データ telops.json

| 項目 | 意味 |
|---|---|
| `speaker` / `track` / `style` | 話者、XML のトラック番号、Premiere のスタイル名 |
| `start` / `end` | 秒（Main_cam の先頭が0） |
| `start_frame` / `end_frame` | 29.97fps のフレーム番号（書き出しはこちらを使う） |
| `lines` | 表示行の配列（最大2つ） |
| `ids` | 元になった proofread.tsv の id（あとで追えるように） |
| `flags` | 要確認の印（`long` / `fast` / `wide`） |

---

## 11. 決まったこと・残っていること

### 決まったこと

| 項目 | 決定 | 根拠 |
|---|---|---|
| 書き出し先 | Premiere Pro だけ | 依頼者の回答 |
| Premiere への入れ方 | **SRT（話者別）を本命**、XML は予備として毎回書き出す | 7.2 |
| 文字起こしエンジン | whisper.cpp の large-v3-turbo＋用語集の初期プロンプト。無ければ bootstrap.sh / .ps1 → setup_env.py が導入する（Homebrew・Python・numpy も含む） | 無料の候補を 09 で比べて最良（references/engine-choice.md） |
| Vrew | 入力には使わない。精度の比べ先にだけ使った | 時刻を持たず、編集メモが混ざる |
| 話者分け | 5章の A（撮影素材の L/R）。撮影素材が無いときは校正で文脈から決める | 09 で合いの手の質問・相槌がすべて staff になった |
| テロップの種類 | セリフだけ（小林さん・合いの手の2種） | 番号付き・ヘッダー・扉絵・強調は演出なので編集者に任せる |
| スキルの置き場所 | このリポジトリの `.agents/skills/` | 案件の作業フォルダと一緒に管理するため |

### 残っていること

1. **Premiere の実機で読み込みを確かめる**（references/premiere-import.md の「実機で確かめること」）。
   09 の試作が `work/analysis/trial09/speaker/export/` にある。文字化け・2行テロップ・トラックスタイル・時刻を見る。
2. **10・11 の完成テロップ**: 入手できれば、ルールが 09 以外でも合うかを確かめる。
3. compose_telops.py の改行位置の点数づけ（`score_break`）を仕上げる。

---

## 出典

- Antigravity Skills（公式）: https://antigravity.google/docs/skills
- Antigravity の探索パス（公式）: https://antigravity.google/docs/customization-discovery/
- Antigravity の権限（公式）: https://antigravity.google/docs/permissions/
- Claude Code からの移行（公式）: https://antigravity.google/docs/migration/claude-code/
- Agent Skills の標準仕様: https://agentskills.io/specification
- 約25MB を超える音声の不具合報告: https://github.com/google-antigravity/antigravity-cli/issues/2245
- Premiere のキャプションをグラフィックに変える機能（Adobe）: https://community.adobe.com/announcements-732/discuss-upgrade-captions-to-graphics-313291
- SRT と Premiere の手順: https://www.captionplug.com/blog/srt-files-premiere-pro
- Vrew と Premiere の連携: https://ics.media/entry/200910/
- GraphicAndType で編集できる字幕を XML に書く実装: https://github.com/linwownil/xmeml
- Text ジェネレーターで XML を書く実装: https://github.com/takeyama88/premiere-fcp-xml
- harness-creator 1.4.71: ref-claude-code-skill-spec、ref-cross-platform-runtime、ref-skill-naming-convention、ref-skill-design-rubric、run-skill-create
