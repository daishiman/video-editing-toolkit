"""生成・比較・学習で使う、時刻付きのテロップの読み取り。"""
from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

TIMEBASE = 30
FPS_NUMERATOR = TIMEBASE * 1000
FPS_DENOMINATOR = 1001
FPS = FPS_NUMERATOR / FPS_DENOMINATOR
XML_NTSC = "TRUE"
TXT_TIME = re.compile(r"^\[(\d+):(\d+\.\d+) - (\d+):(\d+\.\d+)\][ \t　]+(.+)$")
SRT_TIME = re.compile(r"^(\d{2,}):(\d{2}):(\d{2}),(\d{3})[ \t]+-->[ \t]+(\d{2,}):(\d{2}):(\d{2}),(\d{3})$")


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    lines: tuple[str, ...]
    track: int | None = None


def validate_frame_rate(rate: object) -> None:
    """組版・SRT・XML が使う 29.97 fps の契約を確認する。旧 JSON の小数丸めは許容する。"""
    value = rate.get("value") if isinstance(rate, dict) else None
    if not (type(value) in (int, float) and math.isclose(value, FPS, rel_tol=0, abs_tol=1e-7)
            and rate.get("timebase") == TIMEBASE and rate.get("ntsc") is True):
        raise ValueError("fps は 29.97（timebase: 30、ntsc: true）を指定してください")


def rounded_frame_seconds(frame: int) -> float:
    """一覧の表示用に、フレーム時刻をミリ秒単位で四捨五入する。"""
    milliseconds = (frame * FPS_DENOMINATOR * 1000 + FPS_NUMERATOR // 2) // FPS_NUMERATOR
    return milliseconds / 1000


def output_name(data: dict) -> str:
    return f"{Path((data.get('source') or {}).get('path') or 'telop').stem}_telop"


def check_generated_file(path: Path) -> None:
    if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink > 1)):
        raise ValueError(f"書き込み先が通常のファイルではありません。{path}")


def check_export_directory(out: Path) -> None:
    if out.is_symlink() or out.resolve().parent != out.parent.resolve() or (out.exists() and not out.is_dir()):
        raise ValueError(f"書き出し先を通常のフォルダーにしてください。{out}")


def xml_display_text(text: str) -> str:
    """Premiere の Text ジェネレーターで表示する本文にそろえる。"""
    return text.replace("&", "＆")


def source_end_frame(source: dict | None, fps: float = FPS) -> int | None:
    """実際に読み取った音声区間を、字幕が終端を超えないフレームに換算する。"""
    if not isinstance(source, dict):
        return None
    duration = source.get("audio_duration_sec")
    if duration is None:
        duration = source.get("duration")  # 旧版の部分文字起こし
    return math.floor((source.get("start", 0) + duration) * fps + 1e-9) if duration is not None else None


def cue_text(cue: Cue) -> str:
    """比較用に、表示の改行と空白を除いた本文を返す。"""
    return "".join("".join(cue.lines).split())


def channel_kinds(cues: list[Cue]) -> list[str]:
    """チャンネルの完成TXTに現れる装飾候補を、表示時刻と本文の手がかりから分ける。"""
    kinds = ["dialogue"] * len(cues)
    texts = [cue_text(cue) for cue in cues]
    durations = [cue.end - cue.start for cue in cues]
    chapter = [text.rsplit("/", 1)[-1] for text in texts]
    long_headers = {i for i, cue in enumerate(cues) if durations[i] > 20 and any(
        cue.start <= other.start < cue.end and durations[j] <= 20 and texts[j] != texts[i]
        for j, other in enumerate(cues)
    )}
    titles = {chapter[i] for i in long_headers}
    headers = long_headers | {i for i, cue in enumerate(cues) if 3 < durations[i] <= 20 and texts[i] in titles and any(
        cue.start <= other.start < cue.end and texts[j] != texts[i] for j, other in enumerate(cues)
    )}
    # 番号だけでは発話と区別できないため、近接する連番を要点の候補にする。
    points = [(i, ord(text[0])) for i, text in enumerate(texts)
              if text and "①" <= text[0] <= "⑳" and durations[i] <= 7]
    numbered = {i for (a, x), (b, y) in zip(points, points[1:])
                if y == x + 1 and 0 <= cues[b].start - cues[a].end <= 45 for i in (a, b)}
    for i, cue in enumerate(cues):
        if i in headers:
            kinds[i] = "header"
        elif durations[i] <= 3:
            starting = {chapter[j] for j in headers if abs(cues[j].start - cue.end) <= .04}
            if texts[i] == "おまけ" or texts[i] in starting:
                kinds[i] = "door"
            elif texts[i] in titles and starting:
                kinds[i] = "header"
        if kinds[i] == "dialogue" and i in numbered:
            kinds[i] = "point"
    if cues and cues[0].start <= 1:
        for i, (left, right) in enumerate(zip(cues, cues[1:])):
            gap = right.start - left.end
            if left.end > 15 or (abs(gap) > .15 and i == 0):
                break
            # 単独の冒頭発話と区別し、切れ目なく連なる複数枚のあとに空白がある場合だけ候補にする。
            if i >= 1 and right.start >= 15 and gap >= 3:
                kinds[:i + 1] = ["highlight"] * (i + 1)
                break
            if abs(gap) > .15:
                break
    return kinds


def select_cue_kinds(kinds: list[str], keep: set[int], exclude: set[int]) -> list[str]:
    """完成側の1始まりの枚番号で装飾候補を訂正する。"""
    if keep & exclude or any(not 1 <= n <= len(kinds) for n in keep | exclude):
        raise ValueError("完成側の枚番号を1から枚数までの範囲で指定し、残す枚と除外する枚を重複させないでください")
    return ["dialogue" if n in keep else "manual" if n in exclude else kind
            for n, kind in enumerate(kinds, 1)]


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
    return parse_srt(read_text(path), path.name, strict=strict)


def parse_srt(text: str, name: str, *, strict: bool = False) -> list[Cue]:
    data = text.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    if strict and re.search(r"\n[ \t]*\n[ \t]*\n", data):
        raise ValueError(f"{name}: 空行が 2 行以上続いています")
    cues = []
    for n, block in enumerate((b for b in re.split(r"\n[ \t]*\n\s*", data) if b.strip()), 1):
        lines = block.splitlines()
        m = SRT_TIME.fullmatch(lines[1].strip()) if len(lines) > 1 else None
        if len(lines) < 3 or not lines[0].strip().isdigit() or not m or (strict and lines[0].strip() != str(n)):
            raise ValueError(f"{name} {n} 枚目: 番号・時刻・本文の形が崩れています")
        h1, m1, s1, ms1, h2, m2, s2, ms2 = map(int, m.groups())
        start, end = h1 * 3600 + m1 * 60 + s1 + ms1 / 1000, h2 * 3600 + m2 * 60 + s2 + ms2 / 1000
        if max(m1, s1, m2, s2) >= 60 or end <= start:
            raise ValueError(f"{name} {n} 枚目: 開始・終了時刻が不正です")
        if any(not line.strip() for line in lines[2:]):
            raise ValueError(f"{name} {n} 枚目: 本文に空の行があります")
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
    if sequence.findtext("rate/timebase") != str(TIMEBASE) or sequence.findtext("rate/ntsc") != XML_NTSC:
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
