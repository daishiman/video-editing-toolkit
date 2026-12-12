#!/usr/bin/env python3
"""工程をまとめて実行する。LLM の校正をはさんで、前半（prepare）と後半（finish）の2回に分ける。

使い方:
  python3 pipeline.py prepare INPUT --dir work/<案件ID>/telop [--reference 撮影素材.MP4 | --stereo]
                      [--prompt-file 用語.txt] [--model large-v3-turbo]
      setup_env --check → transcribe → label_speakers（--reference / --stereo のときだけ）→ apply_rules
      終わると draft.tsv と review.md ができている。LLM が proofread.tsv を作る（references/proofread-guide.md）。

  python3 pipeline.py finish --dir work/<案件ID>/telop [--name 名前] [--offset-sec 秒] [--encoding utf-8|utf-8-bom|utf-16]
      check_proofread --fix → compose_telops → export_telops → check_output
      確認はこの1回だけ。auto ルールの当て忘れは --fix で自動で直す。
      それ以外の NG が出た段で止まるので、表示された箇所だけ直して finish をもう1回実行する。
      注意と印（long・fast・wide）では止まらない。人に見てもらう。

それぞれの段は scripts/ の同名スクリプトを呼ぶだけ。1段ずつ実行したいときは各スクリプトを直接使う（--help に詳細）。
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def run(step: str, *args: str) -> None:
    print(f"\n== {step} ==", flush=True)
    code = subprocess.run([sys.executable, str(HERE / f"{step}.py"), *args]).returncode
    if code != 0:
        print(f"\n{step} が終了コード {code} で止まりました。上の表示を見て直してから、もう一度実行してください。")
        sys.exit(code)


def prepare(a: argparse.Namespace) -> None:
    out = a.dir
    if (out / "proofread.tsv").exists():
        sys.exit(f"{out / 'proofread.tsv'} が既にあります。校正をやり直すなら別のフォルダを使うか、手で退避してください。")
    # 話者分けをするなら numpy も先に確かめる（文字起こしの後で止まると、待った時間が無駄になる）
    run("setup_env", "--check", "--model", a.model, *(["--with-speakers"] if a.reference or a.stereo else []))
    tr = ["transcribe", str(a.input), "--out-dir", str(out), "--model", a.model]
    if a.prompt_file:
        tr += ["--prompt-file", str(a.prompt_file)]
    run(*tr)
    if a.reference:
        run("label_speakers", str(out / "transcript.json"), "--reference", str(a.reference))
    elif a.stereo:
        run("label_speakers", str(out / "transcript.json"), "--stereo")
    else:
        print("\n== label_speakers ==\n撮影素材が無いので話者判定は省きました。話者は校正の段で文脈から決めます。")
    run("apply_rules", str(out / "transcript.json"), "--out-dir", str(out))
    print(f"\n前半が終わりました。次は LLM の校正です: {out / 'draft.tsv'} を {out / 'proofread.tsv'} に写して直す。")


def finish(a: argparse.Namespace) -> None:
    run("check_proofread", str(a.dir), "--fix")
    run("compose_telops", str(a.dir))
    ex = ["export_telops", str(a.dir), "--offset-sec", str(a.offset_sec)]
    if a.name:
        ex += ["--name", a.name]
    ex += ["--encoding", a.encoding]
    run(*ex)
    run("check_output", str(a.dir / "export"))
    print(f"\n後半が終わりました。{a.dir / 'export'} を Premiere に読み込みます（references/premiere-import.md）。")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare", help="文字起こしから校正の下書きまで")
    p.add_argument("input", type=Path, help="Main_cam などの動画・音声")
    p.add_argument("--dir", type=Path, required=True, help="作業フォルダ（work/<案件ID>/telop）")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--reference", type=Path, help="L/R が分かれた撮影素材")
    g.add_argument("--stereo", action="store_true", help="INPUT 自体が L/R 分離済み")
    p.add_argument("--prompt-file", type=Path, help="案件の固有名詞（台本から拾う）")
    p.add_argument("--model", default="large-v3-turbo")
    f = sub.add_parser("finish", help="校正の監査から書き出しと検査まで")
    f.add_argument("--dir", type=Path, required=True)
    f.add_argument("--name")
    f.add_argument("--offset-sec", type=float, default=0.0)
    f.add_argument("--encoding", default="utf-8", choices=["utf-8", "utf-8-bom", "utf-16"],
                   help="SRT の文字コード。Premiere で化けたときだけ変える")
    a = ap.parse_args()
    prepare(a) if a.cmd == "prepare" else finish(a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
