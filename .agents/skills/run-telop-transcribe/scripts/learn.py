#!/usr/bin/env python3
"""直した差分を学び、次の回の文字起こしから当てる（ナレッジ）。本文は溜めず、直しの形と回数、動画ごとの誤差と変換の内訳だけを溜める。

使い方:
  python3 learn.py observe --dir DIR                   校正の直し（draft.tsv → edits.tsv を当てた本文）を学ぶ。finish の最後に自動で呼ばれる
  python3 learn.py observe --dir DIR --fixed 直した版   人が直した版（完成テロップ.txt・SRT・TSV）との差を学ぶ
  python3 learn.py observe ... --keep                  基準にするサンプル用。この回で学んだ形とカット・言い換えを、古くなっても捨てない
  python3 learn.py term 渡辺 [--yomi わたなべ]          表記を登録する。次の回から、異体字と読みが同じ書き方をそろえる
  python3 learn.py find 語                             その語にかかわる直しを引く（表記・異体字・読みのどれでも）
  python3 learn.py list                                一覧（knowledge.md と同じ）
  python3 learn.py set L0003 off|review|auto|clear     人が決める。clear で自動の判定に戻す

置き場所（rules_lib.knowledge_dir。既定はスキルの knowledge/。TELOP_KNOWLEDGE_DIR か --knowledge で変えられる）:
  learning.json      ナレッジの入口。効いている直し（terms: 表記 / fixes: 言い回しなど。人が決めた・戻された off も）と、動画ごとの誤差・変換の内訳。
                     1 件 1 行なので grep でも引ける。観察中の候補はここに入れない（大きくしない）
  candidates.jsonl   観察中の候補と、直されなかっただけの off（1 行 1 件）。古い 1 回きりの候補は捨て、件数に上限がある（config の store）
  rewrites.jsonl     長い差（カット・言い換え）を 1 か所 1 行で。テロップにするときの編集の記録（ルールにはしない。find で引ける）
  rules/learned.csv  learning.json から作るルール。prepare と finish はこれだけを読む（JSON は開かない）
  knowledge.md       人が読む一覧（誤差・変換の内訳・効いている直し）

速さのための約束:
  - 学ぶのはその 1 本だけ。過去の動画は比べ直さず、回数を足し込む。同じ入力をもう一度渡しても指紋で見分けて飛ばす。
  - 既にある直しは、その回の本文に出てくる形だけを数える（全件の比べ直しはしない）。
  - 実行時に読むのは rules/learned.csv だけ。LLM は台帳を読まない（当たった候補だけが review.md に出る）。

学び方:
  1. 直す前と直した後を文字でそろえ（空白・｜・@話者 は除く）、短い差（max_change_chars 字以下）を拾う。長い差は言い換えかカット。
  2. 差の前後に文脈を 0〜3 字足し、その回の中で「この形が出たら必ずこう直した」になる最短の形を選ぶ。
  3. 差を種類に分けて数える（表記・異体字・言い回し・数字・削除・挿入・記号）。直された字の割合を誤差として残す。
  4. 回数から状態を決める（config/learn-settings.json）。observation → review（LLM に候補）→ auto（自動）。直されない・戻されたものは off。
  5. 表記の直しは、その語の異体字と、読みが同じ・近い書き方にも当てる（yomi.py）。言い回しの直しは、読みが同じ別の書き方にも当てる。
  既にあるルールで直る形、保護語を消す形、句読点だけの差は学ばない。
"""
from __future__ import annotations

import argparse
import bisect
import csv
import datetime as dt
import difflib
import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rules_lib as rl  # noqa: E402
import yomi  # noqa: E402
from compare_final import load as load_cards  # noqa: E402

CFG = json.loads((HERE.parent / "config" / "learn-settings.json").read_text(encoding="utf-8"))
CSV_FIELDS = ["id", "from", "to", "match", "mode", "scope", "note", "source"]
STATES = ("auto", "review", "off", "observation")
MANUAL = ("auto", "review", "off")
KINDS = ("表記", "異体字", "言い回し", "数字", "削除", "挿入", "記号", "カット", "長い言い換え", "長い挿入")
LONG = {"delete": "カット", "replace": "長い言い換え", "insert": "長い挿入"}  # max_change_chars を超える差（編集の判断）
TERM_KINDS = ("表記", "異体字")
KANA = re.compile(r"[ぁ-ゖァ-ヺー]+")
DIGITS = re.compile(r"[0-9０-９〇一二三四五六七八九十百千万億兆]")
FORMAT = 2


def plain(text: str) -> str:
    """比べる形。｜・@話者・空白を除く。"""
    return "".join(t for _, t in rl.split_parts(text, "")).replace(" ", "").replace("　", "")


def trivial(s: str) -> bool:
    return all(unicodedata.category(c)[0] in "PSZ" for c in s)


