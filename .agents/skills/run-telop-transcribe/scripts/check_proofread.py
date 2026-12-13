#!/usr/bin/env python3
"""LLM の校正を draft.tsv に当てて proofread.tsv を作り、rules/ に照らして監査する（step4）。

使い方:
  python3 check_proofread.py DIR            # 校正内容を監査する
  python3 check_proofread.py DIR --fix      # auto ルールを当て直して proofread.tsv に書き戻す

edits.tsv（LLM が直す行だけを `id<TAB>本文` で書いたもの）があれば、draft.tsv に当てて監査し、
通過した本文を proofread.tsv に保存する。edits.tsv が無ければ、手で作った proofread.tsv を監査する。

NG（直すまで次へ進めない。終了コード 1）:
  edits.tsv の形が違う・draft.tsv に無い id がある / 行数・id が draft.tsv と違う / 話者 id が speakers.json に無い / 列の数が違う
  句読点・全角スペース・行頭行末の空白が残っている / auto ルールがまだ当たる（--fix で直る）
  話者タグや改行・枚の区切りの位置が正しくない / auto の修正に重なる改行を復元できない
  保護語のある行を丸ごと消し、隣の行にも残らない（単独のケバ取り・相槌を除く）
注意（目で確かめる。終了コード 0）:
  保護語が減った / 原文から大きく変わった（要約していないか） / 話者が unknown のまま / 見慣れない記号
  確信度の低い文字を書き換えた（推測で直していないか）
参考:
  review の候補が残っている数（残してよいものもある）、消した行の数
書き出すもの:
  listen.md  校正中の判断保留、意味に関わる語の変更、確信度の低い文字をまとめる
"""
from __future__ import annotations

import argparse
import difflib
import json
import sys
import unicodedata
from collections import Counter
from dataclasses import replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rules_lib as rl  # noqa: E402

SIMILARITY_WARN = 0.6  # draft との一致率がこれ未満なら「要約していないか」を確かめる
SHOW = 8  # 種類ごとに表示する件数
LISTEN_NOTES = "聞き直しメモ.md"


def mmss(sec: float) -> str:
    return f"{int(sec // 60):02d}:{sec % 60:05.2f}"


def write_listen(rows: list[tuple[bool, dict, str, str]], changes: list[str], notes: str, path: Path) -> None:
    """人の判断が必要な情報を一か所に載せる。"""
    rows = sorted(rows, key=lambda x: (not x[0], x[1]["start"]))
    out = ["# 人が音声を聞き直す所", ""]
    if notes:
        out += ["## 校正中に残った判断", "", notes, ""]
    if changes:
        out += ["## 意味に関わる語の変更", "",
                "当事者や数値などが下書きから変わった箇所です。案件資料に基づく訂正も含みます。", "",
                *[f"- {change}" for change in changes], ""]
    out += ["## 音声認識の確信度", "",
           "whisper が自信のなかった文字（確信度が低い）を含む行です。",
           "「書き換え」は校正で別の語にした行で、推測で直している恐れがあります。音声を聞いて確かめてください。", "",
           "| 時刻 | 書き換え | 自信がない文字 | 下書き | 校正後 |", "|---|---|---|---|---|"]
    for changed, j, before, after in rows:
        out.append(f"| {mmss(j['start'])} | {'書き換え' if changed else ''} | {j['low_confidence']} | {before} | {after} |")
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def odd_symbols(text: str, allowed: str) -> set[str]:
    return {c for c in text if unicodedata.category(c)[0] in "PS" and c not in allowed and c not in "｜|@_"}


