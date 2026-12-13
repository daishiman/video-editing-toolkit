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

  vad_segments.json  話している区間（whisper-vad-speech-segments の結果。--vad と同じ既定値）
  refill/            聞き漏れを起こし直した結果（下の「聞き漏れ」）

区間は whisper の区切りを文末記号（。？！）でさらに分けたもの（話者の判定と校正を文の単位で行うため）。
--reparse を付けると whisper を動かさずに whisper.json から作り直す（区切り方を変えたときなど）。

聞き漏れ: whisper は話している所を数秒まるごと飛ばすことがある（10 では 12:53 から 5 秒、約 60 字）。
VAD が「話している」とした所に文字が無ければ、その部分だけ切り出してもう一度 whisper にかけ、区間に足す
（flags に refill が付く）。編集のカットは真似せず、話したことは全部起こす。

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
from collections import deque
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from envpaths import CONFIG, extend_path  # noqa: E402

extend_path()  # Homebrew や公式リリースの置き場所が PATH に無くても見つける
RULES_DIR = HERE.parent / "rules"  # 用語集（glossary.csv）の置き場所。案件の上書きがあれば --rules-dir で差し替える
PROMPT_MAX = 150  # 初期プロンプトの最大文字数
LOW_P = 0.50  # これ未満の確信度のトークンを「聞き直し候補」にする。
# Vrew の全文と比べた実測（10・11）: 0.40 は聞き違いの 2〜5% しか拾えない。0.50 で拾える数が約 2 倍になり、当たりの割合（46〜56%）は落ちない
SENT_SPLIT = re.compile(r"(?<=[。？?！!])")  # 1区間に文が複数あるときの切れ目
WORD = re.compile(r"[^\s。、？?！!「」]")
PROGRESS = re.compile(r"\bprogress\s*=\s*(\d+)%")
VAD_GAP = 0.3  # 区間の頭と終わりで時刻の差がこれより開いていたら、区間の中で無音が抜かれている
# whisper.cpp の --vad の既定値（whisper_vad: 区間の後ろに重ねる長さと、区間の間に入れる無音の長さ）
VAD_OVERLAP, VAD_SILENCE = 0.10, 0.10
SNAP_LEAD = 1.0  # 区間の頭が「抜いた無音」のこの秒数以内の手前にあり、本文が無音の後ろへ続くなら、区間ごと後ろへ送る
FILL_MIN_GAP = 1.2  # 文字と文字の間がこれ以上空いていて
FILL_MIN_SPEECH = 0.8  # その間で VAD が「話している」とした時間がこれ以上なら、聞き漏れとして起こし直す
HALLUCINATIONS = ("ご視聴ありがとうございました",)  # 短い音声で whisper が作りがちな文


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
    return ff, [*whisper_cmd(a, wav, out / "whisper", vad=not a.no_vad), "-pp"]


def whisper_cmd(a: argparse.Namespace, wav: Path, of: Path, vad: bool) -> list[str]:
    m = CONFIG["models"][a.model]
    wc = [CONFIG["engine"]["cli"], "-m", str(models_dir() / m["file"]), "-l", "ja", "-f", str(wav),
          "-ojf", "-of", str(of), "-np", "-t", str(a.threads)]
    if vad:
        wc += ["--vad", "-vm", str(models_dir() / CONFIG["vad_model"]["file"])]
    prompt = build_prompt(a.prompt_file, a.no_glossary, a.rules_dir)
    if prompt:
        wc += ["--prompt", prompt]
    return wc


