# Premiere Pro への読み込み

`export_telops.py` は SRT と XML の両方を書く。話者別のキャプションにする場合は SRT、テキストクリップを持つシーケンスにする場合は XML を使う。
既定の時刻は **文字起こしに使った素材の先頭を 0 秒**とする。ファイルの構造と内容の一致は `check_output.py` で確認する。

## 読み込み仕様と根拠

- **SRTはキャプションのサイドカーファイル。** 番号、`時:分:秒,ミリ秒 --> 時:分:秒,ミリ秒`、1〜2行の本文を1組にし、空行で次のテロップと区切る。校正で指定した同じ枚の改行は本文中の実際の改行になる。プロジェクトに読み込んだSRTをシーケンスへ配置する。 [Adobeの対応形式](https://helpx.adobe.com/jp/premiere/desktop/add-text-images/insert-captions/supported-file-formats-for-captions.html)・[AdobeのSRT読み込み手順](https://helpx.adobe.com/ie/premiere/desktop/add-text-images/insert-captions/import-caption-file-from-third-party-service.html)・[SubRipのファイル構造](https://www.loc.gov/preservation/digital/formats/fdd/fdd000569.shtml)
- **XMLはシーケンス交換用のFinal Cut Pro XML（xmeml v4）。** 29.97fpsでは `timebase=30` と `ntsc=TRUE` を使い、開始と終了をフレーム番号で入れる。話者ごとのビデオトラックにTextジェネレーターを並べる。Adobeが別途案内するキャプションXML（TTML系）と読み込み口が異なり、Final Cut Pro Xの `.fcpxml` は変換が必要。 [AppleのXML v4定義](https://developer.apple.com/library/archive/documentation/AppleApplications/Reference/FinalCutPro_XML/DTD/DTD.html)・[Appleのタイミング仕様](https://developer.apple.com/library/archive/documentation/AppleApplications/Reference/FinalCutPro_XML/Topics/Topics.html)・[AdobeのXML読み込み案内](https://helpx.adobe.com/premiere/desktop/organize-media/import-files/migrate-from-final-cut-pro-x.html)
- Adobeの旧版リファレンスはFinal Cut ProのTextジェネレーターをPremiereのタイトルへ取り込むと説明している。現在のPremiereでの改行・フォント・配置は、使用する版で確認する。 [Adobeの旧版リファレンス](https://helpx.adobe.com/pdf/cs6/premiere_pro_reference.pdf#page=118)

完成見本のTXTは本文と切れ目を比較する資料。Premiereに渡すときは、スキルが入力素材の時刻から書き出したSRTまたはXMLを使う。

## 書き出されるもの

リポジトリ直下の `成果物/案件_<素材の親フォルダー名>/素材_<ファイル名>_<拡張子>/` に、検査済みのファイルを配置する。

| ファイル | 使い道 |
|---|---|
| `テロップ_話者_小林大祐.srt` | 小林さんのキャプショントラック用（A01_Kobayashi_dialogue を当てる） |
| `テロップ_話者_スタッフ.srt` | 合いの手のキャプショントラック用（Z01_staff を当てる） |
| `テロップ_全体.srt` | 全員分。内容の確認用 |
| `テロップ_話者別.xml` | FCP7 xmeml v4。読み込み用シーケンスの V2 に小林さん、V3 にスタッフの Text ジェネレーターを置く（V1 は空き） |

発話のある話者の SRT を書き出す。`unknown` のままの行は小林さんの SRT と V2 に入る。

## A. SRT で読み込む（おすすめ）

1. Main_cam を置いたシーケンス（29.97fps）を**先に**開いておく。シーケンスが無いまま読み込むと、時刻の基準がずれることがある。
   **カットする前**に入れる（テロップが映像と一緒にカットされるように）。
2. `ファイル → 読み込み` で `テロップ_話者_小林大祐.srt` を選び、プロジェクトパネルからタイムラインへドラッグする。キャプショントラックができる。
   入力素材がシーケンスの途中から始まるときは、素材の頭に合わせて置く（または `pipeline.py finish --input 素材 --offset-sec 秒` で書き出し直す）。
3. キャプショントラックを選び、エッセンシャルグラフィックス（またはテキストパネル）の「トラックスタイル」で `A01_Kobayashi_dialogue` を当てる。
4. `テロップ_話者_スタッフ.srt` も同じように読み込み、別のキャプショントラックに置いて `Z01_staff` を当てる。
5. グラフィックとして動かしたいときは、キャプショントラックを右クリックして「キャプションをグラフィックにアップグレード」。トラックスタイルは引き継がれる。
   **元に戻せないので、先にキャプショントラックを複製しておく。** 変換したものはいちばん上のビデオトラックに置かれる。
   メニューの名前は版によって変わるので、見つからなければ「グラフィック」で探す。

- キャプショントラックは1本につき1スタイルしか持てない。だから話者ごとに SRT を分けている。
- テンプレートのキャプショントラックの上限は「1行 40 字・24 行」。スキルの組版の目安は [テロップに組む](steps.md#8-テロップに組む) を参照する。
- テキストボックスの幅と文字サイズは、確認結果に出る表示設定に合わせる。読み込み後に使うスタイルの文字間隔や縁取りによって、Premiere が追加で折り返す場合がある。
- スタイルは「ローカルフォルダー」か `.prtextstyle` に保存しておくと、次の案件でもすぐ当てられる。
- SRT のミリ秒は切り上げて書いている。Premiere が切り捨てで読んでも、四捨五入で読んでも、同じフレームに入る（切り捨てで読むという報告は非公式）。
- 空行が 2 つ続くと、そこで読み込みが止まる例がある。`check_output.py` が NG にする。`<i>` などのタグには頼らない（そのまま文字で出ることがある）。

## B. XML で読み込む

1. `ファイル → 読み込み` で `テロップ_話者別.xml` を選ぶ。プロジェクトパネルに読み込み用シーケンスができる。
2. 読み込み用シーケンスの V2 と V3 で話者を選び分け、対象のクリップをコピーする。素材の時刻を基準に本番シーケンスへ配置する。開始前に無音がある場合は、最初のテロップの開始位置も照合する。
3. 小林さんに `A01_Kobayashi_dialogue`、スタッフに `Z01_staff` を適用する。Text ジェネレーターには話者を区別する色が入る。読み込み後の表示を確認し、必要に応じてテンプレートのテキストへ貼り替える。
4. 本番シーケンスの V2（telop）に両話者を置く。V3（overlay）は画像素材に使う。

XML の本文にある半角 `&` は書き出し時に全角 `＆` に揃える。Main_cam は本番シーケンスに置いた素材を使う。XML の読み込みに失敗した場合は、英数字のパスへ移して試す。

## 実機で確かめること（未確認）

| 項目 | 確かめ方 | だめだったとき |
|---|---|---|
| SRT の文字化け | 読み込んで日本語が出るか | `--encoding utf-8-bom` で書き直す。それでも化けたら `--encoding utf-16` |
| SRT の2行テロップ | 2行のテロップが2行で出るか | — |
| XML の2行テロップ | Text ジェネレーターの改行（`&#13;`）が改行として出るか | 1行目と2行目の間に空白が出るだけなら、手で改行する |
| XML の文字の大きさと位置 | 1080p で 64px・画面下の中央に出るか | `rules/styles.json` の `size_px_1080` と `center_px` を直す |
| 時刻 | 冒頭・中盤・末尾のテロップが口の動きに合っているか | ずれが一定なら `--offset-sec`、だんだんずれるなら素材のフレームレートを確かめる（29.97fps 前提） |

## 時刻の基準（09 で照合した結果）

- Main_cam の 0 秒は、完成動画の約 20.2 秒にあたる（その前はハイライトと OP）。
- 完成版は Premiere 上で Main_cam からさらに約 43 秒をカットしている。だからテロップは**カットの前に入れ、映像と一緒にカットされるようにする**。