class Pair:
    """直す前 b と直した後 a。文字でそろえた結果を持つ。"""

    def __init__(self, b: str, a: str):
        self.b, self.a = b, a
        self.ops = difflib.SequenceMatcher(None, b, a, autojunk=False).get_opcodes()
        self.starts = [o[1] for o in self.ops]
        big = CFG["max_change_chars"]
        self.cut = [(i1, i2) for op, i1, i2, j1, j2 in self.ops if op != "equal" and max(i2 - i1, j2 - j1) > big]

    def map(self, p: int) -> int:
        """b の位置 p に当たる a の位置。直された所は直した後の頭に寄せる。"""
        if p >= len(self.b):
            return len(self.a)
        op, i1, _, j1, _ = self.ops[bisect.bisect_right(self.starts, p) - 1]
        return j1 + (p - i1) if op == "equal" else j1

    def stats(self, f: str, t: str) -> tuple[int, int]:
        """b に f が出た回数と、そのうち a で t に直っていた回数。カットした範囲は数えない。"""
        if not f:
            return 0, 0  # 空の形は数えない（find("") は進まない）
        seen = done = 0
        p = self.b.find(f)
        while p >= 0:
            e = p + len(f)
            if not any(i1 < e and p < i2 for i1, i2 in self.cut):
                seen += 1
                q = self.map(p)
                done += self.a[q:q + len(t)] == t and self.map(e) == q + len(t)
            p = self.b.find(f, e)
        return done, seen


def stats(pairs: list[Pair], f: str, t: str) -> tuple[int, int]:
    d = s = 0
    for p in pairs:
        x, y = p.stats(f, t)
        d, s = d + x, s + y
    return d, s


def term_of(f: str, t: str) -> tuple[str, str] | None:
    """直しが漢字・カタカナの語にかかるとき (直す前の語, 直した後の語)。新宅→信託、は渡部さ→は渡辺さ なら 渡部・渡辺。"""
    if not f or not t:
        return None
    n = min(len(f), len(t))
    left = 0
    while left < n and f[left] == t[left]:
        left += 1
    right = 0
    while right < n - left and f[-1 - right] == t[-1 - right]:
        right += 1
    if len(f) - right <= left or len(t) - right <= left:
        return None

    def grow(s: str, i: int, j: int) -> str:
        while i > 0 and yomi.WORD.fullmatch(s[i - 1]):
            i -= 1
        while j < len(s) and yomi.WORD.fullmatch(s[j]):
            j += 1
        return s[i:j]

    fw, tw = grow(f, left, len(f) - right), grow(t, left, len(t) - right)
    return (fw, tw) if len(tw) >= 2 and yomi.WORD.fullmatch(tw) else None


def kind_of(cb: str, ca: str, f: str, t: str) -> str:
    """差の種類。cb・ca は差そのもの、f・t は前後の文脈を含めた形。"""
    if trivial(cb + ca) or unicodedata.normalize("NFKC", cb) == unicodedata.normalize("NFKC", ca):
        return "記号"
    if not ca:
        return "削除"
    if not cb:
        return "挿入"
    if yomi.itaiji_key(f) == yomi.itaiji_key(t):
        return "異体字"
    if DIGITS.search(cb + ca):
        return "数字"
    w = term_of(f, t)
    if w and yomi.similar(*w) >= CFG["term"]["near_ratio"]:
        return "表記"
    return "言い回し"


WINDOWS = sorted(((x, y) for x in range(CFG["max_context_chars"] + 1) for y in range(CFG["max_context_chars"] + 1)),
                 key=lambda w: (w[0] + w[1], abs(w[0] - w[1]), -w[0]))


def events(pairs: list[Pair], base_rules: list[rl.Rule]) -> dict[tuple[str, str], dict]:
    """短い差ごとに、その回で必ず同じ直しになる最短の形 (from, to) を選んでまとめる。"""
    found: dict[tuple[str, str], dict] = {}
    for pr in pairs:
        b, a = pr.b, pr.a
        for op, i1, i2, j1, j2 in pr.ops:
            core_b, core_a = b[i1:i2], a[j1:j2]
            if op == "equal" or max(len(core_b), len(core_a)) > CFG["max_change_chars"]:
                continue
            if trivial(core_b + core_a) or unicodedata.normalize("NFKC", core_b) == unicodedata.normalize("NFKC", core_a):
                continue  # 句読点・記号・全角半角だけの差は format.json の仕事
            best = None
            for x, y in WINDOWS:
                if (op == "insert" and x == 0) or i1 - x < 0 or i2 + y > len(b) or j2 + y > len(a):
                    continue
                if b[i1 - x:i1] != a[j1 - x:j1] or b[i2:i2 + y] != a[j2:j2 + y]:
                    continue  # 文脈が別の直しにかかっている
                f, t = b[i1 - x:i2 + y], a[j1 - x:j2 + y]
                if len(f) < CFG["min_from_chars"] or "\n" in f or f in t:
                    continue
                done, seen = stats(pairs, f, t)
                if seen and (best is None or done / seen > best[2] + 1e-9):
                    best = (f, t, done / seen)
                if best and best[2] >= 1:
                    break
            if not best:
                continue
            f, t, _ = best
            if rl.apply_auto(f, base_rules)[0] == t or any(r.mode == "review" and r.apply(f) == t for r in base_rules):
                continue  # 既にあるルールで直る（auto は check_proofread --fix が当て、review は候補に出ている）
            before, after = rl.protect_counts(f, base_rules), rl.protect_counts(t, base_rules)
            if any(after[k] < v for k, v in before.items()):
                continue  # 保護語を消す直しは学ばない
            kind = "replace" if core_b and core_a else ("insert" if core_a else "delete")
            found.setdefault((f, t), {"kind": kind, "cat": kind_of(core_b, core_a, f, t),
                                      "ex": b[max(0, i1 - 6):i2 + 6]})
    return found


