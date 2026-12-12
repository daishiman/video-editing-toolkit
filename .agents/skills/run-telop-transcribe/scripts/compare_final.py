#!/usr/bin/env python3
"""作ったテロップと完成テロップを、文字の並びでそろえて比べる。

使い方:
  python3 .agents/skills/run-telop-transcribe/scripts/compare_final.py <作業フォルダ>/telops.txt <案件>_完成テロップ.txt [--md 出力.md]

保守用。いつもの流れでは使わない。完成テロップがある案件で、スキルの出力がどこでずれるかを数える。
時刻付き TXT・SRT・スキルと同じ FCP7 XML に対応する。完成版は編集後の時刻なので、
時刻を比較せず、本文をつないだ文字列どうしを difflib でそろえる。

数えるもの:
  置き換え     作った側 → 完成側の短い置き換え（表記・聞き違い・伏字）。多い順
  消された語   作った側にあって完成側に無い短い語（フィラー・言い直しの候補）
  足された語   完成側にだけある短い語
  切れ目       完成テロップの「枚の切れ目」「2 行目への改行」と同じ位置で、作った側も切れているか
  形           1 行の字数、2 行テロップの割合、1 枚の字数
長い不一致（16 字以上）は、編集差・聞き漏れの可能性がある確認箇所として、語の集計から外す。
"""
from __future__ import annotations

import argparse
import collections
import difflib
import statistics
from pathlib import Path

from telop_files import read_cues

LONG = 16


def flatten(cards: list[tuple[str, ...]]) -> tuple[str, set[int], set[int]]:
    """本文をつなぎ、枚の切れ目と改行の位置（文字の添字）を返す。"""
    text, card_cuts, row_cuts = "", set(), set()
    for rows in cards:
        for i, r in enumerate(rows):
            if i:
                row_cuts.add(len(text))
            text += "".join(r.split())
        card_cuts.add(len(text))
    card_cuts.discard(len(text))  # 末尾には次のテロップがない。
    return text, card_cuts, row_cuts


