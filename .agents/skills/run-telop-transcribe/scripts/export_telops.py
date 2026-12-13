#!/usr/bin/env python3
"""telops.json を Premiere Pro で読み込める SRT と XML（FCP7 xmeml v4）に書き出す。

使い方:
  python3 export_telops.py DIR                       # 名前は素材のファイル名から付ける
  python3 export_telops.py DIR --name 25320_telop --offset-sec 0

書き出すもの（DIR/export/ の中）:
  <name>.srt             全員分（確かめる用）
  <name>_<話者>.srt      話者ごと（キャプショントラックは1本に1スタイルなので、話者ごとに読み込んで A01 / Z01 を当てる）
  <name>.xml             話者ごとのトラックに Text ジェネレーターを並べたシーケンス（V1 は空けておく。V2 主話者 / V3 合いの手）

時刻は telops.json のフレーム番号（29.97fps）から作る。--offset-sec を付けると全体をずらす（素材がタイムラインの途中から始まるとき）。
SRT のミリ秒は切り上げで書く（Premiere はミリ秒を前のフレームへ切り捨てて読むという報告がある。切り上げなら
切り捨てでも四捨五入でも同じフレームに戻る）。文字コードは UTF-8（BOM なし）が既定。化けたら --encoding で変える。
XML の注意（Premiere 2026 で確かめられている制約）: root に <bin> を置かない / 非 ASCII のファイルパスを書かない /
Text ジェネレーターは &amp; をそのまま表示するので「&」は全角「＆」に置き換える。
"""
from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory

from rules_lib import saved_rules
from telop_files import (FPS, FPS_DENOMINATOR, FPS_NUMERATOR, TIMEBASE, XML_NTSC,
                         check_export_directory, check_generated_file, output_name,
                         validate_frame_rate, xml_display_text)


ENCODINGS = {"utf-8": "utf-8", "utf-8-bom": "utf-8-sig", "utf-16": "utf-16"}  # utf-16 は BOM 付きになる


def srt_time(frame: int, num: int = FPS_DENOMINATOR, den: int = FPS_NUMERATOR) -> str:
    """フレーム番号を SRT の時刻にする。ミリ秒は切り上げ（1 フレーム目は 33.37ms → 034）。"""
    ms = (frame * num * 1000 + den - 1) // den
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(telops: list[dict], path: Path, encoding: str) -> int:
    blocks = [f"{n}\n{srt_time(t['start_frame'])} --> {srt_time(t['end_frame'])}\n" + "\n".join(t["lines"]) + "\n"
              for n, t in enumerate(telops, 1)]
    path.write_text("\n".join(blocks), encoding=ENCODINGS[encoding])
    return len(blocks)


def esc(s: str) -> str:
    return xml_display_text(s).replace("<", "&lt;").replace(">", "&gt;")


RATE = f"<rate><timebase>{TIMEBASE}</timebase><ntsc>{XML_NTSC}</ntsc></rate>"


def text_item(n: int, t: dict, style: dict, color: list[int]) -> str:
    frame = style["frame"]
    x = style["xml_text"]
    cx, cy = x["center_px"]
    oh, ov = (cx - frame["width"] / 2) / frame["width"], (cy - frame["height"] / 2) / frame["height"]
    size = round(x["size_px_1080"] * 486 / 1080)
    body = "&#13;".join(esc(line) for line in t["lines"])  # 2行テロップは CR で改行
    dur = t["end_frame"] - t["start_frame"]
    a, r, g, b = color
    return f"""					<generatoritem id="clipitem-{n}">
						<name>{esc(" ".join(t["lines"]))}</name>
						<enabled>TRUE</enabled>
						<duration>{dur}</duration>
						{RATE}
						<start>{t["start_frame"]}</start>
						<end>{t["end_frame"]}</end>
						<in>0</in>
						<out>{dur}</out>
						<anamorphic>FALSE</anamorphic>
						<alphatype>straight</alphatype>
						<effect>
							<name>Text</name>
							<effectid>Text</effectid>
							<effectcategory>Text</effectcategory>
							<effecttype>generator</effecttype>
							<mediatype>video</mediatype>
							<parameter><parameterid>str</parameterid><name>Text</name><value>{body}</value></parameter>
							<parameter><parameterid>fontsize</parameterid><name>Size</name><value>{size}</value></parameter>
							<parameter><parameterid>fontname</parameterid><name>Font</name><value>{esc(x["font"])}</value></parameter>
							<parameter><parameterid>alignment</parameterid><name>Alignment</name><value>2</value></parameter>
							<parameter><parameterid>fontcolor</parameterid><name>Font Color</name><value><alpha>{a}</alpha><red>{r}</red><green>{g}</green><blue>{b}</blue></value></parameter>
							<parameter><parameterid>origin</parameterid><name>Origin</name><value><horiz>{oh:.6f}</horiz><vert>{ov:.6f}</vert></value></parameter>
						</effect>
					</generatoritem>"""