def profile(pairs: list[Pair]) -> dict:
    """誤差と変換の内訳。diff_rate は短い差で直された字の割合、cut_rate は長い差（カット・言い換え）で消えた字の割合（どちらも直す前の字数に対して）。"""
    chars = changed = cut = 0
    kinds = dict.fromkeys(KINDS, 0)
    for pr in pairs:
        chars += len(pr.b)
        for op, i1, i2, j1, j2 in pr.ops:
            if op == "equal":
                continue
            if max(i2 - i1, j2 - j1) > CFG["max_change_chars"]:
                cut += i2 - i1
                kinds[LONG[op]] += 1
                continue
            changed += max(i2 - i1, j2 - j1)
            kinds[kind_of(pr.b[i1:i2], pr.a[j1:j2], pr.b[max(0, i1 - 2):i2 + 2], pr.a[max(0, j1 - 2):j2 + 2])] += 1
    return {"chars": chars, "diff_rate": round(changed / chars, 4) if chars else 0,
            "cut_rate": round(cut / chars, 4) if chars else 0, "kinds": {k: v for k, v in kinds.items() if v}}


def long_diffs(pairs: list[Pair], vid: str) -> list[dict]:
    """長い差を 1 か所ずつ（直前の 4 字・直す前・直した後）。ルールにはしないが、どこをどう編集したかを残す。"""
    out = []
    for pr in pairs:
        for op, i1, i2, j1, j2 in pr.ops:
            if op != "equal" and max(i2 - i1, j2 - j1) > CFG["max_change_chars"]:
                out.append({"v": vid, "k": LONG[op], "pre": pr.b[max(0, i1 - 4):i1], "b": pr.b[i1:i2], "a": pr.a[j1:j2]})
    return out


# ---- ナレッジの読み書き ----
def fingerprint(f: str, t: str) -> str:
    return unicodedata.normalize("NFKC", f) + "\t" + unicodedata.normalize("NFKC", t)


def load(kdir: Path) -> dict:
    p, c = kdir / "learning.json", kdir / "candidates.jsonl"
    st = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {
        "format": FORMAT, "channel": rl.load_index().get("channel", ""), "next_id": 1, "pruned": 0,
        "videos": {}, "terms": [], "fixes": []}
    if st.get("format") != FORMAT:
        sys.exit(f"{p} の形（format {st.get('format')}）はこの learn.py（format {FORMAT}）では読めません")
    st["candidates"] = [json.loads(ln) for ln in c.read_text(encoding="utf-8").splitlines() if ln.strip()] if c.exists() else []
    w = kdir / "rewrites.jsonl"
    st["rewrites"] = [json.loads(ln) for ln in w.read_text(encoding="utf-8").splitlines() if ln.strip()] if w.exists() else []
    return st


def entries(st: dict) -> list[dict]:
    return st["terms"] + st["fixes"] + st["candidates"]


def seq(vid: str | None) -> int:
    return int(vid[1:]) if vid else 0


def totals(e: dict, videos: dict) -> tuple[int, int, int, int, bool]:
    """直した回数・出た回数・戻された回数・直された動画の本数・人の直しがあるか。past は畳んだ古い分 [直した,出た,戻された,本数,人]。"""
    pa = e.get("past") or [0, 0, 0, 0, 0]
    done, seen, back, human = pa[0], pa[1], pa[2], bool(pa[4])
    names = set()
    for v, (x, y, z) in e["n"].items():
        done, seen, back = done + x, seen + y, back + z
        if x:
            names.add(videos.get(v, {}).get("name", v))
            human |= videos.get(v, {}).get("src") == "human"
    return done, seen, back, len(names) + pa[3], human


