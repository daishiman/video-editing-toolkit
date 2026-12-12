#!/usr/bin/env python3
"""校正済みの本文（proofread.tsv）に文字ごとの時刻を対応づけ、テロップ（1枚 1〜2 行）に組み立てる。

使い方:
  python3 compose_telops.py work/<案件ID>/telop             # proofread.tsv を使う
  python3 compose_telops.py work/<案件ID>/telop --draft     # 校正前の draft.tsv で試しに組む

読むもの: proofread.tsv（または draft.tsv）、proofread.json（transcript.json の場所）、transcript.json、
          rules/layout.json、rules/speakers.json
書き出すもの:
  telops.json   テロップごとの話者・トラック・スタイル・開始/終了（秒とフレーム）・行・元の id・印
  telops.txt    `[mm:ss.cc - mm:ss.cc] 1行目 2行目` の形（完成テロップと同じ形。空白が改行）

組み立ての手順:
  1. 行ごとに、その区間と前後の区間の文字を difflib で照合して、校正後の1文字ずつに時刻を付ける
     （語を隣の行へ移しても時刻がずれない。照合できない文字は前後から補う）
  2. 「｜」で分けた部分（話者が変わるところ）ごとに、空白で句に分け、長い句は score_break で割る
     （禁則の位置＝layout.json の kinsoku では割らない）。空白は「行を分けてよい所」で、
     合わせて join_phrase_chars 以下の短い句どうしは 1 行にまとめる
  3. 行を順に 2 行ずつ組んでテロップにする（group の条件。書き起こしの行をまたぐのは短い行だけ）。
     29.97fps のフレームにそろえ、隙間を埋め、最短表示時間を守る
"""
from __future__ import annotations

import argparse
import bisect
import difflib
import json
import math
import statistics as st
import re
import sys
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rules_lib as rl  # noqa: E402

KINSOKU_KEYS = ("no_line_start", "no_line_end", "inseparable", "number_chars", "number_prefix", "number_units")


def width(s: str) -> float:
    return sum(1 if unicodedata.east_asian_width(c) in "FWA" else 0.5 for c in s)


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
# 漢字の直後でも、ここから始まる語なら行の頭に置いてよい（接続詞・副詞・指示語など）
RIGHT_OK = re.compile(r"(?:これ|それ|あれ|この|その|あの|ここ|そこ|すごく|ちょっと|やっぱり|やはり|もう|まだ"
                      r"|でも|だから|なので|つまり|ただ|まず|もし|どう|なぜ|なんで|いま|みんな|すごい|すぐ|いい|いつ|いろ|いや)")


def load_kinsoku(cfg: dict) -> dict[str, set[str]]:
    """layout.json の kinsoku を文字の集合にする（説明の *_jlreq と $comment は読まない）。"""
    return {k: set(cfg["kinsoku"][k]) for k in KINSOKU_KEYS}


def can_break(left: str, right: str, kin: dict[str, set[str]]) -> bool:
    """絶対に割らない位置（禁則と、文字の種類だけで決まる語の途中）。kin は load_kinsoku() の戻り値。"""
    a, b = left[-1], right[0]
    if b in kin["no_line_start"] or a in kin["no_line_end"]:
        return False
    if a == b and a in kin["inseparable"]:  # …… / ——
        return False
    num = lambda c: c.isdigit() or c in kin["number_chars"]  # noqa: E731
    if num(a) and (num(b) or b in kin["number_units"]):  # 3,000万円 / 60代 / 100%
        return False
    if a in kin["number_prefix"] and b.isdigit():  # ¥100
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


