#!/usr/bin/env python3
"""文字起こしエンジンの精度を、完成テロップを正解として文字誤り率（CER）で比べる。

保守用。いつもの流れでは使わない。whisper のモデルを替えるか比べたいときに使う（references/engine-choice.md）。
使い方:
  python3 bench_cer.py 完成テロップ.txt NAME=仮説ファイル [NAME=仮説ファイル ...] [--diff-dir DIR]

仮説ファイルは transcript.txt（`[mm:ss.cc - mm:ss.cc] 本文`）か、時刻なしのテキスト（Vrew の書き出しなど）。
比べる前に、空白・句読点・記号を消し、NFKC で全角半角をそろえる。
完成テロップは校正済み（フィラーを消してある）なので、CER には「校正で消した分」も含まれる。
エンジン同士の比較（相対値）として読むこと。
--diff-dir を付けると、エンジンごとの食い違い箇所を DIR/<NAME>_diff.txt に書く（クライアントの本文を含むので git に入れない場所へ）。
"""
from __future__ import annotations

import argparse
import difflib
import re
import sys
import unicodedata
from pathlib import Path

TS = re.compile(r"^\[(\d+):(\d+\.\d+) - (\d+):(\d+\.\d+)\] ?(.*)$")
DROP = re.compile(r"[\s、。，．,.?？!！・「」『』（）()…ー〜~\-/%]")


def read_text(path: Path, skip_headers: bool) -> str:
    out = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        m = TS.match(line)
        if m:
            s = int(m[1]) * 60 + float(m[2])
            e = int(m[3]) * 60 + float(m[4])
            # 完成テロップのヘッダー（20 秒を超えて出しっぱなしのもの）と冒頭のハイライトは発話ではない
            if skip_headers and (e - s > 20 or s < 15):
                continue
            out.append(m[5])
        elif line.strip():
            out.append(line)
    return "".join(out)


def norm(t: str) -> str:
    t = unicodedata.normalize("NFKC", t).replace("◯", "")
    return DROP.sub("", t)


def edit_distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
        prev = cur
    return prev[-1]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("reference", type=Path)
    ap.add_argument("hyps", nargs="+", help="NAME=path")
    ap.add_argument("--diff-dir", type=Path)
    a = ap.parse_args()
    ref = norm(read_text(a.reference, skip_headers=True))
    print(f"正解の文字数: {len(ref)}")
    print(f"{'engine':24} {'文字数':>6} {'CER':>7} {'置換':>5} {'脱落':>5} {'挿入':>5}")
    for item in a.hyps:
        name, _, p = item.partition("=")
        hyp = norm(read_text(Path(p), skip_headers=False))
        d = edit_distance(ref, hyp)
        sm = difflib.SequenceMatcher(None, ref, hyp, autojunk=False)
        sub = dele = ins = 0
        lines = []
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "replace":
                sub += max(i2 - i1, j2 - j1)
            elif tag == "delete":
                dele += i2 - i1
            elif tag == "insert":
                ins += j2 - j1
            if tag != "equal":
                lines.append(f"{tag:7} 正解[{ref[max(i1-6,0):i1]}【{ref[i1:i2]}】{ref[i2:i2+6]}]  出力【{hyp[j1:j2]}】")
        print(f"{name:24} {len(hyp):6d} {d / len(ref):7.3f} {sub:5d} {dele:5d} {ins:5d}")
        if a.diff_dir:
            a.diff_dir.mkdir(parents=True, exist_ok=True)
            (a.diff_dir / f"{name}_diff.txt").write_text("\n".join(lines), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
