"""rules/ のルールを読み込んで1行の本文に当てる共通部品。apply_rules.py / check_proofread.py / validate_rules.py が使う。

ルールの形（CSV の1行、または grammar.json / format.json の rules の1要素）:
  id, from, to, match(literal|regex|func), mode(auto|review|protect), scope(any|mid|end), note, source
標準ライブラリだけで動く。
"""
from __future__ import annotations

import csv
import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

RULES_DIR = Path(__file__).resolve().parents[1] / "rules"
MODES = {"auto", "review", "protect"}
SCOPES = {"any", "mid", "end"}
MATCHES = {"literal", "regex", "func"}
END_TAIL = re.compile(r"[？！ ]*$")


@dataclass
class Rule:
    id: str
    src: str  # from
    to: str
    match: str
    mode: str
    scope: str
    note: str
    source: str
    file: str
    func: str = ""
    rx: re.Pattern | None = field(default=None, repr=False)

    def compile(self) -> None:
        if self.match == "literal":
            self.rx = re.compile(re.escape(self.src))
        elif self.match == "regex":
            self.rx = re.compile(self.src)

    def _in_scope(self, text: str, m: re.Match) -> bool:
        if self.scope == "any":
            return True
        at_end = END_TAIL.fullmatch(text, m.end()) is not None
        return at_end if self.scope == "end" else not at_end

    def finditer(self, text: str):
        if self.rx is None:
            return []
        return [m for m in self.rx.finditer(text) if self._in_scope(text, m)]

    def apply(self, text: str) -> str:
        if self.match == "func":
            return FUNCS[self.func](text)
        if self.scope == "any":
            return self.rx.sub(self.to, text)
        out, pos = [], 0
        for m in self.finditer(text):
            out += [text[pos:m.start()], m.expand(self.to)]
            pos = m.end()
        return "".join(out) + text[pos:]


def digits_halfwidth(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", c) if "０" <= c <= "９" else c for c in text)


_NUM4 = re.compile(r"(?<![\d,.])(\d{4,})(?![\d年])")


def comma_4digits(text: str) -> str:
    return _NUM4.sub(lambda m: f"{int(m[1]):,}", text)


FUNCS = {"digits_halfwidth": digits_halfwidth, "comma_4digits": comma_4digits}


def load_index(rules_dir: Path = RULES_DIR) -> dict:
    return json.loads((rules_dir / "index.json").read_text(encoding="utf-8"))


def load_rules(rules_dir: Path = RULES_DIR) -> list[Rule]:
    """index.json の apply_order の順にルールを並べて返す（この順で当てる）。"""
    idx = load_index(rules_dir)
    rules: list[Rule] = []
    for name in idx["apply_order"]:
        path = rules_dir / name
        if name.endswith(".csv"):
            with path.open(encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
        else:
            rows = json.loads(path.read_text(encoding="utf-8"))["rules"]
        for r in rows:
            rule = Rule(id=r["id"], src=r.get("from", ""), to=r.get("to", ""), match=r["match"], mode=r["mode"],
                        scope=r.get("scope") or "any", note=r.get("note", ""), source=r.get("source", ""),
                        file=name, func=r.get("func", ""))
            rule.compile()
            rules.append(rule)
    return rules


def apply_auto(text: str, rules: list[Rule]) -> tuple[str, list[str]]:
    """auto のルールを順に当てる。変えた本文と、効いたルールの id を返す。"""
    hit = []
    for r in rules:
        if r.mode != "auto":
            continue
        new = r.apply(text)
        if new != text:
            hit.append(r.id)
            text = new
    return text, hit


def review_hits(text: str, rules: list[Rule]) -> list[dict]:
    """review のルールに当たる箇所を、置き換え案つきで返す（本文は変えない）。
    同じ文字に複数のルールが当たったときは、apply_order で先のルールだけを残す（「ですね」と「ね」など）。
    protect に当たる文字（「今日はね」など）には候補を出さない。"""
    taken = {i for r in rules if r.mode == "protect" for m in r.finditer(text) for i in range(m.start(), m.end())}
    out = []
    for r in rules:
        if r.mode != "review":
            continue
        for m in r.finditer(text):
            span = set(range(m.start(), max(m.end(), m.start() + 1)))
            if span & taken:
                continue
            taken |= span
            out.append({"rule": r.id, "at": m.start(), "found": m.group(0),
                        "suggest": m.expand(r.to) if r.match == "regex" else r.to, "note": r.note})
    return out


def protect_counts(text: str, rules: list[Rule]) -> dict[str, int]:
    return {r.id: len(r.finditer(text)) for r in rules if r.mode == "protect"}


# ---- draft.tsv / proofread.tsv の読み書き（check_proofread.py と compose_telops.py が使う） ----
TSV_HEADER = ["id", "speaker", "text"]
PART_SEP = re.compile(r"[｜|]")  # 1行を複数のテロップに分ける印
SPEAKER_TAG = re.compile(r"^@([A-Za-z0-9_]+)\s*")  # 部分の先頭に書く話者（@staff 本文）


def read_tsv(path: Path) -> list[dict]:
    """id / speaker / text の TSV を読む。列の数が合わない行は error に理由を入れて返す。"""
    rows = []
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].split("\t") != TSV_HEADER:
        raise ValueError(f"{path.name} の1行目は {chr(9).join(TSV_HEADER)!r} にしてください")
    for n, line in enumerate(lines[1:], 2):
        cols = line.split("\t")
        if len(cols) == 2:  # 行を消すときに text 列ごと消してしまった場合
            cols.append("")
        rows.append({"line": n, "id": cols[0].strip(), "speaker": cols[1].strip() if len(cols) > 1 else "",
                     "text": "\t".join(cols[2:]).strip(" ") if len(cols) > 2 else "",
                     "error": "" if len(cols) == 3 else f"列が {len(cols)} 個（3 個のはず）"})
    return rows


def split_parts(text: str, speaker: str) -> list[tuple[str, str]]:
    """「｜」で分けた部分ごとに (話者, 本文) を返す。部分の先頭に @話者 があればその話者にする。"""
    out = []
    for part in PART_SEP.split(text):
        part = part.strip()
        m = SPEAKER_TAG.match(part)
        sp = m[1] if m else speaker
        part = part[m.end():] if m else part
        if part:
            out.append((sp, part))
    return out
