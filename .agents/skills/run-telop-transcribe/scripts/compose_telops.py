#!/usr/bin/env python3
"""校正済みの本文（proofread.tsv）に文字ごとの時刻を対応づけ、テロップ（1枚 1〜2 行）に組み立てる。

使い方:
  python3 compose_telops.py DIR             # proofread.tsv を使う
  python3 compose_telops.py DIR --draft     # 校正前の draft.tsv で試しに組む

読むもの: proofread.tsv（または draft.tsv）、proofread.json（transcript.json の場所）、transcript.json、
          layout.json、speakers.json（既定は DIR/rules_snapshot 内）
書き出すもの:
  telops.json   テロップごとの話者・トラック・スタイル・開始/終了（秒とフレーム）・行・元の id・印
  telops.txt    `[mm:ss.cc - mm:ss.cc] 1行目 2行目` の形（完成テロップと同じ形。空白が改行）

組み立ての手順:
  1. 行ごとに元の区間の文字を difflib で照合して、校正後の1文字ずつに時刻を付ける
     （語を隣の行へ移す場合は隣接区間の未照合部分を使い、照合できない文字は前後から補う）
  2. 「｜」で分けた部分ごとに、空白で句に分け、長い句は score_break で割る
     （禁則の位置＝layout.json の kinsoku では割らない）。空白は「行を分けてよい所」で、
     合わせて join_phrase_chars 以下の短い句どうしは 1 行にまとめる。「↵」は同じ枚の改行に使う
  3. 行を順に 2 行ずつ組んでテロップにする（group の条件。書き起こしの行をまたぐのは短い行だけ）。
     29.97fps のフレームにそろえ、次の発話の開始までの範囲で表示を伸ばす
"""
from __future__ import annotations

import argparse
import bisect
import difflib
import hashlib
import json
import math
import statistics as st
import re
import sys
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rules_lib as rl  # noqa: E402
from layout_settings import AUTO_WRAP_MODEL, KINSOKU_KEYS, WRAP_MODEL_FILE, load_layout, width  # noqa: E402
from telop_files import FPS, parse_srt, rounded_frame_seconds, source_end_frame  # noqa: E402
from transcript_source import read_work_transcript  # noqa: E402

LAYOUT_REFERENCE = "組版参照.txt"
WRAP_REFERENCE = "改行参照.srt"


class LayoutPastSource(ValueError):
    """校正順に並べたテロップが素材の表示可能なフレームに収まらない。"""


def fmt(t: float) -> str:
    m, s = divmod(max(t, 0.0), 60)
    return f"{int(m):02d}:{s:05.2f}"


def key(c: str) -> str:
    """照合に使う文字。空白と記号は照合しない（校正で増減するため）。"""
    c = unicodedata.normalize("NFKC", c)
    return c if c.strip() and unicodedata.category(c[0])[0] not in "PZS" else ""


def is_kata(c: str) -> bool:
    return "ァ" <= c <= "ヺ" or c == "ー"


def char_type(c: str) -> str:
    """H=ひらがな、K=カタカナ、C=漢字、A=英数字、O=そのほか。"""
    if "ぁ" <= c <= "ゖ":
        return "H"
    if is_kata(c):
        return "K"
    if "一" <= c <= "鿿" or c in "々〆":
        return "C"
    return "A" if c.isascii() and c.isalnum() or c.isdigit() else "O"


# score_break が使う語の一覧。辞書を使わず、話し言葉のテロップでよく出る形だけを並べる。
# 割ると読みにくい助動詞・語尾（左右にまたがったら最低点）
AUX_WORDS = ("ない", "なかった", "なくて", "ます", "ました", "ません", "です", "でした", "たい", "たく",
             "てる", "てた", "ている", "ってる", "った", "って", "んです", "んだ", "れる", "れた", "られる",
             "せる", "させる", "だろう", "じゃない", "ちゃう", "ちゃった",
             # 決まった言い回し（ここで割ると、行の頭に語の残りだけが来る）
             "ような", "ように", "ようだ", "という", "っていう", "について", "として", "にとって", "によって",
             # よく出るのに、ひらがなだけなので途中で割られやすい語
             "もう", "ところ", "ありがとう", "もらう", "もらっ", "ください", "いただ")
# left がこれで終わると文節の終わり（強い）。長いものを先に書く必要はない（endswith で見る）
END_GOOD = ("は", "が", "を", "に", "へ", "で", "と", "も", "や", "ね", "よ", "から", "まで", "より", "けど",
            "ので", "のに", "ても", "でも", "たら", "なら", "ながら", "ます", "です", "ました", "でした",
            "けれど", "ですが", "ますが", "って", "て")
# left がこれで終わると文節の終わりのことが多い（弱い。連体形の「な」「の」や過去の「た」）
END_WEAK = ("の", "な", "た", "だ", "し", "か", "ば")
# right がこれで始まると、助詞や助動詞が行の頭に来る
RIGHT_BAD = re.compile(r"(?:は(?!い|っき)|が(?!ん)|を|に|へ|の|も(?!う|し|っと|ちろん)|って|とか|という"
                       r"|けど|から|まで|より|ので|のに|など|だけ|しか|ほど|くらい|ぐらい|みたい)")
# て・で の後にこれが来たら補助動詞（なって / しまう）。行の頭に置かない
HOJO = re.compile(r"(?:しまう|しまっ|しまい|いく|いっ|いける|くる|くれ|もらう|もらっ|あげ|おく|おい|みる|みた|ほしい)")
SENTENCE_END = ("です", "でした", "ます", "ました", "ません", "でしょう", "ください")
SENTENCE_TAIL = re.compile(r"(?:が|けど|から|ので|のに|し(?!かし)|か|よ|ね|と)")
# 漢字の直後でも、ここから始まる語なら行の頭に置いてよい（接続詞・副詞・指示語など）
RIGHT_OK = re.compile(r"(?:これ|それ|あれ|この|その|あの|ここ|そこ|すごく|ちょっと|やっぱり|やはり|もう|まだ"
                      r"|でも|だから|なので|つまり|ただ|まず|もし|どう|なぜ|なんで|いま|みんな|すごい|すぐ|いい|いつ|いろ|いや)")


def load_kinsoku(cfg: dict) -> dict[str, set[str]]:
    """layout.json の kinsoku を文字の集合にする（説明の *_jlreq と $comment は読まない）。"""
    return {k: set(cfg["kinsoku"][k]) for k in KINSOKU_KEYS}