def build_prompt(extra: Path | None, no_glossary: bool, rules_dir: Path = RULES_DIR) -> str:
    """初期プロンプトを作る。案件の用語（--prompt-file）を先に、チャンネル共通の用語（rules/glossary.csv の
    prompt=yes）を後に並べる。whisper の初期プロンプトは 224 トークンまでで、日本語は1文字が1〜3トークンに
    なるため PROMPT_MAX 字で切る。長すぎると効きが悪く、無音部分でプロンプトを読み上げる誤りも増える。"""
    terms: list[str] = []
    if extra:
        terms += [t for t in re.split(r"[\s、,]+", Path(extra).read_text(encoding="utf-8")) if t]
    glossary = rules_dir / "glossary.csv"
    if not no_glossary and glossary.exists():
        with glossary.open(encoding="utf-8") as f:
            terms += [r["term"] for r in csv.DictReader(f) if r["prompt"] == "yes"]
    terms = list(dict.fromkeys(terms))  # 重複を消し、順番は保つ
    if not terms:
        return ""
    prompt = CONFIG.get("prompt_lead", "") + "、".join(terms)
    return prompt[:PROMPT_MAX]


def run_whisper(command: list[str]) -> int:
    """認識器が計測した進捗を表示し、失敗時に診断の末尾を残す。"""
    diagnostics = deque(maxlen=20)
    with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                          text=True, errors="replace") as process:
        assert process.stderr is not None
        for line in process.stderr:
            if match := PROGRESS.search(line):
                print(f"音声認識　{match[1]}%", flush=True)
            else:
                diagnostics.append(line)
        status = process.wait()
    if status:
        print("".join(diagnostics)[-2000:], file=sys.stderr)
    return status


def is_special(tok: dict) -> bool:
    t = tok.get("text", "")
    return t.startswith("[_") and t.endswith("]")


def frame_energy(wav: Path, t0: float, t1: float, hop: float = 0.02) -> list[float]:
    """wav の t0〜t1 秒を hop 秒ごとに区切り、各区切りの平均二乗振幅を返す（16bit モノラル前提）。"""
    import array
    import wave
    with wave.open(str(wav), "rb") as w:
        sr = w.getframerate()
        w.setpos(max(0, min(w.getnframes(), int(t0 * sr))))
        pcm = array.array("h", w.readframes(max(0, int((t1 - t0) * sr))))
    n = max(1, int(sr * hop))
    return [sum(x * x for x in pcm[i:i + n]) / n for i in range(0, len(pcm), n)]


