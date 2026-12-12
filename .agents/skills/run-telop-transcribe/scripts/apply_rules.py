#!/usr/bin/env python3
"""文字起こし（transcript.json）に rules/ の auto ルールを当て、LLM が校正する下書きを作る。

使い方:
  python3 apply_rules.py work/<案件ID>/telop/transcript.json            # 同じフォルダに書き出す
  python3 apply_rules.py transcript.json --out-dir work/<案件ID>/telop

書き出すもの:
  draft.tsv       id / speaker / text の3列。text は auto ルールを当てた後の本文。
                  LLM はこれを proofread.tsv に写して text（と必要なら speaker）だけを直す。行と id は変えない。
  review.md       行ごとの確認リスト（review ルールの候補、確信度の低い文字、話者や繰り返しの印、保護語の警告）
  proofread.json  原文・auto 後・効いたルール・候補・印をまとめた記録（check_proofread.py と compose_telops.py が読む）
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rules_lib as rl  # noqa: E402

TSV_HEADER = "id\tspeaker\ttext"


def fmt(t: float) -> str:
    m, s = divmod(t, 60)
    return f"{int(m):02d}:{s:04.1f}"


def tsv_safe(text: str) -> str:
    return text.replace("\t", " ").replace("\n", " ")


def build(tr: dict, rules: list[rl.Rule]) -> list[dict]:
    rows = []
    for seg in tr["segments"]:
        raw = seg["text"]
        auto, applied = rl.apply_auto(raw, rules)
        before, after = rl.protect_counts(raw, rules), rl.protect_counts(auto, rules)
        lost = {k: before[k] - after[k] for k in before if after[k] < before[k]}
        flags = list(seg.get("flags", []))
        if lost:
            flags.append("protect_lost")
        if seg.get("speaker", "unknown") == "unknown":
            flags.append("speaker_unknown")
        rows.append({
            "id": seg["id"], "start": seg["start"], "end": seg["end"],
            "speaker": seg.get("speaker", "unknown"),
            "raw": raw, "auto": auto, "applied": applied,
            "review": rl.review_hits(auto, rules),
            "low_confidence": seg.get("low_confidence", ""),
            "protect_lost": lost,
            "flags": sorted(set(flags)),
        })
    return rows


def write_draft(rows: list[dict], path: Path) -> None:
    with path.open("w", encoding="utf-8") as f:
        f.write(TSV_HEADER + "\n")
        for r in rows:
            f.write(f"{r['id']}\t{r['speaker']}\t{tsv_safe(r['auto'])}\n")


def write_review(rows: list[dict], rules: list[rl.Rule], src: Path, path: Path) -> int:
    by_id = {r.id: r for r in rules}
    applied = Counter(i for r in rows for i in r["applied"])
    review = Counter(h["rule"] for r in rows for h in r["review"])
    flags = Counter(f for r in rows for f in r["flags"])
    todo = [r for r in rows if r["review"] or r["low_confidence"] or set(r["flags"]) - {"speaker_unknown"}]
    top = lambda c: "、".join(f"{k}×{v}" for k, v in c.most_common(12)) or "なし"  # noqa: E731
    out = [
        "# 校正の確認リスト（apply_rules.py が作成）", "",
        f"- 入力: `{src}`",
        f"- 行: {len(rows)}（確認が要る行: {len(todo)}）",
        f"- auto で直した箇所: {sum(applied.values())}（{top(applied)}）",
        f"- review の候補: {sum(review.values())}（{top(review)}）",
        f"- 印: {top(flags)}", "",
        "draft.tsv を proofread.tsv に写し、text 列を直す（行と id は変えない。消す行は text を空にする）。",
        "1行を2枚のテロップに分けるときは `｜` を入れ、話者が変わる部分は `｜@staff 本文` のように先頭に話者を書く。", "",
        "## 行ごとの候補", "",
    ]
    for r in todo:
        out.append(f"- **{r['id']}** {fmt(r['start'])} {r['speaker']}　{r['auto'] or '（空）'}")
        if r["raw"] != r["auto"]:
            out.append(f"  - 原文: {r['raw']}")
        for h in r["review"]:
            sug = f"「{h['suggest']}」" if h["suggest"] else "削除"
            out.append(f"  - {h['rule']}「{h['found']}」→ {sug}？")
        if r["low_confidence"]:
            out.append(f"  - 聞き取りに自信がない文字: {r['low_confidence']}")
        if r["protect_lost"]:
            out.append(f"  - 警告: auto が保護語を消した {r['protect_lost']}（ルールの見直しが要る）")
        rest = [f for f in r["flags"] if f not in ("speaker_unknown", "protect_lost")]
        if rest:
            out.append(f"  - 印: {', '.join(rest)}")
    order = {r.id: n for n, r in enumerate(rules)}
    used = sorted(set(review) | set(applied), key=order.get)
    out += ["", "## ルールの説明（この案件で使ったものだけ）", ""]
    out += [f"- {i}（{by_id[i].mode}）{by_id[i].note or f'{by_id[i].src} → {by_id[i].to}'}" for i in used]
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return len(todo)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("transcript", type=Path, help="transcribe.py（と label_speakers.py）の出力")
    ap.add_argument("--out-dir", type=Path, help="書き出し先（省略時は transcript.json と同じフォルダ）")
    ap.add_argument("--rules-dir", type=Path, default=rl.RULES_DIR)
    ap.add_argument("--force", action="store_true", help="proofread.tsv が既にあっても draft を作り直す")
    a = ap.parse_args()

    out = a.out_dir or a.transcript.parent
    out.mkdir(parents=True, exist_ok=True)
    if (out / "proofread.tsv").exists() and not a.force:
        print(f"{out / 'proofread.tsv'} があります。校正済みの作業を上書きしないよう止めました（作り直すなら --force）。",
              file=sys.stderr)
        return 2
    tr = json.loads(a.transcript.read_text(encoding="utf-8"))
    rules = rl.load_rules(a.rules_dir)
    rows = build(tr, rules)
    write_draft(rows, out / "draft.tsv")
    n_todo = write_review(rows, rules, a.transcript, out / "review.md")
    record = {"transcript": str(a.transcript.resolve()), "rules_version": rl.load_index(a.rules_dir)["version"],
              "source": tr.get("source"), "engine": tr.get("engine"), "rows": rows}
    (out / "proofread.json").write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    n_auto = sum(len(r["applied"]) for r in rows)
    print(f"行 {len(rows)}、auto で直した行 {sum(1 for r in rows if r['applied'])}（ルール適用 {n_auto} 回）、"
          f"確認が要る行 {n_todo} → {out / 'draft.tsv'}, review.md, proofread.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
