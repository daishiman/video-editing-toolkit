#!/usr/bin/env python3
"""工程をまとめて実行する。LLM の校正をはさんで、前半（prepare）と後半（finish）の2回に分ける。

使い方:
  python3 pipeline.py prepare INPUT [--reference 撮影素材.MP4 | --stereo]
                      [--prompt-file 用語.txt] [--model large-v3-turbo]
      setup_env --check → transcribe → label_speakers（--reference / --stereo のときだけ）→ apply_rules
      終わると review.md（校正の作業表）ができている。必要に応じて案件資料や該当箇所の原音を参照し、
      直す行だけを DIR/edits.tsv に書く（references/proofread-guide.md）。
      DIR/project.md（この回の構成メモ）が無ければひな形を置く。

  python3 pipeline.py finish --input INPUT [--offset-sec 秒] [--encoding utf-8|utf-8-bom|utf-16]
      [--video 案件ID] [--no-learn] [--refresh-rules] [--no-publish]
      check_proofread --fix（edits.tsv を draft.tsv に当てて proofread.tsv を作る）→ compose_telops → export_telops → check_output
      → リポジトリ直下の 成果物/案件_案件名/素材_素材名_拡張子/ に配置
      → learn（校正の直しをナレッジ knowledge/ に溜める。次の回の prepare から当たる。references/knowledge.md）
      auto ルールの当て忘れは --fix で直す。NG で止まった箇所を直す場合は finish から再開できる。
      注意と聞き直し候補は確認結果にまとめる。

動画ごとの違い（出演者・冒頭の予告・残す言い直しなど）は、DIR/override/ に rules/ と同じ名前のファイルを置き、
違う所だけを書く（references/per-video.md）。prepare 時にルールを重ねて校正用のスナップショットを保存する。
finish は下書きと同じルールを使う。ルールを意図して反映し直すときは --refresh-rules で下書きから再生成する。
学んだ直し（ナレッジの rules/learned.csv）があれば、override/ より先に重ねる（override/ で外せる）。
人が直した版（完成テロップ・直した SRT）から学ぶときは learn.py observe --dir DIR --fixed 直した版。
作業先の既定はリポジトリ直下の 作業/ です。既存の作業を続ける場合は --dir でそのフォルダーを指定できます。

それぞれの段は scripts/ の同名スクリプトを呼ぶだけ。1段ずつ実行したいときは各スクリプトを直接使う（--help に詳細）。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rules_lib as rl  # noqa: E402
from output_paths import (  # noqa: E402
    CHECK_REPORT, check_work_directory, locations, owner, publish, reserve_work, write_info,
)
from telop_files import check_export_directory, check_generated_file  # noqa: E402
from transcript_source import (  # noqa: E402
    matches_source, path_id, read_work_transcript, recorded_path, source_path, work_transcript_path,
)

TEMPLATE = HERE.parent / "assets" / "project-template.md"
PREPARE_FILES = ("project.md", "audio_16k.wav", "whisper.json", "vad_segments.json", "transcript.json", "transcript.txt")
DRAFT_FILES = ("draft.tsv", "review.md", "proofread.json")
FINISH_FILES = ("proofread.tsv", "listen.md", "telops.json", "telops.txt", CHECK_REPORT)


class StageFailure(Exception):
    def __init__(self, stage: str, details: str, status: int = 1):
        super().__init__(details)
        self.stage = stage
        self.status = status


def run(step: str, *args: str, quiet: bool = False) -> str:
    command = [sys.executable, str(HERE / f"{step}.py"), *args]
    if quiet:
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                encoding="utf-8", errors="replace", env=env)
    else:
        print(f"\n== {step} ==", flush=True)
        result = subprocess.run(command)
    if result.returncode != 0:
        raise StageFailure(step, (result.stdout or "").strip(), result.returncode)
    return result.stdout or ""


def rules_args(d: Path, *, quiet: bool = False) -> list[str]:
    """override/ があれば rules/ と重ねて検査し、全段に渡す --rules-dir を返す。"""
    if not quiet:
        print("\n== rules ==", flush=True)
    try:
        path, notes = rl.rules_for(d)
    except (ValueError, KeyError, OSError) as e:  # 知らないファイル名、壊れた JSON・CSV
        raise StageFailure("ルールの読み込み", f"{d / rl.OVERRIDE} を重ねられません。{e}") from e
    if not quiet:
        if path == rl.RULES_DIR:
            print("学んだ直しも、この回の上書き（override/）も無し。rules/ をそのまま使います。")
        else:
            print(f"rules/ に重ねました（{len(notes)} 件）→ {path}")
        for n in notes:
            print(f"  {n}")
    if path != rl.RULES_DIR:
        run("validate_rules", "--rules-dir", str(path), quiet=quiet)
    return ["--rules-dir", str(path)]


def check_work_outputs(a: argparse.Namespace) -> None:
    preparing = a.cmd == "prepare"
    files = (*PREPARE_FILES, *DRAFT_FILES) if preparing else FINISH_FILES
    folders = []
    if preparing:
        folders.append("refill")
    else:
        check_export_directory(a.dir / "export")
        if a.refresh_rules:
            files += DRAFT_FILES
        transcript = read_work_transcript(a.dir, check_proofread=not a.refresh_rules, expected=a.input)
        if not a.no_publish and recorded_path(transcript.get("source")) is None:
            raise ValueError(f"文字起こしに素材パスがありません。{a.dir}")
    if preparing or a.refresh_rules:
        folders += [rl.RULES_SNAPSHOT, rl.MERGED]
    elif rl.saved_rules(a.dir) == rl.RULES_DIR:
        folders.append(rl.MERGED)
    for name in files:
        check_generated_file(a.dir / name)
    for name in folders:
        directory = a.dir / name
        check_export_directory(directory)
        if directory.exists():
            for file in directory.iterdir():
                if file.suffix in {".csv", ".json", ".wav"}:
                    check_generated_file(file)


def prepare(a: argparse.Namespace) -> None:
    out = a.dir
    if done := [n for n in ("edits.tsv", "proofread.tsv") if (out / n).exists()]:
        sys.exit(f"{out} に {'・'.join(done)} が既にあります。\n"
                 f'既存の校正から続ける場合は finish --dir "{out}" を使ってください。')
    source = source_path(a.input)
    if not matches_source(owner(out, work=True), a.input, source):
        sys.exit(f"作業フォルダーが別の素材に使われています。{out}")
    write_info(out, path_id(source), source=source)
    memo = out / "project.md"
    if not memo.exists() and TEMPLATE.exists():
        memo.write_text(TEMPLATE.read_text(encoding="utf-8"), encoding="utf-8")
        print(f"この回の構成メモのひな形を置きました: {memo}（分かる所だけ埋める。空のままでも進める）")
    rd = rules_args(out)
    # 話者分けをするなら numpy も先に確かめる（文字起こしの後で止まると、待った時間が無駄になる）
    run("setup_env", "--check", "--model", a.model, *(["--with-speakers"] if a.reference or a.stereo else []))
    tr = ["transcribe", str(source), "--out-dir", str(out), "--model", a.model, *rd]
    prompt_file = a.prompt_file
    if prompt_file is None and (out / "terms.txt").is_file():
        prompt_file = out / "terms.txt"
    if prompt_file is not None:
        tr += ["--prompt-file", str(prompt_file)]
    run(*tr)
    if a.reference:
        run("label_speakers", str(out / "transcript.json"), "--reference", str(a.reference), *rd)
    elif a.stereo:
        run("label_speakers", str(out / "transcript.json"), "--stereo", *rd)
    else:
        print("\n== label_speakers ==\n撮影素材が無いので話者判定は省きました。話者は校正の段で文脈から決めます。")
    run("apply_rules", str(out / "transcript.json"), "--out-dir", str(out), *rd)
    print(f"\n校正の作業表 {out / 'review.md'} を作成しました。"
          f"直す行だけを {out / 'edits.tsv'} に `id<タブ>直した本文` で書く。")


def warnings_from(output: str) -> list[str]:
    warnings = []
    active = False
    for line in output.splitlines():
        if line.startswith("注意 "):
            warnings.append(line)
            active = True
        elif active and line.startswith("   "):
            warnings.append("    " + line.strip())
        else:
            active = False
    return warnings


def write_report(a: argparse.Namespace, proof: str, composed: str, checked: str, listen_summary: str) -> int:
    data = json.loads((a.dir / "telops.json").read_text(encoding="utf-8"))
    flags = Counter(flag for telop in data["telops"] for flag in telop["flags"])
    mark_labels = (("short", "最短未満"), ("frame_shift", "開始フレーム調整"),
                   ("long", "長い"), ("fast", "速い"), ("wide", "幅が広い"))
    marks = "、".join(f"{label} {flags[key]} 枚" for key, label in mark_labels if flags[key])
    layout_warnings = warnings_from(composed)
    sections = [("校正の注意", warnings_from(proof)), ("組版の詳細", layout_warnings),
                ("書き出しの注意", warnings_from(checked))]
    count_line = next((line for line in checked.splitlines() if line.startswith("SRT ")), "")
    listen = "listen.md" if a.no_publish else "テロップ_聞き直し.md"
    layout_summary = marks or ("組版の詳細を参照" if layout_warnings else "なし")
    notes = ["# テロップ確認結果", "", "- 校正監査　OK", "- SRT・XML出力検査　OK", f"- {count_line}",
             f"- 組版の注意　{layout_summary}", f"- [{listen_summary}]({listen})"]
    if fit := data.get("display_fit"):
        notes.append(f"- 表示設定　有効幅 {fit['width_px']:g} px × 高さ {fit['height_px']:g} px、"
                     f"文字サイズ {fit['font_px']:g} px、行送り {fit['line_height_px']:g} px。"
                     f"1行は全角換算 {fit['line_chars_max']:g} 字まで、1枚は {fit['lines_max']} 行まで")
    if reference := data.get("layout_reference"):
        notes.append(f"- 組版参照　{reference['file']}、再組版 {reference['adjusted_cards']} 枚"
                     f"（SHA-256 `{reference['sha256']}`）")
    if refined := data.get("automatic_wrap"):
        notes.append(f"- 自動改行の調整　{refined['adjusted_cards']} 枚（{refined['model']}）")
    if reference := data.get("wrap_reference"):
        notes.append(f"- 改行参照　{reference['file']}、反映 {reference['adjusted_cards']} 枚"
                     f"（SHA-256 `{reference['sha256']}`）")
    for label, warnings in sections:
        notes.extend(("", f"## {label}", ""))
        notes.extend("- " + line if line.startswith("注意 ") else line for line in warnings or ["なし"])
    (a.dir / CHECK_REPORT).write_text("\n".join(notes) + "\n", encoding="utf-8")
    return sum(line.startswith("注意 ") for _, warnings in sections for line in warnings)


def finish(a: argparse.Namespace) -> None:
    if a.refresh_rules:
        rd = rules_args(a.dir, quiet=True)
        run("apply_rules", str(work_transcript_path(a.dir)), "--out-dir", str(a.dir), "--force", *rd, quiet=True)
    saved = rl.saved_rules(a.dir)
    if saved != rl.RULES_DIR:
        rd = ["--rules-dir", str(saved)]
    elif not a.refresh_rules:
        rd = rules_args(a.dir, quiet=True)  # 旧版で作った作業フォルダーにはスナップショットがない
    proof = run("check_proofread", str(a.dir), "--fix", *rd, quiet=True)
    composed = run("compose_telops", str(a.dir), *rd, quiet=True)
    ex = ["export_telops", str(a.dir), "--offset-sec", str(a.offset_sec), *rd]
    if a.name:
        ex += ["--name", a.name]
    ex += ["--encoding", a.encoding]
    run(*ex, quiet=True)
    check = [str(a.dir / "export"), "--telops", str(a.dir / "telops.json"), "--offset-sec", str(a.offset_sec), *rd]
    if a.name:
        check += ["--name", a.name]
    checked = run("check_output", *check, quiet=True)
    listen_summary = next((line.removeprefix("参考 ").partition("→")[0] for line in proof.splitlines()
                           if line.startswith("参考 聞き直し候補 ")), "聞き直し一覧")
    try:
        warning_count = write_report(a, proof, composed, checked, listen_summary)
    except (OSError, ValueError, KeyError) as exc:
        raise StageFailure("確認結果の作成", str(exc)) from exc
    cleanup_notes = []
    try:
        result = a.dir if a.no_publish else publish(a.dir, Path(rd[-1]), a.name, cleanup_notes=cleanup_notes)
    except (OSError, ValueError, KeyError) as exc:
        raise StageFailure("成果物の配置", str(exc)) from exc
    learning_note = "" if a.no_learn else learn(a.dir, a.video)
    location = f"検証用の書き出し先 {result / 'export'}" if a.no_publish else f"成果物を作成しました。{result}"
    lines = [f"完了　校正監査とSRT・XMLの出力検査に合格しました。{location}",
             f"確認結果（注意 {warning_count} 項目・{listen_summary}） {result / CHECK_REPORT}", *cleanup_notes]
    if learning_note:
        lines.append(learning_note)
    print("\n".join(lines))


def learn(d: Path, video: str | None) -> str:
    """校正の直しをナレッジに溜める（次の回の prepare から当たる）。失敗してもテロップは出来ているので止めない。"""
    args = ["observe", "--dir", str(d)]
    if video is not None:
        args += ["--video", video]
    try:
        run("learn", *args, quiet=True)
    except StageFailure as exc:
        details = str(exc).splitlines()
        return "学習を保留しました。 " + (details[-1] if details else f"終了コード {exc.status}")
    return ""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare", help="文字起こしから校正の下書きまで")
    p.add_argument("input", type=Path, help="Main_cam などの動画・音声")
    p.add_argument("--dir", type=Path, help="作業フォルダー。省略するとリポジトリ直下の作業フォルダーを使う")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--reference", type=Path, help="L/R が分かれた撮影素材")
    g.add_argument("--stereo", action="store_true", help="INPUT 自体が L/R 分離済み")
    p.add_argument("--prompt-file", type=Path, help="案件の固有名詞（台本から拾う）")
    p.add_argument("--model", default="large-v3-turbo")
    f = sub.add_parser("finish", help="校正の監査から書き出しと検査まで")
    work = f.add_mutually_exclusive_group(required=True)
    work.add_argument("--input", type=Path, help="prepare に渡した素材")
    work.add_argument("--dir", type=Path, help="既存の作業フォルダー")
    f.add_argument("--name", help="作業用の書き出し名とXMLのシーケンス名")
    f.add_argument("--offset-sec", type=float, default=0.0)
    f.add_argument("--encoding", default="utf-8", choices=["utf-8", "utf-8-bom", "utf-16"],
                   help="SRT の文字コード。Premiere で化けたときだけ変える")
    f.add_argument("--no-learn", action="store_true", help="検証用。今回の校正を共有ナレッジに登録しない")
    f.add_argument("--video", help="学習の案件ID。同じ案件の改訂では同じIDを指定")
    f.add_argument("--no-publish", action="store_true", help="検証用。成果物フォルダーへの配置を省く")
    f.add_argument("--refresh-rules", action="store_true", help="現在のルールで下書きを作り直し、既存の edits.tsv を当てる")
    a = ap.parse_args()
    started = time.monotonic()
    try:
        preparing = a.cmd == "prepare"
        if preparing and not a.input.is_file():
            raise ValueError(f"入力素材がありません。{a.input}")
        a.dir = a.dir.resolve() if a.dir else (reserve_work(a.input) if preparing else locations(a.input)[0])
        check_work_directory(a.dir)
        if preparing:
            print(f"作業フォルダー {a.dir}")
            a.dir.mkdir(parents=True, exist_ok=True)
        elif not a.dir.is_dir():
            raise ValueError(f"作業フォルダーがありません。{a.dir}")
        check_generated_file(a.dir / ".作業ロック")
        with rl.file_lock(a.dir / ".作業ロック"):
            check_work_outputs(a)
            prepare(a) if preparing else finish(a)
    except (OSError, ValueError, KeyError, StageFailure) as exc:
        stage = exc.stage if isinstance(exc, StageFailure) else "作業先・入力の確認"
        status = exc.status if isinstance(exc, StageFailure) else 1
        details = f"\n{exc}" if str(exc) else ""
        print(f"停止　{stage}（終了コード {status}）{details}\n"
              f"上の指摘箇所を修正し、同じ {a.cmd} コマンドをもう一度実行してください。", file=sys.stderr)
        return status
    finally:
        print(f"所要時間　{a.cmd} {time.monotonic() - started:.2f} 秒")
    return 0


if __name__ == "__main__":
    sys.exit(main())