def number_boundary(a: str, b: str, kin: dict[str, set[str]]) -> bool:
    """数値の内部や、接頭記号・単位との境界かを返す。"""
    return ((a.isdigit() or a in kin["number_chars"])
            and (b.isdigit() or b in kin["number_chars"] or b in kin["number_units"])
            or a in kin["number_prefix"] and b.isdigit())


def can_break(left: str, right: str, kin: dict[str, set[str]]) -> bool:
    """絶対に割らない位置（禁則と、文字の種類だけで決まる語の途中）。kin は load_kinsoku() の戻り値。"""
    a, b = left[-1], right[0]
    if "\u200d" in (a, b) or unicodedata.category(b)[0] == "M" or b in "ﾞﾟ":
        return False
    if b in kin["no_line_start"] or a in kin["no_line_end"]:
        return False
    if a == b and a in kin["inseparable"]:  # …… / ——
        return False
    if number_boundary(a, b, kin):  # 3,000万円 / 60代 / 100% / ¥100
        return False
    if is_kata(a) and is_kata(b):  # カタカナ語
        return False
    if a.isascii() and a.isalnum() and b.isascii() and b.isalnum():  # 英単語
        return False
    return True


def score_break(left: str, right: str) -> float:
    """left と right の間で改行するときの「自然さ」の点数。大きいほど良い切れ目。

    left は改行の前（その行の最後まで）、right は改行の後ろ（残り全部）。
    can_break() で禁止された位置は呼ばれない。行の長さのつり合いは呼び出し側が別に減点するので、
    ここでは日本語としての切れ目の良し悪しだけを返す。目安は -3〜+3、1 以上が「自然な切れ目」。

    考え方（字幕の改行の研究と BudouX を、辞書なしで近似したもの）:
      +2  left が助詞・接続助詞・文末の形で終わる（文節の終わり）
      +1  ひらがなの後に漢字・カタカナ・英数字が来る（次の文節の頭になりやすい）
      -2  漢字の熟語の途中、送りがなの前、right が助詞で始まる
      -3  「ない」「ます」などの助動詞を真ん中で割る（買い戻せな / い実家）
    """
    a, b = left[-1], right[0]
    if not RIGHT_OK.match(right) and any(left.endswith(w[:k]) and right.startswith(w[k:]) for w in AUX_WORDS for k in range(1, len(w))):
        return -3.0
    s = 0.0
    if left.endswith(END_GOOD):
        s += 2
    elif left.endswith(END_WEAK):
        s += 1
    if RIGHT_BAD.match(right) or (left.endswith(("て", "で")) and HOJO.match(right)):
        s -= 2
    ta, tb = char_type(a), char_type(b)
    if ta == "H" and tb in "CKA":
        s += 1
    elif ta == "C" and tb == "C":
        s -= 2
    elif ta == "C" and tb == "H" and not RIGHT_OK.match(right):
        s -= 2  # 送りがな・活用語尾の前（買い戻 / せない）
    return max(-3.0, min(3.0, s))


def sentence_end(left: str, right: str) -> bool:
    return left.endswith(SENTENCE_END) and not SENTENCE_TAIL.match(right)


def best_break(phrase: str, cfg: dict, right_max: float, target: float,
               min_score: float = -math.inf) -> int | None:
    """左右の幅と禁則を満たす切れ目を、自然さと行の幅のつり合いで選ぶ。"""
    best: tuple[float, int] | None = None
    for k in range(1, len(phrase)):
        left, right = phrase[:k], phrase[k:]
        left_width, right_width = width(left), width(right)
        if left_width > cfg["line_chars_max"] or right_width > right_max:
            continue
        if min(left_width, right_width) < cfg["line_min_chars"] or not can_break(left, right, cfg["_kinsoku"]):
            continue
        naturalness = score_break(left, right)
        if naturalness < min_score:
            continue
        score = naturalness - cfg["break_balance_weight"] * abs(left_width - target)
        if best is None or score > best[0]:
            best = (score, k)
    return best[1] if best is not None else None


def split_phrase(phrase: str, cfg: dict) -> list[str]:
    """1句を1行 line_chars_max 以下の行に割る。"""
    lmax, hard = cfg["line_chars_max"], cfg["line_chars_hard_max"]
    w = width(phrase)
    if w <= lmax:
        return [phrase]
    n = math.ceil(w / lmax)
    cut = best_break(phrase, cfg, lmax * (n - 1) + (hard - lmax), w / n)
    if w <= hard and (cut is None or score_break(phrase[:cut], phrase[cut:]) < cfg["good_break_score"]):
        return [phrase]  # 少しはみ出すだけで良い切れ目が無いなら割らない（09 には 17〜19 字の行もある）
    if cut is None:  # 割れる位置が無い（長いカタカナ語など）。幅で機械的に割る
        k = next(i for i in range(1, len(phrase) + 1) if width(phrase[:i]) > lmax) - 1
        cut = max(k, 1)
    return [phrase[:cut]] + split_phrase(phrase[cut:], cfg)