def decide(e: dict, videos: dict) -> str:
    if e["kind"] == "term":
        return e.get("manual") or "auto"
    if e.get("manual") in MANUAL:
        return e["manual"]
    done, seen, back, nv, human = totals(e, videos)
    prec = done / seen if seen else 0.0
    off, auto, rev, term = CFG["off"], CFG["auto"], CFG["review"], CFG["term"]
    # 仮名だけの短い形（かん→から）は別の語の中（いかん・やかん）にも出るので、自動にせず候補どまり
    can_auto = not (len(e["from"]) < auto["min_kana_chars"] and KANA.fullmatch(e["from"]))
    if back >= off["reverts"] or (seen >= off["min_seen"] and prec < off["max_precision"]):
        return "off"
    if e.get("cat") == "異体字" and done:
        return "auto"  # 同じ語の字の違いだけ。1 回直されたらそろえる
    if e.get("cat") == "表記":  # 読みが同じか近い漢字・カタカナの語。その文に限った聞き違いより当たりやすい
        # 自動は別の動画 2 本以上で直されたときだけ。同音の普通の語（家庭→仮定）は 1 本の話の筋でしか正しくない
        if can_auto and done >= term["auto_min_adopted"] and prec >= auto["min_precision"] and nv >= auto["min_videos"]:
            return "auto"
        return "review" if done >= term["review_min_adopted"] and prec >= rev["min_precision"] else "observation"
    if (can_auto and e["kind"] in auto["kinds"] and prec >= auto["min_precision"] and done >= auto["min_adopted"]
            and nv >= (auto["min_videos"] if human else auto["min_videos_llm_only"])):
        return "auto"
    if e["kind"] == "delete":  # 消す直しは編集のカットと見分けにくい。何本でも同じように消されたときだけ候補
        ok = nv >= rev["delete_min_videos"] and prec >= rev["delete_min_precision"]
    else:
        ok = prec >= rev["min_precision"]
    return "review" if done >= rev["min_adopted"] and ok else "observation"


def summary(e: dict, videos: dict) -> tuple[int, int, int, str]:
    done, seen, _, nv, _ = totals(e, videos)
    srcs = {videos.get(v, {}).get("src", "?") for v, o in e["n"].items() if o[0]}
    src = "+".join(sorted(srcs)) or ("人が登録" if e["kind"] == "term" else ("過去" if e.get("past") else "-"))
    return done, seen, nv, src


def compact(st: dict) -> None:
    """大きくしすぎない。動画ごとの回数は新しい keep_videos 本分だけ持ち、古い分は past に足し込む。
    候補は、一度も直されていないもの・1 回きりで prune_after_videos 本のあいだ直されなかったものを捨て、max_candidates 件まで残す。
    --keep で学んだもの（基準のサンプル）は捨てず、件数にも数えない。長い差は新しい keep_videos 本分と --keep の動画の分を残す。"""
    s, vids = CFG["store"], st["videos"]
    latest = max((seq(v) for v in vids), default=0)
    for e in entries(st):
        if len(e["n"]) > s["keep_videos"]:
            old = sorted(e["n"], key=seq)[:len(e["n"]) - s["keep_videos"]]
            pa = e.get("past") or [0, 0, 0, 0, 0]
            pa[3] += len({vids.get(v, {}).get("name") for v in old if e["n"][v][0]})
            for v in old:
                x, y, z = e["n"].pop(v)
                pa[0], pa[1], pa[2] = pa[0] + x, pa[1] + y, pa[2] + z
                pa[4] = int(bool(pa[4]) or (x > 0 and vids.get(v, {}).get("src") == "human"))
            e["past"] = pa
    pinned, keep = [e for e in st["candidates"] if e.get("keep")], []
    for e in st["candidates"]:
        done = totals(e, vids)[0]
        if not e.get("keep") and (done > 1 or (done == 1 and latest - seq(e.get("last") or e.get("v")) < s["prune_after_videos"])):
            keep.append(e)
    keep.sort(key=lambda e: (-totals(e, vids)[0], -seq(e.get("last") or e.get("v"))))
    st["pruned"] = st.get("pruned", 0) + len(st["candidates"]) - len(pinned) - min(len(keep), s["max_candidates"])
    st["candidates"] = pinned + keep[:s["max_candidates"]]
    recent = set(sorted(vids, key=seq)[-s["keep_videos"]:]) | {v for v, x in vids.items() if x.get("keep")}
    st["rewrites"] = [r for r in st["rewrites"] if r["v"] in recent]


def rules_of(e: dict, videos: dict) -> list[dict]:
    """1 件の直しから作るルール。元の形（literal）。表記なら語の異体字（literal）と、読みが同じ・近い書き方（yomi・yomi-near）。
    言い回しなら、読みが同じ別の書き方（yomi の review。auto の直しだけ）。
    読みが 3 字未満の形は、どこにでも当たるので読みのルールを作らない。"""
    s, i = e["status"], e["id"]
    done, seen, nv, src = summary(e, videos)

    def row(rid: str, f: str, t: str, match: str, mode: str, note: str) -> dict:
        return {"id": rid, "from": f, "to": t, "match": match, "mode": mode, "scope": "any", "note": note, "source": "learned"}

    out = []
    if e["from"]:
        out.append(row(i, e["from"], e["to"], "literal", s, f"過去の回の直し（直した {done}/{seen} 回・{nv} 本・{src}）。文脈に合わなければそのまま"))
    if e["kind"] == "term":
        tw = e["to"]
    elif e.get("cat") in TERM_KINDS:
        tw = (term_of(e["from"], e["to"]) or ("", ""))[1]
    else:
        tw = ""
    if tw:
        for k, v in enumerate(yomi.variants(tw), 1):
            if v != e["from"]:
                out.append(row(f"{i}i{k}", v, tw, "literal", s, f"{tw} の異体字。{tw} にそろえる（{i}）"))
        y = yomi.norm(e.get("yomi") or yomi.reading(tw))
        if len(y) >= 3:
            if e["kind"] == "term":
                out.append(row(f"{i}y", y, tw, "yomi", s, f"登録した表記 {tw}（読み {y}）。読みが同じ別の書き方をそろえる"))
            out.append(row(f"{i}n", y, tw, "yomi-near", "review",
                           f"読みが {tw}（{y}）と同じか近い語。過去に {tw} と直した（{i}）。話の筋に合えば {tw} に"))
    elif e["kind"] == "replace" and e.get("cat") == "言い回し" and s == "auto":
        # 確かな直し（auto）だけを読みで広げる（何かって言 ↔ なにかってゆう）。候補から広げると外れる（09 で 0/3）
        y = yomi.norm(yomi.reading(e["from"]))
        if len(y) >= 3:
            out.append(row(f"{i}y", y, e["to"], "yomi", "review",
                           f"「{e['from']}」と読みが同じ言い回し。過去に「{e['to']}」と直した（{i}）。文脈に合えば同じように直す"))
    return out


