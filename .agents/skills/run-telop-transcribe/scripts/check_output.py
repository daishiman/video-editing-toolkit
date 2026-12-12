#!/usr/bin/env python3
"""export_telops.py が書いた SRT と XML を検査する（Premiere に渡す前の最後の確認）。

使い方:
  python3 check_output.py work/<案件ID>/telop/export

NG（終了コード 1）:
  SRT: 番号・時刻の形が崩れている / 開始 >= 終了 / 同じファイルの中で時刻が重なる / 句読点・全角スペースが残る /
       空行が 2 つ以上続く（Premiere はそこで読み込みをやめる）
  XML: 読めない / xmeml v4 でない / root に <bin> がある / 非 ASCII のファイルパス / 同じトラックでクリップが重なる /
       本文に「&」がある（Premiere の Text ジェネレーターは &amp; をそのまま表示する）
  SRT と XML の枚数・本文が食い違う、話者ごとの SRT の合計が全員分と合わない
注意: 1行が line_chars_hard_max を超える / 3行以上 / 時刻が 29.97fps のフレームからずれる /
      ミリ秒を切り捨てて読むと前のフレームになる（Premiere の読み方。export_telops.py は切り上げで書く）/
      テロップの間が 0 より大きく 2 フレーム未満（ちらついて見える。つなぐか 2 フレーム以上空ける）
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
RULES = HERE.parent / "rules"
TIME = re.compile(r"^(\d{2}):(\d{2}):(\d{2}),(\d{3}) --> (\d{2}):(\d{2}):(\d{2}),(\d{3})$")
FPS = 30000 / 1001


def width(s: str) -> float:
    return sum(1 if unicodedata.east_asian_width(c) in "FWA" else 0.5 for c in s)


def read_text(path: Path) -> str:
    """export_telops.py --encoding のどれで書いたものでも読む（UTF-16 は BOM で見分ける）。"""
    raw = path.read_bytes()
    return raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")


def read_srt(path: Path, ng: list, warn: list, hard: float) -> list[tuple[float, float, list[str]]]:
    text = read_text(path).replace("\r\n", "\n")
    if re.search(r"\n[ \t]*\n[ \t]*\n", text.strip()):
        ng.append(f"{path.name}: 空行が 2 つ以上続く所がある（Premiere はそこで読み込みをやめる）")
    out = []
    for n, block in enumerate([b for b in re.split(r"\n\s*\n", text.strip()) if b.strip()], 1):
        lines = block.splitlines()
        if len(lines) < 3 or lines[0].strip() != str(n) or not (m := TIME.match(lines[1].strip())):
            ng.append(f"{path.name} {n} 枚目: 番号・時刻の形が崩れている {lines[:2]}")
            continue
        g = [int(x) for x in m.groups()]
        s = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000
        e = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000
        body = lines[2:]
        if s >= e:
            ng.append(f"{path.name} {n}: 開始 >= 終了")
        if out and s < out[-1][1] - 0.0005:
            ng.append(f"{path.name} {n}: 前のテロップと重なる（{out[-1][1]:.3f} > {s:.3f}）")
        elif out and 0.0005 < s - out[-1][1] < 2 / FPS - 0.0005:
            warn.append(f"{path.name} {n}: 前のテロップとの間が 2 フレーム未満（{(s - out[-1][1]) * 1000:.0f}ms）")
        for t in (s, e):
            f = t * FPS
            if abs(f - round(f)) * 1000 / FPS > 1.0:
                warn.append(f"{path.name} {n}: {t:.3f} 秒がフレームの境目からずれる")
            elif math.floor(f + 1e-6) != round(f):
                warn.append(f"{path.name} {n}: {t:.3f} 秒は切り捨てで読むと {round(f) - 1} フレームになる（ミリ秒を切り上げて書く）")
        joined = "".join(body)
        if re.search(r"[、。　]", joined):
            ng.append(f"{path.name} {n}: 句読点・全角スペース「{joined}」")
        if len(body) > 2:
            warn.append(f"{path.name} {n}: {len(body)} 行")
        if any(width(b) > hard for b in body):
            warn.append(f"{path.name} {n}: 1行が {hard} 字を超える「{' / '.join(body)}」")
        out.append((s, e, body))
    return out


def read_xml(path: Path, ng: list) -> list[tuple[int, int, int, str]]:
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as e:
        ng.append(f"{path.name}: XML として読めない（{e}）")
        return []
    if root.tag != "xmeml" or root.get("version") != "4":
        ng.append(f"{path.name}: root が <xmeml version=\"4\"> ではない")
    if root.find("bin") is not None:
        ng.append(f"{path.name}: root に <bin> がある（Premiere が黙って読み込みに失敗する）")
    for p in root.iter("pathurl"):
        if not (p.text or "").isascii():
            ng.append(f"{path.name}: 非 ASCII のファイルパス {p.text}")
    rate = root.find("sequence/rate")
    if rate is None or rate.findtext("timebase") != "30" or rate.findtext("ntsc") != "TRUE":
        ng.append(f"{path.name}: シーケンスが 30 / NTSC（29.97fps）ではない")
    items = []
    for v, track in enumerate(root.iterfind("sequence/media/video/track"), 1):
        prev_end = -1
        for g in track.iterfind("generatoritem"):
            s, e = int(g.findtext("start")), int(g.findtext("end"))
            body = next((p.findtext("value") or "" for p in g.iter("parameter") if p.findtext("parameterid") == "str"), "")
            if "&" in body:
                ng.append(f"{path.name} V{v}: 本文に & がある「{body}」")
            if s >= e:
                ng.append(f"{path.name} V{v}: 開始 >= 終了（{s} {e}）")
            if s < prev_end:
                ng.append(f"{path.name} V{v}: クリップが重なる（{prev_end} > {s}）「{body}」")
            prev_end = e
            items.append((v, s, e, body))
    return items


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("export_dir", type=Path, help="export_telops.py の書き出し先（DIR/export）")
    ap.add_argument("--rules-dir", type=Path, default=RULES)
    a = ap.parse_args()

    layout = json.loads((a.rules_dir / "layout.json").read_text(encoding="utf-8"))
    suffixes = {s["srt_suffix"] for s in json.loads((a.rules_dir / "speakers.json").read_text(encoding="utf-8"))["speakers"].values()}
    ng: list[str] = []
    warn: list[str] = []
    xmls = sorted(a.export_dir.glob("*.xml"))
    if len(xmls) != 1:
        print(f"{a.export_dir} に XML が {len(xmls)} 個あります（1 個のはず）", file=sys.stderr)
        return 2
    name = xmls[0].stem
    whole = read_srt(a.export_dir / f"{name}.srt", ng, warn, layout["line_chars_hard_max"])
    per = {sx: read_srt(p, ng, warn, layout["line_chars_hard_max"])
           for sx in suffixes if (p := a.export_dir / f"{name}_{sx}.srt").exists()}
    items = read_xml(xmls[0], ng)

    if sum(len(v) for v in per.values()) != len(whole):
        ng.append(f"話者ごとの SRT の合計 {sum(len(v) for v in per.values())} 枚が全員分 {len(whole)} 枚と合わない")
    if len(items) != len(whole):
        ng.append(f"XML のクリップ {len(items)} 個が SRT {len(whole)} 枚と合わない")
    srt_bodies = sorted((round(s * FPS), "\n".join(b)) for s, _, b in whole)
    xml_bodies = sorted((s, body.replace("\r", "\n")) for _, s, _, body in items)
    diff = [(x, y) for x, y in zip(srt_bodies, xml_bodies) if x[1] != y[1].replace("＆", "&") or abs(x[0] - y[0]) > 1]
    if diff:
        ng.append(f"SRT と XML で時刻か本文が違うテロップが {len(diff)} 枚（最初: {diff[0]}）")

    for title, msgs in (("NG", ng), ("注意", warn)):
        for m in msgs[:10]:
            print(f"{title} {m}")
        if len(msgs) > 10:
            print(f"{title} …ほか {len(msgs) - 10} 件")
    tracks = sorted({v for v, *_ in items})
    print(f"SRT {len(whole)} 枚（" + "、".join(f"{k} {len(v)}" for k, v in sorted(per.items())) + f"）、XML {len(items)} クリップ（V{tracks}）")
    print("結果: " + ("NG" if ng else "OK（Premiere で読み込めます。手順は references/premiere-import.md）"))
    return 1 if ng else 0


if __name__ == "__main__":
    sys.exit(main())