def align_times(rows: list[dict], segs: list[dict]) -> list[list[list[tuple[float, float]]]]:
    """rows[i] の各部分の各文字に (開始, 終了) を付ける。戻り値は [行][部分][文字]。"""
    raw: list[tuple[str, float, float]] = []
    seg_range: dict[str, tuple[int, int]] = {}
    for s in segs:
        a = len(raw)
        raw += [(k, c[1], c[2]) for c in s["chars"] if (k := key(c[0]))]
        seg_range[str(s["id"])] = (a, len(raw))
    seg_by_id = {str(s["id"]): s for s in segs}
    ids = [str(s["id"]) for s in segs]
    pos = {sid: n for n, sid in enumerate(ids)}
    texts_by_id = {r["id"]: [part.text for part in r["parts"]] for r in rows}
    chars_by_id = {
        sid: [(pi, ci, k) for pi, text in enumerate(texts) for ci, ch in enumerate(text) if (k := key(ch))]
        for sid, texts in texts_by_id.items()
    }
    raw_keys = [c[0] for c in raw]

    def matches_in(lo: int, hi: int, chars: list[tuple[int, int, str]],
                   offset: int = 0) -> list[tuple[int, int, int]]:
        if lo >= hi or not chars:
            return []
        matcher = difflib.SequenceMatcher(None, raw_keys[lo:hi], [c[2] for c in chars], autojunk=False)
        return [(lo + a, offset + b, size) for a, b, size in matcher.get_matching_blocks() if size]

    # 各区間で校正後も使う文字を先に確保する。隣の行に移した語は、その前後から探せる。
    local_by_id = {}
    borrow_bounds = {}
    for sid, (lo, hi) in seg_range.items():
        local = local_by_id[sid] = matches_in(lo, hi, chars_by_id.get(sid, []))
        borrow_bounds[sid] = (local[0][0], local[-1][0] + local[-1][2]) if local else (hi, lo)
    ptr = 0
    out = []
    for r in rows:
        sid = r["id"]
        flat = chars_by_id[sid]
        times: list[list[tuple[float, float] | None]] = [[None] * len(text) for text in texts_by_id[sid]]
        n = pos.get(sid)
        if n is not None and flat:
            lo = max(ptr, borrow_bounds[ids[n - 1]][1] if n else seg_range[sid][0])
            hi = borrow_bounds[ids[n + 1]][0] if n + 1 < len(ids) else seg_range[sid][1]
            local = local_by_id[sid]
            if local:
                raw_start, text_start, _ = local[0]
                raw_last, text_last, size = local[-1]
                text_end = text_last + size
                matches = (matches_in(lo, raw_start, flat[:text_start]) + local
                           + matches_in(raw_last + size, hi, flat[text_end:], text_end))
            else:
                matches = matches_in(lo, hi, flat)
            for a, b, size in matches:
                for j in range(size):
                    pi, ci, _ = flat[b + j]
                    times[pi][ci] = raw[a + j][1:]
            if matches:
                a, _, size = matches[-1]
                ptr = a + size
        seg = seg_by_id.get(sid)
        out.append(fill_gaps(times, seg))
    return out


def fill_gaps(times: list[list], seg: dict | None) -> list[list[tuple[float, float]]]:
    """照合できなかった文字の時刻を、行の中の前後の文字（無ければ区間の開始・終了）から補う。"""
    flat = [t for p in times for t in p]
    n = len(flat)
    known = [i for i, t in enumerate(flat) if t is not None]
    s0 = seg["start"] if seg else (flat[known[0]][0] if known else 0.0)
    s1 = seg["end"] if seg else (flat[known[-1]][1] if known else s0)
    for i in range(n):
        if flat[i] is not None:
            continue
        j = bisect.bisect(known, i)
        prev_t = flat[known[j - 1]][1] if j > 0 else s0
        next_t = flat[known[j]][0] if j < len(known) else s1
        prev_i = known[j - 1] if j > 0 else -1
        next_i = known[j] if j < len(known) else n
        frac0 = (i - prev_i - 1) / (next_i - prev_i - 1)
        frac1 = (i - prev_i) / (next_i - prev_i - 1)
        span = max(next_t - prev_t, 0.0)
        flat[i] = (prev_t + span * frac0, prev_t + span * frac1)
    res, k = [], 0
    for part in times:
        res.append(flat[k:k + len(part)])
        k += len(part)
    return res


def build_lines(text: str, cfg: dict) -> list[tuple[int, int, int]]:
    """部分の本文を行に分ける。戻り値は (開始位置, 終了位置, 句の番号)。行の本文は空白を除いて使う。

    空白は「行を分けてよい所」。空白をまたいでも、合わせて join_phrase_chars 以下なら 1 行にまとめる
    （校正で短い句に空白を入れすぎても、細切れのテロップにならない。完成版は 1 行の中央値が 11 字）。
    """
    lines: list[tuple[int, int, int]] = []
    pos = 0
    for pn, phrase in enumerate(text.split(" ")):
        if phrase:
            for piece in split_phrase(phrase, cfg):
                end = pos + len(piece)
                if lines and lines[-1][2] != pn and width(text[lines[-1][0]:end].replace(" ", "")) <= cfg["join_phrase_chars"]:
                    lines[-1] = (lines[-1][0], end, pn)
                else:
                    lines.append((pos, end, pn))
                pos = end
        pos += 1  # 空白の分
    return lines


def fit_pages(text: str, times: list[tuple[float, float]], cfg: dict) -> list[list[tuple[int, int, int]]]:
    """幅から枚送りが必要な発話を、文節と息継ぎを見て末尾から組む。"""
    offsets, timings, spaces = [], [], set()
    for i, char in enumerate(text):
        if char == " ":
            spaces.add(len(offsets))
        else:
            offsets.append(i)
            timings.append(times[i])
    body = text.replace(" ", "")
    end = len(body)
    hard, target = cfg["line_chars_hard_max"], cfg["line_chars_max"]
    widths, quality, stops = [0.0], {end: 0.0}, []
    phrases = phrase_boundaries(body) if cfg.get("auto_wrap_model") == AUTO_WRAP_MODEL else set()
    for i, char in enumerate(body):
        widths.append(widths[-1] + width(char))
        if i and can_break(body[:i], body[i:], cfg["_kinsoku"]):
            left, right = body[:i], body[i:]
            pause = max(0., timings[i][0] - timings[i - 1][1])
            quality[i] = (0.5 * score_break(left, right) + 1.5 * (i in phrases) + 1.5 * sentence_end(left, right)
                          + 2.5 * (i in spaces) + 4 * min(pause, .5))
            # 疑問・感嘆の終わりや長い無音は枚で区切る。
            if pause > cfg["gap_fill_max_sec"] or body[i - 1] in "？！?!":
                stops.append(i)
    stops.append(end)
    stop_set = set(stops)
    cuts = [0, *sorted(quality)]
    line_ends = {}
    for n, start in enumerate(cuts[:-1]):
        stop = stops[bisect.bisect_right(stops, start)]
        lo = n + 1
        hi = min(bisect.bisect_right(cuts, stop),
                 bisect.bisect_right(cuts, bisect.bisect_right(widths, widths[start] + hard) - 1))
        # 禁則でこれ以上割れない単語は一続きの行に残し、幅超過の注意で示す。
        line_ends[start] = cuts[lo:max(hi, lo + 1)]

    def line_cost(a: int, b: int) -> float:
        w = widths[b] - widths[a]
        return (0.12 * max(0., w - target) + max(0., cfg["line_min_chars"] - w)
                + 3 * max(0., w - hard))

    best_cost, pages = {end: 0.0}, {}
    for start in reversed(cuts[:-1]):
        best = math.inf
        for middle in line_ends[start]:
            following = (line_ends.get(middle, []) if cfg["lines_max"] == 2 and middle not in stop_set
                         and widths[middle] - widths[start] <= hard else [])
            for last in (middle, *following):
                duration = timings[last - 1][1] - timings[start][0]
                if last != middle and (duration > cfg["duration_split_sec"] or widths[last] - widths[middle] > hard):
                    continue
                available = timings[last][0] - timings[start][0] if last not in stop_set else duration
                page_cost = (6 + 3 * max(0., cfg["duration_min_sec"] - available)
                             + 0.25 * max(0., widths[last] - widths[start] - cfg["two_line_chars_max"]))
                page_cut = 0.0 if last == end else 1.5 - min(5., quality[last])
                wrap_cost = 0.0 if last == middle else (1.4 - 0.6 * quality[middle] + line_cost(middle, last)
                            + .05 * abs(2 * widths[middle] - widths[start] - widths[last]))
                cost = page_cost + page_cut + line_cost(start, middle) + wrap_cost + best_cost[last]
                if cost < best:
                    best = cost
                    pages[start] = (middle, last)
        best_cost[start] = best

    result = []
    start = 0
    while start < end:
        middle, last = pages[start]
        page = [(offsets[start], offsets[middle - 1] + 1, 0)]
        if last != middle:
            page.append((offsets[middle], offsets[last - 1] + 1, 0))
        result.append(page)
        start = last
    return result


