#!/usr/bin/env python3
"""LLM の校正を draft.tsv に当てて proofread.tsv を作り、rules/ に照らして監査する（step4）。

使い方:
  python3 check_proofread.py work/<案件ID>/telop            # 監査だけ
  python3 check_proofread.py work/<案件ID>/telop --fix      # auto ルールを当て直して proofread.tsv に書き戻す

edits.tsv（LLM が直す行だけを `id<TAB>本文` で書いたもの）があれば、毎回それを draft.tsv に当てて
proofread.tsv を作り直してから監査する。edits.tsv が無ければ、手で作った proofread.tsv をそのまま監査する。

NG（直すまで次へ進めない。終了コード 1）:
  edits.tsv の形が違う・draft.tsv に無い id がある / 行数・id が draft.tsv と違う / 話者 id が speakers.json に無い / 列の数が違う
  句読点・全角スペース・行頭行末の空白が残っている / auto ルールがまだ当たる（--fix で直る）
  保護語のある行を丸ごと消し、隣の行にも残らない（単独のケバ取り・相槌を除く）
注意（目で確かめる。終了コード 0）:
  保護語が減った / 原文から大きく変わった（要約していないか） / 話者が unknown のまま / 見慣れない記号
  確信度の低い文字を書き換えた（推測で直していないか）
参考:
  review の候補が残っている数（残してよいものもある）、消した行の数
書き出すもの:
  listen.md  人が音声を聞き直す所の一覧（時刻つき）。確信度の低い文字を含む行を、書き換えた行から順に並べる
"""
from __future__ import annotations

import argparse
import difflib
import json
import sys
import unicodedata
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rules_lib as rl  # noqa: E402

SIMILARITY_WARN = 0.6  # draft との一致率がこれ未満なら「要約していないか」を確かめる
SHOW = 8  # 種類ごとに表示する件数


def mmss(sec: float) -> str:
    return f"{int(sec // 60):02d}:{sec % 60:05.2f}"