def write_xml(telops: list[dict], path: Path, name: str, style: dict, colors: dict[int, list[int]]) -> None:
    max_track = max([t["track"] for t in telops] + [2])
    tracks = []
    n = 0
    for v in range(1, max_track + 1):  # 空のトラックも書く（V 番号をテンプレートとそろえるため）
        items = []
        for t in (t for t in telops if t["track"] == v):
            n += 1
            items.append(text_item(n, t, style, colors.get(v, [255, 255, 255, 255])))
        tracks.append("\t\t\t\t<track>\n" + "\n".join(items) + ("\n" if items else "")
                      + "\t\t\t\t\t<enabled>TRUE</enabled>\n\t\t\t\t\t<locked>FALSE</locked>\n\t\t\t\t</track>")
    w, h = style["frame"]["width"], style["frame"]["height"]
    total = max((t["end_frame"] for t in telops), default=0)
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE xmeml>
<xmeml version="4">
	<sequence id="sequence-1">
		<duration>{total}</duration>
		{RATE}
		<name>{esc(name)}</name>
		<media>
			<video>
				<format>
					<samplecharacteristics>
						{RATE}
						<width>{w}</width>
						<height>{h}</height>
						<anamorphic>FALSE</anamorphic>
						<pixelaspectratio>square</pixelaspectratio>
						<fielddominance>none</fielddominance>
						<colordepth>24</colordepth>
					</samplecharacteristics>
				</format>
{chr(10).join(tracks)}
			</video>
		</media>
		<timecode>
			{RATE}
			<string>00:00:00:00</string>
			<frame>0</frame>
			<displayformat>NDF</displayformat>
		</timecode>
	</sequence>
</xmeml>
"""
    path.write_text(xml, encoding="utf-8")
    ET.parse(path)  # 壊れた XML を書いていないか確かめる


def track_colors(style: dict, speakers: dict) -> dict[int, list[int]]:
    colors = {}
    for kind in style["kinds"].values():
        # 旧スナップショットにはトラックを直接指定した色もある。
        track = speakers.get(kind.get("speaker"), {}).get("track", kind.get("track"))
        if track and kind.get("xml_color"):
            colors[track] = kind["xml_color"]
    return colors


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dir", type=Path, help="telops.json があるフォルダ")
    ap.add_argument("--name", help="書き出すファイル名（拡張子なし）。省略時は <素材名>_telop")
    ap.add_argument("--offset-sec", type=float, default=0.0, help="全体をこの秒数だけ後ろへずらす")
    ap.add_argument("--encoding", choices=list(ENCODINGS), default="utf-8",
                    help="SRT の文字コード。既定は BOM なし UTF-8。Premiere で化けたら utf-8-bom、それでも化けたら utf-16")
    ap.add_argument("--bom", action="store_true", help="--encoding utf-8-bom と同じ（前の版との互換）")
    ap.add_argument("--rules-dir", type=Path, help="使用する規則（既定: DIR/rules_snapshot があれば使う）")
    a = ap.parse_args()
    enc = "utf-8-bom" if a.bom else a.encoding
    if a.name is not None and (not a.name.strip() or a.name in {".", ".."} or any(c in a.name for c in "/\\:\x00")):
        ap.error("--name には拡張子を除いたファイル名を指定してください。パスは使えません。")

    src = a.dir / "telops.json"
    if not src.exists():
        print(f"{src} がありません。先に compose_telops.py を実行してください。", file=sys.stderr)
        return 2
    rules = a.rules_dir or saved_rules(a.dir)
    try:
        data = json.loads(src.read_text(encoding="utf-8"))
        validate_frame_rate(data.get("fps"))
        style = json.loads((rules / "styles.json").read_text(encoding="utf-8"))
        speakers = json.loads((rules / "speakers.json").read_text(encoding="utf-8"))["speakers"]
        shift = round(a.offset_sec * FPS)
    except (OSError, ValueError, KeyError, OverflowError) as exc:
        print(f"書き出しエラー {exc}", file=sys.stderr)
        return 2
    telops = data["telops"]
    if any(t["start_frame"] + shift < 0 for t in telops):
        print("--offset-sec を適用するとテロップの開始時刻が負になります。", file=sys.stderr)
        return 2
    for t in telops:
        t["start_frame"] += shift
        t["end_frame"] += shift
    colors = track_colors(style, speakers)
    name = a.name or output_name(data)
    out = a.dir / "export"
    parts = {suffix: [] for suffix in dict.fromkeys(s["srt_suffix"] for s in speakers.values())}
    for telop in telops:
        suffix = speakers.get(telop["speaker"], speakers["unknown"])["srt_suffix"]
        parts[suffix].append(telop)
    srts = {f"{name}.srt": telops, **{f"{name}_{suffix}.srt": items for suffix, items in parts.items()}}
    xml = f"{name}.xml"
    try:
        check_export_directory(out)
        for filename in (*srts, xml):
            if any(char in filename for char in "/\\:\x00"):
                raise ValueError(f"書き出し名にパスは使えません。{filename}")
            check_generated_file(out / filename)
        out.mkdir(exist_ok=True)
        with TemporaryDirectory(prefix=".テロップ_", dir=out) as directory:
            staged = Path(directory)
            msgs = []
            for filename, items in srts.items():
                if items or filename == f"{name}.srt":
                    n = write_srt(items, staged / filename, enc)
                    msgs.append(f"{filename}（{n} 枚）")
            write_xml(telops, staged / xml, name, style, colors)
            msgs.append(f"{xml}（V2〜V{max([t['track'] for t in telops] + [2])}）")
            for filename in (*srts, xml):
                if (staged / filename).exists():
                    (staged / filename).replace(out / filename)
                else:
                    (out / filename).unlink(missing_ok=True)
    except (OSError, ValueError, ET.ParseError) as exc:
        print(f"書き出しエラー {exc}", file=sys.stderr)
        return 2
    print(f"書き出し先 {out}: " + "、".join(msgs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
