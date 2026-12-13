"""表示ボックスから組版と出力検査で使う共通の上限を求める。"""
from __future__ import annotations

import json
import math
import unicodedata
from pathlib import Path

from telop_files import validate_frame_rate

AUTO_WRAP_MODEL = "budoux-ja-0.10.5"
WRAP_MODEL_FILE = Path(__file__).resolve().parents[1] / "assets" / "budoux" / "ja-0.10.5.json"
KINSOKU_KEYS = ("no_line_start", "no_line_end", "inseparable", "number_chars", "number_prefix", "number_units")


def width(text: str) -> float:
    return sum(1 if unicodedata.east_asian_width(c) in "FWA" else 0.5 for c in text)


def number(value: object, name: str) -> float:
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} は正の数を指定してください")
    return value


def load_layout(rules_dir: Path) -> dict:
    layout = json.loads((rules_dir / "layout.json").read_text(encoding="utf-8"))
    validate_frame_rate(layout.get("fps"))
    if "auto_wrap_model" in layout:
        if layout["auto_wrap_model"] != AUTO_WRAP_MODEL:
            raise ValueError(f"layout.json auto_wrap_model は {AUTO_WRAP_MODEL} を指定してください")
        if not WRAP_MODEL_FILE.is_file():
            raise ValueError(f"自動改行モデルがありません。{WRAP_MODEL_FILE}")
    styles_path = rules_dir / "styles.json"
    styles = json.loads(styles_path.read_text(encoding="utf-8")) if styles_path.exists() else {}
    text = styles.get("xml_text", {})
    # 表示ボックスを持たない旧規則のスナップショットは、その案件で使った上限を保つ。
    box_keys = ("box_width_ratio", "box_height_ratio", "line_height_em")
    if not any(key in text for key in box_keys):
        target = number(layout.get("line_chars_max"), "layout.json line_chars_max")
        hard = number(layout.get("line_chars_hard_max"), "layout.json line_chars_hard_max")
        if target > hard:
            raise ValueError("layout.json line_chars_max > line_chars_hard_max")
        return layout
    width_ratio, height_ratio, line_height = (number(text.get(key), f"styles.json xml_text.{key}")
                                             for key in box_keys)
    if max(width_ratio, height_ratio) > 1:
        raise ValueError("styles.json のボックス幅・高さの比率は 1 以下にしてください")
    frame = styles.get("frame", {})
    frame_width = number(frame.get("width"), "styles.json frame.width")
    frame_height = number(frame.get("height"), "styles.json frame.height")
    font_size = number(text.get("size_px_1080"), "styles.json xml_text.size_px_1080") * frame_height / 1080
    box_width, box_height = frame_width * width_ratio, frame_height * height_ratio
    columns = math.floor(box_width / font_size)
    rows = math.floor(box_height / (font_size * line_height))
    if min(columns, rows) < 1:
        raise ValueError("表示ボックスに全角1字・1行が収まりません。ボックス寸法と文字サイズを確認してください")
    max_lines = layout["lines_max"]
    if type(max_lines) is not int or not 1 <= max_lines <= 2:
        raise ValueError("layout.json lines_max は 1 または 2 を指定してください")
    hard = min(columns, number(layout.get("line_chars_hard_max", columns), "layout.json line_chars_hard_max"))
    if hard < 1:
        raise ValueError("layout.json line_chars_hard_max は全角1字以上を指定してください")
    target = min(hard, number(layout["line_chars_max"], "layout.json line_chars_max"))
    max_lines = min(rows, max_lines)
    layout.update(line_chars_hard_max=hard, line_chars_max=target, lines_max=max_lines,
                  join_phrase_chars=min(hard, layout["join_phrase_chars"]),
                  line_min_chars=min(hard, layout["line_min_chars"]),
                  two_line_chars_max=min(2 * hard, layout["two_line_chars_max"]))
    layout["display_fit"] = {"width_px": box_width, "height_px": box_height, "font_px": font_size,
                             "line_height_px": font_size * line_height,
                             "line_chars_max": hard, "lines_max": max_lines}
    return layout