def split_phrase(phrase: str, cfg: dict) -> list[str]:
    """1句を1行 line_chars_max 以下の行に割る。"""
    lmax, hard = cfg["line_chars_max"], cfg["line_chars_hard_max"]
    w = width(phrase)
    if w <= lmax:
        return [phrase]
    n = math.ceil(w / lmax)
    target = w / n
    best: tuple[float, int] | None = None
    for k in range(1, len(phrase)):
        left, right = phrase[:k], phrase[k:]
        if width(left) > lmax or width(right) > lmax * (n - 1) + (hard - lmax):
            continue
        if min(width(left), width(right)) < cfg["line_min_chars"] or not can_break(left, right, cfg["_kinsoku"]):
            continue
        s = score_break(left, right) - cfg["break_balance_weight"] * abs(width(left) - target)
        if best is None or s > best[0]:
            best = (s, k)
    if w <= hard and (best is None or score_break(phrase[:best[1]], phrase[best[1]:]) < cfg["good_break_score"]):
        return [phrase]  # 少しはみ出すだけで良い切れ目が無いなら割らない（09 には 17〜19 字の行もある）
    if best is None:  # 割れる位置が無い（長いカタカナ語など）。幅で機械的に割る
        k = next(i for i in range(1, len(phrase) + 1) if width(phrase[:i]) > lmax) - 1
        best = (0.0, max(k, 1))
    k = best[1]
    return [phrase[:k]] + split_phrase(phrase[k:], cfg)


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
    ptr = 0
    out = []
    for r in rows:
        parts = r["parts"]
        flat = [(pi, ci, k) for pi, (_, t) in enumerate(parts) for ci, ch in enumerate(t) if (k := key(ch))]
        times: list[list[tuple[float, float] | None]] = [[None] * len(t) for _, t in parts]
        n = pos.get(r["id"])
        if n is not None and flat:
            lo = max(ptr, seg_range[ids[max(n - 1, 0)]][0])
            hi = seg_range[ids[min(n + 1, len(ids) - 1)]][1]
            window = raw[lo:hi]
            sm = difflib.SequenceMatcher(None, [w[0] for w in window], [f[2] for f in flat], autojunk=False)
            last = None
            for a, b, size in sm.get_matching_blocks():
                for j in range(size):
                    pi, ci, _ = flat[b + j]
                    times[pi][ci] = window[a + j][1:]
                    last = lo + a + j
            if last is not None:
                ptr = last + 1
        seg = seg_by_id.get(r["id"])
        out.append(fill_gaps(times, parts, seg))
    return out


def fill_gaps(times: list[list], parts: list[tuple[str, str]], seg: dict | None) -> list[list[tuple[float, float]]]:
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
    for _, t in parts:
        res.append(flat[k:k + len(t)])
        k += len(t)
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


def group(items: list[dict], cfg: dict) -> list[list[dict]]:
    """行を前から順に、次の行と組めるなら 2 行のテロップにする。

    items は動画の頭からの全部の行（話者 sp・部分 part・句の番号 pn・幅 w・開始 s・終了 e）。組む条件:
      - 同じ話者で、2 行を合わせた表示が duration_split_sec 以下
      - 同じ部分（書き起こしの 1 行の同じ話者）なら、長い句を割った 2 行か、合計 two_line_chars_max 以下
      - 部分をまたぐなら、前の行が pair_short_line_chars 未満で、合計 two_line_chars_max 以下、
        間が gap_fill_max_sec 以下（書き起こしの行の境目は、完成版では 8 割が枚の切れ目なので、短い行だけ）
    """
    def pair(x: dict, y: dict) -> bool:
        if x["sp"] != y["sp"] or y["e"] - x["s"] > cfg["duration_split_sec"]:
            return False
        if x["part"] == y["part"]:
            return x["pn"] == y["pn"] or x["w"] + y["w"] <= cfg["two_line_chars_max"]
        return (x["w"] < cfg["pair_short_line_chars"] and x["w"] + y["w"] <= cfg["two_line_chars_max"]
                and y["s"] - x["e"] <= cfg["gap_fill_max_sec"])

    telops, i = [], 0
    while i < len(items):
        n = 2 if i + 1 < len(items) and pair(items[i], items[i + 1]) else 1
        telops.append(items[i:i + n])
        i += n
    return telops


