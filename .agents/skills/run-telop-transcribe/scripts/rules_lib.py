"""rules/ のルールを読み込んで1行の本文に当てる共通部品。apply_rules.py / check_proofread.py / validate_rules.py が使う。

ルールの形（CSV の1行、または grammar.json / format.json の rules の1要素）:
  id, from, to, match(literal|regex|func|yomi|yomi-near), mode(auto|review|protect), scope(any|mid|end), note, source
  yomi は from に読み（ひらがな）を書き、読みが同じ所（表記や言い回しが違っても）を to にする。
  yomi-near はそれに加えて、to と同じ字を含み読みが近い漢字の並び（渡鍋 → 渡辺）も拾う。どちらも yomi.py（pykakasi）を使い、
  pykakasi が無ければ何にも当たらない（ほかのルールは標準ライブラリだけで動く）。
"""
from __future__ import annotations

import csv
import difflib
import json
import os
import re
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

RULES_DIR = Path(__file__).resolve().parents[1] / "rules"
RULES_SNAPSHOT = "rules_snapshot"
MODES = {"auto", "review", "protect"}
SCOPES = {"any", "mid", "end"}
MATCHES = {"literal", "regex", "func", "yomi", "yomi-near"}
YOMI = {"yomi", "yomi-near"}
END_TAIL = re.compile(r"[？！ ]*$")
LINE_BREAK = "↵"
MEANING_TERMS = re.compile(
    r"(?:売り?|買い?|貸し?|借り?)主|(?:月|年)末|期限|"
    r"[0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?(?:万|億|兆)?(?:円|年[末目]?|月末?|日|棟|度|%|万|億|兆)"
)


