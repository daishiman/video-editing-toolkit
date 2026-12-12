#!/usr/bin/env python3
"""作ったテロップ（telops.txt）と完成テロップを、文字の並びでそろえて比べる。

使い方:
  python3 .agents/skills/run-telop-transcribe/scripts/compare_final.py <作業フォルダ>/telops.txt <案件>_完成テロップ.txt [--md 出力.md]

保守用。いつもの流れでは使わない。完成テロップがある案件で、スキルの出力がどこでずれるかを数える。
完成テロップは編集後の時刻なので、時刻は使わず、本文をつないだ文字列どうしを difflib でそろえる。
比べるときに LLM が読むのはこの表示だけ（telops.txt・完成テロップ・SRT を開かない。末尾に「直す先」の表がある）。

数えるもの:
  置き換え     作った側 → 完成側の短い置き換え（表記・聞き違い・伏字）。多い順
  消された語   作った側にあって完成側に無い短い語（フィラー・言い直しの候補）
  足された語   完成側にだけある短い語
  切れ目       完成テロップの「枚の切れ目」「2 行目への改行」と同じ位置で、作った側も切れているか
  形           1 行の字数、2 行テロップの割合、1 枚の字数
長い不一致（16 字以上）は、編集で切った場面か冒頭のハイライトとみなして、語の集計から外す。
"""
from __future__ import annotations

import argparse
import collections
import difflib
import re
import statistics
from pathlib import Path

TS = re.compile(r"^\[(\d+):(\d+\.\d+) - (\d+):(\d+\.\d+)\] (.*)$")
LONG = 16  # これ以上の不一致は場面ごとの切り取りとみなす


def load(path: Path, skip_headings: bool) -> list[list[str]]:
    """1 枚 = 行のリスト。見出し（20 秒超）は除く。"""
    out = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        m = TS.match(line.strip())
        if not m:
            continue
        s, e = int(m[1]) * 60 + float(m[2]), int(m[3]) * 60 + float(m[4])
        if skip_headings and e - s > 20:
            continue
        rows = [r for r in re.split(r"[ 　]+", m[5]) if r]
        if rows:
            out.append(rows)
    return out


def flatten(cards: list[list[str]]) -> tuple[str, set[int], set[int]]:
    """本文をつなぎ、枚の切れ目と改行の位置（文字の添字）を返す。"""
    text, card_cuts, row_cuts = "", set(), set()
    for rows in cards:
        for i, r in enumerate(rows):
            if i:
                row_cuts.add(len(text))
            text += r
        card_cuts.add(len(text))
    return text, card_cuts, row_cuts


def shape(cards: list[list[str]]) -> dict:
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
    ap.add_argument("made", type=Path, help="作ったテロップ（telops.txt）")
    ap.add_argument("final", type=Path, help="完成テロップ")
    ap.add_argument("--md", type=Path, help="結果を Markdown で書く")
    ap.add_argument("--top", type=int, default=15)
    a = ap.parse_args()

    mc, fc = load(a.made, False), load(a.final, True)
    mt, mcut, mrow = flatten(mc)
    ft, fcut, frow = flatten(fc)
    sm = difflib.SequenceMatcher(None, mt, ft, autojunk=False)

    rep, dele, ins = collections.Counter(), collections.Counter(), collections.Counter()
    ex: dict[str, str] = {}  # 中身 → 最初の例（前後 6 字）
    m2f = {}  # 作った側の添字 → 完成側の添字（一致した所だけ）
    same = 0
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        a_, b_ = mt[i1:i2], ft[j1:j2]
        if op == "equal":
            same += i2 - i1
            for k in range(i2 - i1 + 1):
                m2f[i1 + k] = j1 + k
        elif max(len(a_), len(b_)) >= LONG:
            continue
        else:
            key = f"{a_} → {b_}" if op == "replace" else (a_ if op == "delete" else b_)
            {"replace": rep, "delete": dele, "insert": ins}[op][key] += 1
            ex.setdefault(key, f"{mt[max(0, i1 - 6):i2 + 6]} → {ft[max(0, j1 - 6):j2 + 6]}")

    # 切れ目の一致: 完成側の切れ目のうち、そろった範囲にあるものだけで比べる
    f_of_m_cut = {m2f[i] for i in mcut | mrow if i in m2f}
    f_cover = set(m2f.values())

    def hit(cuts: set[int]) -> str:
        c = [x for x in cuts if x in f_cover]
        return f"{sum(x in f_of_m_cut for x in c)}/{len(c)} ({sum(x in f_of_m_cut for x in c) / max(1, len(c)):.0%})"

    lines = ["# 作ったテロップと完成テロップの比較", ""]
    lines += [f"- 作った側: {a.made}", f"- 完成側: {a.final}（見出しを除く）",
              f"- 本文の一致: 作った側 {len(mt)} 字のうち {same} 字が完成側と同じ並び（{same / max(1, len(mt)):.0%}）。完成側は {len(ft)} 字", ""]
    lines += ["## 形", "", "| 項目 | 作った側 | 完成側 |", "|---|---|---|"]
    sa, sb = shape(mc), shape(fc)
    lines += [f"| {k} | {sa[k]} | {sb[k]} |" for k in sa]
    lines += ["", "## 切れ目の一致（完成側の切れ目で、作った側も切れている割合）", "",
              f"- 枚の切れ目: {hit(fcut)}", f"- 2 行目への改行: {hit(frow)}", ""]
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
              "| 16 字以上の不一致・完成側に無い場面 | 編集のカット。文字起こしでは起こすので直さない |", ""]
    out = "\n".join(lines)
    if a.md:
        a.md.write_text(out, encoding="utf-8")
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
