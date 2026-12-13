#!/usr/bin/env python3
"""文字起こし（transcript.json）に rules/ の auto ルールを当て、LLM が校正する下書きを作る。

使い方:
  python3 apply_rules.py DIR/transcript.json            # 同じフォルダに書き出す
  python3 apply_rules.py transcript.json --out-dir DIR
  rules/ に、学んだ直し（knowledge/rules/learned.csv）と書き出し先の override/ を重ねて当てる（--rules-dir で変えられる）。

書き出すもの:
  draft.tsv       id / speaker / text の3列。text は auto ルールを当てた後の本文（スクリプトが読む。LLM は読まない）
  review.md       校正の作業表。全行の本文に、行ごとの確認すること（review ルールの候補、確信度の低い文字、
                  話者や繰り返しの印、保護語の警告）を並べたもの。ここを起点に校正し、直す行を edits.tsv に書く
  proofread.json  原文・auto 後・効いたルール・候補・印をまとめた記録（check_proofread.py と compose_telops.py が読む）
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import unicodedata
from collections import Counter
from itertools import groupby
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


def collapsed_timing(chars: list[list]) -> tuple[float, int] | None:
    """読み文字が同じ時刻に畳まれ、表示を割り当てられない区間の手がかりを返す。"""
    points = (start if start == end else None for char, start, end, *_ in chars if char.isalnum())
    clusters = ((point, sum(1 for _ in group)) for point, group in groupby(points) if point is not None)
    longest = max(clusters, key=lambda cluster: cluster[1], default=None)
    return longest if longest and longest[1] >= 6 else None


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
            "meaning_terms": list(dict.fromkeys(rl.meaning_terms(auto))),
            "low_confidence": seg.get("low_confidence", ""),
            "protect_lost": lost,
            "collapsed_timing": collapsed_timing(seg.get("chars", [])),
            "flags": sorted(set(flags)),
        })
    return rows


def write_draft(rows: list[dict], path: Path) -> None:
    with path.open("w", encoding="utf-8") as f:
        f.write(TSV_HEADER + "\n")
        for r in rows:
            f.write(f"{r['id']}\t{r['speaker']}\t{tsv_safe(r['auto'])}\n")


FLAG_NOTE = {  # 作業表の末尾に載せる印の意味（出たものだけ）
    "speaker_low_corr": "撮影素材と音がそろわず話者を決められなかった。文脈で決める",
    "speaker_unclear": "左右の音量の差が小さく話者を決められなかった。文脈で決める",
    "speaker_mixed": "1行に2人の声が入っている。替わる所に `｜@話者 本文` を入れる",
    "refill": "聞き漏れを起こし直した行。前後の行と重なっていないか見る",
    "repeat": "同じ文が3回以上続いた（無音での幻聴の恐れ）。重なりは <削除>",
}


def notes_of(r: dict) -> str:
    """作業表の1行に付ける「確認すること」。無ければ空。"""
    hits = Counter(f"{h['rule']}「{h['found']}」→{h['suggest'] or '削除'}" for h in r["review"])
    terms = r["meaning_terms"]
    out = ["意味に関わる語「" + "、".join(terms) + "」"] if terms else []
    out += [k + (f"×{n}" if n > 1 else "") for k, n in hits.items()]
    # 句読点や auto で消えた文字は確かめようがないので出さない
    if low := "".join(c for c in r["low_confidence"] if c in r["auto"] and not unicodedata.category(c).startswith("P")):
        out.append(f"自信なし「{low}」")
    if collapsed := r["collapsed_timing"]:
        point, count = collapsed
        out.append(f"時刻集中 {fmt(point)} に {count} 字が同時刻。前後の発話・表示時刻を照合")
    if r["protect_lost"]:
        out.append(f"警告 auto が保護語 {','.join(r['protect_lost'])} を消した（原文: {r['raw']}）")
    if rest := [f for f in r["flags"] if f not in ("speaker_unknown", "protect_lost")]:
        out.append("印 " + ",".join(rest))
    return " / ".join(out)


def write_review(rows: list[dict], rules: list[rl.Rule], src: Path, path: Path) -> int:
    """全行の本文と、行ごとの確認事項を校正用の作業表にまとめる。"""
    by_id = {r.id: r for r in rules}
    applied = Counter(i for r in rows for i in r["applied"])
    review = Counter(h["rule"] for r in rows for h in r["review"])
    flags = Counter(f for r in rows for f in r["flags"])
    notes = {r["id"]: notes_of(r) for r in rows}
    todo = sum(1 for n in notes.values() if n)
    top = lambda c, k: "、".join(f"{i}×{v}" for i, v in c.most_common(k)) or "なし"  # noqa: E731
    out = [
        "# 校正の作業表", "",
        f"入力 `{src}`。行 {len(rows)}、確認することがある行 {todo}（「←」の後）。"
        f"auto で直した箇所 {sum(applied.values())}（{top(applied, 5)}）。",
        "直す行だけを edits.tsv に `id<タブ>直した本文` で書く。話者を変えるなら本文の頭に `@staff ` などを付け、"
        f"行ごと消すなら `{rl.DELETE_MARK}` と書く。書かなかった行は下の本文のまま使う（references/proofread-guide.md）。", "",
        "## 本文（id・話者・素材の開始時刻・本文・句読点の参考 ← 確認すること）", "",
    ]
    for r in rows:
        minutes, seconds = divmod(round(r["start"], 2), 60)
        line = f"{r['id']}\t{r['speaker']}\t{int(minutes):02d}:{seconds:05.2f}\t{r['auto'] or '（空）'}"
        raw = tsv_safe(r["raw"]).strip()
        punctuation = [f"「{raw[max(0, i - 8):i + 1]}」"
                       for i, char in enumerate(raw[:-1]) if char in "、。"]
        if punctuation:
            line += "\t参考 元の句読点 " + " ".join(punctuation[:4]) + (" ほか" if len(punctuation) > 4 else "")
        out.append(f"{line}\t← {notes[r['id']]}" if notes[r["id"]] else line)
    order = {r.id: n for n, r in enumerate(rules)}
    out += ["", "## 確認することの意味（この回に出たものだけ）", ""]
    out += [f"- {i} {by_id[i].note or f'{by_id[i].src} → {by_id[i].to}'}" for i in sorted(review, key=order.get)]
    out += [f"- 印 {f}: {FLAG_NOTE[f]}" for f in FLAG_NOTE if flags[f]]
    if any(r["meaning_terms"] for r in rows):
        out += ["- 意味に関わる語は当事者・数字と単位・期限など。確信度とは別の手がかり。疑わしい箇所は前後の発話や案件資料を使って判断する。"]
    out += ["- 自信なし: whisper が自信のなかった文字。必要に応じて原音や案件資料を参照し、根拠があれば直す。"]
    out += ["- 元の句読点: 1区間内の読点・句点の手がかり。語のつながり・間・前後を見て、同じ枚の改行 ↵ と、次の枚 ｜ を決める。"]
    if flags["speaker_unknown"]:
        out += [f"- 話者 unknown（{flags['speaker_unknown']} 行）: 声と会話の流れから分かれば @話者id を付ける。"]
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return todo


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("transcript", type=Path, help="transcribe.py（と label_speakers.py）の出力")
    ap.add_argument("--out-dir", type=Path, help="書き出し先（省略時は transcript.json と同じフォルダ）")
    ap.add_argument("--rules-dir", type=Path,
                    help="ルールのフォルダ（省略時は rules/ に、学んだ直しと書き出し先の override/ を重ねる。pipeline と同じ）")
    ap.add_argument("--force", action="store_true", help="edits.tsv・proofread.tsv が既にあっても draft を作り直す")
    a = ap.parse_args()

    out = a.out_dir or a.transcript.parent
    out.mkdir(parents=True, exist_ok=True)
    done = [n for n in ("edits.tsv", "proofread.tsv") if (out / n).exists()]
    if done and not a.force:
        print(f"{out} に {'・'.join(done)} があります。校正済みの作業とずれないよう止めました（作り直すなら --force）。",
              file=sys.stderr)
        return 2
    if a.rules_dir is None:
        try:
            a.rules_dir, notes = rl.rules_for(out)
        except (ValueError, KeyError, OSError) as e:  # 知らないファイル名、壊れた JSON・CSV
            print(f"{out / rl.OVERRIDE} を重ねられません: {e}", file=sys.stderr)
            return 1
        for n in notes:
            print(n)
    tr = json.loads(a.transcript.read_text(encoding="utf-8"))
    rules = rl.load_rules(a.rules_dir)
    rows = build(tr, rules)
    write_draft(rows, out / "draft.tsv")
    n_todo = write_review(rows, rules, a.transcript, out / "review.md")
    record = {"transcript": str(a.transcript.resolve()), "rules_version": rl.load_index(a.rules_dir)["version"],
              "source": tr.get("source"), "engine": tr.get("engine"), "rows": rows}
    (out / "proofread.json").write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    snapshot = out / rl.RULES_SNAPSHOT
    if a.rules_dir.resolve() != snapshot.resolve():
        snapshot.mkdir(exist_ok=True)
        for rule_file in a.rules_dir.iterdir():
            if rule_file.is_file() and rule_file.suffix in {".csv", ".json"}:
                shutil.copy2(rule_file, snapshot / rule_file.name)
    n_auto = sum(len(r["applied"]) for r in rows)
    print(f"行 {len(rows)}、auto で直した行 {sum(1 for r in rows if r['applied'])}（ルール適用 {n_auto} 回）、"
          f"確認することがある行 {n_todo} → {out / 'review.md'}（校正の作業表）, draft.tsv, proofread.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
