#!/usr/bin/env python3
"""直した差分を学び、次の回の文字起こしから当てる（ナレッジ）。本文は溜めず、直しの形と回数、動画ごとの誤差と変換の内訳だけを溜める。

使い方:
  python3 learn.py observe --dir DIR                   校正の直し（draft.tsv → edits.tsv を当てた本文）を学ぶ。finish の最後に自動で呼ばれる
  python3 learn.py observe --dir DIR --fixed 発話校正版 人が直した発話の本文（TXT・SRT・XML・TSV）との差を学ぶ
  python3 learn.py observe --dir DIR --video 案件ID      別素材でも同じ案件なら、観測明細を保って1案件として数える
  python3 learn.py observe ... --keep                  基準にするサンプル用。この回で学んだ形とカット・言い換えを、古くなっても捨てない
  python3 learn.py term 渡辺 [--yomi わたなべ]          表記を登録する。次の回から、異体字と読みが同じ書き方をそろえる
  python3 learn.py find 語                             その語にかかわる直しを引く（表記・異体字・読みのどれでも）
  python3 learn.py list                                概要（knowledge.md と同じ）
  python3 learn.py list --state review                  状態を指定して台帳を確認する
  python3 learn.py list --videos                        観測ID・素材・案件IDを確認する
  python3 learn.py list --write                         台帳から概要だけを書き直す
  python3 learn.py group --video 案件ID v1 v5          過去の観測明細を保ち、同じ案件として集計する
  python3 learn.py set L0003 off|review|auto|clear     人が決める。clear で自動の判定に戻す

置き場所（rules_lib.knowledge_dir。既定はスキルの knowledge/。TELOP_KNOWLEDGE_DIR か --knowledge で変えられる）:
  learning.json      ナレッジの入口。効いている直し（terms: 表記 / fixes: 言い回しなど。人が決めた・戻された off も）と、動画ごとの誤差・変換の内訳。
                     1 件 1 行なので grep でも引ける。観察中の候補はここに入れない（大きくしない）
  candidates.jsonl   観察中の候補と、直されなかっただけの off（1 行 1 件）。古い 1 回きりの候補は捨て、件数に上限がある（config の store）
  rewrites.jsonl     長い差（カット・言い換え）を 1 か所 1 行で。テロップにするときの編集の記録（ルールにはしない。find で引ける）
  rules/learned.csv  learning.json から作るルール。prepare と finish はこれだけを読む（JSON は開かない）
  knowledge.md       人が読む概要（直近の観測・よく使う直し）。詳細は list --state / find

速さのための約束:
  - 学ぶのはその 1 本だけ。同じ素材の同じ出どころの観測を差し替え、変更がなければ指紋で見分けて飛ばす。
  - 既にある直しは、その回の本文に出てくる形だけを数える（全件の比べ直しはしない）。
  - 実行時に読むのは rules/learned.csv だけ。LLM は台帳を読まない（当たった候補だけが review.md に出る）。

学び方:
  1. 直す前と直した後を文字でそろえ（空白・↵・｜・@話者 は除く）、短い差（max_change_chars 字以下）を拾う。長い差は言い換えかカット。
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
import io
import json
import re
import sys
import tempfile
import unicodedata
from collections import Counter
from contextlib import contextmanager
from heapq import nlargest, nsmallest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rules_lib as rl  # noqa: E402
import yomi  # noqa: E402
from transcript_source import (  # noqa: E402
    check_work_source, name_key, path_id, path_key, read_proofread_record, read_work_transcript, recorded_path,
    same_source, source_path, source_range, work_transcript_path,
)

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
PENDING = ".learn-pending"
OUTPUTS = ("learning.json", "candidates.jsonl", "rewrites.jsonl", "knowledge.md", f"rules/{rl.LEARNED}")


def plain(text: str) -> str:
    """比べる形。↵・｜・@話者・空白を除く。"""
    return "".join(t for _, t in rl.split_parts(text, "")).replace(rl.LINE_BREAK, "").replace(" ", "").replace("　", "")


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


def publish_pending(kdir: Path) -> None:
    pending = kdir / PENDING
    if pending.is_dir():
        for name in OUTPUTS:
            staged = pending / name
            if staged.exists():
                staged.replace(kdir / name)
        if (pending / "rules").exists():
            (pending / "rules").rmdir()
        pending.rmdir()


@contextmanager
def knowledge_lock(kdir: Path):
    """止まったプロセスのロックは OS が解放する。排他中に保留中の世代を復旧する。"""
    kdir.mkdir(parents=True, exist_ok=True)
    with rl.file_lock(kdir / ".learn.lock"):
        publish_pending(kdir)
        yield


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
    by_video = {}
    for v, observation in e["n"].items():
        video = videos.get(v, {})
        key = video.get("key") or video.get("name", v)
        rank = (video.get("src") == "human", seq(v))
        previous = by_video.get(key)
        if previous is None or rank > previous[0]:
            by_video[key] = (rank, observation)
    adopted = 0
    for (is_human, _), (x, y, z) in by_video.values():
        done, seen, back = done + x, seen + y, back + z
        if x:
            adopted += 1
            human |= is_human
    return done, seen, back, adopted + pa[3], human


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
    """古い未採用候補を整理する。残る候補は、同じ動画を学び直せるように観測の明細を保つ。"""
    s, vids = CFG["store"], st["videos"]
    latest = max((seq(v) for v in vids), default=0)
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


def rule_reading(word: str, previous: dict[str, str]) -> str:
    return yomi.norm(yomi.reading(word)) or previous.get(yomi.itaiji_key(word), "")


def rules_of(e: dict, videos: dict, previous: dict[str, str]) -> list[dict]:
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
        y = yomi.norm(e.get("yomi", "")) or rule_reading(tw, previous)
        if len(y) >= 3:
            if e["kind"] == "term":
                out.append(row(f"{i}y", y, tw, "yomi", s, f"登録した表記 {tw}（読み {y}）。読みが同じ別の書き方をそろえる"))
            out.append(row(f"{i}n", y, tw, "yomi-near", "review",
                           f"読みが {tw}（{y}）と同じか近い語。過去に {tw} と直した（{i}）。話の筋に合えば {tw} に"))
    elif e["kind"] == "replace" and e.get("cat") == "言い回し" and s == "auto":
        # 確かな直し（auto）だけを読みで広げる（何かって言 ↔ なにかってゆう）。候補から広げると外れる（09 で 0/3）
        y = rule_reading(e["from"], previous)
        if len(y) >= 3:
            out.append(row(f"{i}y", y, e["to"], "yomi", "review",
                           f"「{e['from']}」と読みが同じ言い回し。過去に「{e['to']}」と直した（{i}）。文脈に合えば同じように直す"))
    return out


def previous_readings(kdir: Path, st: dict) -> dict[str, str]:
    """pykakasi がない環境でも、前回の辞書で得た読みを使う。"""
    path = kdir / "rules" / rl.LEARNED
    if yomi.available() or not path.exists():
        return {}
    by_id = {e["id"]: e for e in entries(st)}
    readings = {}
    with path.open(encoding="utf-8", newline="") as fp:
        for row in csv.DictReader(fp):
            if row["match"] == "yomi-near":
                word = row["to"]
            elif row["match"] == "yomi" and (entry := by_id.get(row["id"][:-1])):
                word = entry["to"] if entry["kind"] == "term" else entry["from"]
            else:
                continue
            readings[yomi.itaiji_key(word)] = yomi.norm(row["from"])
    return readings


def learned_rows(st: dict, previous: dict[str, str]) -> list[dict]:
    active = [e for e in st["terms"] + st["fixes"] if e["status"] in ("auto", "review")]
    preferred = {yomi.itaiji_key(e["to"]): e["to"] for e in active if e["kind"] == "term"}
    # 動作の同じ候補は１行にまとめ、手動指定、登録語、自動適用の順に代表を決める。
    selected = {}
    for e in active:
        term = term_of(e["from"], e["to"]) if e.get("cat") == "異体字" else None
        if term and preferred.get(yomi.itaiji_key(term[1]), term[1]) != term[1] and not e.get("manual"):
            continue
        for row in rules_of(e, st["videos"], previous):
            trigger = (row["match"], row["from"], row["scope"])
            key = (*trigger, row["to"])
            priority = (bool(e.get("manual")), e["kind"] == "term", row["mode"] == "auto", -int(e["id"][1:]))
            if key not in selected or priority > selected[key][0]:
                selected[key] = (priority, row)
    by_trigger = {}
    for key, pair in selected.items():
        by_trigger.setdefault(key[:-1], []).append(pair)
    for matches in by_trigger.values():
        if len(matches) > 1:
            manual = [r for priority, r in matches if priority[0] and r["mode"] == "auto"]
            for _, row in matches:
                if len(manual) != 1 or row is not manual[0]:
                    row["mode"] = "review"
    return [row for _, row in selected.values()]


def _one_line(v) -> str:
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))


def save(kdir: Path, st: dict, *, prune: bool = True) -> dict[str, int]:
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
    if prune:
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
    csv_buffer = io.StringIO(newline="")
    writer = csv.DictWriter(csv_buffer, fieldnames=CSV_FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(learned_rows(st, previous_readings(kdir, st)))
    contents = ("{\n" + ",\n".join(parts) + "\n}\n",
                "".join(_one_line(e) + "\n" for e in st["candidates"]),
                "".join(_one_line(r) + "\n" for r in st["rewrites"]),
                report(st), csv_buffer.getvalue())
    with tempfile.TemporaryDirectory(prefix=".learn-stage-", dir=kdir) as stage:
        staged = Path(stage)
        (staged / "rules").mkdir()
        for name, content in zip(OUTPUTS, contents):
            with (staged / name).open("w", encoding="utf-8", newline="\n") as fp:
                fp.write(content)
        staged.replace(kdir / PENDING)
    publish_pending(kdir)
    return count


def _table(rows: list[dict], vids: dict, top: int | None = None) -> list[str]:
    out = ["| id | 状態 | 種類 | 直す前 → 直した後 | 直した/出た | 本数 | 出どころ | 例（直す前） |", "|---|---|---|---|---|---|---|---|"]
    for e in rows[:top]:
        done, seen, nv, src = summary(e, vids)
        mark = "（人）" if e.get("manual") in MANUAL else ""
        out.append(f"| {e['id']} | {e.get('status', '')}{mark} | {e.get('cat', '')} | {e['from'] or '（登録）'} → {e['to'] or '（消す）'} "
                   f"| {done}/{seen} | {nv} | {src} | {e.get('ex', '')} |")
    return out


def cell(value: str, limit: int) -> str:
    text = " ".join(value.split()).replace("|", "｜")
    return text if len(text) <= limit else text[:limit - 1] + "…"


def recent_videos(videos: dict, count: int) -> list[str]:
    return nlargest(count, videos, key=lambda v: (videos[v].get("date", ""), seq(v)))


def report(st: dict) -> str:
    vids = st["videos"]
    rules = entries(st)
    counts = Counter(e["status"] for e in rules)
    limits = CFG["summary"]
    out = ["# ナレッジの概要", "",
           f"自動 {counts['auto']} 件・校正候補 {counts['review']} 件・無効 {counts['off']} 件・観察中 {counts['observation']} 件。",
           f"観測 {len(vids)} 件・保管中の長い差 {len(st['rewrites'])} 件。詳細は `learn.py find 語` または `learn.py list --state review`。",
           "", f"## 最近の観測（最大 {limits['recent_observations']} 件）", "",
           "| 案件 | 出どころ | 日付 | 短い修正 | カット・言い換え |", "|---|---|---|---:|---:|"]
    for key in recent_videos(vids, limits["recent_observations"]):
        v = vids[key]
        out.append(f"| {cell(v['name'], 48)} | {v['src']} | {v['date']} | {v.get('diff_rate', 0):.1%} "
                   f"| {v.get('cut_rate', 0):.1%} |")
    out += ["", f"## よく使う直し（自動・校正候補から各 {limits['rules_per_state']} 件まで）", "",
            "| ID | 状態 | 直す前 → 直した後 | 直した回数 |", "|---|---|---|---:|"]
    for state, label in (("auto", "自動"), ("review", "校正候補")):
        ranked = ((totals(e, vids)[0], e) for e in rules if e["status"] == state)
        for done, e in nsmallest(limits["rules_per_state"], ranked, key=lambda item: (-item[0], item[1]["id"])):
            before = cell(e["from"], 24) or "（登録）"
            after = cell(e["to"], 24) or "（消す）"
            out.append(f"| {e['id']} | {label} | {before} → {after} | {done} |")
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
    """人が直した発話本文を 1 本の文字列にする。"""
    from telop_files import has_txt_timestamps, read_cues, read_text

    suffix = path.suffix.lower()
    if suffix == ".tsv":
        return "".join(plain(r["text"]) for r in rl.read_tsv(path))
    if suffix == ".txt":
        text = read_text(path)
        if not has_txt_timestamps(text):
            return "".join(plain(ln) for ln in text.splitlines())
    return "".join(plain(line) for cue in read_cues(path, skip_headings=True) for line in cue.lines)


def video_identity(d: Path, videos: dict) -> tuple[str, str, set[str]]:
    if work_transcript_path(d).is_file():
        src = read_work_transcript(d).get("source")
    else:
        src = read_proofread_record(d).get("source")
        check_work_source(d, recorded_path(src))
    if original := recorded_path(src):
        path = source_path(original)
        start, duration = source_range(src)

        def key_of(value: Path) -> str:
            identity = _one_line([path_key(value), start, duration])
            return "media:" + hashlib.sha256(identity.encode()).hexdigest()

        name = f"{path.parent.name}/{path.name}"
        key = key_of(path)
        aliases = {key_of(original)}
        # 旧形式の表示名から綴りを復元でき、同じ実ファイルを指す場合だけ旧キーも使う。
        if sys.platform == "darwin":
            old_names = {v.get("name", "") for v in videos.values()}
            for old_name in old_names - {name}:
                if name_key(old_name) == name_key(name):
                    previous = path.parent.parent / old_name
                    if same_source(previous, path):
                        aliases.add(key_of(previous))
        return key, name, aliases - {key}
    resolved = d.resolve()
    return f"dir:{path_id(resolved)}", resolved.name, set()


def observation_ids(videos: dict, identity: str, name: str, explicit: str | None,
                    aliases: set[str] | None = None) -> tuple[str, list[str]]:
    """案件の集計キーと、今回の素材に対応する観測だけを返す。"""
    legacy_names = {name, explicit} if identity.startswith("media:") or not explicit else {explicit}
    identities = {identity, *(aliases or ())}
    matches = []
    groups = set()
    for vid, record in videos.items():
        key = record.get("key") or ""
        material = record.get("media")
        if (
            key in identities or material in identities
            or (not key and record["name"] in legacy_names)
            or (key.startswith("video:") and not material and record["name"] == name)
        ):
            matches.append(vid)
            if key.startswith("video:"):
                groups.add(key)
    key = f"video:{explicit}" if explicit else min(groups, default=identity)
    if groups - {key}:
        raise ValueError(f"{name} は別の案件IDで登録されています。登録済みの案件IDを指定してください。"
                         f"（{'、'.join(sorted(group.removeprefix('video:') for group in groups))}）")
    return key, matches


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


LID = re.compile(r"L\d{4,}")  # 学んだ直しのルール id（L0321、異体字 L0321i1、読み L0321y・L0321n）の元のエントリ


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
    st = load(kdir)
    vids = st["videos"]
    identity, default_name, aliases = video_identity(a.dir, vids)
    name = a.video or default_name
    pairs = build_pairs(a.dir, a.fixed)
    if not pairs or not any(p.b for p in pairs):
        sys.exit(f"{a.dir} に比較できる下書きがありません")
    if a.fixed and not any(p.a for p in pairs):
        sys.exit(f"{a.fixed} に比較できる本文がありません")
    digest = hashlib.sha1("\n".join(p.b + "\t" + p.a for p in pairs).encode()).hexdigest()[:16]
    key, matching = observation_ids(vids, identity, default_name, a.video, aliases)
    vid = max((v for v in matching if vids[v]["src"] == source), key=seq, default=None)
    changed_key = False
    for v in matching:
        record = vids[v]
        material = identity if key != identity else None
        if record.get("key") != key or record.get("media") != material:
            record["key"] = key
            if material:
                record["media"] = material
            else:
                record.pop("media", None)
            changed_key = True
    if vid and vids[vid].get("hash") == digest and not a.force and (not a.keep or vids[vid].get("keep")):
        if changed_key:
            save(kdir, st, prune=False)
        print(f"学んだ直し: {name}（{source}）は前と同じ入力なので飛ばしました（{kdir / 'knowledge.md'}）")
        return 0
    if any(any(seq(e.get("v")) <= seq(v) < min((seq(n) for n in e["n"]), default=float("inf"))
               for v in matching) for e in entries(st) if e.get("past")):
        sys.exit(f"{name} の以前の観測は旧形式の集計に含まれる可能性があり、重複なしで置き換えられません。"
                 "当時の案件を使って別のナレッジディレクトリから組み直してください。")
    vid = vid or f"v{max((seq(v) for v in vids), default=0) + 1}"
    base = rl.load_rules(rl.RULES_DIR)  # 学んだ直しを除いた既定のルール（同じ直しを二重に学ばない）
    previous_observations = {}
    for e in entries(st):
        if observation := e["n"].pop(vid, None):
            previous_observations[e["id"]] = observation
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
        # 自動適用したままの箇所から新しい採用実績を作らない。再学習時は確認済みの回数の範囲で保持する。
        previous_done = previous_observations.get(e["id"], [0])[0]
        retained = min(max(0, previous_done - done), max(0, k - back))
        done, seen = done + retained, seen + retained + min(k, back)
        if done or seen or back:
            e["n"][vid] = [done, seen, back]
        if a.keep and (done or e.get("v") == vid):
            e["keep"] = 1  # 基準のサンプルで直された形は捨てない
    for e in entries(st):
        last = max((v for v, n in e["n"].items() if n[0]), key=seq, default=None)
        if last:
            e["last"] = last
        elif not e.get("past"):
            e.pop("last", None)
    keep = a.keep or vids.get(vid, {}).get("keep")
    vids[vid] = {"name": default_name, "key": key, "src": source, "date": dt.date.today().isoformat(), "hash": digest,
                 **({"media": identity} if key != identity else {}),
                 **({"keep": 1} if keep else {}), **profile(pairs)}
    st["rewrites"] = [r for r in st["rewrites"] if r["v"] != vid] + long_diffs(pairs, vid)
    count = save(kdir, st)
    pf = st["videos"][vid]
    print(f"学んだ直し: {name}（{source}）直された字 {pf['diff_rate']:.1%}・カット {pf['cut_rate']:.1%}。新しい形 {new} 件。"
          f"auto {count['auto']}・review {count['review']}・off {count['off']}・観察中 {count['observation']} → {kdir / 'knowledge.md'}")
    return 0


def add_term(st: dict, word: str, reading: str) -> dict:
    word = word.strip()
    if not word:
        sys.exit("登録する表記を指定してください")
    key = yomi.itaiji_key(word)
    matches = [e for e in st["terms"] if e["kind"] == "term" and yomi.itaiji_key(e["to"]) == key]
    if matches:
        e, *duplicates = sorted(matches, key=lambda item: int(item["id"][1:]))
        e["to"], e["yomi"] = word, reading or e.get("yomi", "")
        for duplicate in duplicates:
            e.setdefault("aliases", []).extend([duplicate["id"], *duplicate.get("aliases", [])])
            if duplicate.get("manual") and not e.get("manual"):
                e["manual"] = duplicate["manual"]
            st["terms"].remove(duplicate)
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


def group_observations(a: argparse.Namespace, kdir: Path, st: dict) -> int:
    vids = st["videos"]
    selected = dict.fromkeys(a.ids)
    if missing := selected.keys() - vids.keys():
        raise ValueError(f"観測IDが見つかりません。{'、'.join(sorted(missing))}")
    key = f"video:{a.video}"
    for vid in selected:
        current = vids[vid].get("key") or ""
        if current.startswith("video:") and current != key:
            raise ValueError(f"{vid} は案件ID {current.removeprefix('video:')} に登録されています。")
    for vid in selected:
        record = vids[vid]
        current = record.get("key") or ""
        if current.startswith(("media:", "dir:")):
            record["media"] = current
        record["key"] = key
    save(kdir, st, prune=False)
    print(f"案件ID {a.video} で {'、'.join(selected)} を集計します。観測明細は保持しました。")
    return 0


def run_command(a: argparse.Namespace, kdir: Path) -> int:
    if a.cmd == "observe":
        return observe(a, kdir)
    st = load(kdir)
    if a.cmd == "group":
        return group_observations(a, kdir, st)
    if a.cmd == "term":
        e = add_term(st, a.word, yomi.norm(a.yomi))
        save(kdir, st)
        rows = [r for r in learned_rows(st, previous_readings(kdir, st)) if LID.match(r["id"])[0] == e["id"]]
        detail = "、".join(f"{r['from']}→{r['to']}（{r['match']}・{r['mode']}）" for r in rows)
        print(f"{e['id']} {e['to']} を {e['status']} で登録しました。" + (f" 次の回から当てるもの {detail}" if detail else ""))
        if not yomi.available():
            print("pykakasi を追加すると、読みが同じ・近い語との照合も使えます。")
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
        e = next((e for e in entries(st) if a.id == e["id"] or a.id in e.get("aliases", [])), None)
        if not e:
            sys.exit(f"{a.id} はありません（{kdir / 'learning.json'}）")
        if a.state == "clear":
            e.pop("manual", None)
        else:
            e["manual"] = a.state
        save(kdir, st)
        how = "自動の判定に戻した" if a.state == "clear" else "人が決めたもの"
        print(f"{e['id']} {e['from'] or '（登録）'} → {e['to']} を {e['status']} にしました（{how}。次の回の prepare から効く）")
        return 0
    if a.state:
        rows = sorted((e for e in entries(st) if e.get("status") == a.state),
                      key=lambda e: int(e["id"][1:]))
        selected = rows[a.offset:a.offset + a.limit]
        print(f"{a.state} {len(rows)} 件（このページ {len(selected)} 件、開始位置 {a.offset}）")
        if selected:
            print("\n".join(_table(selected, st["videos"])))
        return 0
    if a.videos:
        videos = st["videos"]
        selected = recent_videos(videos, a.offset + a.limit)[a.offset:]
        print(f"観測 {len(videos)} 件（このページ {len(selected)} 件、開始位置 {a.offset}）")
        if selected:
            print("\n| 観測ID | 素材 | 案件ID | 出どころ | 日付 | 字数 | 短い修正 | カット・言い換え | 変換の内訳 |"
                  "\n|---|---|---|---|---|---:|---:|---:|---|")
        for key in selected:
            v = videos[key]
            kinds = "・".join(f"{kind} {n}" for kind, n in sorted(v.get("kinds", {}).items(), key=lambda item: -item[1]))
            group = v.get("key") or ""
            project = group.removeprefix("video:") if group.startswith("video:") else "—"
            print(f"| {key} | {cell(v['name'], 100)} | {cell(project, 100)} | {v['src']} | {v['date']} | {v.get('chars', 0)} "
                  f"| {v.get('diff_rate', 0):.1%} | {v.get('cut_rate', 0):.1%} | {kinds} |")
        return 0
    overview = report(st)
    if a.write:
        with tempfile.TemporaryDirectory(prefix=".learn-report-", dir=kdir) as temp:
            staged = Path(temp) / "knowledge.md"
            staged.write_text(overview, encoding="utf-8")
            staged.replace(kdir / staged.name)
    print(overview, end="")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--knowledge", type=Path, help="ナレッジの置き場所（既定は rules_lib.knowledge_dir）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    o = sub.add_parser("observe", help="直した差分を学ぶ")
    o.add_argument("--dir", type=Path, required=True, help="作業フォルダ（draft.tsv がある所）")
    o.add_argument("--fixed", type=Path, help="人が校正した発話本文（TXT・SRT・XML・TSV）。装飾や編集カットを含む完成見本は比較用")
    o.add_argument("--source", choices=["llm", "human"], help="出どころ（既定: --fixed があれば human、無ければ llm）")
    o.add_argument("--video", help="同じ案件の別素材をまとめて集計する案件ID（既定: 登録済みの案件ID、または素材のパスと範囲）")
    o.add_argument("--force", action="store_true", help="前と同じ入力でも学び直す")
    o.add_argument("--keep", action="store_true", help="この回で学んだ形と長い差を、古くなっても捨てない（基準にするサンプル用）")
    t = sub.add_parser("term", help="表記を登録する（異体字と読みが同じ書き方をそろえる）")
    t.add_argument("word")
    t.add_argument("--yomi", default="", help="読み（ひらがな）。辞書の読みと違う人名などに")
    f = sub.add_parser("find", help="語にかかわる直しを引く")
    f.add_argument("word")
    listing = sub.add_parser("list", help="概要または状態別の台帳を表示する")
    mode = listing.add_mutually_exclusive_group()
    mode.add_argument("--state", choices=STATES, help="状態で絞った詳細")
    mode.add_argument("--videos", action="store_true", help="案件ごとの観測と変換の内訳を表示する")
    mode.add_argument("--write", action="store_true", help="knowledge.md の概要だけを更新する")
    listing.add_argument("--limit", type=int, default=40, help="詳細の1ページあたりの件数")
    listing.add_argument("--offset", type=int, default=0, help="詳細で先頭から飛ばす件数")
    grouping = sub.add_parser("group", help="既存の観測明細を保ち、同じ案件として集計する")
    grouping.add_argument("--video", required=True, help="共通の案件ID")
    grouping.add_argument("ids", nargs="+", help="list --videos に出る観測ID（v1 など）")
    s = sub.add_parser("set", help="人が状態を決める")
    s.add_argument("id")
    s.add_argument("state", choices=[*MANUAL, "clear"])
    a = ap.parse_args()
    if a.cmd in {"observe", "group"} and a.video is not None:
        a.video = a.video.strip()
        if not a.video:
            ap.error("--video は空でない案件IDを指定してください")
    if a.cmd == "list" and (a.limit < 1 or a.offset < 0):
        ap.error("--limit は1以上、--offset は0以上を指定してください")
    kdir = a.knowledge or rl.knowledge_dir()
    try:
        with knowledge_lock(kdir):
            return run_command(a, kdir)
    except (OSError, ValueError) as e:
        sys.exit(f"ナレッジの処理に失敗しました（{kdir}）\n{e}")


if __name__ == "__main__":
    sys.exit(main())