def _one_line(v) -> str:
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))


def save(kdir: Path, st: dict) -> dict[str, int]:
    """状態を決め直して節に分け、learning.json・candidates.jsonl・rules/learned.csv・knowledge.md を書く。状態ごとの件数を返す。"""
    vids = st["videos"]
    allx = entries(st)
    for e in allx:
        e["status"] = decide(e, vids)
    # learning.json に置くのは、効いている直し（auto・review）と、人が決めたもの・元に戻されて外したもの（覚えておく理由がある off）。
    # ただ直されなかっただけの off は候補と同じ扱い（candidates.jsonl。古くなれば捨て、また直されれば数え直す）
    live = [e for e in allx if e["status"] in ("auto", "review") or e.get("manual") in MANUAL
            or (e["status"] == "off" and totals(e, vids)[2] > 0)]
    ids = {e["id"] for e in live}
    st["terms"] = [e for e in live if e["kind"] == "term" or e.get("cat") in TERM_KINDS]
    st["fixes"] = [e for e in live if not (e["kind"] == "term" or e.get("cat") in TERM_KINDS)]
    st["candidates"] = [e for e in allx if e["id"] not in ids]
    compact(st)
    count = {s: sum(e["status"] == s for e in entries(st)) for s in STATES}
    st.update(format=FORMAT, updated=dt.date.today().isoformat(), counts=count)
    (kdir / "rules").mkdir(parents=True, exist_ok=True)
    st["counts"]["rewrites"] = len(st["rewrites"])
    head = {k: st.get(k) for k in ("format", "channel", "updated", "next_id", "counts", "pruned")}
    head["about"] = ("学んだ直し（learn.py が書く。手で直さない）。terms=表記、fixes=言い回しなど（人が決めた off と、元に戻されて外した off も残す）。"
                     "videos=学んだ動画ごとの誤差と変換の内訳。観察中の候補は candidates.jsonl、長い差（カット・言い換え）は rewrites.jsonl。実行時に使うのは rules/learned.csv")
    parts = [f' "{k}": {json.dumps(v, ensure_ascii=False)}' for k, v in head.items()]
    parts.append(' "videos": {' + ",".join(f'\n  "{k}": {_one_line(v)}' for k, v in vids.items()) + "\n }")
    for sec in ("terms", "fixes"):
        parts.append(f' "{sec}": [' + ",".join(f"\n  {_one_line(e)}" for e in st[sec]) + "\n ]")
    (kdir / "learning.json").write_text("{\n" + ",\n".join(parts) + "\n}\n", encoding="utf-8")
    (kdir / "candidates.jsonl").write_text("".join(_one_line(e) + "\n" for e in st["candidates"]), encoding="utf-8")
    (kdir / "rewrites.jsonl").write_text("".join(_one_line(r) + "\n" for r in st["rewrites"]), encoding="utf-8")
    with (kdir / "rules" / rl.LEARNED).open("w", encoding="utf-8", newline="") as fp:
        w = csv.DictWriter(fp, fieldnames=CSV_FIELDS, lineterminator="\n")
        w.writeheader()
        for e in st["terms"] + st["fixes"]:
            if e["status"] in ("auto", "review"):
                w.writerows(rules_of(e, vids))
    (kdir / "knowledge.md").write_text(report(st), encoding="utf-8")
    return count


def _table(rows: list[dict], vids: dict, top: int | None = None) -> list[str]:
    out = ["| id | 状態 | 種類 | 直す前 → 直した後 | 直した/出た | 本数 | 出どころ | 例（直す前） |", "|---|---|---|---|---|---|---|---|"]
    for e in rows[:top]:
        done, seen, nv, src = summary(e, vids)
        mark = "（人）" if e.get("manual") in MANUAL else ""
        out.append(f"| {e['id']} | {e.get('status', '')}{mark} | {e.get('cat', '')} | {e['from'] or '（登録）'} → {e['to'] or '（消す）'} "
                   f"| {done}/{seen} | {nv} | {src} | {e.get('ex', '')} |")
    return out


