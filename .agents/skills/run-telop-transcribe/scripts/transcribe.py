#!/usr/bin/env python3
"""動画・音声を whisper.cpp で文字起こしし、文字ごとの時刻つきで保存する。

使い方:
  python3 transcribe.py INPUT --out-dir DIR [--model large-v3-turbo] [--prompt-file glossary.txt]
                        [--start 秒 --duration 秒] [--no-vad] [--dry-run]

出力（DIR の中）:
  audio_16k.wav      whisper に渡した 16kHz モノラル音声
  whisper.json       whisper-cli の生の出力（-ojf）
  transcript.json    区間ごとの本文・時刻・文字ごとの時刻・確信度の低い箇所
  transcript.txt     `[mm:ss.cc - mm:ss.cc] 本文` を1区間1行で並べたもの（目で確かめる用）

区間は whisper の区切りを文末記号（。？！）でさらに分けたもの（話者の判定と校正を文の単位で行うため）。
--reparse を付けると whisper を動かさずに whisper.json から作り直す（区切り方を変えたときなど）。

時刻はすべて INPUT の先頭を 0 秒とした秒数（--start を付けても元の時刻に戻して書く）。
標準ライブラリだけで動く。ffmpeg と whisper-cli は setup_env.py で導入する。
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from envpaths import CONFIG, extend_path  # noqa: E402

extend_path()  # Homebrew や公式リリースの置き場所が PATH に無くても見つける
GLOSSARY = HERE.parent / "rules" / "glossary.csv"
PROMPT_MAX = 150  # 初期プロンプトの最大文字数
LOW_P = 0.40  # これ未満の確信度のトークンを「聞き直し候補」にする
SENT_SPLIT = re.compile(r"(?<=[。？?！!])")  # 1区間に文が複数あるときの切れ目
WORD = re.compile(r"[^\s。、？?！!「」]")


def models_dir() -> Path:
    return Path(os.environ.get(CONFIG["models_dir_env"]) or CONFIG["models_dir_default"]).expanduser()


def fmt(t: float) -> str:
    m, s = divmod(max(t, 0.0), 60)
    return f"{int(m):02d}:{s:05.2f}"


def build_commands(a: argparse.Namespace, out: Path) -> tuple[list[str], list[str]]:
    wav = out / "audio_16k.wav"
    ff = ["ffmpeg", "-v", "error", "-y"]
    if a.start:
        ff += ["-ss", str(a.start)]
    if a.duration:
        ff += ["-t", str(a.duration)]
    ff += ["-i", str(a.input), "-vn", "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)]
    m = CONFIG["models"][a.model]
    wc = [CONFIG["engine"]["cli"], "-m", str(models_dir() / m["file"]), "-l", "ja", "-f", str(wav),
          "-ojf", "-of", str(out / "whisper"), "-np", "-t", str(a.threads)]
    if not a.no_vad:
        wc += ["--vad", "-vm", str(models_dir() / CONFIG["vad_model"]["file"])]
    prompt = build_prompt(a.prompt_file, a.no_glossary)
    if prompt:
        wc += ["--prompt", prompt]
    return ff, wc


def build_prompt(extra: Path | None, no_glossary: bool) -> str:
    """初期プロンプトを作る。案件の用語（--prompt-file）を先に、チャンネル共通の用語（rules/glossary.csv の
    prompt=yes）を後に並べる。whisper の初期プロンプトは 224 トークンまでで、日本語は1文字が1〜3トークンに
    なるため PROMPT_MAX 字で切る。長すぎると効きが悪く、無音部分でプロンプトを読み上げる誤りも増える。"""
    terms: list[str] = []
    if extra:
        terms += [t for t in re.split(r"[\s、,]+", Path(extra).read_text(encoding="utf-8")) if t]
    if not no_glossary and GLOSSARY.exists():
        with GLOSSARY.open(encoding="utf-8") as f:
            terms += [r["term"] for r in csv.DictReader(f) if r["prompt"] == "yes"]
    terms = list(dict.fromkeys(terms))  # 重複を消し、順番は保つ
    if not terms:
        return ""
    prompt = CONFIG.get("prompt_lead", "") + "、".join(terms)
    return prompt[:PROMPT_MAX]


def is_special(tok: dict) -> bool:
    t = tok.get("text", "")
    return t.startswith("[_") and t.endswith("]")


def parse_whisper(path: Path, offset: float) -> list[dict]:
    """-ojf の JSON を読む。日本語は1文字が複数トークンに割れて不正な UTF-8 になるので、
    surrogateescape でバイト列を保ったまま読み、トークンのバイトをつないでから文字に戻す。"""
    data = json.loads(path.read_bytes().decode("utf-8", "surrogateescape"))
    segments = []
    for si, seg in enumerate(data.get("transcription", [])):
        chars: list[list] = []  # [文字, 開始秒, 終了秒, 確信度]
        pending = b""
        p_start, p_min = None, 1.0
        for tok in seg.get("tokens", []):
            if is_special(tok):
                continue
            t0 = tok["offsets"]["from"] / 1000 + offset
            t1 = tok["offsets"]["to"] / 1000 + offset
            p = float(tok.get("p", 1.0))
            if p_start is None:
                p_start = t0
            p_min = min(p_min, p)
            pending += tok["text"].encode("utf-8", "surrogateescape")
            text = pending.decode("utf-8", "ignore")
            # 末尾が文字の途中なら、残りのバイトは次のトークンに持ち越す
            keep = len(pending) - len(text.encode("utf-8"))
            pending = pending[len(pending) - keep:] if keep else b""
            if not text:
                continue
            n = len(text)
            for k, ch in enumerate(text):
                c0 = p_start + (t1 - p_start) * k / n
                c1 = p_start + (t1 - p_start) * (k + 1) / n
                chars.append([ch, round(c0, 3), round(c1, 3), round(p_min, 3)])
            p_start, p_min = None, 1.0
        text = "".join(c[0] for c in chars).strip()
        if not text:
            continue
        low = [c[0] for c in chars if c[3] < LOW_P]
        segments.append({
            "id": len(segments) + 1,
            "start": round(seg["offsets"]["from"] / 1000 + offset, 3),
            "end": round(seg["offsets"]["to"] / 1000 + offset, 3),
            "text": text,
            "chars": [c for c in chars if c[0].strip()],
            "low_confidence": "".join(low),
            "speaker": "unknown",
        })
    return segments


def split_sentences(segments: list[dict]) -> list[dict]:
    """1区間に文が複数入っていたら文末記号（。？！）で分ける。
    初期プロンプトがあると whisper は句読点を打つ代わりに区間を長くとり、話者の交代も1区間に入れてしまう。
    話者の判定と校正を文の単位で行えるよう、文字ごとの時刻を使って区間を切り直す。"""
    out: list[dict] = []
    for seg in segments:
        parts = [t for t in SENT_SPLIT.split(seg["text"]) if t]
        merged: list[str] = []
        for t in parts:  # 記号だけの断片（「？」「」」など）は前の文に付ける
            if merged and not WORD.search(t):
                merged[-1] += t
            else:
                merged.append(t)
        pos = 0
        for t in merged:
            n = sum(1 for c in t if c.strip())
            chars = seg["chars"][pos:pos + n]
            pos += n
            text = t.strip()
            if not text or not chars:
                continue
            piece = {**seg, "text": text, "chars": chars,
                     "start": chars[0][1] if len(merged) > 1 else seg["start"],
                     "end": chars[-1][2] if len(merged) > 1 else seg["end"],
                     "low_confidence": "".join(c[0] for c in chars if c[3] < LOW_P)}
            out.append(piece)
    for i, seg in enumerate(out, 1):
        seg["id"] = i
    return out


def flag_repeats(segments: list[dict]) -> None:
    """無音のところで whisper が同じ文を繰り返す（幻聴）ことがあるので印を付ける。"""
    for i in range(2, len(segments)):
        if segments[i]["text"] == segments[i - 1]["text"] == segments[i - 2]["text"]:
            for j in (i - 2, i - 1, i):
                segments[j]["flags"] = sorted(set(segments[j].get("flags", [])) | {"repeat"})


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input", type=Path, help="動画または音声（mp4 / mov / mp3 / wav など）")
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--model", default=CONFIG["default_model"], choices=sorted(CONFIG["models"]))
    ap.add_argument("--prompt-file", type=Path, help="案件の固有名詞を並べたテキスト（台本から拾う。初期プロンプトの先頭に入る）")
    ap.add_argument("--no-glossary", action="store_true", help="rules/glossary.csv を初期プロンプトに入れない")
    ap.add_argument("--start", type=float, default=0.0, help="ここから文字起こしする（秒）")
    ap.add_argument("--duration", type=float, default=0.0, help="この長さだけ文字起こしする（秒）")
    ap.add_argument("--threads", type=int, default=max(1, (os.cpu_count() or 4) - 2))
    ap.add_argument("--no-vad", action="store_true", help="無音区間の検出を使わない")
    ap.add_argument("--dry-run", action="store_true", help="実行するコマンドを表示するだけ")
    ap.add_argument("--reparse", action="store_true",
                    help="whisper を動かさず、OUT_DIR の whisper.json から transcript.json を作り直す")
    a = ap.parse_args()

    a.out_dir.mkdir(parents=True, exist_ok=True)
    ff, wc = build_commands(a, a.out_dir)
    if a.dry_run:
        print(" ".join(ff))
        print(" ".join(wc))
        return 0
    if a.reparse:
        if not (a.out_dir / "whisper.json").exists():
            print(f"{a.out_dir / 'whisper.json'} がありません。--reparse を外して文字起こしから実行してください。", file=sys.stderr)
            return 2
        return write_outputs(a)
    missing = [c for c in ("ffmpeg", CONFIG["engine"]["cli"]) if not shutil.which(c)]
    model_path = Path(wc[wc.index("-m") + 1])
    if missing or not model_path.exists():
        print(f"準備が足りません（{', '.join(missing) or model_path}）。先に `python3 {HERE / 'setup_env.py'} --install` を実行してください。",
              file=sys.stderr)
        return 2
    if not a.input.exists():
        print(f"入力が見つかりません: {a.input}", file=sys.stderr)
        return 2
    subprocess.run(ff, check=True)
    r = subprocess.run(wc, capture_output=True, text=True, errors="replace")
    if r.returncode != 0:
        print(r.stderr[-2000:], file=sys.stderr)
        return r.returncode
    return write_outputs(a)


def write_outputs(a: argparse.Namespace) -> int:
    segments = split_sentences(parse_whisper(a.out_dir / "whisper.json", a.start))
    flag_repeats(segments)
    result = {
        "source": {"path": str(a.input.resolve()), "start": a.start, "duration": a.duration or None},
        "engine": {"name": CONFIG["engine"]["name"], "model": a.model, "vad": not a.no_vad,
                   "prompt": build_prompt(a.prompt_file, a.no_glossary)},
        "time_base": "入力ファイルの先頭を 0 秒とする",
        "segments": segments,
    }
    (a.out_dir / "transcript.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    with open(a.out_dir / "transcript.txt", "w", encoding="utf-8") as f:
        for s in segments:
            f.write(f"[{fmt(s['start'])} - {fmt(s['end'])}] {s['text']}\n")
    low = sum(1 for s in segments if s["low_confidence"])
    print(f"区間 {len(segments)} 件、確信度の低い文字を含む区間 {low} 件 → {a.out_dir / 'transcript.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
