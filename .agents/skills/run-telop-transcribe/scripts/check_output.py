#!/usr/bin/env python3
"""SRT と XML の構造、本文、改行、開始・終了時刻、話者のトラックを検査する。

使い方:
  python3 check_output.py work/<案件ID>/telop/export
  python3 check_output.py DIR/export --telops DIR/telops.json --offset-sec 0
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import unicodedata
from collections import defaultdict
from collections.abc import Callable
from itertools import zip_longest
from pathlib import Path

from export_telops import output_name
from telop_files import FPS, Cue, read_srt, read_xml

RULES = Path(__file__).resolve().parent.parent / "rules"
FrameItem = tuple[int, int, tuple[str, ...]]


def width(text: str) -> float:
    return sum(1 if unicodedata.east_asian_width(c) in "FWA" else 0.5 for c in text)


def load_output(path: Path, reader: Callable[..., list[Cue]], ng: list[str]) -> list[Cue]:
    try:
        return reader(path, strict=True)
    except (OSError, ValueError) as e:
        ng.append(str(e))
        return []


def inspect_srt(path: Path, cues: list[Cue], ng: list[str], warn: list[str], layout: dict) -> None:
    previous_end = 0.0
    for n, cue in enumerate(cues, 1):
        label = f"{path.name} {n} 枚目"
        if n > 1:
            gap = cue.start - previous_end
            if gap < -0.0005:
                ng.append(f"{label}: 前のテロップと重なっています")
            elif 0.0005 < gap < 2 / FPS - 0.0005:
                warn.append(f"{label}: 前のテロップとの間が 2 フレーム未満です（{gap * 1000:.0f}ms）")
        previous_end = cue.end
        for t in (cue.start, cue.end):
            f = t * FPS
            if abs(f - round(f)) * 1000 / FPS > 1.0:
                warn.append(f"{label}: {t:.3f} 秒がフレームの境目からずれています")
            elif math.floor(f + 1e-6) != round(f):
                warn.append(f"{label}: 切り捨て時に {t:.3f} 秒が前のフレームになります")
        if any(re.search(r"[、。　]", line) for line in cue.lines):
            ng.append(f"{label}: 句読点または全角スペースがあります")
        if len(cue.lines) > layout["lines_max"]:
            warn.append(f"{label}: {len(cue.lines)} 行あります")
        hard = layout["line_chars_hard_max"]
        if any(width(line) > hard for line in cue.lines):
            warn.append(f"{label}: 1行が {hard} 字を超えています「{' / '.join(cue.lines)}」")


def frames(cue: Cue) -> FrameItem:
    return round(cue.start * FPS), round(cue.end * FPS), cue.lines


def xml_text(item: FrameItem) -> FrameItem:
    start, end, lines = item
    return start, end, tuple(line.replace("&", "＆") for line in lines)


def compare(label: str, seen: list, expected: list, ng: list[str]) -> None:
    if len(seen) != len(expected):
        ng.append(f"{label}: 件数が {len(seen)} 件です（期待値 {len(expected)} 件）")
    for n, (actual, target) in enumerate(zip_longest(seen, expected), 1):
        if actual != target:
            ng.append(f"{label} {n} 件目: 本文・改行・時刻・トラックのいずれかが一致しません"
                      f"（実際 {actual}、期待 {target}）")
            return


def check(export_dir: Path, data: dict | None, name: str | None, offset: float, rules_dir: Path) -> int:
    layout = json.loads((rules_dir / "layout.json").read_text(encoding="utf-8"))
    speakers = json.loads((rules_dir / "speakers.json").read_text(encoding="utf-8"))["speakers"]
    tracks_by_suffix = defaultdict(set)
    for s in speakers.values():
        tracks_by_suffix[s["srt_suffix"]].add(s["track"])

    if name is None:
        if data is not None:
            name = output_name(data)
        else:
            xmls = sorted(export_dir.glob("*.xml"))
            if len(xmls) != 1:
                raise ValueError(f"{export_dir} に XML が {len(xmls)} 個あります。確認する名前を --name で指定してください")
            name = xmls[0].stem

    ng: list[str] = []
    warn: list[str] = []
    srt = export_dir / f"{name}.srt"
    whole = load_output(srt, read_srt, ng)
    if not whole:
        ng.append(f"{srt.name}: テロップが 0 枚です")
    inspect_srt(srt, whole, ng, warn, layout)

    parts = {}
    for suffix in sorted(tracks_by_suffix):
        path = export_dir / f"{name}_{suffix}.srt"
        if path.exists():
            parts[suffix] = load_output(path, read_srt, ng)
            if not parts[suffix]:
                ng.append(f"{path.name}: テロップが 0 枚です")
            inspect_srt(path, parts[suffix], ng, warn, layout)
    srt_order = lambda cue: (cue.start, cue.end, cue.lines)
    compare("話者別 SRT の合計と全員分 SRT", sorted(srt_order(cue) for part in parts.values() for cue in part),
            [srt_order(cue) for cue in whole], ng)

    xml = load_output(export_dir / f"{name}.xml", read_xml, ng)
    compare("XML と全員分 SRT", sorted(map(frames, xml)), sorted(xml_text(frames(cue)) for cue in whole), ng)
    actual_xml = {frames(cue): cue.track for cue in xml}
    for suffix, cues in parts.items():
        for n, cue in enumerate(cues, 1):
            track = actual_xml.get(xml_text(frames(cue)))
            if track not in tracks_by_suffix[suffix]:
                ng.append(f"{name}_{suffix}.srt {n} 枚目: XML のトラック {track} が話者の指定と一致しません")

    if data is not None:
        shift = round(offset * data["fps"]["value"])
        expected_whole: list[FrameItem] = []
        expected_parts: dict[str, list[FrameItem]] = defaultdict(list)
        expected_xml = []
        for t in data["telops"]:
            entry = speakers[t["speaker"]]
            item = t["start_frame"] + shift, t["end_frame"] + shift, tuple(t["lines"])
            expected_whole.append(item)
            expected_parts[entry["srt_suffix"]].append(item)
            expected_xml.append((entry["track"], xml_text(item)))
        compare("全員分 SRT と telops.json", list(map(frames, whole)), expected_whole, ng)
        for suffix in sorted(parts.keys() | expected_parts.keys()):
            compare(f"{name}_{suffix}.srt と telops.json", list(map(frames, parts.get(suffix, []))),
                    expected_parts[suffix], ng)
        compare("XML と telops.json", sorted((cue.track, frames(cue)) for cue in xml), sorted(expected_xml), ng)

    for title, messages in (("NG", ng), ("注意", warn)):
        for message in messages[:10]:
            print(f"{title} {message}")
        if len(messages) > 10:
            print(f"{title} …ほか {len(messages) - 10} 件")
    part_counts = "、".join(f"{k} {len(v)}" for k, v in parts.items())
    tracks = "・".join(f"V{v}" for v in sorted({cue.track for cue in xml}))
    print(f"SRT {len(whole)} 枚（{part_counts}）、XML {len(xml)} クリップ（{tracks}）")
    print("結果: " + ("NG" if ng else "OK（ファイルの構造と出力間の整合を確認）"))
    return 1 if ng else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("export_dir", type=Path, help="export_telops.py の書き出し先（DIR/export）")
    ap.add_argument("--rules-dir", type=Path, default=RULES)
    ap.add_argument("--name", help="確認するファイル名（拡張子なし）")
    ap.add_argument("--telops", type=Path, help="照合に使う telops.json")
    ap.add_argument("--offset-sec", type=float, default=0.0, help="書き出し時に指定したオフセット")
    a = ap.parse_args()
    try:
        data = json.loads(a.telops.read_text(encoding="utf-8")) if a.telops else None
        return check(a.export_dir, data, a.name, a.offset_sec, a.rules_dir)
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as e:
        print(f"NG {e}", file=sys.stderr)
        print("結果: NG")
        return 2


if __name__ == "__main__":
    sys.exit(main())