def group(items: list[dict], cfg: dict) -> list[list[dict]]:
    """行を前から順に、次の行と組めるなら 2 行のテロップにする。

    items は動画の頭からの全部の行（話者 sp・部分 part・句の番号 pn・幅 w・開始 s・終了 e）。組む条件:
      - 「↵」で指定した同じ枚の行は組む。「｜」の前後は組まない
      - 自動で組むのは同じ話者で、合わせた表示が duration_split_sec 以下、間が gap_fill_max_sec 以下
      - 質問や感嘆の終わりは次の文と組まない
      - 同じ部分（書き起こしの 1 行の同じ話者）なら、長い句を割った 2 行か、合計 two_line_chars_max 以下
      - 部分をまたぐなら、前の行が pair_short_line_chars 未満で、合計 two_line_chars_max 以下、
        間が gap_fill_max_sec 以下（書き起こしの行の境目は、完成版では 8 割が枚の切れ目なので、短い行だけ）
    """
    def pair(x: dict, y: dict) -> bool:
        if x["break_after"] or y["break_before"]:
            return False
        if x["explicit"] or y["explicit"]:
            return x["part"] == y["part"]
        if x["part"] != y["part"] and x["id"] == y["id"]:
            return False  # 「｜」は同じ話者でも次のテロップを始める
        if (x["sp"] != y["sp"] or y["e"] - x["s"] > cfg["duration_split_sec"]
                or y["s"] - x["e"] > cfg["gap_fill_max_sec"] or x["text"].endswith(("？", "！", "?", "!"))):
            return False
        if x["part"] == y["part"]:
            return x["pn"] == y["pn"] or x["w"] + y["w"] <= cfg["two_line_chars_max"]
        return x["w"] < cfg["pair_short_line_chars"] and x["w"] + y["w"] <= cfg["two_line_chars_max"]

    telops, i = [], 0
    while i < len(items):
        n = 2 if cfg["lines_max"] == 2 and i + 1 < len(items) and pair(items[i], items[i + 1]) else 1
        telops.append(items[i:i + n])
        i += n
    return telops


def group_lines(items: list[dict], cfg: dict) -> list[str]:
    lines = [item["text"] for item in items]
    if len(items) != 2:
        return lines
    first, second = items
    if first["explicit"] or second["explicit"]:
        return lines
    kin = cfg["_kinsoku"]
    if first["part"] != second["part"]:
        # 認識区間をまたいだ数値と単位も、同じ枚の一行に収まるなら続けて見せる。
        text = "".join(lines)
        if number_boundary(lines[0][-1], lines[1][0], kin) and width(text) <= cfg["line_chars_hard_max"]:
            return [text]
        return lines
    if can_break(*lines, kin):
        return lines
    # 空白で分かれた句の境界も、同じ枚に組んだときは改行の禁則に従う。
    text = "".join(lines)
    cut = best_break(text, cfg, cfg["line_chars_max"], width(text) / 2, cfg["good_break_score"])
    return [text[:cut], text[cut:]] if cut is not None else lines


def line_spans(part: rl.ProofPart, times: list[tuple[float, float]], cfg: dict,
               *, reflow_wide: bool) -> tuple[list[tuple[int, int, int]], bool]:
    """行の範囲と、校正の改行位置をそのまま使うかを返す。"""
    if len(part.lines) == 1:
        return build_lines(part.text, cfg), False
    left, right = part.lines
    cut = len(left)
    requested = [(0, cut, 0), (cut, cut + len(right), 1)]
    hard = cfg["line_chars_hard_max"]
    if not reflow_wide or all(width(line.replace(" ", "")) <= hard for line in part.lines):
        return requested, True
    if "display_fit" in cfg and cfg["lines_max"] == 1:
        # 1行の設定では指定の改行を枚の境界にし、幅を超える行を個別に分ける。
        return [(a + start, a + end, pn)
                for a, b, _ in requested
                for page in fit_pages(part.text[a:b], times[a:b], cfg)
                for start, end, pn in page], False

    # 幅を超えた指定だけを組み直し、元の改行位置は空白と同じ手がかりにする。
    hinted = f"{left} {right}"
    spans = build_lines(hinted, cfg)
    lines = [hinted[start:end].replace(" ", "") for start, end, _ in spans]
    if (any(width(line) > hard for line in lines)
            or any(not can_break(a, b, cfg["_kinsoku"]) for a, b in zip(lines, lines[1:]))):
        return requested, True
    # 空白は候補を探すための手がかりなので、照合済みの文字位置に戻す。
    return [(start - (start > cut), end - (end > cut), pn) for start, end, pn in spans], False