@contextmanager
def file_lock(path: Path):
    """同じファイルを操作するプロセスを順番に実行する。終了時は OS がロックを解放する。"""
    with path.open("a+b") as fp:
        if os.name == "nt":
            import msvcrt

            fp.seek(0)
            msvcrt.locking(fp.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(fp, fcntl.LOCK_EX)
        yield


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
        if self.match in YOMI:
            import yomi  # noqa: PLC0415  読みのルールがあるときだけ読み込む
            spans = yomi.find(text, yomi.norm(self.src), self.to, near=self.match == "yomi-near")
            return [m for m in (Span(text, a, b) for a, b in spans) if self._in_scope(text, m)]
        if self.rx is None:
            return []
        return [m for m in self.rx.finditer(text) if self._in_scope(text, m)]

    def apply(self, text: str) -> str:
        if self.match == "func":
            return FUNCS[self.func](text)
        if self.scope == "any" and self.match not in YOMI:
            return self.rx.sub(self.to, text)
        out, pos = [], 0
        for m in self.finditer(text):
            out += [text[pos:m.start()], m.expand(self.to)]
            pos = m.end()
        return "".join(out) + text[pos:]


@dataclass
class Span:
    """読みのルールが当たった所。re.Match と同じ呼び方で使える（start・end・group・expand）。"""
    text: str
    a: int
    b: int

    def start(self) -> int:
        return self.a

    def end(self) -> int:
        return self.b

    def group(self, _: int = 0) -> str:
        return self.text[self.a:self.b]

    def expand(self, template: str) -> str:
        return template


def digits_halfwidth(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", c) if "０" <= c <= "９" else c for c in text)


_NUM4 = re.compile(r"(?<![\d,.])(\d{4,})(?![\d年])")


def comma_4digits(text: str) -> str:
    return _NUM4.sub(lambda m: f"{int(m[1]):,}", text)


FUNCS = {"digits_halfwidth": digits_halfwidth, "comma_4digits": comma_4digits}


OVERRIDE = "override"  # 案件フォルダ（DIR）に置く、その回だけの上書き。rules/ と同じファイル名で、違う所だけを書く
MERGED = "rules_merged"  # rules/ に override/ を重ねた結果（pipeline.py が作る。手で直さない）
OFF = "off"  # override の CSV・rules 配列で mode（glossary.csv は kind）をこれにすると、その id の既定ルールを外す


def _key(row: dict, fields: list[str]) -> str:
    return row.get("id") or row.get(fields[0], "")


def _is_off(row: dict) -> bool:
    return (row.get("mode") or row.get("kind") or "").strip() == OFF


def _merge_rows(base: list[dict], over: list[dict], fields: list[str]) -> tuple[list[dict], list[str]]:
    """id（glossary.csv は term）が同じ行は置き換え、無い行は末尾に足す。mode=off の行は既定の行を外す。"""
    out, notes = list(base), []
    pos = {_key(r, fields): i for i, r in enumerate(out)}
    for r in over:
        k = _key(r, fields)
        if k in pos:
            notes.append(f"{k} を{'外した' if _is_off(r) else '置き換えた'}")
            out[pos[k]] = None if _is_off(r) else r
        elif not _is_off(r):
            notes.append(f"{k} を足した")
            pos[k] = len(out)
            out.append(r)
    return [r for r in out if r is not None], notes


def _merge_json(base, over, path: str, notes: list[str]):
    if isinstance(base, dict) and isinstance(over, dict):
        out = dict(base)
        for k, v in over.items():
            if k.startswith("$"):  # $comment などの説明は override の側のメモ。既定の説明を残す
                continue
            sub = f"{path}.{k}" if path else k
            out[k] = _merge_json(base[k], v, sub, notes) if k in base else v
            if k not in base:
                notes.append(f"{sub} を足した")
        return out
    if (path in ("rules",) and isinstance(base, list) and isinstance(over, list)
            and all(isinstance(r, dict) and "id" in r for r in base + over)):
        merged, n = _merge_rows(base, over, ["id"])
        notes += n
        return merged
    if base != over:
        notes.append(f"{path} を {json.dumps(over, ensure_ascii=False)[:40]} にした")
    return over


def merge_rules(base: Path, override: Path, out: Path) -> list[str]:
    """base（スキルの rules/）に override（案件の上書き）を重ねて out に書く。変えた所の説明を返す。
    JSON は辞書を深く重ね（書いたキーだけ変わる）、rules 配列と CSV は id ごとに置き換え・追加・削除（mode=off）する。"""
    known = {f.name for f in base.iterdir() if f.suffix in (".json", ".csv")}
    unknown = sorted(f.name for f in override.iterdir() if f.suffix in (".json", ".csv") and f.name not in known)
    if unknown:
        raise ValueError(f"{override} に rules/ に無いファイルがあります: {', '.join(unknown)}")
    out.mkdir(parents=True, exist_ok=True)
    notes: list[str] = []
    for name in sorted(known):
        src, ov, dst = base / name, override / name, out / name
        if not ov.exists():
            dst.write_bytes(src.read_bytes())
            continue
        if name.endswith(".csv"):
            with src.open(encoding="utf-8") as f:
                rd = csv.DictReader(f)
                fields, rows = list(rd.fieldnames or []), list(rd)
            with ov.open(encoding="utf-8-sig") as f:
                orows = list(csv.DictReader(f))
            merged, n = _merge_rows(rows, orows, fields)
            with dst.open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
                w.writeheader()
                w.writerows({k: (r.get(k) or "") for k in fields} for r in merged)
        else:
            n = []
            data = _merge_json(json.loads(src.read_text(encoding="utf-8")), json.loads(ov.read_text(encoding="utf-8-sig")), "", n)
            dst.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        notes += [f"{name}: {x}" for x in n]
    return notes


KNOWLEDGE_ENV = "TELOP_KNOWLEDGE_DIR"  # ナレッジの置き場所を変える環境変数（チャンネルごとに分けるとき・git の外に置くとき）
KNOWLEDGE_DIR = RULES_DIR.parent / "knowledge"  # 既定はスキルの中。Antigravity と Gemini CLI が同じスキルを読むので、どちらで学んでも共有される
LEARNED = "learned.csv"  # 学んだ直しのルール。ナレッジの rules/ に learn.py が作る（スキルの rules/ にあるのは見出しだけ）


def knowledge_dir(work_dir: Path | None = None) -> Path:  # noqa: ARG001  呼び方をそろえるため work_dir を受ける
    """ナレッジ（learning.json と、そこから作る rules/learned.csv）の置き場所。TELOP_KNOWLEDGE_DIR があればそこ。"""
    if env := os.environ.get(KNOWLEDGE_ENV):
        return Path(env).expanduser()
    return KNOWLEDGE_DIR


def _learned_counts(path: Path) -> dict[str, int]:
    with path.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    out = {m: sum(r.get("mode") == m for r in rows) for m in ("auto", "review")}
    out["yomi"] = sum(r.get("match") in YOMI for r in rows)
    return out


def rules_for(work_dir: Path) -> tuple[Path, list[str]]:
    """rules/ に、学んだ直し（ナレッジの rules/learned.csv）と、この回の上書き（override/）を順に重ねたフォルダを返す。
    どちらも無ければ rules/ を返す。学んだ直しが読めないときは警告だけにして使わない（テロップ作りを止めない）。"""
    out, base, notes = work_dir / MERGED, RULES_DIR, []
    kn = knowledge_dir(work_dir) / "rules"
    if (kn / LEARNED).is_file():
        try:
            c = _learned_counts(kn / LEARNED)
            if c["auto"] or c["review"]:
                merge_rules(RULES_DIR, kn, out)
                base = out
                notes.append(f"学んだ直し: auto {c['auto']}・review {c['review']} を重ねた（{kn.parent}）")
                if c["yomi"]:
                    import yomi  # noqa: PLC0415
                    if not yomi.available():
                        notes.append(f"読みで照らすルール {c['yomi']} 件は、pykakasi が無いので使わない"
                                     "（setup_env.py --install で入る。ほかの学んだ直しは使う）")
        except (ValueError, KeyError, OSError, csv.Error) as e:
            notes.append(f"学んだ直しを読めないので使わない（{kn / LEARNED}: {e}）")
    ov = work_dir / OVERRIDE
    if ov.is_dir() and any(f.suffix in (".json", ".csv") for f in ov.iterdir()):
        notes += merge_rules(base, ov, out)
        base = out
    return base, notes


def load_index(rules_dir: Path = RULES_DIR) -> dict:
    return json.loads((rules_dir / "index.json").read_text(encoding="utf-8"))


def saved_rules(work_dir: Path) -> Path:
    """下書きと同じ規則を使い、旧版の作業先では既定規則を使う。"""
    snapshot = work_dir / RULES_SNAPSHOT
    return snapshot if snapshot.is_dir() else RULES_DIR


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


def _auto_steps(text: str, rules: list[Rule]):
    for rule in rules:
        if rule.mode != "auto":
            continue
        new = rule.apply(text)
        if new != text:
            yield rule, text, new
            text = new


def apply_auto(text: str, rules: list[Rule]) -> tuple[str, list[str]]:
    """auto のルールを順に当てる。変えた本文と、効いたルールの id を返す。"""
    hit = []
    for rule, _, text in _auto_steps(text, rules):
        hit.append(rule.id)
    return text, hit


def review_hits(text: str, rules: list[Rule]) -> list[dict]:
    """review のルールに当たる箇所を、置き換え案つきで返す（本文は変えない）。
    複数のルールが重なったら原則として先のルールが優先。同じ学習条件から出た別の置き換え案は並べる。
    protect に当たる文字（「今日はね」など）には候補を出さない。"""
    taken = {i for r in rules if r.mode == "protect" for m in r.finditer(text) for i in range(m.start(), m.end())}
    learned_matches = {}
    out = []
    for r in rules:
        if r.mode != "review":
            continue
        for m in r.finditer(text):
            span = set(range(m.start(), max(m.end(), m.start() + 1)))
            match = (r.match, r.src, r.scope, m.start(), m.end())
            learned = r.file == LEARNED
            if span & taken and not (learned and match in learned_matches):
                continue
            suggest = m.expand(r.to) if r.match == "regex" else r.to
            if learned:
                suggestions = learned_matches.setdefault(match, set())
                if suggest in suggestions:
                    continue
                suggestions.add(suggest)
            taken |= span
            out.append({"rule": r.id, "at": m.start(), "found": m.group(0),
                        "suggest": suggest, "note": r.note})
    return out


def protect_counts(text: str, rules: list[Rule]) -> dict[str, int]:
    return {r.id: len(r.finditer(text)) for r in rules if r.mode == "protect"}


def meaning_terms(text: str) -> list[str]:
    """確信度にかかわらず、意味への影響を確認する語を拾う。表記違いはそろえる。"""
    text = unicodedata.normalize("NFKC", text)
    return [re.sub(r"([売買貸借])[りいし](?=主)", r"\1", term.replace(",", ""))
            for term in MEANING_TERMS.findall(text)]


# ---- draft.tsv / proofread.tsv の読み書き（apply_rules.py・check_proofread.py・compose_telops.py が使う） ----
TSV_HEADER = ["id", "speaker", "text"]
CARD_BREAKS = ("｜", "|")
PART_SEP = re.compile(r"[｜|]")  # 1行を複数のテロップに分ける印
SPEAKER_TAG = re.compile(r"^@([A-Za-z0-9_]+)\s*")  # 部分の先頭に書く話者（@staff 本文）


@dataclass(frozen=True)
class ProofPart:
    speaker: str
    lines: tuple[str, ...]

    @property
    def text(self) -> str:
        return "".join(self.lines)


@dataclass(frozen=True)
class ProofText:
    parts: tuple[ProofPart, ...]
    break_before: bool
    break_after: bool
    errors: tuple[str, ...]

    def render(self, speaker: str) -> str:
        parts = []
        for part in self.parts:
            body = LINE_BREAK.join(part.lines)
            parts.append(body if part.speaker == speaker else f"@{part.speaker} {body}")
        return ("｜" if self.break_before else "") + "｜".join(parts) + ("｜" if self.break_after else "")


def take_speaker(text: str, default: str) -> tuple[str, str]:
    match = SPEAKER_TAG.match(text)
    return (match[1], text[match.end():]) if match else (default, text)


def parse_proofread(text: str, speaker: str) -> ProofText:
    parts, errors = [], []
    text = text.strip()
    for raw in PART_SEP.split(text):
        if not (raw := raw.strip()):
            continue
        part_speaker, body = take_speaker(raw, speaker)
        if not body:
            errors.append(f"話者タグ {raw} の後に本文が必要です")
            continue
        lines = tuple(body.split(LINE_BREAK))
        if len(lines) > 2 or any(not line.strip() for line in lines):
            errors.append("↵ は1枚に1個まで。前後それぞれに本文が必要です")
        if any(SPEAKER_TAG.match(line.lstrip()) for line in lines):
            errors.append("話者タグは本文の頭か ｜ の直後に書いてください")
        parts.append(ProofPart(part_speaker, lines))
    if not parts and not errors and text:
        errors.append("｜だけの行です。表示する本文も書いてください")
    return ProofText(tuple(parts), text.startswith(CARD_BREAKS), text.endswith(CARD_BREAKS), tuple(errors))


def _move_line_break(cut: int, rule: Rule, before: str, after: str) -> int | None:
    if rule.func == "digits_halfwidth":
        return cut  # 各全角数字を対応する半角数字に置き換えるため、位置は変わらない。
    if rule.match == "func":
        replacements = [(0, before, after)]
    else:
        replacements = [(m.start(), m.group(), m.expand(rule.to)) for m in rule.finditer(before)]
    shift = 0
    for start, old, new in replacements:
        changes = difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes()
        for op, left, right, new_left, new_right in changes:
            if op == "equal":
                continue
            left, right = start + left, start + right
            if left < cut < right or left == right == cut:
                return None
            if right <= cut:
                shift += (new_right - new_left) - (right - left)
    return cut + shift


def correct_part(part: ProofPart, rules: list[Rule]) -> tuple[ProofPart, list[str]]:
    """組版記号を除いた本文に auto を当て、位置が確かな改行を戻す。"""
    if len(part.lines) == 1:
        text, hits = apply_auto(part.text, rules)
        return ProofPart(part.speaker, (text,)), hits
    after, hits = part.text, []
    cut = len(part.lines[0])
    for rule, before, after in _auto_steps(after, rules):
        hits.append(rule.id)
        moved = _move_line_break(cut, rule, before, after)
        if moved is None:
            raise ValueError(f"auto {rule.id} が ↵ の位置に重なります。本文を「{after}」に直し、↵ の位置を指定してください")
        cut = moved
    lines = (after[:cut], after[cut:])
    if any(not line.strip() for line in lines):
        raise ValueError(f"auto {', '.join(hits)} の適用で ↵ の前後いずれかが空になります。改行の位置を見直してください")
    return ProofPart(part.speaker, lines), hits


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


def write_tsv(rows: list[dict], path: Path) -> None:
    with path.open("w", encoding="utf-8") as f:
        f.write("\t".join(TSV_HEADER) + "\n")
        for r in rows:
            f.write(f"{r['id']}\t{r['speaker']}\t{r['text']}\n")


# ---- edits.tsv（LLM は直す行だけを書く。check_proofread.py が draft.tsv に当てて proofread.tsv を作る） ----
EDITS_HEADER = ["id", "text"]
DELETE_MARK = "<削除>"  # 行ごと消す印。空欄だと末尾のタブが落ちたときに見分けられない


def read_edits(path: Path) -> tuple[dict[str, str], list[str]]:
    """edits.tsv（id<TAB>直した本文）を読む。戻り値は {id: 本文} と、読めなかった行の理由。"""
    edits, errors = {}, []
    for n, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip() or line.startswith("#") or line.split("\t") == EDITS_HEADER:
            continue
        rid, sep, text = line.partition("\t")
        rid = rid.strip()
        if not sep or not rid or "\t" in text:
            errors.append(f"{path.name} {n} 行目: `id<タブ>本文` の 2 列になっていない「{line[:40]}」")
        elif rid in edits:
            errors.append(f"{path.name} {n} 行目: id {rid} が 2 回ある（1 行にまとめる）")
        else:
            edits[rid] = text.strip()
    return edits, errors


def apply_edits(draft: list[dict], edits: dict[str, str]) -> tuple[list[dict], list[str]]:
    """draft の行に edits を当てる。本文の頭の @話者 は speaker 列に移す。行の数と id は draft のまま。"""
    ids = {r["id"] for r in draft}
    errors = [f"edits.tsv の id {k} は draft.tsv に無い" for k in edits if k not in ids]
    out = []
    for r in draft:
        sp, text = r["speaker"], edits.get(r["id"], r["text"])
        if text == DELETE_MARK:
            text = ""
        else:
            sp, text = take_speaker(text, sp)
            if not text and r["id"] in edits:
                errors.append(f"edits.tsv の id {r['id']} の本文が空（行ごと消すなら {DELETE_MARK} と書く）")
        out.append({**r, "speaker": sp, "text": text})
    return out, errors


def split_parts(text: str, speaker: str) -> list[tuple[str, str]]:
    """「｜」で分けた部分ごとに (話者, 本文) を返す。部分の先頭に @話者 があればその話者にする。"""
    return [(part.speaker, LINE_BREAK.join(part.lines)) for part in parse_proofread(text, speaker).parts]