def report(st: dict) -> str:
    vids, n = st["videos"], st["counts"]
    rank = {s: k for k, s in enumerate(STATES)}
    key = lambda e: (rank[e["status"]], -summary(e, vids)[0])  # noqa: E731
    cats: dict[str, int] = {}
    for e in st["terms"] + st["fixes"]:
        if e["status"] != "off":
            cats[e.get("cat", "")] = cats.get(e.get("cat", ""), 0) + 1
    top = CFG["report_top"]
    out = ["# ナレッジ（learn.py が作成。手で直さない。決めるときは learn.py set / term）", "",
           f"auto {n['auto']}（自動で当てる）・review {n['review']}（LLM に候補として出す）・off {n['off']}（外した）・"
           f"観察中 {n['observation']}（candidates.jsonl。捨てた候補 {st.get('pruned', 0)}）。引くときは `learn.py find 語`。", "",
           "効いている直しの種類: " + ("・".join(f"{k} {c}" for k, c in sorted(cats.items(), key=lambda x: -x[1])) or "まだ無い"), "",
           "## 誤差（直す前の文字起こしと、直した後の差）", "",
           "直された字＝短い差（max_change_chars 字以下）の字数。カット・言い換え＝長い差で消えた字。完成テロップとの差には編集のカットが入る。", "",
           "| 学んだもの | 出どころ | 日付 | 字数 | 直された字 | カット・言い換え | 変換の内訳（か所） |", "|---|---|---|---|---|---|---|"]
    for v in vids.values():
        kinds = "・".join(f"{k} {c}" for k, c in sorted(v.get("kinds", {}).items(), key=lambda x: -x[1]))
        out.append(f"| {v['name']} | {v['src']} | {v['date']} | {v.get('chars', 0)} | {v.get('diff_rate', 0):.1%} "
                   f"| {v.get('cut_rate', 0):.1%} | {kinds} |")
    out += ["", f"## 表記（用語・人名・異体字。似た書き方にも当てる。上位 {top} 件）", "", *_table(sorted(st["terms"], key=key), vids, top),
            "", f"## 言い回し・数字・削除・挿入（上位 {top} 件）", "", *_table(sorted(st["fixes"], key=key), vids, top),
            "", f"## 長い差（カット・言い換え。編集の判断なのでルールにはしない。全 {len(st['rewrites'])} か所は rewrites.jsonl、長い順に {top} 件）", "",
            *_rewrite_table(sorted(st["rewrites"], key=lambda r: -max(len(r["b"]), len(r["a"])))[:top], vids)]
    return "\n".join(out) + "\n"


def _rewrite_table(rows: list[dict], vids: dict) -> list[str]:
    cut = lambda x: x if len(x) <= 40 else x[:39] + "…"  # noqa: E731
    out = ["| 動画 | 種類 | 直前 | 直す前 | 直した後 |", "|---|---|---|---|---|"]
    for r in rows:
        v = vids.get(r["v"], {})
        out.append(f"| {v.get('name', r['v'])}（{v.get('src', '')}） | {r['k']} | {r['pre']} | {cut(r['b']) or '（無し）'} | {cut(r['a']) or '（無し）'} |")
    return out


# ---- 直す前と直した後を読む ----
def rows_of(path: Path) -> dict[str, dict]:
    return {r["id"]: r for r in rl.read_tsv(path)}


def read_fixed(path: Path) -> str:
    """人が直した版を 1 本の文字列にする。"""
    if path.suffix.lower() == ".tsv":
        return "".join(plain(r["text"]) for r in rl.read_tsv(path))
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".srt":
        lines = [ln for ln in text.splitlines() if ln.strip() and not ln.strip().isdigit() and "-->" not in ln]
        return "".join(plain(ln) for ln in lines)
    cards = load_cards(path, True)  # 完成テロップ.txt（[mm:ss.s - mm:ss.s] 本文、見出しは除く）
    return "".join("".join(c) for c in cards) if cards else "".join(plain(ln) for ln in text.splitlines())


def video_key(d: Path) -> str:
    pj = d / "proofread.json"
    if pj.exists():
        src = json.loads(pj.read_text(encoding="utf-8")).get("source") or {}
        if p := (src.get("path") if isinstance(src, dict) else src):
            return f"{Path(p).parent.name}/{Path(p).name}"
    return d.resolve().name


def build_pairs(d: Path, fixed: Path | None) -> list[Pair]:
    draft = rows_of(d / "draft.tsv")
    if fixed:  # 人の直し: 渡したもの（proofread.tsv、無ければ draft.tsv）と直した版
        ours = rows_of(d / "proofread.tsv") if (d / "proofread.tsv").exists() else draft
        return [Pair("".join(plain(r["text"]) for r in ours.values()), read_fixed(fixed))]
    if (d / "edits.tsv").exists():  # 校正の直し: --fix で auto を当て直す前の、LLM が書いたままの本文
        edits, _ = rl.read_edits(d / "edits.tsv")
        after = {r["id"]: r for r in rl.apply_edits(list(draft.values()), edits)[0]}
    elif (d / "proofread.tsv").exists():
        after = rows_of(d / "proofread.tsv")
    else:
        raise SystemExit(f"{d} に edits.tsv も proofread.tsv もありません（校正の後に実行する）")
    out = []
    for rid, r in draft.items():
        a = after.get(rid, {}).get("text", "")
        if a:  # 行ごと消した行は学ばない（カットしない方針。消すのは重複や幻聴だけ）
            out.append(Pair(plain(r["text"]), plain(a)))
    return out