def assemble_telops(rows: list[dict], times: list[list[list[tuple[float, float]]]], cfg: dict, speakers: dict,
                    *, reflow_wide: bool) -> tuple[list[dict], list[str]]:
    items = []
    reflowed_ids = []
    for r, rt in zip(rows, times):
        for pi, (part, ct) in enumerate(zip(r["parts"], rt)):
            spans, explicit = line_spans(part, ct, cfg, reflow_wide=reflow_wide)
            reflowed = len(part.lines) == 2 and not explicit
            if reflowed:
                reflowed_ids.append(r["id"])
            text = part.text
            hard = cfg["line_chars_hard_max"]
            capacity = cfg["lines_max"] * hard
            fitted = ("display_fit" in cfg and len(part.lines) == 1 and (
                any(width(phrase) > capacity for phrase in text.split(" "))
                or any(width(text[a:b].replace(" ", "")) > hard for a, b, _ in spans)
                or any(b == c and not can_break(text[a:b], text[c:d], cfg["_kinsoku"])
                       for (a, b, _), (c, d, _) in zip(spans, spans[1:]))
                or (cfg["lines_max"] == 1 and len(spans) > 1)))
            pages = fit_pages(text, ct, cfg) if fitted else [spans]
            for page in pages:
                for li, (a0, b0, pn) in enumerate(page):
                    line = text[a0:b0].replace(" ", "")
                    items.append({"sp": part.speaker, "part": (r["id"], pi), "pn": pn, "text": line, "w": width(line),
                                  "s": ct[a0][0], "e": ct[b0 - 1][1], "id": r["id"], "explicit": explicit,
                                  "break_before": li == 0 and (fitted or reflowed
                                                              or (r["layout"].break_before and pi == 0)),
                                  "break_after": li == len(page) - 1 and (fitted or reflowed or (
                                      r["layout"].break_after and pi == len(r["parts"]) - 1))})
    telops = []
    for g in group(items, cfg):
        sp = g[0]["sp"]
        info = speakers.get(sp, speakers["unknown"])
        telops.append({"speaker": sp, "track": info["track"], "style": info["style"],
                       "start": g[0]["s"], "end": g[-1]["e"], "lines": group_lines(g, cfg),
                       "ids": list(dict.fromkeys(x["id"] for x in g)),
                       "flags": ["speaker_unknown"] if sp == "unknown" else []})
    return telops, list(dict.fromkeys(reflowed_ids))


@dataclass(frozen=True)
class LayoutText:
    """校正の文字と時刻を、組版で使う空白抜きの同じ座標にそろえる。"""

    text: str
    times: list[tuple[float, float]]
    speakers: list[str]
    ids: list[str]
    spaces: set[int]
    locked: set[int]
    explicit: set[int]


def layout_text(rows: list[dict], times: list[list[list[tuple[float, float]]]]) -> LayoutText:
    chars, char_times, speakers, ids = [], [], [], []
    spaces, locked, explicit = set(), set(), set()
    for row, row_times in zip(rows, times):
        if row["layout"].break_before:
            locked.add(len(chars))
        for index, (part, part_times) in enumerate(zip(row["parts"], row_times)):
            start = len(chars)
            if index:
                locked.add(start)
            for char, timing in zip(part.text, part_times):
                if char == " ":
                    spaces.add(len(chars))
                else:
                    chars.append(char)
                    char_times.append(timing)
                    speakers.append(part.speaker)
                    ids.append(row["id"])
            if len(part.lines) == 2:
                explicit.update(range(start, len(chars)))
        if row["layout"].break_after:
            locked.add(len(chars))
    return LayoutText("".join(chars), char_times, speakers, ids, spaces, locked, explicit)


def match_reference(body: str, guide: list[str]) -> tuple[list[int], list[tuple[int, int, int | None]],
                                                           list[difflib.Match]]:
    """参照の本文を照合して、文字位置、参照各枚の範囲、一致区間を返す。"""
    positions, keys = [], []
    for i, char in enumerate(body):
        if normalized := key(char):
            positions.append(i)
            keys.append(normalized)
    guide_keys, ranges = [], []
    for line in guide:
        start = len(guide_keys)
        guide_keys.extend(k for char in line if (k := key(char)))
        if start < len(guide_keys):
            left, mark, _ = line.partition(rl.LINE_BREAK)
            cut = start + sum(bool(key(char)) for char in left) if mark else None
            ranges.append((start, len(guide_keys), cut))
    matcher = difflib.SequenceMatcher(None, guide_keys, keys, autojunk=False)
    return positions, ranges, matcher.get_matching_blocks()


def reference_interval(body: str, positions: list[int], start: int, end: int) -> tuple[int, int]:
    """照合に使った範囲を、末尾の約物を含む元の文字位置に戻す。"""
    first, last = positions[start], positions[end - 1] + 1
    while last < len(body) and body[last] in "？！!?）」』":
        last += 1
    return first, last


def reference_spans(body: str, guide: list[str]) -> list[tuple[int, int, int | None]]:
    """参照の各行を、正規化した文字が連続して一致する範囲に対応づける。"""
    positions, ranges, blocks = match_reference(body, guide)
    spans = []
    next_range = 0
    for start, target, size in blocks:
        end = start + size
        while next_range < len(ranges) and ranges[next_range][0] < end:
            lo, hi, cut = ranges[next_range]
            next_range += 1
            if not start <= lo < hi <= end:
                continue
            first, last = reference_interval(body, positions, target + lo - start, target + hi - start)
            row_break = positions[target + cut - start] if cut is not None and lo < cut < hi else None
            spans.append((first, last, row_break))
    return spans


def reviewed_wraps(body: str, guide: list[str]) -> tuple[list[int], set[tuple[int, int]]]:
    """確認済みの改行は前後の本文で照合し、確認済みの1行は枚の全文で照合する。"""
    positions, ranges, blocks = match_reference(body, guide)
    breaks, singles = [], set()
    first_block = 0
    for lo, hi, cut in ranges:
        anchor = lo if cut is None else cut
        while first_block < len(blocks):
            start, target, size = blocks[first_block]
            if start + size > anchor:
                break
            first_block += 1
        else:
            break
        end = start + size
        if cut is not None:
            left_context, right_context = min(4, cut - lo), min(4, hi - cut)
            if min(left_context, right_context) >= 2 and start <= cut - left_context and cut + right_context <= end:
                breaks.append(positions[target + cut - start])
        elif start <= lo < hi <= end:
            singles.add(reference_interval(body, positions, target + lo - start, target + hi - start))
    return breaks, singles


@lru_cache(maxsize=1)
def wrap_model() -> tuple[dict, int]:
    # BudouX の日本語モデル（Google LLC、Apache-2.0）。同梱モデルを固定して使う。
    model = json.loads(WRAP_MODEL_FILE.read_text(encoding="utf-8"))
    return model, sum(sum(group.values()) for group in model.values())


