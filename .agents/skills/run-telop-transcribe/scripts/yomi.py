"""表記ゆれを同じ語とみなす部品。学んだ直しを、字が違う・読みが同じ・言い回しが違う形にも当てるのに使う。
rules_lib.py（match が yomi / yomi-near のルール）と learn.py が使う。

- 異体字（渡辺・渡邊・渡邉、斎藤・齋藤 など）は ITAIJI の表で同じ字とみなす。標準ライブラリだけで動く。
- 読み（新宅と信託、わたなべ と ワタナベ と 渡辺、「かって言う」と「かっていう」）は pykakasi で仮名にして比べる。
  pykakasi が無ければ読みでの照合だけを使わない（available() が False。ほかの部品は止めない）。
"""
from __future__ import annotations

import difflib
import re
import sys
import unicodedata
from functools import lru_cache
from itertools import product
from pathlib import Path

# 同じ語として扱う字の組。人名・地名に多い旧字・異体字。足すときは 1 組を 1 つの文字列で足す
ITAIJI_GROUPS = (
    "辺邊邉", "斎齋斉齊", "沢澤", "高髙", "崎﨑嵜碕", "吉𠮷", "浜濱濵", "島嶋嶌", "国國", "桜櫻", "竜龍", "恵惠",
    "広廣", "徳德", "富冨", "関關", "栄榮", "実實", "学學", "礼禮", "来來", "亀龜", "万萬", "円圓", "県縣", "真眞",
    "黒黑", "条條", "桧檜", "灯燈", "弥彌", "寿壽", "与與", "芸藝", "恒恆", "晋晉", "伝傳", "剣劍", "薫薰", "槙槇",
    "野埜", "峰峯", "瀬瀨", "曽曾", "籠篭", "館舘", "尭堯", "凛凜", "穂穗", "顕顯", "遥遙", "淵渕渊", "彦彥", "絵繪",
    "郎郞", "鉄鐵", "壮壯", "将將", "粋粹", "隆隆", "塚塚", "祐祐", "神神", "福福", "都都",
)
ITAIJI = {c: g[0] for g in ITAIJI_GROUPS for c in unicodedata.normalize("NFC", g)}
SMALL = set("ぁぃぅぇぉっゃゅょゎー")  # ここで語を切らない（「かんじ」が「かんじゃ」の頭に当たらないように）
WORD = re.compile(r"[々〆ァ-ヺー㐀-鿿豈-﫿\U00020000-\U0002ffff]+")  # 漢字・カタカナの並び
KANJI = re.compile(r"[々〆㐀-鿿豈-﫿\U00020000-\U0002ffff]")
KANA = re.compile(r"[ぁ-ゖァ-ヺー]+")


def itaiji_key(s: str) -> str:
    """異体字と全角半角をそろえた形。同じ語なら同じ形になる。"""
    return "".join(ITAIJI.get(c, c) for c in unicodedata.normalize("NFKC", s))


def variants(s: str, cap: int = 24) -> list[str]:
    """s の異体字の書き方（s 自身は除く）。組み合わせが多いときは cap 件まで。"""
    opts = [[c] + [v for v in ITAIJI_GROUPS_OF.get(ITAIJI.get(c, ""), "") if v != c] for c in s]
    out = []
    for p in product(*opts):
        w = "".join(p)
        if w != s:
            out.append(w)
            if len(out) >= cap:
                break
    return out


ITAIJI_GROUPS_OF = {g[0]: unicodedata.normalize("NFC", g) for g in ITAIJI_GROUPS}


@lru_cache(maxsize=1)
def _kakasi():
    try:
        import pykakasi  # noqa: PLC0415
    except ImportError:
        try:  # setup_env が専用 venv に入れたとき（OS の Python が pip を拒む場合）
            from envpaths import home  # noqa: PLC0415
            for sp in sorted((home() / "venv").glob("lib/python*/site-packages")) + [home() / "venv/Lib/site-packages"]:
                if sp.is_dir() and str(sp) not in sys.path:
                    sys.path.append(str(sp))
            import pykakasi  # noqa: PLC0415
        except ImportError:
            return None
    return pykakasi.kakasi()


def available() -> bool:
    return _kakasi() is not None


def norm(r: str) -> str:
    """読みをそろえる。カタカナはひらがな、「ってゆう」「とゆう」は「いう」。"""
    r = "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in unicodedata.normalize("NFKC", r))
    return re.sub(r"(?<=[っとて])ゆう", "いう", r)


@lru_cache(maxsize=4096)
def reading(s: str) -> str:
    """s の読み（ひらがな）。空白と記号は除く。pykakasi が無ければ空。"""
    return "".join(y for _, _, y in units(s))