class VadMap:
    """--vad の whisper.cpp は、話している区間だけをつなぎ（区間の後ろに 0.1 秒重ね、間に 0.1 秒の無音を入れる）、
    区間の時刻だけを元の時間へ戻す。トークンの時刻は詰めたまま残る。同じ VAD の区間から同じ対応表を作り、文字の時刻を戻す。"""

    def __init__(self, speech: list[tuple[float, float]]):
        self.speech = speech
        pts, off, self.gaps = [], 0.0, []
        for i, (s, e) in enumerate(speech):
            ln = e - s + (VAD_OVERLAP if i < len(speech) - 1 else 0.0)
            pts += [(off, s), (off + ln, e)]
            off += ln
            if i < len(speech) - 1:
                self.gaps.append((off, e))  # 詰めた時間での無音の位置と、元の時間での無音の始まり
                off += VAD_SILENCE
        self.p = [x for x, _ in pts]
        self.o = [y for _, y in pts]

    @classmethod
    def load(cls, out: Path, wav: Path) -> "VadMap | None":
        """vad_segments.json があれば読み、無ければ whisper-vad-speech-segments で作る。道具が無ければ None。"""
        p = out / "vad_segments.json"
        if not p.exists():
            tool, model = shutil.which(CONFIG["engine"]["vad_tool"]), models_dir() / CONFIG["vad_model"]["file"]
            if not (tool and model.exists() and wav.exists()):
                return None
            r = subprocess.run([tool, "-vm", str(model), "-f", str(wav), "-np"], capture_output=True, text=True, errors="replace")
            speech = [[float(x) / 100, float(y) / 100]  # センチ秒で出る
                      for x, y in re.findall(r"start = ([\d.]+), end = ([\d.]+)", r.stdout)]
            if r.returncode != 0 or not speech:
                return None
            p.write_text(json.dumps(speech), encoding="utf-8")
        return cls([tuple(x) for x in json.loads(p.read_text(encoding="utf-8"))])

    def orig(self, t: float) -> float:
        import bisect
        for g, e in self.gaps:  # 間に入れた無音の上は、その前の区間の終わりに寄せる
            if g <= t < g + VAD_SILENCE:
                return e
        i = bisect.bisect_right(self.p, t) - 1
        if i < 0:
            return self.o[0]
        if i >= len(self.p) - 1:
            return self.o[-1] + t - self.p[-1]
        span = self.p[i + 1] - self.p[i]
        return self.o[i] + (t - self.p[i]) * (self.o[i + 1] - self.o[i]) / span if span else self.o[i]

    def remap(self, chars: list[list]) -> list[list]:
        """1 区間ぶんの文字（詰めた時間）を元の時間へ戻す。
        whisper は区間の頭の時刻を早めに出す（前の区間の終わりに付ける）。そのため無音の直後から話し始めた区間でも、
        先頭の数語が無音の手前に来て「皆さんどう｜も」「本｜日の動画」のように語の途中で切れる（10・11 の 26 か所すべて、
        区間の頭は無音の 0.1〜0.65 秒前）。区間の頭が無音の少し手前にあって本文が無音の後ろへ続くなら、区間ごと後ろへ送る。"""
        if not chars:
            return chars
        f, last = chars[0][1], chars[-1][2]
        for g, _ in self.gaps:
            g1 = g + VAD_SILENCE
            if g - SNAP_LEAD <= f < g1 < last:
                k = (last - g1) / (last - f)  # 区間を [無音の後ろ, 区間の終わり] に縮める
                chars = [[c[0], g1 + (c[1] - f) * k, g1 + (c[2] - f) * k, c[3]] for c in chars]
                break
        out, prev = [], 0.0
        for c in chars:
            t0 = max(prev, self.orig(c[1]))
            t1 = max(t0, self.orig(c[2]))
            out.append([c[0], round(t0, 3), round(t1, 3), c[3]])
            prev = t0
        return out


def vad_remap(chars: list[list], seg_from: float, seg_to: float, wav: Path | None) -> list[list]:
    """VadMap が使えないとき（whisper-vad-speech-segments が無い）の代わり。
    --vad の whisper.cpp は区間の時刻を元の時間に戻すが、トークンの時刻は無音を詰めたままにする
    （10・11 で最後の区間が 20〜27 秒早くなっていた）。区間の時刻との差だけ、文字の時刻を後ろへずらす。
    区間の頭と終わりで差が違えば、区間の中で無音が抜かれている。どこで抜かれたかは音の大きさで探し、
    文字が一番大きい音の上に乗る切れ目 k を選ぶ（k より前は頭の差、後ろは終わりの差でずらす）。
    時刻はどれも whisper に渡した wav の先頭からの秒数。"""
    if not chars:
        return chars
    a, b = seg_from - chars[0][1], seg_to - chars[-1][2]
    k = len(chars)
    if b - a > VAD_GAP:
        k = 0  # 音声が無いときは、無音が頭にある（話し始めが遅れた）とみなす
        if wav and wav.exists():
            hop = 0.02
            e = frame_energy(wav, seg_from, seg_to, hop)
            # 声 = 区間で一番大きい音から 15dB 以内（1/30 倍以上）。前の場面のフェードの残りを声に数えない
            loud = max(e, default=0.0) / 30
            pre = [0.0]
            for x in e:
                pre.append(pre[-1] + (x >= loud))

            def cover(c0: float, c1: float) -> float:
                i, j = int((c0 - seg_from) / hop), int((c1 - seg_from) / hop) + 1
                i, j = max(0, min(len(e), i)), max(0, min(len(e), j))
                return pre[j] - pre[i]
            on_a = [cover(c[1] + a, c[2] + a) for c in chars]
            on_b = [cover(c[1] + b, c[2] + b) for c in chars]
            best, acc_a, acc_b = -1.0, 0.0, sum(on_b)
            for i in range(len(chars) + 1):  # i 文字目までを a、残りを b
                if acc_a + acc_b > best:
                    best, k = acc_a + acc_b, i
                if i < len(chars):
                    acc_a += on_a[i]
                    acc_b -= on_b[i]
    return [[c[0], round(c[1] + (a if i < k else b), 3), round(c[2] + (a if i < k else b), 3), c[3]]
            for i, c in enumerate(chars)]