LID = re.compile(r"L\d{4}")  # 学んだ直しのルール id（L0321、異体字 L0321i1、読み L0321y・L0321n）の元のエントリ


def drafted(d: Path) -> tuple[dict[str, int], set[str]]:
    """この回の下書きで、学んだ直しを自動で当てた行の数（エントリごと）と、候補として見せたエントリ。proofread.json の記録から。
    自動で当てた所は下書きから直す前の形が消えるので、本文だけを見ると証拠が消える。見せていない直しを
    校正が直さなかったのは、知らなかっただけで反証にならない。"""
    applied: dict[str, int] = {}
    shown: set[str] = set()
    pj = d / "proofread.json"
    if pj.exists():
        for r in json.loads(pj.read_text(encoding="utf-8")).get("rows", []):
            for m in {LID.match(str(x)) for x in r.get("applied", [])} - {None}:
                applied[m.group()] = applied.get(m.group(), 0) + 1
            shown |= {m.group() for c in r.get("review", []) if (m := LID.match(str(c.get("rule", ""))))}
    return applied, shown


def new_entry(st: dict, f: str, t: str, kind: str, cat: str, ex: str, vid: str) -> dict:
    e = {"id": f"L{st['next_id']:04d}", "from": f, "to": t, "kind": kind, "cat": cat, "ex": ex,
         "first": dt.date.today().isoformat(), "v": vid, "n": {}}
    st["next_id"] += 1
    return e


def observe(a: argparse.Namespace, kdir: Path) -> int:
    source = a.source or ("human" if a.fixed else "llm")
    name = a.video or video_key(a.dir)
    pairs = build_pairs(a.dir, a.fixed)
    digest = hashlib.sha1("\n".join(p.b + "\t" + p.a for p in pairs).encode()).hexdigest()[:16]
    st = load(kdir)
    vid = next((k for k, v in st["videos"].items() if v["name"] == name and v["src"] == source), None)
    if vid and st["videos"][vid].get("hash") == digest and not a.force:
        print(f"学んだ直し: {name}（{source}）は前と同じ入力なので飛ばしました（{kdir / 'knowledge.md'}）")
        return 0
    vid = vid or f"v{max((seq(v) for v in st['videos']), default=0) + 1}"
    base = rl.load_rules(rl.RULES_DIR)  # 学んだ直しを除いた既定のルール（同じ直しを二重に学ばない）
    for e in entries(st):
        e["n"].pop(vid, None)  # 同じ動画・出どころは学び直し（置き換え）
    by_fp = {fingerprint(e["from"], e["to"]): e for e in entries(st)}
    new = 0
    for (f, t), ev in events(pairs, base).items():
        if fingerprint(f, t) not in by_fp:
            e = new_entry(st, f, t, ev["kind"], ev["cat"], ev["ex"], vid)
            st["candidates"].append(e)
            by_fp[fingerprint(f, t)] = e
            new += 1
    joined = "\n".join(p.b for p in pairs)
    applied, shown = drafted(a.dir)
    for e in entries(st):  # 既にある直しも、この回で出た・直された・戻された回数を足す（off も数える。直されるようになれば戻る）
        k = applied.get(e["id"], 0)  # 下書きで自動で当てた行の数
        auto_kept = bool(k) or (e.get("status") == "auto" and e["to"] and e["to"] in joined)
        if not e["from"] or (e["from"] not in joined and not auto_kept):
            continue  # この回に出ていない形は数えない（全件の比べ直しはしない）
        done, seen = stats(pairs, e["from"], e["to"])
        back = stats(pairs, e["to"], e["from"])[0] if auto_kept else 0  # 自動で直した形を、校正か人が元に戻した回数
        if source == "llm" and not (done or k or e["id"] in shown):
            continue  # 校正に見せていない直し。直さなかったのは知らなかっただけなので数えない
        done, seen = done + max(0, k - back), seen + k  # 自動で当てて戻されなかった所は、直した回数に入れる
        if done or seen or back:
            e["n"][vid] = [done, seen, back]
            if done:
                e["last"] = vid
        if a.keep and (done or e.get("v") == vid):
            e["keep"] = 1  # 基準のサンプルで直された形は捨てない
    keep = a.keep or st["videos"].get(vid, {}).get("keep")
    st["videos"][vid] = {"name": name, "src": source, "date": dt.date.today().isoformat(), "hash": digest,
                         **({"keep": 1} if keep else {}), **profile(pairs)}
    st["rewrites"] = [r for r in st["rewrites"] if r["v"] != vid] + long_diffs(pairs, vid)
    count = save(kdir, st)
    pf = st["videos"][vid]
    print(f"学んだ直し: {name}（{source}）直された字 {pf['diff_rate']:.1%}・カット {pf['cut_rate']:.1%}。新しい形 {new} 件。"
          f"auto {count['auto']}・review {count['review']}・off {count['off']}・観察中 {count['observation']} → {kdir / 'knowledge.md'}")
    return 0


