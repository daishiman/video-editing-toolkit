#!/usr/bin/env python3
"""工程をまとめて実行する。LLM の校正をはさんで、前半（prepare）と後半（finish）の2回に分ける。

使い方:
  python3 pipeline.py prepare INPUT --dir work/<案件ID>/telop [--reference 撮影素材.MP4 | --stereo]
                      [--prompt-file 用語.txt] [--model large-v3-turbo]
      setup_env --check → transcribe → label_speakers（--reference / --stereo のときだけ）→ apply_rules
      終わると review.md（校正の作業表）ができている。LLM は project.md と review.md だけを読み、
      直す行だけを DIR/edits.tsv に書く（references/proofread-guide.md）。
      DIR/project.md（この回の構成メモ）が無ければひな形を置く。

  python3 pipeline.py finish --dir work/<案件ID>/telop [--name 名前] [--offset-sec 秒] [--encoding utf-8|utf-8-bom|utf-16]
      [--no-learn] [--refresh-rules]
      check_proofread --fix（edits.tsv を draft.tsv に当てて proofread.tsv を作る）→ compose_telops → export_telops → check_output
      → learn（校正の直しをナレッジ knowledge/ に溜める。次の回の prepare から当たる。references/knowledge.md）
      確認はこの1回だけ。auto ルールの当て忘れは --fix で自動で直す。
      それ以外の NG が出た段で止まるので、表示された id の行だけ edits.tsv で直して finish をもう1回実行する。
      注意と印（long・fast・wide）では止まらない。人に見てもらう。

動画ごとの違い（出演者・冒頭の予告・残す言い直しなど）は、DIR/override/ に rules/ と同じ名前のファイルを置き、
違う所だけを書く（references/per-video.md）。prepare 時にルールを重ねて校正用のスナップショットを保存する。
finish は下書きと同じルールを使う。ルールを意図して反映し直すときは --refresh-rules で下書きから再生成する。
学んだ直し（ナレッジの rules/learned.csv）があれば、override/ より先に重ねる（override/ で外せる）。
人が直した版（完成テロップ・直した SRT）から学ぶときは learn.py observe --dir DIR --fixed 直した版。

それぞれの段は scripts/ の同名スクリプトを呼ぶだけ。1段ずつ実行したいときは各スクリプトを直接使う（--help に詳細）。
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rules_lib as rl  # noqa: E402
from apply_rules import RULES_SNAPSHOT  # noqa: E402

TEMPLATE = HERE.parent / "assets" / "project-template.md"


def run(step: str, *args: str) -> None:
    print(f"\n== {step} ==", flush=True)
    code = subprocess.run([sys.executable, str(HERE / f"{step}.py"), *args]).returncode
    if code != 0:
        print(f"\n{step} が終了コード {code} で止まりました。上の表示を見て直してから、もう一度実行してください。")
        sys.exit(code)


def rules_args(d: Path) -> list[str]:
    """override/ があれば rules/ と重ねて検査し、全段に渡す --rules-dir を返す。"""
    print("\n== rules ==", flush=True)
    try:
        path, notes = rl.rules_for(d)
    except (ValueError, KeyError, OSError) as e:  # 知らないファイル名、壊れた JSON・CSV
        sys.exit(f"{d / rl.OVERRIDE} を重ねられません: {e}")
    if path == rl.RULES_DIR:
        print("学んだ直しも、この回の上書き（override/）も無し。rules/ をそのまま使います。")
        for n in notes:
            print(f"  {n}")
        return ["--rules-dir", str(path)]
    print(f"rules/ に重ねました（{len(notes)} 件）→ {path}")
    for n in notes:
        print(f"  {n}")
    run("validate_rules", "--rules-dir", str(path))
    return ["--rules-dir", str(path)]


def prepare(a: argparse.Namespace) -> None:
    out = a.dir
    if done := [n for n in ("edits.tsv", "proofread.tsv") if (out / n).exists()]:
        sys.exit(f"{out} に {'・'.join(done)} が既にあります。校正をやり直すなら別のフォルダを使うか、手で退避してください。")
    out.mkdir(parents=True, exist_ok=True)
    memo = out / "project.md"
    if not memo.exists() and TEMPLATE.exists():
        memo.write_text(TEMPLATE.read_text(encoding="utf-8"), encoding="utf-8")
        print(f"この回の構成メモのひな形を置きました: {memo}（分かる所だけ埋める。空のままでも進める）")
    rd = rules_args(out)
    # 話者分けをするなら numpy も先に確かめる（文字起こしの後で止まると、待った時間が無駄になる）
    run("setup_env", "--check", "--model", a.model, *(["--with-speakers"] if a.reference or a.stereo else []))
    tr = ["transcribe", str(a.input), "--out-dir", str(out), "--model", a.model, *rd]
    if a.prompt_file:
        tr += ["--prompt-file", str(a.prompt_file)]
    run(*tr)
    if a.reference:
        run("label_speakers", str(out / "transcript.json"), "--reference", str(a.reference), *rd)
    elif a.stereo:
        run("label_speakers", str(out / "transcript.json"), "--stereo", *rd)
    else:
        print("\n== label_speakers ==\n撮影素材が無いので話者判定は省きました。話者は校正の段で文脈から決めます。")
    run("apply_rules", str(out / "transcript.json"), "--out-dir", str(out), *rd)
    print(f"\n前半が終わりました。次は LLM の校正です: {memo} と {out / 'review.md'} だけを読み、"
          f"直す行だけを {out / 'edits.tsv'} に `id<タブ>直した本文` で書く。")


def finish(a: argparse.Namespace) -> None:
    snapshot = a.dir / RULES_SNAPSHOT
    if a.refresh_rules:
        rd = rules_args(a.dir)
        run("apply_rules", str(a.dir / "transcript.json"), "--out-dir", str(a.dir), "--force", *rd)
    if snapshot.is_dir():
        rd = ["--rules-dir", str(snapshot)]
    elif not a.refresh_rules:
        rd = rules_args(a.dir)  # 旧版で作った作業フォルダーにはスナップショットがない
    run("check_proofread", str(a.dir), "--fix", *rd)
    run("compose_telops", str(a.dir), *rd)
    ex = ["export_telops", str(a.dir), "--offset-sec", str(a.offset_sec), *rd]
    if a.name:
        ex += ["--name", a.name]
    ex += ["--encoding", a.encoding]
    run(*ex)
    check = [str(a.dir / "export"), "--telops", str(a.dir / "telops.json"), "--offset-sec", str(a.offset_sec), *rd]
    if a.name:
        check += ["--name", a.name]
    run("check_output", *check)
    if not a.no_learn:
        learn(a.dir)
    print(f"\n後半が終わりました。{a.dir / 'export'} を Premiere に読み込みます（references/premiere-import.md）。")


def learn(d: Path) -> None:
    """校正の直しをナレッジに溜める（次の回の prepare から当たる）。失敗してもテロップは出来ているので止めない。"""
    print("\n== learn ==", flush=True)
    code = subprocess.run([sys.executable, str(HERE / "learn.py"), "observe", "--dir", str(d)]).returncode
    if code != 0:
        print(f"learn.py が終了コード {code} で止まりました。テロップはできています。学ぶのは次の回でもかまいません。")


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
    f.add_argument("--no-learn", action="store_true", help="検証用。今回の校正を共有ナレッジに登録しない")
    f.add_argument("--refresh-rules", action="store_true", help="現在のルールで下書きを作り直し、既存の edits.tsv を当てる")
    a = ap.parse_args()
    prepare(a) if a.cmd == "prepare" else finish(a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
