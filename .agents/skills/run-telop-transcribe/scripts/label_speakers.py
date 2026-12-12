#!/usr/bin/env python3
"""文字起こしの区間ごとに話者（主話者 / 合いの手）を付ける。

撮影現場では主話者と合いの手役のピンマイクが L と R に分かれて録られている。
ただしカット済みの Main_cam は左右が同じ音になっているので、撮影素材（カメラの元ファイル）と
波形で照合して、区間ごとに L と R のどちらが大きいかを測る。

使い方:
  python3 label_speakers.py work/transcript.json --reference 撮影素材.MP4     # 照合して判定（numpy が必要）
  python3 label_speakers.py work/transcript.json --stereo                     # 入力自体が L/R 分離済みのとき
  python3 label_speakers.py work/transcript.json --reference X.MP4 --dry-run  # 書き込まずに集計だけ出す

結果は transcript.json の各区間の speaker（speakers.json の id）と speaker_evidence に書く。
判定できない区間は unknown にし、flags に理由を入れる（校正の段で LLM か人が決める）。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from envpaths import extend_path, venv_python  # noqa: E402

DEFAULT_RULES = HERE.parent / "rules"
extend_path()
SR, DEC = 8000, 4  # 8kHz で読み、照合は 2kHz に間引いて行う

try:
    import numpy as np
except ImportError:  # 照合には numpy が要る。無いときは理由を出して止める
    np = None


def read_pcm(path: str, channels: int, start: float = 0.0, duration: float | None = None) -> "np.ndarray":
    cmd = ["ffmpeg", "-v", "error"]
    if start:
        cmd += ["-ss", str(start)]
    if duration:
        cmd += ["-t", str(duration)]
    cmd += ["-i", path, "-vn", "-map", "0:a:0", "-ac", str(channels), "-ar", str(SR), "-f", "s16le", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    a = np.frombuffer(raw, np.int16).astype(np.float64)
    return a.reshape(-1, channels) if channels == 2 else a


def decimate(x: "np.ndarray") -> "np.ndarray":
    n = len(x) // DEC * DEC
    return x[:n].reshape(-1, DEC).mean(1)


def lr_db(seg: "np.ndarray") -> tuple[float, float, float] | None:
    """50ms ごとの L-R の音量差（dB）を、大きい方の半分のフレームで集計する。"""
    if len(seg) < 800:
        return None
    f = seg[: len(seg) // 400 * 400].reshape(-1, 400, 2)
    el = 10 * np.log10((f[..., 0] ** 2).mean(1) + 1)
    er = 10 * np.log10((f[..., 1] ** 2).mean(1) + 1)
    mx = np.maximum(el, er)
    d = (el - er)[mx > np.percentile(mx, 50)]
    return float(np.median(d)), float((d > 3).mean()), float((d < -3).mean())


def main_channel(stereo: "np.ndarray") -> str:
    """発話量の多いチャンネルを主話者とみなす（09 は L、11 は R だった）。"""
    r = lr_db(stereo)
    return "L" if r and r[1] >= r[2] else "R"


def align(fin: "np.ndarray", ref_mono: "np.ndarray", s: float, e: float, cache: dict) -> tuple[float, float]:
    """区間 [s, e] の音を撮影素材の中から探し、(ずれの秒数, 相関) を返す。"""
    sr = SR // DEC
    if "MF" not in cache:
        n = len(ref_mono)
        cache["nfft"] = 1 << (n + 20 * sr).bit_length()
        cache["MF"] = np.fft.rfft(ref_mono, cache["nfft"])
        cache["cs2"] = np.concatenate([[0], np.cumsum(ref_mono ** 2)])
    n, nfft, cs2 = len(ref_mono), cache["nfft"], cache["cs2"]
    mid, half = (s + e) / 2, max(1.5, (e - s) / 2)  # 短い区間は前後を含めて 3 秒以上で照合する
    a, b = max(int((mid - half) * sr), 0), min(int((mid + half) * sr), len(fin))
    w = fin[a:b] - fin[a:b].mean()
    m = len(w)
    if m < sr or m >= n:
        return 0.0, 0.0
    num = np.fft.irfft(cache["MF"] * np.conj(np.fft.rfft(w, nfft)), nfft)[: n - m]
    en = np.sqrt(np.maximum(cs2[m:n] - cs2[: n - m], 1e-9))
    c = np.abs(num / (en * np.sqrt((w ** 2).sum()) + 1e-9))
    k = int(np.argmax(c))
    return (k - a) / sr, float(c[k])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("transcript", type=Path)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--reference", help="L/R が分かれた撮影素材（カメラの元ファイル）")
    g.add_argument("--stereo", action="store_true", help="文字起こしの入力自体が L/R 分離済み")
    ap.add_argument("--rules-dir", type=Path, default=DEFAULT_RULES)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if np is None:
        # setup_env --install が、pip を拒む Python のときは専用 venv に numpy を入れている。そちらでやり直す
        vpy = venv_python()
        if vpy.exists() and str(vpy) != sys.executable:
            return subprocess.run([str(vpy), str(Path(__file__).resolve()), *sys.argv[1:]]).returncode
        print("numpy が見つかりません。`python3 scripts/setup_env.py --install` で入れるか、話者は校正の段で文脈から決めてください。",
              file=sys.stderr)
        return 2

    cfg = json.loads((a.rules_dir / "speakers.json").read_text(encoding="utf-8"))
    det = cfg["detection"]
    main_id, sub_id = cfg["roles"]["main"], cfg["roles"]["sub"]
    tr = json.loads(a.transcript.read_text(encoding="utf-8"))
    src = tr["source"]
    if a.stereo:
        ref = read_pcm(src["path"], 2, src.get("start") or 0, src.get("duration"))
        fin = None
    else:
        ref = read_pcm(a.reference, 2)
        fin = decimate(read_pcm(src["path"], 1, src.get("start") or 0, src.get("duration")))
    ch = main_channel(ref)
    sign = 1 if ch == "L" else -1
    ref_mono = decimate(ref.mean(1)) if fin is not None else None
    base = src.get("start") or 0.0
    cache: dict = {}
    counts = {main_id: 0, sub_id: 0, "unknown": 0}
    for seg in tr["segments"]:
        s, e = seg["start"] - base, seg["end"] - base  # 読み込んだ音声の中での位置
        off, corr = (0.0, 1.0) if fin is None else align(fin, ref_mono, s, e, cache)
        part = ref[max(int((s + off) * SR), 0): max(int((e + off) * SR), 0)]
        r = lr_db(part)
        flags = set(seg.get("flags", [])) - {"speaker_low_corr", "speaker_mixed", "speaker_unclear"}
        sp = "unknown"
        if corr < det["min_corr"]:
            flags.add("speaker_low_corr")
        elif r is None:
            flags.add("speaker_unclear")
        else:
            d = r[0] * sign
            frac_main, frac_sub = (r[1], r[2]) if sign == 1 else (r[2], r[1])
            if d >= det["min_db"]:
                sp = main_id
            elif d <= -det["min_db"]:
                sp = sub_id
            else:
                flags.add("speaker_unclear")
            if min(frac_main, frac_sub) >= det["mixed_fraction"]:
                flags.add("speaker_mixed")  # 1つの区間に二人の声が入っている。テロップを分けるか確認する
        counts[sp] += 1
        seg["speaker"] = sp
        seg["speaker_evidence"] = {"main_channel": ch, "offset_sec": round(off, 2), "corr": round(corr, 3),
                                   "lr_db": None if r is None else round(r[0], 1)}
        seg["flags"] = sorted(flags)
    print(f"主話者のチャンネル: {ch} / 判定: {counts}")
    if not a.dry_run:
        a.transcript.write_text(json.dumps(tr, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"書き込み: {a.transcript}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
