# 文字起こしエンジンの選び方（09 で比較した結果）

結論: **whisper.cpp ＋ large-v3-turbo ＋ 用語集の初期プロンプト**を既定にする（`config/engines.json` の `default_model`）。
無料で、Mac の中だけで動き、文字ごとの時刻が取れる。重いモデルに替えても精度は上がらなかった。

## 比較の条件

- 素材: 09 の `Main_cam.mp3`（869.86 秒）。正解は `09_25320不実家_完成テロップ.txt`（空白を除いて 5,488 字）。
- 測り方: `scripts/bench_cer.py`（保守用）。本文だけを1本につなげ、記号と空白を除いて文字単位で照合する。
- 機械: この Mac（Apple M1 Pro、whisper.cpp 1.8.3 を Homebrew で導入、GPU は既定のまま、VAD 有効）。

## 結果

| 方式 | 時間 | 区間 | 確信度の低い区間 | CER | 置換 | 脱落 | 挿入 |
|---|---|---|---|---|---|---|---|
| Vrew（参考） | — | 438 行 | — | 0.225 | 284 | 67 | 902 |
| base | 42 秒 | 504 | 328 | 0.490 | 1,780 | 146 | 860 |
| kotoba-whisper-v2.0 | 71 秒 | 263 | 86 | 0.640 | 2,731 | 852 | 652 |
| large-v3-turbo | 82 秒 | 412 | 33 | 0.351 | 654 | 170 | 1,128 |
| **large-v3-turbo＋用語集** | **88 秒** | 268 | 41 | **0.335** | 608 | 139 | 1,120 |
| large-v3＋用語集 | 200 秒 | 311 | 28 | 0.360 | 592 | 197 | 1,227 |
| turbo＋用語集 → apply_rules 後 | ＋0.2 秒 | 268 | — | 0.321 | 578 | 121 | 1,091 |

### 読み方

- **挿入が多いのは、編集者が話を削ったから**。完成テロップは Vrew の約 12% を削っている（`measurements.md`）。
  CER の絶対値は高く出るので、**方式どうしの比較には「置換」の数を見る**。
- **Vrew が良く見えるのは割り引いて読む**。完成テロップは Vrew の文字起こしを直して作られているので、Vrew に有利に出る。
  それでも置換は turbo の半分ほどで、Vrew の日本語は強い。Vrew を使う案件では、Vrew の書き出しを使う道もある（今のスクリプトは未対応）。
- **large-v3 は 2.3 倍遅いのに、置換が 16 減っただけ**で、脱落と挿入が増えた。既定にする理由がない。turbo で誤りが目立つ素材だけ `--model large-v3` で再実行する。
- **kotoba-whisper-v2.0 は採らない**。脱落が 852 と多く、長い区間（最長 16.8 秒）で文をまとめて落とす。文字ごとの時刻（DTW）にも対応していない。
- **base は動作確認だけに使う**。確信度の低い区間が 65% を占める。

## 用語集（初期プロンプト）の効き目と副作用

`transcribe.py` は既定で、`config/engines.json` の `prompt_lead`（「不動産アニキの小林大祐です。」）と、`rules/glossary.csv` の `prompt=yes` の語を初期プロンプトに入れる。上限は 150 字。

- **効き目**: 置換が 654 → 608。「不動産アニキ」「小林大祐」「需給」などの固有名詞が当たるようになる。
- **副作用 1: 句読点が付く**。プロンプトの文体（句点つき）に引っぱられる。句読点は `rules/format.json` の FM01・FM02 が空白に置き換えるので、害はない。
- **副作用 2: 区間が長くなる**（412 → 236 区間、最長 16 秒）。話者が替わっても1区間に入ってしまう。
  そこで `transcribe.py` は whisper の区間を**文末記号（。？！）でさらに分ける**（236 → 268 区間）。話者の判定と校正を文の単位で行える。
  分け方を変えたときは `--reparse` で、whisper を動かさずに `whisper.json` から作り直せる。
- **過学習に注意**: 用語集に語を入れすぎると、言っていない語が出る（whisper の「幻聴」）。案件ごとの語は `--prompt-file` で渡し、`glossary.csv` にはチャンネル共通の語だけを入れる。
  入れたら、その語が出た箇所を `review.md` の確信度の低い文字と照らして確かめる。

## Gemini に直接文字起こしさせない理由

- Antigravity の App は約 25MB を超える音声で失敗する報告がある（`sources.md`）。
- 時刻の精度が保証されていない。テロップは 1/30 秒の単位で合わせるので、文字ごとの時刻が取れる whisper.cpp を使う。
- 校正（耳と文脈の仕事）は LLM に任せる。役割を分けると、時刻を失わずに済む。

## 導入

入口は `scripts/bootstrap.sh`（Windows は `bootstrap.ps1`）。足りないものだけを次の順に入れる。

| 順 | 入れるもの | macOS | Windows | Linux |
|---|---|---|---|---|
| 1 | パッケージ管理 | Homebrew（公式インストーラー。パスワードを聞かれる） | winget（OS に付属） | apt-get / dnf（OS に付属） |
| 2 | Python 3.9 以上 | `brew install python` | `winget install -e --id Python.Python.3.12` | `apt-get install python3 python3-venv python3-pip` |
| 3 | numpy（話者分け） | pip。拒まれたら `~/.telop-skill/venv` | pip --user | pip。拒まれたら venv |
| 4 | ffmpeg | `brew install ffmpeg` | `winget install -e --id Gyan.FFmpeg` | `apt-get install ffmpeg` |
| 5 | whisper-cli | `brew install whisper-cpp` | 公式リリースの whisper-bin-x64.zip | 公式リリースの whisper-bin-ubuntu-x64.tar.gz（x86_64 のみ） |
| 6 | モデル | `~/.whisper-models/`（`TELOP_MODELS_DIR` で変えられる） | 同じ | 同じ |

2〜6 は `scripts/setup_env.py --install` が行う。bootstrap は 1 と 2 を済ませてから、これを呼ぶ。

- Python の下限 3.9 は、macOS 付属の `/usr/bin/python3`（3.9.6）で全工程を通して決めた（2026-12-12）。
- whisper.cpp の公式リリースは、実行ファイルを `v1.x.y` ではなく `bNNNN` のビルド番号のリリースに付けている。
  setup_env は新しい順に探し、GitHub が公開する sha256 と照合してから `~/.telop-skill/tools/` に展開する。
  展開先の外を指す項目がある書庫は展開しない。
- pip を拒む Python（PEP 668。Homebrew や Debian の Python）に `--break-system-packages` は使わない。専用の venv に入れ、
  label_speakers.py が numpy の無いときだけ、その venv の Python で自分を起動し直す。
Antigravity のサンドボックスではネットワークが使えないので、`--install` はターミナルで実行する。