def check_parts(parts: tuple[rl.ProofPart, ...], rules: list[rl.Rule]) -> list[tuple[rl.ProofPart, list[str], str | None]]:
    checked = []
    for part in parts:
        try:
            corrected, hits = rl.correct_part(part, rules)
        except ValueError as exc:
            checked.append((part, [], str(exc)))
        else:
            checked.append((corrected, hits, None))
    return checked


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dir", type=Path, help="draft.tsv と proofread.tsv があるフォルダ")
    ap.add_argument("--rules-dir", type=Path)
    ap.add_argument("--fix", action="store_true", help="auto ルールを当て直して proofread.tsv に書き戻す")
    a = ap.parse_args()

    draft_p, proof_p, edits_p = a.dir / "draft.tsv", a.dir / "proofread.tsv", a.dir / "edits.tsv"
    if not proof_p.exists() and not edits_p.exists():
        print(f"{edits_p} がありません。直す行だけを `id<タブ>本文` で書いてから実行してください（references/proofread-guide.md）。",
              file=sys.stderr)
        return 2
    rules_dir = a.rules_dir if a.rules_dir is not None else rl.saved_rules(a.dir)
    rules = rl.load_rules(rules_dir)
    fillers = [r for r in rules if r.file == "fillers.csv" and r.mode != "protect" and not r.to]
    speakers = set(json.loads((rules_dir / "speakers.json").read_text(encoding="utf-8"))["speakers"])
    allowed = json.loads((rules_dir / "format.json").read_text(encoding="utf-8"))["allowed_symbols"]
    from_edits = edits_p.exists()
    try:
        draft = rl.read_tsv(draft_p)
        if from_edits:  # edits.tsv が正。proofread.tsv はそこから毎回作る
            edits, errors = rl.read_edits(edits_p)
            proof, more = rl.apply_edits(draft, edits)
            if errors + more:
                print(f"NG edits.tsv: {len(errors + more)} 件", *(f"   {m}" for m in (errors + more)[:SHOW]), sep="\n")
                return 1
        else:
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
    meaning_changes: list[str] = []
    order = {r["id"]: i for i, r in enumerate(draft)}
    parsed = [rl.parse_proofread(r["text"], r["speaker"]) for r in proof]
    corrections = [check_parts(row.parts, rules) if not row.errors else [] for row in parsed]
    # 隣の行に移した語は、どちらの行も同じ段階の本文で照合する。
    draft_texts = [r["text"] for r in draft]
    proof_texts = [
        " ".join(part.text for part, _, _ in checked) if a.fix and not row.errors
        else " ".join(part.text for part in row.parts)
        for row, checked in zip(parsed, corrections)
    ]

    def neighbors(rid: str, texts: list[str]) -> list[str]:
        i = order[rid]
        return texts[max(0, i - 1): i + 2]

    fixed, review_left, emptied, unknown = 0, Counter(), 0, []
    for r, row, checked, body in zip(proof, parsed, corrections, proof_texts):
        tag = f"{r['id']}"
        if r["error"]:
            add(ng, "列の数", f"{proof_p.name} {r['line']} 行目: {r['error']}")
        if row.errors:
            for error in row.errors:
                add(ng, "校正記号", f"id {tag}: {error}")
            continue
        emptied += int(not row.parts)
        for part, (new_part, hit, error) in zip(row.parts, checked):
            sp = part.speaker
            if sp not in speakers:
                add(ng, "話者 id", f"{tag}: {sp!r}（使えるのは {', '.join(sorted(speakers))}）")
            elif sp == "unknown":
                unknown.append(tag)
            if error is not None:
                add(ng, "改行指定", f"id {tag}: {error}")
            if hit and not a.fix:
                add(ng, "auto ルールがまだ当たる", f"{tag}: {', '.join(hit)}「{part.text}」→「{new_part.text}」")
            for h in rl.review_hits(new_part.text, rules):
                review_left[h["rule"]] += 1
            if odd := odd_symbols(new_part.text, allowed):
                add(warn, "見慣れない記号", f"{tag}: {''.join(sorted(odd))}「{new_part.text}」")
        corrected = tuple(part for part, _, _ in checked)
        if a.fix and corrected != row.parts:
            changed = replace(row, parts=corrected).render(r["speaker"])
            for error in rl.parse_proofread(changed, r["speaker"]).errors:
                add(ng, "auto を当てた後の校正記号", f"id {tag}: {error}")
            r["text"] = changed
            fixed += sum(old != new for old, new in zip(row.parts, corrected))
        if d := by_id.get(r["id"]):
            # 単独の相槌・ケバの削除は候補ルールで照合する。「そうだね」の全削除も文脈で許容する。
            deleted_filler = bool(d["text"] and not body) and any(
                not rule.apply(d["text"]).strip() for rule in fillers
            )
            before, after = rl.protect_counts(d["text"], rules), rl.protect_counts(body, rules)
            lost = [k for k in before if after[k] < before[k]]
            if lost and not deleted_filler:
                # 語を隣の行へ移してよい（「今日はね」を前の行へ、など）。前後1行を合わせても減っていれば注意にする
                wb, wa = (rl.protect_counts(" ".join(neighbors(r["id"], texts)), rules)
                          for texts in (draft_texts, proof_texts))
                if lost := [k for k in lost if wa[k] < wb[k]]:
                    messages = warn if body else ng
                    add(messages, "保護語が減った", f"{tag}: {', '.join(lost)}「{d['text']}」→「{body}」")
            j = meta.get(r["id"])
            before_terms, after_terms = (rl.meaning_terms(text) for text in (d["text"], body))
            if before_terms != after_terms:
                before_counts, after_counts = Counter(before_terms), Counter(after_terms)
                removed, added = before_counts - after_counts, after_counts - before_counts
                moved = False
                if bool(removed) != bool(added):
                    # 追加か削除の片方だけなら、前後の行へ移した可能性がある。
                    wb, wa = (Counter(term for text in neighbors(r["id"], texts) for term in rl.meaning_terms(text))
                              for texts in (draft_texts, proof_texts))
                    moved = wb == wa
                if not moved:
                    old = "、".join(removed.elements()) if removed or added else "、".join(before_terms)
                    new = "、".join(added.elements()) if removed or added else "、".join(after_terms)
                    spot = f" {mmss(j['start'])}" if j else ""
                    meaning_changes.append(f"id {tag}{spot} 「{old or 'なし'}」→「{new or 'なし'}」")
            if j and j.get("low_confidence"):
                # 下書きに残っている「自信がない文字」が校正後に消えていたら、そこを書き換えている
                gone = Counter(j["low_confidence"]) & Counter(d["text"]) - Counter(body)
                listen.append((bool(gone), j, d["text"], body))
                if gone:
                    add(warn, "確信度の低い文字を書き換えた（推測で直していないか。listen.md）",
                        f"{tag} {mmss(j['start'])}: {''.join(gone.elements())}「{d['text']}」→「{body}」")
            ratio = difflib.SequenceMatcher(None, d["text"], body, autojunk=False).ratio()
            if ratio < SIMILARITY_WARN and not deleted_filler:
                add(warn, "原文から大きく変わった（要約していないか）", f"{tag}: {ratio:.2f}「{d['text']}」→「{body}」")

    notes_path = a.dir / LISTEN_NOTES
    notes = notes_path.read_text(encoding="utf-8-sig").strip() if notes_path.is_file() else ""
    write_listen(listen, meaning_changes, notes, a.dir / "listen.md")
    if meaning_changes:
        warn["意味に関わる語が変わった（listen.md）"] = meaning_changes
    if unknown:
        ids = list(dict.fromkeys(unknown))
        add(warn, f"話者が unknown のまま（{len(ids)} 行。書き出しでは主話者のトラックに入る）", "id " + ", ".join(ids))
    if not ng and (from_edits or fixed):
        rl.write_tsv(proof, proof_p)
        if from_edits:
            print(f"edits.tsv の {len(edits)} 行を draft.tsv に当てて {proof_p.name} を作りました"
                  + ("（直しが 0 行。校正を忘れていないか）" if not edits else ""))
        if fixed:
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
    extra = [f"意味に関わる語の変更 {len(meaning_changes)} 行"] if meaning_changes else []
    if notes:
        extra.append("校正メモあり")
    suffix = "".join(f"・{item}" for item in extra)
    print(f"参考 聞き直し候補 {len(listen)} 行（うち書き換え {sum(c for c, *_ in listen)}）{suffix}→ {a.dir / 'listen.md'}")
    where = "edits.tsv に、その id の行を書いて" if edits_p.exists() else "proofread.tsv で"
    print("結果: " + (f"NG（{where}直してから、もう一度）" if ng else "OK（compose_telops.py へ進めます）"))
    return 1 if ng else 0


if __name__ == "__main__":
    sys.exit(main())
