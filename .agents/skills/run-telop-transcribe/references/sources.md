# 出典

## 依頼者の資料（読むだけ。git の対象外）

| 資料 | 場所 | 使ったところ |
|---|---|---|
| 文字起こし用プロンプト（PDF の付録） | `文字起こし用のサンプルデータ/共通資料/文字起こし用プロンプト（PDF付録）.txt`（写しは `source-prompt.md`） | 校正ルールのすべての元 |
| 動画編集要件 PDF（10 ページ） | `文字起こし用のサンプルデータ/共通資料/不動産アニキの非常識な投資学 動画編集要件.pdf` | 改行位置の良い例・悪い例、L/R の話者、誤変換の例、章題の表記 |
| 09 の完成テロップ | `文字起こし用のサンプルデータ/09_25320不実家/09_25320不実家_完成テロップ.txt` | `measurements.md` の実測、CER の正解 |
| 09 の完成動画 | 同じフォルダの `25320不実家_藤原拓也_装飾あり.mp4` | テロップの色と話者の対応、時刻の基準 |
| Vrew の文字起こし | 各案件の `Main_cam.txt` | 削り方の実測（Vrew → 完成テロップ）、CER の比較 |
| 撮影素材 | 09 `A057C005`、10 `A057C089`、11 `C0143` | L/R の話者分けの実測 |
| Premiere のテンプレート | `文字起こし用のサンプルデータ/共通資料/新プロマネテンプレ.prproj` | マスタースタイル名（A01_Kobayashi_dialogue / Z01_staff）、トラック構成 |

新しい案件は、リポジトリ直下の `docs/video-editing-routine.md` に従って置く。原本は `private/<案件ID>/`、作業は `work/<案件ID>/telop/`、確定版は `deliverables/<案件ID>/`。

## 文字起こし

- whisper.cpp（ggml-org）: https://github.com/ggml-org/whisper.cpp — `whisper-cli -ojf`（文字ごとの時刻つき JSON）、`--vad`（Silero VAD）、`--prompt`（初期プロンプト）
- モデル: https://huggingface.co/ggerganov/whisper.cpp
- VAD モデル: https://huggingface.co/ggml-org/whisper-vad
- kotoba-whisper-v2.0（比較用）: https://huggingface.co/kotoba-tech/kotoba-whisper-v2.0-ggml

## Premiere Pro

- キャプションをグラフィックにアップグレード（Adobe）: https://community.adobe.com/announcements-732/discuss-upgrade-captions-to-graphics-313291
- SRT と Premiere の手順: https://www.captionplug.com/blog/srt-files-premiere-pro
- Vrew と Premiere の連携: https://ics.media/entry/200910/
- FCP7 xmeml の Text ジェネレーター（参考実装。読むだけ）: https://github.com/takeyama88/premiere-fcp-xml — Premiere 2026 の制約（root に `<bin>` を置かない、非 ASCII のパスを書かない、`&` が `&amp;` と表示される）の出どころ
- GraphicAndType で編集できる字幕を書く実装（採らなかった案）: https://github.com/linwownil/xmeml

## Antigravity Skills

- Skills（公式）: https://antigravity.google/docs/skills
- 探索パス（公式）: https://antigravity.google/docs/customization-discovery/
- 権限とサンドボックス（公式）: https://antigravity.google/docs/permissions/
- Claude Code からの移行（公式）: https://antigravity.google/docs/migration/claude-code/
- Agent Skills の標準仕様: https://agentskills.io/specification
- 約 25MB を超える音声で失敗する報告: https://github.com/google-antigravity/antigravity-cli/issues/2245

## 設計の規約

- harness-creator 1.4.71: ref-claude-code-skill-spec、ref-cross-platform-runtime、ref-skill-naming-convention、ref-skill-design-rubric、run-skill-create
  （名前は run- の接頭辞を付けた kebab-case、description は日本語でトリガーちょうど 2 つ、本文は 300 行以内、Python は標準ライブラリのみ）

## Premiere の読み込みとテロップのルール（2026-12 に調べた）

- キャプションファイルの読み込み（公式）: https://helpx.adobe.com/premiere/desktop/add-text-images/insert-captions/import-caption-file-from-third-party-service.html
- 対応するキャプション形式（公式）: https://helpx.adobe.com/premiere/desktop/add-text-images/insert-captions/supported-file-formats-for-captions.html
- トラックスタイル（公式）: https://helpx.adobe.com/premiere/desktop/add-text-images/stylize-text/apply-linked-and-track-styles.html
- XML の読み込み（公式）: https://helpx.adobe.com/premiere-pro/using/importing-xml-project-files-final.html
- キャプションをグラフィックにアップグレード（Adobe コミュニティ）: https://community.adobe.com/announcements-732/discuss-upgrade-captions-to-graphics-313291
- SRT の日本語の文字化け（Adobe コミュニティ）: https://community.adobe.com/t5/premiere-pro%E3%83%95%E3%82%A9%E3%83%BC%E3%83%A9%E3%83%A0/srt%E3%83%95%E3%82%A1%E3%82%A4%E3%83%AB%E6%97%A5%E6%9C%AC%E8%AA%9E%E6%96%87%E5%AD%97%E5%8C%96%E3%81%91%E3%82%92%E7%9B%B4%E3%81%97%E3%81%9F%E3%81%84-mac/td-p/9996421
- SRT のタグがそのまま出る例（Adobe コミュニティ）: https://community.adobe.com/t5/premiere-pro-discussions/captions-srt-export-includes-html-code/m-p/14880006
- 日本語テロップの規則の調べものは `telop-rules-research.md` にまとめた