def phrase_boundaries(text: str) -> set[int]:
    model, total = wrap_model()
    # 各候補の前後にある1〜3文字の素性を、公開モデルの窓に合わせて加算する。
    windows = (("UW", 1, range(-3, 3)), ("BW", 2, range(-2, 1)), ("TW", 3, range(-3, 1)))
    features = [(model[f"{kind}{n}"], offset, length)
                for kind, length, offsets in windows for n, offset in enumerate(offsets, 1)]
    return {cut for cut in range(1, len(text))
            if 2 * sum(scores.get(text[cut + offset:cut + offset + length], 0)
                       for scores, offset, length in features
                       if 0 <= cut + offset <= len(text) - length) > total}


def valid_wrap(left: str, right: str, cfg: dict) -> bool:
    return (all(cfg["line_min_chars"] <= width(line) <= cfg["line_chars_hard_max"] for line in (left, right))
            and can_break(left, right, cfg["_kinsoku"]))


def automatic_wrap(lines: list[str], start: int, spaces: set[int], times: list[tuple[float, float]],
                   cfg: dict) -> list[str]:
    text = "".join(lines)
    old_cut = len(lines[0])
    boundaries = phrase_boundaries(text)

    def rank(cut: int, left: str, right: str) -> float:
        left_width, right_width = width(left), width(right)
        pause = min(max(0., times[start + cut][0] - times[start + cut - 1][1]), .5)
        naturalness = score_break(left, right)
        sentence = "display_fit" in cfg and sentence_end(left, right)
        # 文節、校正の空白、実際の間を優先し、幅と現在の改行位置も考慮する。
        return (0.5 * naturalness + 1.5 * (cut in boundaries) + (start + cut in spaces)
                + 6 * pause + 1.2 * (cut == old_cut) - 0.12 * abs(left_width - right_width)
                - 0.6 * max(0., max(left_width, right_width) - cfg["line_chars_max"])
                - 0.03 * (left_width - right_width) + 1.5 * sentence)

    best = rank(old_cut, *lines) if "display_fit" not in cfg or valid_wrap(*lines, cfg) else -math.inf
    for cut in range(1, len(text)):
        left, right = text[:cut], text[cut:]
        if valid_wrap(left, right, cfg) and (score := rank(cut, left, right)) > best:
            lines, best = [left, right], score
    return lines


def refine_wraps(telops: list[dict], layout: LayoutText, layout_guide: list[str],
                 wrap_guide: list[str], cfg: dict) -> tuple[int, int]:
    """既に決まった枚へ自動・確認済みの改行を反映する。表示フレームと本文はそのまま使う。"""
    body = layout.text
    cuts, singles = reviewed_wraps(body, wrap_guide) if wrap_guide else ([], set())
    marked_guide = any(rl.LINE_BREAK in line for line in layout_guide)
    manually_wrapped = ({cut for _, _, cut in reference_spans(body, layout_guide) if cut is not None}
                        if marked_guide else set())
    auto_count, reviewed_count = 0, 0
    start = 0
    for telop in telops:
        old = telop["lines"]
        text = "".join(old)
        end = start + len(text)
        old_cut = start + len(old[0]) if len(old) == 2 else None
        if old_cut in manually_wrapped or any(i in layout.explicit for i in range(start, end)):
            start = end
            continue
        known = cuts[bisect.bisect_right(cuts, start):bisect.bisect_left(cuts, end)]
        confirmed = None
        if len(known) == 1 and cfg["lines_max"] == 2:
            left, right = body[start:known[0]], body[known[0]:end]
            if valid_wrap(left, right, cfg):
                confirmed = [left, right]
        elif not known and (start, end) in singles and width(text) <= cfg["line_chars_hard_max"]:
            confirmed = [text]
        if confirmed is not None:
            telop["lines"] = confirmed
            reviewed_count += int(confirmed != old)
        elif cfg.get("auto_wrap_model") == AUTO_WRAP_MODEL and len(old) == 2:
            telop["lines"] = automatic_wrap(old, start, layout.spaces, layout.times, cfg)
            auto_count += int(telop["lines"] != old)
        if telop["lines"] != old:
            telop["flags"] = [flag for flag in telop["flags"] if flag != "wide"]
        start = end
    return auto_count, reviewed_count


