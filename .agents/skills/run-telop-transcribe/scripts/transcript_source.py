"""素材のパスをそろえ、作業フォルダーから校正元の文字起こしを読む。"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import unicodedata
from pathlib import Path

INFO = ".素材情報.json"


def name_key(value: str) -> str:
    return unicodedata.normalize("NFC", value).casefold()


def path_key(path: Path) -> str:
    """旧版と同じ方法でパスを識別用の文字列にする。"""
    return os.path.normcase(str(path.resolve()))


def path_id(path: Path) -> str:
    return hashlib.sha256(path_key(path).encode()).hexdigest()


def source_path(path: Path) -> Path:
    """macOS では大小文字・Unicode表記違いを実際の名前にそろえる。"""
    path = path.resolve()
    if sys.platform != "darwin" or not path.exists():
        return path
    parent = Path(path.anchor)
    try:
        for part in path.parts[1:]:
            names = {entry.name for entry in parent.iterdir()}
            if part not in names:
                match = next((name for name in names if name_key(name) == name_key(part)
                              and (parent / name).samefile(parent / part)), None)
                part = match or part
            parent /= part
    except OSError:
        return path
    return parent


def source_id(path: Path) -> str:
    return path_id(source_path(path))


def same_source(first: Path, second: Path) -> bool:
    if path_key(first) == path_key(second):
        return True
    try:
        return first.samefile(second)
    except OSError:
        return False


def recorded_path(source: dict | str | None) -> Path | None:
    value = source.get("path") if isinstance(source, dict) else source
    return Path(value) if isinstance(value, str) and value else None


def source_range(source: dict | str | None) -> tuple[float, float | None]:
    if not isinstance(source, dict):
        return 0.0, None
    duration = source.get("duration")
    return float(source.get("start") or 0), float(duration) if duration else None


def read_proofread_record(work: Path) -> dict:
    path = work / "proofread.json"
    return read_record(path) if path.is_file() else {}


def read_record(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"記録の形式が不正です。{path}")
    return data


def read_material_info(directory: Path) -> dict:
    path = directory / INFO
    if path.is_symlink():
        raise ValueError(f"素材情報がリンクです。{path}")
    return read_record(path) if path.exists() else {}


def matches_source(record: tuple[str | None, Path | None], *sources: Path) -> bool:
    identity, path = record
    if path is not None:
        return any(same_source(path, source) for source in sources)
    return identity is None or any(identity == path_id(source) for source in sources)


def check_work_source(work: Path, current: Path | None, expected: Path | None = None) -> None:
    if expected is not None:
        if current is None:
            raise ValueError(f"文字起こしに素材パスがありません。{work}")
        if not same_source(current, expected):
            raise ValueError(f"指定された素材と文字起こしの素材が異なります。{work}")
    info = read_material_info(work)
    if info:
        sources = () if current is None else (current, source_path(current), expected or current)
        if not matches_source((info.get("素材ID"), recorded_path(info.get("素材パス"))), *sources):
            raise ValueError(f"作業フォルダーの素材情報と文字起こしの素材が異なります。{work}")


def work_transcript_path(work: Path, proofread: dict | None = None) -> Path:
    """移設した作業では手元の文字起こしを使い、無いときは記録に戻る。"""
    path = work / "transcript.json"
    if path.exists():
        return path
    if proofread is None:
        proofread = read_proofread_record(work)
    if original := proofread.get("transcript"):
        return Path(original)
    return path


def read_work_transcript(work: Path, *, check_proofread: bool = True, expected: Path | None = None) -> dict:
    proofread = read_proofread_record(work) if check_proofread else {}
    path = work_transcript_path(work, proofread if check_proofread else None)
    transcript = read_record(path)
    current = transcript.get("source")
    actual = recorded_path(current)
    check_work_source(work, actual, expected)
    if check_proofread:
        recorded = proofread.get("source")
        if recorded_media := recorded_path(recorded):
            if actual is None or not same_source(recorded_media, actual):
                raise ValueError(f"校正記録と文字起こしの素材が異なります。{path}")
            if isinstance(recorded, dict) and source_range(recorded) != source_range(current):
                raise ValueError(f"校正記録と文字起こしの範囲が異なります。{path}")
    return transcript
