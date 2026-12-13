# 日本語テロップの規則（外部の資料と、このスキルへの反映）

完成テロップ（09・10・11、計 1,171 枚）に例が無いところを、外部の字幕・話し言葉の資料で補った。
**完成テロップの実測と食い違うときは実測を優先する**（rules/index.json の precedence で research は rank 5）。

## 反映したこと

| 項目 | 外部の資料 | このスキルでの扱い | 置き場所 |
|---|---|---|---|
| 禁則（行頭に来てはいけない文字） | W3C JLREQ の cl-02〜07・09〜11（閉じ括弧、ハイフン類、区切り約物、中点、句点・読点、繰り返し記号、長音、小書きの仮名） | そこでは行を割らない | layout.json `kinsoku.no_line_start` |
| 禁則（行末に来てはいけない文字） | JLREQ cl-01（開き括弧） | 同上 | `kinsoku.no_line_end` |
| 分けてはいけないもの | JLREQ cl-08（…… ——）、数字の中、数字と単位、¥ と数字 | 同上 | `kinsoku.inseparable`・`number_*` |
| 改行の位置 | 文の切れ目 → 読点 → 文節の切れ目。助詞の前や語の途中で割らない（2001 年の論文、BudouX） | compose_telops.py の `score_break` が点数を付ける | compose_telops.py |
| フィラー | 国語研 CSJ のフィラーの一覧（あのですね、その＋長音、うーん、あー など） | F26・F27 は auto。うーん・あー・うん・はい・すぐ続く繰り返しは review | fillers.csv F26〜F32 |
| 字幕の間 | Netflix：字幕どうしの間は 0 か 2 フレーム以上 | 組んだ直後は起きない。手で直したときのために注意を出す | check_output.py |
| SRT の時刻 | Premiere はミリ秒を前のフレームへ切り捨てて読むという報告（非公式） | ミリ秒は切り上げて書く。切り捨てでも四捨五入でも同じフレームに入る | export_telops.py |
| SRT の文字コード | 日本語の文字化けの報告（Adobe コミュニティ） | 既定は UTF-8。化けたら utf-8-bom、次に utf-16 | export_telops.py `--encoding` |

## 反映しなかったこと（実測を優先した）

| 外部の指針 | 実測（完成テロップ 1,171 枚） | 判断 |
|---|---|---|
| Netflix 日本語：1 行 16 字まで | 16 字を超えるのは 5.0%、19 字を超えるのは 0.1% | 16 字を目標、19 字まで許す（`wide`） |
| 読む速さ 4〜7 字/秒（Netflix） | 8 字/秒を超えるのは 32.6%、10 で 11.7%、12 で 3.2% | 印 `fast` は 12 字/秒のまま（低くすると印だらけになる） |
| 最短の表示 5/6 秒（Netflix） | 0.83 秒未満は 1.8%、0.6 秒未満は 0.5% | 最短は 0.6 秒のまま |

YouTube のトーク動画は放送字幕より速く、1 枚に入れる字も多い。外部の数字はそのまま当てず、
「完成テロップのどの割合に印が付くか」で決めた（layout.json の notes に数字を残してある）。

## ASR とフィラーの実測（3 本）

- 「えー」「えっと」「あのー」「そのー」「うーん」は、Vrew も whisper もほとんど出さない（3 本で 0 回）。もともと落としている。
- 単独の「うん」（whisper の下書きに 11 行）と「はい」（約 10 行）は、完成版では 0 枚。だから F30・F31 を review で置いた。
- すぐ続く繰り返し（「なるほど なるほど」など）は whisper に 5 回、完成版に 0 回。F32 を review で置いた。

## 出典

- Netflix 日本語の字幕ガイド: https://partnerhelp.netflixstudios.com/hc/en-us/articles/215767517
- Netflix 共通の字幕ガイド: https://partnerhelp.netflixstudios.com/hc/en-us/articles/215758617
- 総務省 字幕付与の指針: https://www.soumu.go.jp/main_content/000279990.pdf
- 国語研 日本語話し言葉コーパス（CSJ）の転記基準: https://clrd.ninjal.ac.jp/csj/manu-f/transcription.pdf
- W3C 日本語組版処理の要件（JLREQ）: https://www.w3.org/TR/jlreq/
- 字幕の改行位置の研究（映像情報メディア学会 2001）: https://www.jstage.jst.go.jp/article/itetr/25.35/0/25.35_1/_pdf
- 自動2行の文節候補には BudouX 0.10.5 の日本語モデルを使用。Copyright 2021 Google LLC。 [BudouX](https://github.com/google/budoux)・[Apache-2.0](../assets/budoux/LICENSE.md)