def align_layout_reference(telops: list[dict], layout: LayoutText, cfg: dict, speakers: dict,
                           guide: list[str]) -> tuple[list[dict], int]:
    """参照に揃えられる区間だけ、前後の字幕も無理なく表示できるときに組み直す。"""
    body, char_times = layout.text, layout.times
    original = {}
    pos = 0
    for telop in telops:
        end = pos + len("".join(telop["lines"]))
        original[pos] = (end, telop)
        pos = end
    boundaries = sorted((*original, pos))
    boundary_set = set(boundaries)
    kin = cfg["_kinsoku"]

    def candidate(lo: int, hi: int, line_break: int | None = None) -> dict | None:
        if (hi - lo < 4 or len(set(layout.speakers[lo:hi])) != 1
                or any(i in layout.explicit for i in range(lo, hi))
                or any(i in layout.locked for i in range(lo + 1, hi))):
            return None
        if any(0 < at < len(body) and not can_break(body[:at], body[at:], kin) for at in (lo, hi)):
            return None
        text = body[lo:hi]
        limit = "line_chars_max" if line_break is None else "line_chars_hard_max"
        if width(text) > cfg["lines_max"] * cfg[limit]:
            return None
        lines = [body[lo:line_break], body[line_break:hi]] if line_break is not None else split_phrase(text, cfg)
        if (len(lines) > cfg["lines_max"] or any(width(line) > cfg["line_chars_hard_max"] for line in lines)
                or (len(lines) == 2 and not can_break(*lines, kin))):
            return None
        start, end = char_times[lo][0], char_times[hi - 1][1]
        display_end = end
        if hi < len(body) and char_times[hi][0] - end <= cfg["gap_fill_max_sec"]:
            display_end = char_times[hi][0]
        # 読む時間は推定表示区間で判定する。既存の幅・時間・速さの基準を使う。
        available = (round(display_end * FPS) - round(start * FPS)) / FPS
        if (available < cfg["duration_min_sec"] or end - start > cfg["duration_split_sec"]
                or width(text) > cfg["chars_per_sec_warn"] * available):
            return None
        speaker = layout.speakers[lo]
        info = speakers.get(speaker, speakers["unknown"])
        return {"speaker": speaker, "track": info["track"], "style": info["style"], "start": start, "end": end,
                "lines": lines, "ids": list(dict.fromkeys(layout.ids[lo:hi])),
                "flags": ["speaker_unknown"] if speaker == "unknown" else []}

    edges = {}
    for lo, hi, line_break in reference_spans(body, guide):
        if card := candidate(lo, hi, line_break):
            edges[lo] = (hi, card, line_break is not None)
    replacements: dict[int, tuple[int, list[tuple[int, int, dict]]]] = {}
    scores: dict[int, tuple[int, int, int]] = {}
    for start in sorted(edges):
        left = boundaries[bisect.bisect_right(boundaries, start) - 1]
        prefix = candidate(left, start) if left < start else None
        if left < start and prefix is None:
            continue
        pieces = [(left, start, prefix)] if prefix is not None else []
        cursor, new_boundaries, reference_count = start, 0, 0
        while cursor in edges:
            end, card, has_line_break = edges[cursor]
            existing = original.get(cursor)
            if existing and existing[0] == end:
                if has_line_break and card["lines"] != existing[1]["lines"]:
                    # 枚の範囲はそのままに、確認済みの行だけを反映する。
                    card = dict(existing[1], lines=card["lines"])
                    new_boundaries += 1
                else:
                    card = existing[1]
            pieces.append((cursor, end, card))
            new_boundaries += int(cursor not in boundary_set) + int(end not in boundary_set)
            reference_count += 1
            cursor = end
            right = boundaries[bisect.bisect_left(boundaries, end)]
            suffix = candidate(end, right) if end < right else None
            if end < right and suffix is None:
                continue
            # 参照の切れ目を多く活かせる区間を選び、同点なら前後の分割が少ない方を使う。
            priority = (new_boundaries, reference_count, -int(prefix is not None) - int(suffix is not None))
            if new_boundaries and (left not in scores or priority > scores[left]):
                scores[left] = priority
                replacements[left] = (right, pieces + ([(end, right, suffix)] if suffix is not None else []))

    result = []
    adjusted = 0
    cursor = 0
    while cursor < pos:
        if cursor not in replacements:
            cursor, card = original[cursor]
            result.append(card)
            continue
        cursor, pieces = replacements[cursor]
        for lo, _, card in pieces:
            result.append(card)
            if lo not in original or card is not original[lo][1]:
                adjusted += 1
    return result, adjusted


def finalize(telops: list[dict], cfg: dict, last_frame: int | None = None) -> None:
    """校正順で発話の開始をそろえ、次の発話と素材の終端までの範囲で表示を伸ばす。"""
    min_frames = math.ceil(cfg["duration_min_sec"] * FPS)
    previous = None
    for t in telops:
        natural_start = round(t["start"] * FPS)
        start = natural_start - 1 if natural_start == last_frame else natural_start
        if previous is not None and start <= previous:
            # 開始時刻が重なる枚は、校正順に1フレームずつ確保する。
            start = previous + 1
        if last_frame is not None and not 0 <= start < last_frame:
            ids = "、".join(t["ids"])
            raise LayoutPastSource(f"素材の終端までに表示できません（id {ids}）。枚の区切りと素材の長さを確認してください")
        if start != natural_start:
            t["flags"].append("frame_shift")
        t["start_frame"] = previous = start
    for n, t in enumerate(telops, 1):
        start = t["start_frame"]
        end = max(round(t["end"] * FPS), start + min_frames)
        if n < len(telops):
            next_start = telops[n]["start_frame"]
            if next_start - end <= cfg["gap_fill_max_sec"] * FPS:
                end = next_start
        if last_frame is not None:
            end = min(end, last_frame)
        t["n"] = n
        t["end_frame"] = end
        t["start"], t["end"] = rounded_frame_seconds(start), rounded_frame_seconds(end)
        dur = (end - start) / FPS
        chars = sum(width(x) for x in t["lines"])
        if end - start < min_frames:
            t["flags"].append("short")
        if dur > cfg["duration_split_sec"]:
            t["flags"].append("long")
        if dur > 0 and chars / dur > cfg["chars_per_sec_warn"]:
            t["flags"].append("fast")
        if any(width(x) > cfg["line_chars_hard_max"] for x in t["lines"]):
            t["flags"].append("wide")