def write_listen(rows: list[tuple[bool, dict, str, str]], path: Path) -> None:
    """確信度の低い文字を含む行を、人が聞き直す一覧にする。書き換えた行（推測の恐れ）を先に出す。"""
    rows = sorted(rows, key=lambda x: (not x[0], x[1]["start"]))
    out = ["# 人が音声を聞き直す所", "",
           "whisper が自信のなかった文字（確信度が低い）を含む行です。",
           "「書き換え」は校正で別の語にした行で、推測で直している恐れがあります。音声を聞いて確かめてください。", "",
           "| 時刻 | 書き換え | 自信がない文字 | 下書き | 校正後 |", "|---|---|---|---|---|"]
    for changed, j, before, after in rows:
        out.append(f"| {mmss(j['start'])} | {'書き換え' if changed else ''} | {j['low_confidence']} | {before} | {after} |")
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def odd_symbols(text: str, allowed: str) -> set[str]:
    return {c for c in text if unicodedata.category(c)[0] in "PS" and c not in allowed and c not in "｜|@_"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dir", type=Path, help="draft.tsv と proofread.tsv があるフォルダ")
    ap.add_argument("--rules-dir", type=Path, default=rl.RULES_DIR)
    ap.add_argument("--fix", action="store_true", help="auto ルールを当て直して proofread.tsv に書き戻す")
    a = ap.parse_args()

    draft_p, proof_p, edits_p = a.dir / "draft.tsv", a.dir / "proofread.tsv", a.dir / "edits.tsv"
    if not proof_p.exists() and not edits_p.exists():
        print(f"{edits_p} がありません。直す行だけを `id<タブ>本文` で書いてから実行してください（references/proofread-guide.md）。",
              file=sys.stderr)
        return 2
    rules = rl.load_rules(a.rules_dir)
    fillers = [r for r in rules if r.file == "fillers.csv" and r.mode != "protect" and not r.to]
    speakers = set(json.loads((a.rules_dir / "speakers.json").read_text(encoding="utf-8"))["speakers"])
    allowed = json.loads((a.rules_dir / "format.json").read_text(encoding="utf-8"))["allowed_symbols"]
    try:
        draft = rl.read_tsv(draft_p)
        if edits_p.exists():  # edits.tsv が正。proofread.tsv はそこから毎回作る
            edits, errors = rl.read_edits(edits_p)
            built, more = rl.apply_edits(draft, edits)
            if errors + more:
                print(f"NG edits.tsv: {len(errors + more)} 件", *(f"   {m}" for m in (errors + more)[:SHOW]), sep="\n")
                return 1
            rl.write_tsv(built, proof_p)
            print(f"edits.tsv の {len(edits)} 行を draft.tsv に当てて {proof_p.name} を作りました"
                  + ("（直しが 0 行。校正を忘れていないか）" if not edits else ""))
        proof = rl.read_tsv(proof_p)
    except ValueError as e:
        print(f"NG {e}", file=sys.stderr)
        return 1

    ng: dict[str, list[str]] = {}
    warn: dict[str, list[str]] = {}
    add = lambda d, k, msg: d.setdefault(k, []).append(msg)  # noqa: E731

    if [r["id"] for r in draft] != [r["id"] for r in proof]:
        dids, pids = [r["id"] for r in draft], [r["id"] for r in proof]
        first = next((i for i, (x, y) in enumerate(zip(dids, pids)) if x != y), min(len(dids), len(pids)))
        add(ng, "行数・id", f"draft {len(dids)} 行 / proofread {len(pids)} 行。最初のずれ: {first + 2} 行目付近")
    by_id = {r["id"]: r for r in draft}
    meta_p = a.dir / "proofread.json"  # apply_rules.py が書く。時刻と確信度の低い文字がある
    meta = {str(r["id"]): r for r in json.loads(meta_p.read_text(encoding="utf-8"))["rows"]} if meta_p.exists() else {}
    listen: list[tuple[bool, dict, str, str]] = []
    order = {r["id"]: i for i, r in enumerate(draft)}
    texts = {"draft": [r["text"] for r in draft],
             "proof": [" ".join(t for _, t in rl.split_parts(r["text"], r["speaker"])) for r in proof]}

    def neighbors(rid: str, key: str) -> list[str]:
        i = order[rid]
        return texts[key][max(0, i - 1): i + 2]

    fixed, review_left, emptied, unknown = 0, Counter(), 0, []
    for r in proof:
        tag = f"{r['id']}"
        if r["error"]:
            add(ng, "列の数", f"{proof_p.name} {r['line']} 行目: {r['error']}")
        parts = rl.split_parts(r["text"], r["speaker"])
        if not parts:
            emptied += 1
        for sp, _ in parts:
            if sp not in speakers:
                add(ng, "話者 id", f"{tag}: {sp!r}（使えるのは {', '.join(sorted(speakers))}）")
            elif sp == "unknown":
                unknown.append(tag)
        new_parts = []
        for sp, text in parts:
            auto, hit = rl.apply_auto(text, rules)
            if hit:
                add(ng, "auto ルールがまだ当たる", f"{tag}: {', '.join(hit)}「{text}」→「{auto}」")
            new_parts.append((sp, auto))
            for h in rl.review_hits(auto, rules):
                review_left[h["rule"]] += 1
            if odd := odd_symbols(auto, allowed):
                add(warn, "見慣れない記号", f"{tag}: {''.join(sorted(odd))}「{auto}」")
            if auto != text and a.fix:
                fixed += 1
        if a.fix and parts:
            r["text"] = "｜".join(t if sp == r["speaker"] else f"@{sp} {t}" for sp, t in new_parts)
        body = " ".join(t for _, t in (new_parts if a.fix else parts))
        if d := by_id.get(r["id"]):
            # 単独の相槌・ケバの削除は候補ルールで照合する。「そうだね」の全削除も文脈で許容する。
            deleted_filler = bool(d["text"] and not body) and any(
                not rule.apply(d["text"]).strip() for rule in fillers
            )
            before, after = rl.protect_counts(d["text"], rules), rl.protect_counts(body, rules)
            lost = [k for k in before if after[k] < before[k]]
            if lost and not deleted_filler:
                # 語を隣の行へ移してよい（「今日はね」を前の行へ、など）。前後1行を合わせても減っていれば注意にする
                wb, wa = (rl.protect_counts(" ".join(neighbors(r["id"], key)), rules) for key in ("draft", "proof"))
                if lost := [k for k in lost if wa[k] < wb[k]]:
                    messages = warn if body else ng
                    add(messages, "保護語が減った", f"{tag}: {', '.join(lost)}「{d['text']}」→「{body}」")
            if (j := meta.get(r["id"])) and j.get("low_confidence"):
                # 下書きに残っている「自信がない文字」が校正後に消えていたら、そこを書き換えている
                gone = Counter(j["low_confidence"]) & Counter(d["text"]) - Counter(body)
                listen.append((bool(gone), j, d["text"], body))
                if gone:
                    add(warn, "確信度の低い文字を書き換えた（推測で直していないか。listen.md）",
                        f"{tag} {mmss(j['start'])}: {''.join(gone.elements())}「{d['text']}」→「{body}」")
            ratio = difflib.SequenceMatcher(None, d["text"], body, autojunk=False).ratio()
            if ratio < SIMILARITY_WARN and not deleted_filler:
                add(warn, "原文から大きく変わった（要約していないか）", f"{tag}: {ratio:.2f}「{d['text']}」→「{body}」")

    write_listen(listen, a.dir / "listen.md")
    if unknown:
        ids = list(dict.fromkeys(unknown))
        add(warn, f"話者が unknown のまま（{len(ids)} 行。書き出しでは主話者のトラックに入る）", "id " + ", ".join(ids))
    if a.fix and fixed:
        rl.write_tsv(proof, proof_p)
        ng.pop("auto ルールがまだ当たる", None)
        print(f"--fix: {fixed} 箇所に auto ルールを当てて {proof_p} に書き戻しました")

    for title, d in (("NG", ng), ("注意", warn)):
        for k, msgs in d.items():
            print(f"{title} {k}: {len(msgs)} 件")
            for m in msgs[:SHOW]:
                print(f"   {m}")
            if len(msgs) > SHOW:
                print(f"   …ほか {len(msgs) - SHOW} 件")
    top = "、".join(f"{k}×{v}" for k, v in review_left.most_common(10)) or "なし"
    print(f"参考 行 {len(proof)}（消した行 {emptied}）、残っている review の候補: {top}")
    if listen:
        print(f"参考 聞き直す所 {len(listen)} 行（うち書き換え {sum(c for c, *_ in listen)}）→ {a.dir / 'listen.md'}")
    where = "edits.tsv に、その id の行を書いて" if edits_p.exists() else "proofread.tsv で"
    print("結果: " + (f"NG（{where}直してから、もう一度）" if ng else "OK（compose_telops.py へ進めます）"))
    return 1 if ng else 0


if __name__ == "__main__":
    sys.exit(main())