def shape(cards: list[tuple[str, ...]]) -> dict:
    rows = [len(r) for c in cards for r in c]
    per = [sum(len(r) for r in c) for c in cards]
    q = lambda xs, p: sorted(xs)[min(len(xs) - 1, int(len(xs) * p))]
    return {
        "枚数": len(cards),
        "2行の割合": f"{sum(len(c) >= 2 for c in cards) / len(cards):.0%}",
        "1行の字数 中央/p90/最大": f"{statistics.median(rows):.0f} / {q(rows, .9)} / {max(rows)}",
        "1枚の字数 中央/p90": f"{statistics.median(per):.0f} / {q(per, .9)}",
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("made", type=Path, help="作ったテロップ（時刻付き TXT、SRT、XML）")
    ap.add_argument("final", type=Path, help="完成テロップ（時刻付き TXT、SRT、XML）")
    ap.add_argument("--md", type=Path, help="結果を Markdown で書く")
    ap.add_argument("--top", type=int, default=15)
    a = ap.parse_args()

    if a.top < 0:
        ap.error("--top は 0 以上を指定してください")
    try:
        mc = [cue.lines for cue in read_cues(a.made)]
        fc = [cue.lines for cue in read_cues(a.final, skip_headings=True)]
    except (ValueError, OSError) as e:
        ap.error(str(e))
    mt, mcut, mrow = flatten(mc)
    ft, fcut, frow = flatten(fc)
    if ".xml" in {a.made.suffix.lower(), a.final.suffix.lower()}:
        # スキルの XML 書き出し時に発生する全角化だけを、比較時にもそろえる。
        mt, ft = mt.replace("&", "＆"), ft.replace("&", "＆")
    sm = difflib.SequenceMatcher(None, mt, ft, autojunk=False)

    rep, dele, ins = collections.Counter(), collections.Counter(), collections.Counter()
    ex: dict[str, str] = {}  # 中身 → 最初の例（前後 6 字）
    m2f = {}  # 確実に対応する一致区間の内部だけを、切れ目の比較に使う。
    same = 0
    long_count, long_made, long_final = 0, 0, 0
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        a_, b_ = mt[i1:i2], ft[j1:j2]
        if op == "equal":
            same += i2 - i1
            for k in range(1, i2 - i1):
                m2f[i1 + k] = j1 + k
        elif max(len(a_), len(b_)) >= LONG:
            long_count += 1
            long_made += len(a_)
            long_final += len(b_)
        else:
            key = f"{a_} → {b_}" if op == "replace" else (a_ if op == "delete" else b_)
            {"replace": rep, "delete": dele, "insert": ins}[op][key] += 1
            ex.setdefault(key, f"{mt[max(0, i1 - 6):i2 + 6]} → {ft[max(0, j1 - 6):j2 + 6]}")

    def rate(num: int, den: int) -> str:
        return f"{num}/{den} ({num / den:.1%})" if den else "比較対象なし"

    def hit(made: set[int], final: set[int]) -> str:
        mapped = {m2f[i] for i in made if i in m2f}
        covered = final.intersection(m2f.values())
        count = len(mapped & covered)
        return f"生成側 {rate(count, len(mapped))}、完成側 {rate(count, len(covered))}"

    headings = "（表示が20秒を超える行を見出しの目安として除外）" if a.final.suffix.lower() == ".txt" else ""
    long_diff = f"{long_count} か所（生成側 {long_made} 字、完成側 {long_final} 字）。原因は要確認。" if long_count else "0 か所"
    lines = ["# 作ったテロップと完成テロップの比較", ""]
    lines += [f"- 生成側 {a.made}", f"- 完成側 {a.final}{headings}",
              f"- 本文の一致（字数）　生成側 {rate(same, len(mt))}、完成側 {rate(same, len(ft))}",
              f"- 16 字以上の差　{long_diff}", ""]
    lines += ["## 形", "", "| 項目 | 作った側 | 完成側 |", "|---|---|---|"]
    sa, sb = shape(mc), shape(fc)
    lines += [f"| {k} | {sa[k]} | {sb[k]} |" for k in sa]
    lines += ["", "## 切れ目の一致（本文が一致した区間の内部）", "",
              f"- 枚の切れ目　{hit(mcut, fcut)}", f"- 枚の中の改行　{hit(mrow, frow)}", ""]
    for title, cnt in (("置き換え（作った側 → 完成側）", rep), ("消された語（作った側だけにある）", dele), ("足された語（完成側だけにある）", ins)):
        lines += [f"## {title}", "", "| 回数 | 中身 | 最初の例（作った側 → 完成側） |", "|---|---|---|"]
        lines += [f"| {n} | {k} | {ex[k]} |" for k, n in cnt.most_common(a.top)]
        lines += [""]
    lines += ["## 直す先（ずれの種類 → 変えるもの。rules/ を変えたら validate_rules.py を通す）", "",
              "| ずれ | 直す先 |", "|---|---|",
              "| 置き換えで、どの回でも同じ表記・聞き違い | rules/notation.csv・misconversion.csv に1行（auto か review） |",
              "| 消された語が毎回フィラー・口癖 | rules/fillers.csv の mode（review→auto は 3 本で同じ向きのときだけ） |",
              "| 足された語が助詞（を・は） | rules/colloquial.csv の C06〜C08（review の候補） |",
              "| 足された語が長い句・相槌 | 聞き漏れ。スキルでは直さず、報告で人に渡す |",
              "| 2 行の割合・1 行の字数・切れ目 | rules/layout.json の数値 |",
              "| この回だけの用語・出演者・残し方 | DIR/override/（references/per-video.md）。rules/ は変えない |",
              "| 16 字以上の不一致・完成側に無い場面 | 音声・編集箇所と照合する。編集上のカットを校正ルールにしない |", ""]
    out = "\n".join(lines)
    if a.md:
        a.md.write_text(out, encoding="utf-8")
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