def summarize(telops: list[dict], cfg: dict) -> str:
    lw = sorted(width(x) for t in telops for x in t["lines"])
    du = sorted(t["end"] - t["start"] for t in telops)
    q = lambda xs, p: xs[min(len(xs) - 1, int(len(xs) * p))] if xs else 0  # noqa: E731
    dist = {n: sum(1 for t in telops if len(t["lines"]) == n) for n in (1, 2, 3)}
    m = cfg["measured"]["all"]
    flags = {f: sum(f in t["flags"] for t in telops) for f in ("short", "frame_shift", "long", "fast", "wide")}
    return (f"テロップ {len(telops)} 枚（1行 {dist[1]} / 2行 {dist[2]}）  3本の実測: {m['dialogue_telops']} 枚 {m['lines_distribution']}\n"
            f"1行の文字数 p50 {q(lw, .5)} / p95 {q(lw, .95)} / 最大 {lw[-1] if lw else 0}  3本: {m['line_chars']}\n"
            f"表示時間 p50 {st.median(du) if du else 0:.2f} 秒 / 最短 {du[0] if du else 0:.2f} 秒  3本: {m['duration_sec']}\n"
            f"印: {flags}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dir", type=Path, help="proofread.tsv と proofread.json があるフォルダ")
    ap.add_argument("--draft", action="store_true", help="proofread.tsv の代わりに draft.tsv を使う（試し組み）")
    ap.add_argument("--rules-dir", type=Path)
    a = ap.parse_args()

    tsv = a.dir / ("draft.tsv" if a.draft else "proofread.tsv")
    if not tsv.exists():
        print(f"{tsv} がありません。", file=sys.stderr)
        return 2
    reference = a.dir / LAYOUT_REFERENCE
    guide = []
    if reference.exists():
        try:
            guide_bytes = reference.read_bytes()
            guide = guide_bytes.decode("utf-8-sig").splitlines()
        except (OSError, UnicodeError) as exc:
            print(f"NG {LAYOUT_REFERENCE} をUTF-8で読めません。{exc}", file=sys.stderr)
            return 1
        if not any(key(char) for line in guide for char in line):
            print(f"NG {LAYOUT_REFERENCE} に本文の行がありません。", file=sys.stderr)
            return 1
        for number, line in enumerate(guide, 1):
            if rl.LINE_BREAK in line:
                parts = line.split(rl.LINE_BREAK)
                if len(parts) != 2 or not all(any(key(char) for char in part) for part in parts):
                    print(f"NG {LAYOUT_REFERENCE} {number} 行目。↵ は1個までで、前後に本文が必要です。", file=sys.stderr)
                    return 1
    wrap_reference = a.dir / WRAP_REFERENCE
    wrap_guide = []
    if wrap_reference.exists():
        try:
            wrap_bytes = wrap_reference.read_bytes()
            encoding = "utf-16" if wrap_bytes.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
            wrap_guide = [rl.LINE_BREAK.join(cue.lines) for cue in parse_srt(wrap_bytes.decode(encoding), WRAP_REFERENCE)
                          if len(cue.lines) <= 2]
            if not wrap_guide:
                raise ValueError("1〜2行の字幕がありません。")
        except (OSError, ValueError) as exc:
            print(f"NG {WRAP_REFERENCE}。{exc}", file=sys.stderr)
            return 1
    rules_dir = a.rules_dir if a.rules_dir is not None else rl.saved_rules(a.dir)
    try:
        cfg = load_layout(rules_dir)
    except (OSError, ValueError, KeyError) as exc:
        print(f"NG 組版設定。{exc}", file=sys.stderr)
        return 1
    cfg["_kinsoku"] = load_kinsoku(cfg)
    spk = json.loads((rules_dir / "speakers.json").read_text(encoding="utf-8"))["speakers"]
    try:
        tr = read_work_transcript(a.dir)
    except (OSError, ValueError, KeyError) as exc:
        print(f"NG 文字起こし。{exc}", file=sys.stderr)
        return 1
    rows = rl.read_tsv(tsv)
    for r in rows:
        row = r["layout"] = rl.parse_proofread(r["text"], r["speaker"])
        if row.errors:
            print(f"NG {tsv.name} id {r['id']}: {'。'.join(row.errors)}", file=sys.stderr)
            return 1
        r["parts"] = [
            rl.ProofPart(part.speaker, tuple(" ".join(line.split()) for line in part.lines))
            for part in row.parts
        ]
    times = align_times(rows, tr["segments"])
    refine = bool(wrap_guide) or cfg.get("auto_wrap_model") == AUTO_WRAP_MODEL
    layout = layout_text(rows, times) if guide or refine else None

    last_frame = source_end_frame(tr.get("source"))
    restored_ids = []
    reference_restored = False
    for reflow_wide in (True, False):
        telops, reflowed_ids = assemble_telops(rows, times, cfg, spk, reflow_wide=reflow_wide)
        adjusted = 0
        if guide and layout is not None:
            guided, adjusted = align_layout_reference(telops, layout, cfg, spk, guide)
            if adjusted:
                # 時刻を確定する前の通常組版を残し、終端に収まらなければそちらを書き出す。
                guided = [dict(card, flags=card["flags"].copy()) for card in guided]
                try:
                    finalize(guided, cfg, last_frame)
                except LayoutPastSource:
                    reference_restored = True
                    adjusted = 0
                else:
                    telops = guided
                    break
        try:
            finalize(telops, cfg, last_frame)
        except ValueError as exc:
            if not reflowed_ids or not isinstance(exc, LayoutPastSource):
                print(f"NG {exc}", file=sys.stderr)
                return 1
            restored_ids = reflowed_ids  # 追加した枚が終端に収まらなければ、元の指定で一度だけ組み直す。
        else:
            break
    out = {"source": tr.get("source"), "from": tsv.name, "fps": cfg["fps"], "telops": telops}
    if "display_fit" in cfg:
        out["display_fit"] = cfg["display_fit"]
    if guide:
        out["layout_reference"] = {"file": reference.name, "sha256": hashlib.sha256(guide_bytes).hexdigest(),
                                   "adjusted_cards": adjusted}
    if refine and layout is not None:
        auto_count, reviewed_count = refine_wraps(telops, layout, guide, wrap_guide, cfg)
        if cfg.get("auto_wrap_model") == AUTO_WRAP_MODEL:
            out["automatic_wrap"] = {"model": AUTO_WRAP_MODEL, "adjusted_cards": auto_count}
        if wrap_guide:
            out["wrap_reference"] = {"file": wrap_reference.name, "sha256": hashlib.sha256(wrap_bytes).hexdigest(),
                                     "adjusted_cards": reviewed_count}
    (a.dir / "telops.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    with open(a.dir / "telops.txt", "w", encoding="utf-8") as f:
        for t in telops:
            f.write(f"[{fmt(t['start'])} - {fmt(t['end'])}] {' '.join(t['lines'])}\n")
    print(summarize(telops, cfg))
    if reference_restored and not adjusted:
        print("注意 参照の切れ目を素材の終端までに配置できなかったため通常の組版を使いました")
    reflow_notes = (
        (reflowed_ids, f"指定した改行の幅が {cfg['line_chars_hard_max']} 字を超えたため自動で組み直しました"),
        (restored_ids, "自動で分けた枚が素材の終端に収まらないため元の指定改行を維持しました"),
    )
    for ids, label in reflow_notes:
        if ids:
            suffix = f" ほか {len(ids) - 8} id" if len(ids) > 8 else ""
            print(f"注意 {label}（id {', '.join(ids[:8])}{suffix}）")
    for flag, label in (("short", "次の発話や素材の終端に合わせて最短表示時間を下回った枚"),
                        ("frame_shift", "重なりや素材の終端に合わせて開始フレームを調整した枚")):
        flagged = [t for t in telops if flag in t["flags"]]
        if flagged:
            ids = list(dict.fromkeys(rid for t in flagged for rid in t["ids"]))
            suffix = f" ほか {len(ids) - 8} id" if len(ids) > 8 else ""
            print(f"注意 {label} {len(flagged)} 枚（id {', '.join(ids[:8])}{suffix}）")
    print(f"→ {a.dir / 'telops.json'}, telops.txt")
    return 0


if __name__ == "__main__":
    sys.exit(main())
