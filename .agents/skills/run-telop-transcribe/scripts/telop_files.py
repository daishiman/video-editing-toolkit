"""生成・比較・学習で使う、時刻付きのテロップの読み取り。"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

FPS = 30000 / 1001
TXT_TIME = re.compile(r"^\[(\d+):(\d+\.\d+) - (\d+):(\d+\.\d+)\][ \t　]+(.+)$")
SRT_TIME = re.compile(r"^(\d{2,}):(\d{2}):(\d{2}),(\d{3})[ \t]+-->[ \t]+(\d{2,}):(\d{2}):(\d{2}),(\d{3})$")


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    lines: tuple[str, ...]
    track: int | None = None


def read_text(path: Path) -> str:
    raw = path.read_bytes()
    encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    return raw.decode(encoding)


def has_txt_timestamps(text: str) -> bool:
    return bool(re.search(r"^\s*\[\d+:", text, re.MULTILINE))


def read_txt(path: Path, skip_headings: bool) -> list[Cue]:
    cues = []
    for n, line in enumerate(read_text(path).splitlines(), 1):
        if not line.strip():
            continue
        m = TXT_TIME.fullmatch(line.strip())
        if not m:
            raise ValueError(f"{path.name} {n} 行目: [分:秒 - 分:秒] 本文 の形ではありません")
        start, end = int(m[1]) * 60 + float(m[2]), int(m[3]) * 60 + float(m[4])
        # 完成TXTは丸めて記録するため、同じ時刻になった行も本文の比較に使う。
        if start > end:
            raise ValueError(f"{path.name} {n} 行目: 終了時刻が開始時刻より前です")
        if not skip_headings or end - start <= 20:
            cues.append(Cue(start, end, tuple(re.split(r"[ 　]+", m[5]))))
    return cues


def read_srt(path: Path, *, strict: bool = False) -> list[Cue]:
    data = read_text(path).replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    if strict and re.search(r"\n[ \t]*\n[ \t]*\n", data):
        raise ValueError(f"{path.name}: 空行が 2 行以上続いています")
    cues = []
    for n, block in enumerate((b for b in re.split(r"\n[ \t]*\n\s*", data) if b.strip()), 1):
        lines = block.splitlines()
        m = SRT_TIME.fullmatch(lines[1].strip()) if len(lines) > 1 else None
        if len(lines) < 3 or not lines[0].strip().isdigit() or not m or (strict and lines[0].strip() != str(n)):
            raise ValueError(f"{path.name} {n} 枚目: 番号・時刻・本文の形が崩れています")
        h1, m1, s1, ms1, h2, m2, s2, ms2 = map(int, m.groups())
        start, end = h1 * 3600 + m1 * 60 + s1 + ms1 / 1000, h2 * 3600 + m2 * 60 + s2 + ms2 / 1000
        if max(m1, s1, m2, s2) >= 60 or end <= start:
            raise ValueError(f"{path.name} {n} 枚目: 開始・終了時刻が不正です")
        if any(not line.strip() for line in lines[2:]):
            raise ValueError(f"{path.name} {n} 枚目: 本文に空の行があります")
        cues.append(Cue(start, end, tuple(lines[2:])))
    return cues


def read_xml(path: Path, *, strict: bool = False) -> list[Cue]:
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as e:
        raise ValueError(f"{path.name}: XML として読めません（{e}）") from e
    if root.tag != "xmeml" or root.get("version") != "4":
        raise ValueError(f"{path.name}: <xmeml version=\"4\"> 形式が必要です")
    if strict and root.find("bin") is not None:
        raise ValueError(f"{path.name}: root に <bin> があります")
    if strict and any(not (p.text or "").isascii() for p in root.iter("pathurl")):
        raise ValueError(f"{path.name}: 非 ASCII のファイルパスが含まれています")
    sequences = root.findall("sequence")
    if len(sequences) != 1:
        raise ValueError(f"{path.name}: 直下にシーケンスが 1 個必要です")
    sequence = sequences[0]
    if sequence.findtext("rate/timebase") != "30" or sequence.findtext("rate/ntsc") != "TRUE":
        raise ValueError(f"{path.name}: シーケンスが 29.97fps ではありません")
    cues = []
    for track, elem in enumerate(sequence.iterfind("media/video/track"), 1):
        previous_end = -1
        for n, item in enumerate(elem.iterfind("generatoritem"), 1):
            label = f"{path.name} V{track} の {n} クリップ目"
            text = next((p.findtext("value") for p in item.iter("parameter") if p.findtext("parameterid") == "str"), None)
            lines = tuple(text.replace("\r\n", "\n").replace("\r", "\n").split("\n")) if text else ()
            if not lines or any(not line.strip() for line in lines) or (strict and "&" in text):
                raise ValueError(f"{label}: Text ジェネレーター本文が不正です")
            try:
                start, end = int(item.findtext("start", "")), int(item.findtext("end", ""))
            except ValueError as e:
                raise ValueError(f"{label}: 開始・終了のフレーム番号が不正です") from e
            if start < 0 or end <= start or (strict and start < previous_end):
                raise ValueError(f"{label}: 開始・終了フレームが逆転または重複しています")
            previous_end = end
            cues.append(Cue(start / FPS, end / FPS, lines, track))
    return cues


def read_cues(path: Path, *, skip_headings: bool = False) -> list[Cue]:
    suffix = path.suffix.lower()
    if suffix == ".txt":
        cues = read_txt(path, skip_headings)
    elif suffix == ".srt":
        cues = read_srt(path)
    elif suffix == ".xml":
        cues = sorted(read_xml(path), key=lambda cue: (cue.start, cue.end, cue.track))
    else:
        raise ValueError(f"{path.name}: 時刻付きTXT、SRT、XML に対応しています")
    if not cues:
        raise ValueError(f"{path.name}: 比較・学習に使えるテロップがありません")
    return cues