def add_term(st: dict, word: str, reading: str) -> dict:
    for e in st["terms"]:
        if e["kind"] == "term" and e["to"] == word:
            e["yomi"], e["manual"] = reading or e.get("yomi", ""), ""
            return e
    e = new_entry(st, "", word, "term", "表記", "（人が登録）", "")
    e["yomi"] = reading
    st["terms"].append(e)
    return e


def find(st: dict, q: str) -> list[dict]:
    """q にかかわる直し。効いている直しは表記・異体字・読みで、観察中の候補は表記と異体字で引く（候補の読みは調べない。速さのため）。"""
    qk, qy = yomi.itaiji_key(q), yomi.norm(yomi.reading(q))

    def hit(e: dict) -> bool:
        return q in e["from"] or q in e["to"] or qk in yomi.itaiji_key(e["from"] + "\t" + e["to"])

    def sounds(e: dict) -> bool:
        return len(qy) >= 2 and any(qy in yomi.norm(yomi.reading(s)) for s in (e["to"], e["from"], e.get("yomi", "")) if s)

    return [e for e in st["terms"] + st["fixes"] if hit(e) or sounds(e)] + [e for e in st["candidates"] if hit(e)]


def find_rewrites(st: dict, q: str) -> list[dict]:
    qk = yomi.itaiji_key(q)
    return [r for r in st["rewrites"] if q in r["b"] or q in r["a"] or qk in yomi.itaiji_key(r["b"] + "\t" + r["a"])]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--knowledge", type=Path, help="ナレッジの置き場所（既定は rules_lib.knowledge_dir）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    o = sub.add_parser("observe", help="直した差分を学ぶ")
    o.add_argument("--dir", type=Path, required=True, help="作業フォルダ（draft.tsv がある所）")
    o.add_argument("--fixed", type=Path, help="人が直した版（完成テロップ.txt・SRT・TSV）")
    o.add_argument("--source", choices=["llm", "human"], help="出どころ（既定: --fixed があれば human、無ければ llm）")
    o.add_argument("--video", help="動画の名前（既定: proofread.json の元動画）")
    o.add_argument("--force", action="store_true", help="前と同じ入力でも学び直す")
    o.add_argument("--keep", action="store_true", help="この回で学んだ形と長い差を、古くなっても捨てない（基準にするサンプル用）")
    t = sub.add_parser("term", help="表記を登録する（異体字と読みが同じ書き方をそろえる）")
    t.add_argument("word")
    t.add_argument("--yomi", default="", help="読み（ひらがな）。辞書の読みと違う人名などに")
    f = sub.add_parser("find", help="語にかかわる直しを引く")
    f.add_argument("word")
    sub.add_parser("list", help="一覧を表示する")
    s = sub.add_parser("set", help="人が状態を決める")
    s.add_argument("id")
    s.add_argument("state", choices=[*MANUAL, "clear"])
    a = ap.parse_args()
    kdir = a.knowledge or rl.knowledge_dir()
    if a.cmd == "observe":
        return observe(a, kdir)
    st = load(kdir)
    if a.cmd == "term":
        e = add_term(st, a.word, yomi.norm(a.yomi))
        save(kdir, st)
        rows = rules_of(e, st["videos"])
        print(f"{e['id']} {a.word} を登録しました。次の回から当てるもの: "
              + "、".join(f"{r['from']}→{r['to']}（{r['match']}・{r['mode']}）" for r in rows))
        if not yomi.available():
            print("pykakasi が無いので、読みでそろえるのは使えません（異体字だけ）。setup_env.py --install で入ります。")
        return 0
    if a.cmd == "find":
        rows, rw = find(st, a.word), find_rewrites(st, a.word)
        if rows:
            print("\n".join(_table(rows, st["videos"])))
        if rw:
            print(f"\n長い差（カット・言い換え）{len(rw)} か所:\n" + "\n".join(_rewrite_table(rw[:CFG["report_top"]], st["videos"])))
        if not rows and not rw:
            print(f"「{a.word}」にかかわる直しはありません（{kdir}）")
        return 0
    if a.cmd == "set":
        hit = [e for e in entries(st) if e["id"] == a.id]
        if not hit:
            sys.exit(f"{a.id} はありません（{kdir / 'learning.json'}）")
        e = hit[0]
        if a.state == "clear":
            e.pop("manual", None)
        else:
            e["manual"] = a.state
        save(kdir, st)
        how = "自動の判定に戻した" if a.state == "clear" else "人が決めたもの"
        print(f"{e['id']} {e['from'] or '（登録）'} → {e['to']} を {e['status']} にしました（{how}。次の回の prepare から効く）")
        return 0
    print(report(st) if entries(st) else f"まだ何も学んでいません（{kdir}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