def finalize(telops: list[dict], cfg: dict) -> None:
    """フレームにそろえ、重なりを除き、隙間を埋め、最短表示時間を守る。"""
    fps = cfg["fps"]["value"]
    telops.sort(key=lambda t: t["start"])
    for t in telops:
        t["start"], t["end"] = round(t["start"] * fps) / fps, round(t["end"] * fps) / fps
    for i, t in enumerate(telops):
        nxt = telops[i + 1] if i + 1 < len(telops) else None
        if t["end"] - t["start"] < cfg["duration_min_sec"]:
            t["end"] = t["start"] + math.ceil(cfg["duration_min_sec"] * fps) / fps
        if nxt:
            gap = nxt["start"] - t["end"]
            if gap < 0:  # 重なり。次を後ろへずらす（最短表示時間を守るため）
                nxt["start"] = t["end"]
                nxt["end"] = max(nxt["end"], nxt["start"] + math.ceil(cfg["duration_min_sec"] * fps) / fps)
            elif gap <= cfg["gap_fill_max_sec"]:
                t["end"] = nxt["start"]
    for n, t in enumerate(telops, 1):
        t["n"] = n
        t["start_frame"], t["end_frame"] = round(t["start"] * fps), round(t["end"] * fps)
        t["start"], t["end"] = round(t["start"], 3), round(t["end"], 3)
        dur = t["end"] - t["start"]
        chars = sum(width(x) for x in t["lines"])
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
    flags = {f: sum(f in t["flags"] for t in telops) for f in ("long", "fast", "wide")}
    return (f"テロップ {len(telops)} 枚（1行 {dist[1]} / 2行 {dist[2]}）  3本の実測: {m['dialogue_telops']} 枚 {m['lines_distribution']}\n"
            f"1行の文字数 p50 {q(lw, .5)} / p95 {q(lw, .95)} / 最大 {lw[-1] if lw else 0}  3本: {m['line_chars']}\n"
            f"表示時間 p50 {st.median(du) if du else 0:.2f} 秒 / 最短 {du[0] if du else 0:.2f} 秒  3本: {m['duration_sec']}\n"
            f"印: {flags}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dir", type=Path, help="proofread.tsv と proofread.json があるフォルダ")
    ap.add_argument("--draft", action="store_true", help="proofread.tsv の代わりに draft.tsv を使う（試し組み）")
    ap.add_argument("--rules-dir", type=Path, default=rl.RULES_DIR)
    a = ap.parse_args()

    tsv = a.dir / ("draft.tsv" if a.draft else "proofread.tsv")
    if not tsv.exists():
        print(f"{tsv} がありません。", file=sys.stderr)
        return 2
    cfg = json.loads((a.rules_dir / "layout.json").read_text(encoding="utf-8"))
    cfg["_kinsoku"] = load_kinsoku(cfg)
    spk =json.loads((a.rules_dir / "speakers.json").read_text(encoding="utf-8"))["speakers"]
    rec = json.loads((a.dir / "proofread.json").read_text(encoding="utf-8"))
    tr_path = Path(rec["transcript"])
    tr = json.loads((tr_path if tr_path.exists() else a.dir / "transcript.json").read_text(encoding="utf-8"))
    rows = rl.read_tsv(tsv)
    for r in rows:
        r["parts"] = [(sp, " ".join(t.split())) for sp, t in rl.split_parts(r["text"], r["speaker"])]
    times = align_times(rows, tr["segments"])

    items = []
    for r, rt in zip(rows, times):
        for pi, ((sp, text), ct) in enumerate(zip(r["parts"], rt)):
            for a0, b0, pn in build_lines(text, cfg):
                line = text[a0:b0].replace(" ", "")
                items.append({"sp": sp, "part": (r["id"], pi), "pn": pn, "text": line, "w": width(line),
                              "s": ct[a0][0], "e": ct[b0 - 1][1], "id": r["id"]})
    telops = []
    for g in group(items, cfg):
        sp = g[0]["sp"]
        info = spk.get(sp, spk["unknown"])
        telops.append({"speaker": sp, "track": info["track"], "style": info["style"],
                       "start": g[0]["s"], "end": g[-1]["e"], "lines": [x["text"] for x in g],
                       "ids": list(dict.fromkeys(x["id"] for x in g)),
                       "flags": ["speaker_unknown"] if sp == "unknown" else []})
    finalize(telops, cfg)
    out = {"source": tr.get("source"), "from": tsv.name, "fps": cfg["fps"], "telops": telops}
    (a.dir / "telops.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    with open(a.dir / "telops.txt", "w", encoding="utf-8") as f:
        for t in telops:
            f.write(f"[{fmt(t['start'])} - {fmt(t['end'])}] {' '.join(t['lines'])}\n")
    print(summarize(telops, cfg))
    print(f"→ {a.dir / 'telops.json'}, telops.txt")
    return 0


if __name__ == "__main__":
    sys.exit(main())
