#!/usr/bin/env python3
"""LLM が直した proofread.tsv を、draft.tsv と rules/ に照らして監査する（step4）。

使い方:
  python3 check_proofread.py work/<案件ID>/telop            # 監査だけ
  python3 check_proofread.py work/<案件ID>/telop --fix      # auto ルールを当て直して proofread.tsv に書き戻す

NG（直すまで次へ進めない。終了コード 1）:
  行数・id が draft.tsv と違う / 話者 id が speakers.json に無い / 列の数が違う
  句読点・全角スペース・行頭行末の空白が残っている / auto ルールがまだ当たる（--fix で直る）
注意（目で確かめる。終了コード 0）:
  保護語が減った / 原文から大きく変わった（要約していないか） / 話者が unknown のまま / 見慣れない記号
参考:
  review の候補が残っている数（残してよいものもある）、消した行の数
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


def odd_symbols(text: str, allowed: str) -> set[str]:
    return {c for c in text if unicodedata.category(c)[0] in "PS" and c not in allowed and c not in "｜|@_"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dir", type=Path, help="draft.tsv と proofread.tsv があるフォルダ")
    ap.add_argument("--rules-dir", type=Path, default=rl.RULES_DIR)
    ap.add_argument("--fix", action="store_true", help="auto ルールを当て直して proofread.tsv に書き戻す")
    a = ap.parse_args()

    draft_p, proof_p = a.dir / "draft.tsv", a.dir / "proofread.tsv"
    if not proof_p.exists():
        print(f"{proof_p} がありません。draft.tsv を写して校正してから実行してください。", file=sys.stderr)
        return 2
    rules = rl.load_rules(a.rules_dir)
    speakers = set(json.loads((a.rules_dir / "speakers.json").read_text(encoding="utf-8"))["speakers"])
    allowed = json.loads((a.rules_dir / "format.json").read_text(encoding="utf-8"))["allowed_symbols"]
    try:
        draft, proof = rl.read_tsv(draft_p), rl.read_tsv(proof_p)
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
            continue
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
        if a.fix:
            r["text"] = "｜".join(t if sp == r["speaker"] else f"@{sp} {t}" for sp, t in new_parts)
        body = " ".join(t for _, t in parts)
        if d := by_id.get(r["id"]):
            before, after = rl.protect_counts(d["text"], rules), rl.protect_counts(body, rules)
            lost = [k for k in before if after[k] < before[k]]
            if lost:
                # 語を隣の行へ移してよい（「今日はね」を前の行へ、など）。前後1行を合わせても減っていれば注意にする
                wb, wa = (rl.protect_counts(" ".join(neighbors(r["id"], key)), rules) for key in ("draft", "proof"))
                if lost := [k for k in lost if wa[k] < wb[k]]:
                    add(warn, "保護語が減った", f"{tag}: {', '.join(lost)}「{d['text']}」→「{body}」")
            ratio = difflib.SequenceMatcher(None, d["text"], body, autojunk=False).ratio()
            if ratio < SIMILARITY_WARN:
                add(warn, "原文から大きく変わった（要約していないか）", f"{tag}: {ratio:.2f}「{d['text']}」→「{body}」")

    if unknown:
        add(warn, "話者が unknown のまま", "id " + ", ".join(dict.fromkeys(unknown)))
    if a.fix and fixed:
        with proof_p.open("w", encoding="utf-8") as f:
            f.write("\t".join(rl.TSV_HEADER) + "\n")
            for r in proof:
                f.write(f"{r['id']}\t{r['speaker']}\t{r['text']}\n")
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
    print("結果: " + ("NG（直してから compose_telops.py へ）" if ng else "OK（compose_telops.py へ進めます）"))
    return 1 if ng else 0


if __name__ == "__main__":
    sys.exit(main())
