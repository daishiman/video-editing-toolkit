#!/usr/bin/env python3
"""rules/ のルールを検査する。ルールを足したり直したりしたら必ず実行する。

使い方:
  python3 validate_rules.py [--rules-dir DIR]

調べること:
  - index.json の apply_order と files に載ったファイルがすべてあるか
  - 列の値（match / mode / scope）が決まった値か、id が全体で重複していないか
  - 正規表現がコンパイルできるか、func が存在するか
  - auto のルールに、各ルールの例（note の「A→B」）を当てて壊れないか（簡易の自己テスト）
  - speakers.json の roles が speakers にあるか、layout.json の数値の大小が正しいか、禁則文字（kinsoku）がそろっているか
問題があれば一覧を出して exit 1。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rules_lib as rl  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rules-dir", type=Path, default=rl.RULES_DIR)
    a = ap.parse_args()
    errs: list[str] = []
    idx = rl.load_index(a.rules_dir)
    for name in set(idx["apply_order"]) | {f["file"] for f in idx["files"]}:
        if not (a.rules_dir / name).exists():
            errs.append(f"ファイルがない: {name}")
    if errs:
        print("\n".join(errs))
        return 1
    try:
        rules = rl.load_rules(a.rules_dir)
    except re.error as e:
        print(f"正規表現のエラー: {e}")
        return 1
    seen: dict[str, str] = {}
    for r in rules:
        where = f"{r.file}:{r.id}"
        if r.id in seen:
            errs.append(f"{where} id が {seen[r.id]} と重複")
        seen[r.id] = where
        if r.match not in rl.MATCHES:
            errs.append(f"{where} match が不正: {r.match}")
        if r.mode not in rl.MODES:
            errs.append(f"{where} mode が不正: {r.mode}")
        if r.scope not in rl.SCOPES:
            errs.append(f"{where} scope が不正: {r.scope}")
        if r.match == "func" and r.func not in rl.FUNCS:
            errs.append(f"{where} func がない: {r.func}")
        if r.match != "func" and not r.src:
            errs.append(f"{where} from が空")
        if r.mode == "auto" and r.match != "func" and r.rx.search("") is not None:
            errs.append(f"{where} 空文字に当たる（何にでも当たってしまう）")
    # note に書いた「A→B」の例で auto を試す。A に当てて B が出なければ知らせる（警告どまり）
    warns = []
    for r in rules:
        if r.mode != "auto" or r.match == "func":
            continue
        for a_, b_ in re.findall(r"([^\s（）/、]+)→([^\s（）/、。]+)", r.note):
            if r.rx.search(a_) and r.apply(a_) != b_:
                warns.append(f"{r.file}:{r.id} 例「{a_}→{b_}」が「{r.apply(a_)}」になる")
    sp = json.loads((a.rules_dir / "speakers.json").read_text(encoding="utf-8"))
    for role, sid in sp["roles"].items():
        if sid not in sp["speakers"]:
            errs.append(f"speakers.json roles.{role}={sid} が speakers にない")
    lay = json.loads((a.rules_dir / "layout.json").read_text(encoding="utf-8"))
    if not lay["line_chars_max"] <= lay["line_chars_hard_max"]:
        errs.append("layout.json line_chars_max > line_chars_hard_max")
    kin = lay.get("kinsoku", {})
    for k in ("no_line_start", "no_line_end", "inseparable", "number_chars", "number_prefix", "number_units"):
        if not isinstance(kin.get(k), str):
            errs.append(f"layout.json kinsoku.{k} がない（compose_telops.py の can_break が読む文字列）")
    if both := set(kin.get("no_line_start", "")) & set(kin.get("no_line_end", "")):
        errs.append(f"layout.json kinsoku の行頭禁則と行末禁則の両方にある文字: {''.join(sorted(both))}")
    counts = {m: sum(r.mode == m for r in rules) for m in rl.MODES}
    print(f"ルール {len(rules)} 件（auto {counts['auto']} / review {counts['review']} / protect {counts['protect']}）")
    for w in warns:
        print(f"[警告] {w}")
    for e in errs:
        print(f"[NG] {e}")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
