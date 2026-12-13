# 文字起こしテロップ スキル 情報整理・仕様

文字起こしテロップの設計判断と調査時の比較を記録する。現行の操作と成果物は [スキルの実行手順と出力契約](../.agents/skills/run-telop-transcribe/SKILL.md)、利用環境ごとの設定は [導入手順](../.agents/skills/run-telop-transcribe/README.md) を参照する。

## スキルの境界

素材に含まれる発話を、依頼者が使う Premiere Pro に渡せるようにする。ハイライトの選定、ヘッダー・扉絵・強調の演出、BGM・効果音、アニメーション、サムネイルは編集工程で扱う。要件PDFの各項目を扱う工程は [依頼資料との対応表](../.agents/skills/run-telop-transcribe/references/source-prompt.md) に記録した。

文字起こし・校正と組版・書き出しを別々のスキルにする案も検討した。各段が次の段に校正行と時刻を渡すため、呼び出しは一つのスキルにまとめ、スクリプトごとに工程を分けた。`transcript.json` で音声との対応を持ち、校正では `draft.tsv` と `proofread.tsv` の行IDを維持する。発話内容を確定した後、テロップの切れ目と表示時間を決める。この順によって、表示上の枚数を調整しても校正行を元の発話まで追える。

Vrewのテキストは時刻がなく、編集メモも混ざるため、認識結果や完成テロップと比べる資料に使った。文字起こしエンジンの比較と用語集の効果は [エンジンの選び方](../.agents/skills/run-telop-transcribe/references/engine-choice.md)、資料の内訳と組版・校正の根拠は [実測値](../.agents/skills/run-telop-transcribe/references/measurements.md) にまとめた。

## 話者と時刻

撮影素材の左右に話者別のマイク音声が入っている回は、編集用音声と撮影素材の時刻を照合して話者を見分ける。撮影素材がない回は、前後の発話から校正者が判断する。台本だけで話者を推定すると台本にない相槌を拾いにくく、話者を分けずに読み込むと編集者がスタッフの字幕を手で選ぶ必要がある。比較に使った素材の相関と判定結果は [話者の実測](../.agents/skills/run-telop-transcribe/references/measurements.md#話者のlr) を参照する。

案件09では、同じ発話でもカット前の編集用音声と完成動画とで時刻の差が変わった。スキルは文字起こしに使った素材の先頭を0秒とし、編集者が素材とテロップを同じタイムラインでカットできるようにした。照合結果は [時刻の実測](../.agents/skills/run-telop-transcribe/references/measurements.md#時刻の基準) を参照する。

## Premiere Pro への受け渡し

SRTを話者ごとに分けると、Premiere Proで話者ごとにキャプションのトラックスタイルを当てられる。XMLはテキストクリップを並べた読み込み用シーケンスを渡すために使う。

| XMLで検討した方式 | 比較結果 |
|---|---|
| `GraphicAndType` の編集済みXMLから `Source Text` のバイナリを書き換える | スタイル付きのテキストになるが、非公開形式に依存する。調査した参考実装は長さの1バイトを書き換える方式で、UTF-8で255バイトまでだった。調査時の対応確認は Premiere 23.5。 |
| FCP7 xmeml v4 の Text ジェネレーターを使う | 公開仕様に沿って本文と時刻を記述できるため採用した。Premiereで使うトラックスタイルは読み込み後に当てる。 |

書き出したファイルの形式、タイムラインへの配置、実機で確認する項目は [Premiere Pro への読み込み](../.agents/skills/run-telop-transcribe/references/premiere-import.md) を参照する。XMLの調査実装は [出典](../.agents/skills/run-telop-transcribe/references/sources.md#premiere-pro) に記録した。

## 中間データ `telops.json`

| 項目 | 意味 |
|---|---|
| `source` / `from` / `fps` | 元の素材情報、組版に使った本文のファイル名、フレームレート |
| `telops[].speaker` / `track` / `style` | 話者、XMLのトラック番号、Premiereのスタイル名 |
| `telops[].start` / `end` | 素材先頭を0とする秒数 |
| `telops[].start_frame` / `end_frame` | 書き出しに使うフレーム番号 |
| `telops[].lines` / `ids` | 表示行と、対応する校正行ID |
| `telops[].flags` | 要確認の印。最短表示未満、開始フレームの調整、表示が長い・速い、幅が広い、話者未判定など |

案件09の試作データと改良例は [案件09の比較](../.agents/skills/run-telop-transcribe/examples/09-before-after.md)、同じ条件で比較する手順は [保守と検証](../.agents/skills/run-telop-transcribe/references/steps.md#保守と検証) を参照する。