def _split(s: int, orig: str, hira: str) -> list[tuple[int, int, str]]:
    """pykakasi の 1 区切りを、照らし合わせの単位 (始め, 終わり, 読み) に分ける。
    仮名は 1 字ずつ。漢字は頭と末尾の仮名（送り仮名）を 1 字ずつ外し、残りの漢字を 1 単位にする。"""
    if not KANJI.search(orig):
        if len(orig) != len(hira):
            return [(s, s + len(orig), norm(hira))]
        return [(s + i, s + i + 1, norm(h)) for i, (c, h) in enumerate(zip(orig, hira))
                if not c.isspace() and unicodedata.category(c)[0] not in "PSZ"]
    head, tail = [], []
    i, j, hi, hj = 0, len(orig), 0, len(hira)
    while i < j - 1 and KANA.fullmatch(orig[i]) and hi < hj and norm(orig[i]) == norm(hira[hi]):
        head.append((s + i, s + i + 1, norm(hira[hi])))
        i, hi = i + 1, hi + 1
    while j - 1 > i and KANA.fullmatch(orig[j - 1]) and hj > hi and norm(orig[j - 1]) == norm(hira[hj - 1]):
        tail.insert(0, (s + j - 1, s + j, norm(hira[hj - 1])))
        j, hj = j - 1, hj - 1
    return head + [(s + i, s + j, norm(hira[hi:hj]) or orig[i:j])] + tail


@lru_cache(maxsize=4096)
def units(text: str) -> tuple[tuple[int, int, str], ...]:
    k = _kakasi()
    if k is None:
        return ()
    out, pos = [], 0
    for seg in k.convert(text):
        orig = seg["orig"]
        s = text.find(orig, pos)
        if s < 0 or not orig.strip():
            continue
        pos = s + len(orig)
        out += _split(s, orig, seg["hira"])
    return tuple(u for u in out if u[2])


def find(text: str, pat: str, to: str, near: bool = False, ratio: float = 0.85) -> list[tuple[int, int]]:
    """text の中で、読みが pat の所（語の切れ目にそろう所だけ）を (始め, 終わり) で返す。
    near のときは、to と同じ字を含む漢字・カタカナの並びで読みが近いもの（渡鍋 → 渡辺）も返す。
    今の表記が to と同じ所（異体字の違いだけの所も）と、to を含む・to に含まれる所（相続税と相続、資産と融資産）は返さない。
    語が長い・短いだけの違いは聞き違いではないことが多い（足りない字は literal の直しが受け持つ）。
    ratio（読みの近さ。濁点は無視）は 0.85: 渡鍋/渡辺 は 0.89 で拾い、資資産/純資産・上資産/融資産（0.8）は拾わない（09 で確かめた）。"""
    us = units(text)
    if not us or not pat:
        return []
    starts, ends, ys, pos = {}, {}, [], 0
    for s, e, y in us:
        starts.setdefault(pos, s)
        pos += len(y)
        ends[pos] = e
        ys.append(y)
    whole = norm("".join(ys))  # norm は字数を変えないので、つないだ後にそろえても位置はずれない
    same = itaiji_key(to)
    spans = []
    p = whole.find(pat)
    while p >= 0:
        q = p + len(pat)
        if p in starts and q in ends and whole[q:q + 1] not in SMALL:
            spans.append((starts[p], ends[q]))
        p = whole.find(pat, p + 1)
    if near and KANJI.search(to):
        keys = set(same)
        for m in WORD.finditer(text):
            run = m.group(0)
            for n in range(max(2, len(to) - 1), len(to) + 2):
                for i in range(0, len(run) - n + 1):
                    w = run[i:i + n]
                    if not keys & set(itaiji_key(w)):
                        continue
                    if _ratio(reading(w), pat) >= ratio:
                        spans.append((m.start() + i, m.start() + i + n))
    out, taken = [], set()
    for s, e in sorted(set(spans)):
        k = itaiji_key(text[s:e])
        if k in same or same in k or taken & set(range(s, e)):
            continue
        taken |= set(range(s, e))
        out.append((s, e))
    return out


def seion(r: str) -> str:
    """濁点・半濁点を外した読み（きぞん と きそん を近いとみなす）。"""
    return unicodedata.normalize("NFC", "".join(c for c in unicodedata.normalize("NFD", r) if c not in "\u3099\u309a"))


def _ratio(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, seion(a), seion(b), autojunk=False).ratio() if a and b else 0.0


def similar(a: str, b: str) -> float:
    """読みの近さ（0〜1。濁点の違いは無視）。読めなければ 0。"""
    return _ratio(reading(a), reading(b))