def parse_whisper(path: Path, offset: float, vmap: VadMap | None = None, wav: Path | None = None,
                  vad: bool = True) -> list[dict]:
    """-ojf の JSON を読む。日本語は1文字が複数トークンに割れて不正な UTF-8 になるので、
    surrogateescape でバイト列を保ったまま読み、トークンのバイトをつないでから文字に戻す。
    vad=True なら文字の時刻を元の時間へ戻す（vmap があれば正確に、無ければ wav の音の大きさから推定）。"""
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
        # ここまでの時刻には offset が足してある。wav の中の位置で直してから戻す
        chars = [[c[0], c[1] - offset, c[2] - offset, c[3]] for c in chars]
        if vmap:
            chars = vmap.remap(chars)
        elif vad:
            chars = vad_remap(chars, seg["offsets"]["from"] / 1000, seg["offsets"]["to"] / 1000, wav)
        chars = [[c[0], round(c[1] + offset, 3), round(c[2] + offset, 3), c[3]] for c in chars]
        shown = [c for c in chars if c[0].strip()]
        low = [c[0] for c in chars if c[3] < LOW_P]
        segments.append({
            "id": len(segments) + 1,
            # 区間の時刻は話している所だけにする（whisper の区間は前後の無音を含むことがある）
            "start": shown[0][1] if shown else round(seg["offsets"]["from"] / 1000 + offset, 3),
            "end": shown[-1][2] if shown else round(seg["offsets"]["to"] / 1000 + offset, 3),
            "text": text,
            "chars": shown,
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


def wav_seconds(wav: Path) -> float:
    import wave
    with wave.open(str(wav), "rb") as w:
        return w.getnframes() / w.getframerate()


def find_gaps(segments: list[dict], speech: list[tuple[float, float]], offset: float, total: float) -> list[tuple[float, float]]:
    """VAD が「話している」としたのに文字が無い所（wav の中の秒）を返す。"""
    bounds = sorted((c[1] - offset, c[2] - offset) for seg in segments for c in seg["chars"])
    gaps, prev = [], 0.0
    for c0, c1 in bounds + [(total, total)]:
        if c0 - prev >= FILL_MIN_GAP:
            talk = sum(max(0.0, min(e, c0) - max(s, prev)) for s, e in speech)
            if talk >= FILL_MIN_SPEECH:
                gaps.append((round(prev, 2), round(c0, 2)))
        prev = max(prev, c1)
    return gaps


def run_refill(a: argparse.Namespace, gaps: list[tuple[float, float]]) -> None:
    """聞き漏れの所だけ切り出して whisper にかけ直す（VAD は使わない。切り出した所はほぼ全部が話し声）。"""
    import wave
    d = a.out_dir / "refill"
    d.mkdir(exist_ok=True)
    index = []
    with wave.open(str(a.out_dir / "audio_16k.wav"), "rb") as w:
        params, sr = w.getparams(), w.getframerate()
        for n, (g0, g1) in enumerate(gaps, 1):
            w.setpos(int(g0 * sr))
            pcm = w.readframes(int((g1 - g0) * sr))
            clip = d / f"gap{n:02d}.wav"
            with wave.open(str(clip), "wb") as o:
                o.setparams(params)
                o.writeframes(pcm)
            r = subprocess.run(whisper_cmd(a, clip, d / f"gap{n:02d}", vad=False), capture_output=True, text=True, errors="replace")
            if r.returncode == 0:
                index.append({"file": f"gap{n:02d}.json", "start": g0, "end": g1})
    (d / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")


def read_refill(a: argparse.Namespace, segments: list[dict]) -> list[dict]:
    """refill/ の結果を区間にする。前後の区間と同じ文や、よくある作り話の文は捨てる。"""
    p = a.out_dir / "refill" / "index.json"
    if not p.exists():
        return []
    texts = {s["text"] for s in segments}
    out = []
    for g in json.loads(p.read_text(encoding="utf-8")):
        for seg in parse_whisper(p.parent / g["file"], a.start + g["start"], vad=False):
            seg["chars"] = [c for c in seg["chars"] if c[1] <= a.start + g["end"] + 0.3]
            if not seg["chars"] or seg["text"] in texts or any(h in seg["text"] for h in HALLUCINATIONS):
                continue
            seg["text"] = "".join(c[0] for c in seg["chars"])
            seg["start"], seg["end"] = seg["chars"][0][1], seg["chars"][-1][2]
            seg["low_confidence"] = "".join(c[0] for c in seg["chars"] if c[3] < LOW_P)
            seg["flags"] = ["refill"]
            out.append(seg)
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
    ap.add_argument("--rules-dir", type=Path, default=RULES_DIR, help="glossary.csv を読むフォルダ（案件の上書きを重ねたもの）")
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
    print(f"音声認識を開始　対象 {fmt(wav_seconds(a.out_dir / 'audio_16k.wav'))}、モデル {a.model}", flush=True)
    if status := run_whisper(wc):
        return status
    for old in ("vad_segments.json", "refill/index.json"):  # 前の実行の結果を使わない
        (a.out_dir / old).unlink(missing_ok=True)
    return write_outputs(a, refill=True)


def write_outputs(a: argparse.Namespace, refill: bool = False) -> int:
    wav = a.out_dir / "audio_16k.wav"
    audio_duration = wav_seconds(wav) if wav.is_file() else None
    vmap = None if a.no_vad else VadMap.load(a.out_dir, wav)
    if not a.no_vad and not vmap:
        print(f"注意: {CONFIG['engine']['vad_tool']} が見つからないので、時刻は音の大きさから推定し、聞き漏れは探しません", file=sys.stderr)
    base = parse_whisper(a.out_dir / "whisper.json", a.start, vmap, wav, vad=not a.no_vad)
    if refill and vmap and audio_duration is not None:
        gaps = find_gaps(base, vmap.speech, a.start, audio_duration)
        if gaps:
            print(f"聞き漏れの候補 {len(gaps)} か所（" + "、".join(f"{fmt(g0 + a.start)}〜{g1 - g0:.1f}秒" for g0, g1 in gaps)
                  + "）を起こし直します")
            run_refill(a, gaps)
    added = read_refill(a, base)
    segments = split_sentences(sorted(base + added, key=lambda s: s["start"]))
    flag_repeats(segments)
    result = {
        "source": {"path": str(a.input.resolve()), "start": a.start, "duration": a.duration or None,
                   "audio_duration_sec": audio_duration},
        "engine": {"name": CONFIG["engine"]["name"], "model": a.model, "vad": not a.no_vad,
                   "prompt": build_prompt(a.prompt_file, a.no_glossary, a.rules_dir)},
        "time_base": "入力ファイルの先頭を 0 秒とする",
        "segments": segments,
    }
    (a.out_dir / "transcript.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    with open(a.out_dir / "transcript.txt", "w", encoding="utf-8") as f:
        for s in segments:
            f.write(f"[{fmt(s['start'])} - {fmt(s['end'])}] {s['text']}\n")
    low = sum(1 for s in segments if s["low_confidence"])
    refilled = sum(1 for s in segments if "refill" in s.get("flags", []))
    print(f"区間 {len(segments)} 件、確信度の低い文字を含む区間 {low} 件、聞き漏れから起こし直した区間 {refilled} 件"
          f" → {a.out_dir / 'transcript.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
