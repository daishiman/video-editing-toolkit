#!/usr/bin/env python3
"""校正ルールごとに、編集前（Vrew の Main_cam.txt）と完成テロップで当たる回数を案件ごとに数える。

使い方:
  python3 .agents/skills/run-telop-transcribe/scripts/rule_evidence.py 文字起こし用のサンプルデータ [--md 出力.md]

保守用。いつもの流れでは使わない。完成テロップが増えたときに、rules/ のどれを auto・review・protect にするか決める材料を出す。

完成テロップがある案件（<案件>/<案件>_完成テロップ.txt）だけを数える。
編集者がいつも消している語は auto に、残している語は review / protect にする判断材料にする。
装飾候補の分類と枚番号は compare_final.py と共通。実際の発話を残す場合は --keep-cue、別の装飾を外す場合は --exclude-cue を案件ID:枚番号で指定する。

印:
  auto→残る      auto なのに完成版で半分以上残っている（auto にすると編集者の判断とずれる）
  auto候補       review だが、編集前に 5 回以上あり、完成版ではどの案件でも 0 回
  protect→消える  protect なのに完成版で半分未満に減っている
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rules_lib as rl  # noqa: E402
from telop_files import channel_kinds, read_cues, select_cue_kinds  # noqa: E402

def final_lines(path: Path, keep: set[int], exclude: set[int]) -> list[str]:
    cues = read_cues(path)
    kinds = select_cue_kinds(channel_kinds(cues), keep, exclude)
    return [" ".join(cue.lines) for cue, kind in zip(cues, kinds) if kind == "dialogue"]


def cue_overrides(values: list[str]) -> dict[str, set[int]]:
    result: dict[str, set[int]] = {}
    for value in values:
        case, sep, number = value.partition(":")
        if not case or not sep or not number.isdecimal():
            raise ValueError(f"案件ID:枚番号 の形式で指定してください。{value}")
        result.setdefault(case, set()).add(int(number))
    return result


def vrew_lines(path: Path) -> list[str]:
    return [x.strip() for x in path.read_text(encoding="utf-8-sig").splitlines() if x.strip()]


def count(rule: rl.Rule, lines: list[str]) -> int:
    return sum(len(rule.finditer(x)) for x in lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("data", type=Path)
    ap.add_argument("--md", type=Path, help="結果を Markdown の表で書く")
    ap.add_argument("--keep-cue", action="append", default=[], help="完成側の枚を発話に戻す（例 09:3）")
    ap.add_argument("--exclude-cue", action="append", default=[], help="完成側の枚を明示的に除外する（例 09:3）")
    a = ap.parse_args()

    cases = []
    try:
        keep, exclude = cue_overrides(a.keep_cue), cue_overrides(a.exclude_cue)
        for d in sorted(p for p in a.data.iterdir() if p.is_dir()):
            tel = d / f"{d.name}_完成テロップ.txt"
            if tel.exists() and (d / "Main_cam.txt").exists():
                case = d.name[:2]
                cases.append((case, vrew_lines(d / "Main_cam.txt"),
                              final_lines(tel, keep.pop(case, set()), exclude.pop(case, set()))))
        if keep or exclude:
            raise ValueError(f"対象のサンプルがありません。{'、'.join(sorted(keep.keys() | exclude.keys()))}")
    except (ValueError, OSError) as e:
        ap.error(str(e))
    rules = [r for r in rl.load_rules() if r.rx is not None]
    head = "| id | mode | from | " + " | ".join(f"{c} 前→後" for c, _, _ in cases) + " | 合計 前→後 | 印 |"
    rows = [head, "|" + "---|" * (head.count("|") - 1)]
    flagged = []
    for r in rules:
        pairs = [(count(r, v), count(r, f)) for _, v, f in cases]
        before, after = sum(p[0] for p in pairs), sum(p[1] for p in pairs)
        if before == 0 and after == 0:
            continue
        mark = ""
        if r.mode == "auto" and before >= 3 and after >= before * 0.5:
            mark = "auto→残る"
        elif r.mode == "review" and before >= 5 and all(p[1] == 0 for p in pairs):
            mark = "auto候補"
        elif r.mode == "protect" and before >= 3 and after < before * 0.5:
            mark = "protect→消える"
        src = r.src.replace("|", "\\|")[:28]
        rows.append(f"| {r.id} | {r.mode} | `{src}` | " + " | ".join(f"{b}→{f}" for b, f in pairs)
                    + f" | {before}→{after} | {mark} |")
        if mark:
            flagged.append(rows[-1])
    text = "\n".join(rows)
    print(f"案件: {', '.join(c for c, _, _ in cases)}（編集前の行 {[len(v) for _, v, _ in cases]}、完成テロップの行 {[len(f) for _, _, f in cases]}）")
    print("\n".join([head, *flagged]) if flagged else "印の付いたルールはありません")
    if a.md:
        a.md.write_text(text + "\n", encoding="utf-8")
        print(f"→ {a.md}（当たりのあったルール {len(rows) - 2} 件）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
