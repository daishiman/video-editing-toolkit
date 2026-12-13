"""リポジトリ配下に案件の作業先を決め、検査済みのテロップを日本語名で配置する。"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
import tempfile
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import rules_lib as rl
from telop_files import check_generated_file, output_name
from transcript_source import (
    INFO, matches_source, name_key, path_id, read_material_info, read_proofread_record, read_record,
    recorded_path, same_source, source_id, source_path,
)

SKILL_ROOT = Path(__file__).resolve().parents[1]
CHECK_REPORT = "テロップ_確認結果.md"


def workspace_root() -> Path:
    """スキルの正本が属するリポジトリを優先する。単体配布では実行元を基準にする。"""
    for start in (SKILL_ROOT, Path.cwd().resolve()):
        for directory in (start, *start.parents):
            if (directory / ".git").exists():  # 通常のリポジトリと git worktree の両方
                return directory
    return Path.cwd().resolve()


def safe_part(value: str, fallback: str) -> str:
    name = unicodedata.normalize("NFC", value)
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or fallback
    if len(cleaned.encode("utf-8")) <= 96 and cleaned == name:
        return cleaned
    shortened = cleaned.encode("utf-8")[:85].decode("utf-8", "ignore").rstrip(" .")
    return f"{shortened}_{hashlib.sha256(name.encode()).hexdigest()[:8]}"


def check_work_directory(path: Path) -> None:
    path = source_path(path)
    if path.is_relative_to(SKILL_ROOT):
        raise ValueError(f"作業フォルダーはスキル本体の外に指定してください。{path}")
    results = workspace_root() / "成果物"
    for protected in {results, results.resolve()}:
        if path.is_relative_to(protected) or protected.is_relative_to(path):
            raise ValueError(f"成果物フォルダーと重ならない作業フォルダーを指定してください。{path}")


def check_directory(path: Path, root: Path) -> Path:
    if any(p.is_symlink() for p in (path, *path.parents) if p != root and p.is_relative_to(root)):
        raise ValueError(f"作業先または成果物のフォルダーがリンクです。{path}")
    if not path.resolve().is_relative_to(root) or (path.exists() and not path.is_dir()):
        raise ValueError(f"リポジトリ直下の作業先または成果物を確認してください。{path}")
    return path


def project_paths(source: Path) -> tuple[Path, Path]:
    root = workspace_root().resolve()
    project = "案件_" + safe_part(source.parent.name or "共通", "共通")
    return check_directory(root / "作業" / project, root), check_directory(root / "成果物" / project, root)


def previous_location(result: Path) -> Path:
    return result.with_name("." + result.name + "_前回")


def owner(directory: Path, work: bool = False) -> tuple[str | None, Path | None]:
    data = read_material_info(directory)
    identity = data.get("素材ID")
    if value := data.get("素材パス"):
        return identity, Path(value)
    if work:
        transcript = directory / "transcript.json"
        record = read_record(transcript) if transcript.is_file() else read_proofread_record(directory)
        if path := recorded_path(record.get("source")):
            return identity or path_id(path), path
    return identity, None


def locations(source: Path) -> tuple[Path, Path]:
    original, source = source, source_path(source)
    work_root, result_root = project_paths(source)
    root = work_root.parents[1]
    identity = path_id(source)
    media = "素材_" + safe_part(f"{source.stem}_{source.suffix[1:].upper()}" if source.suffix else source.name, "名称未設定")
    names = [media, f"{media}_{identity[:12]}", f"{media}_{path_id(original)[:12]}"]
    # macOS の旧版が異なる表記から付けた識別子の作業先も、記録の素材を照合して再利用する。
    if sys.platform == "darwin":
        prefix = name_key(media) + "_"
        names.extend(p.name for base in (work_root, result_root) if base.is_dir() for p in base.iterdir()
                     if name_key(p.name).startswith(prefix) and re.fullmatch("[0-9a-f]{12}", p.name[-12:]))
    vacant = None
    for leaf in dict.fromkeys(names):
        work = check_directory(work_root / leaf, root)
        result = check_directory(result_root / leaf, root)
        previous = check_directory(previous_location(result), root)
        records = (owner(work, work=True), owner(result), owner(previous))
        sources = [source, original]
        sources.extend(path for _, path in records if path is not None and same_source(path, source))
        if not all(matches_source(record, *sources) for record in records):
            continue
        if any(identity is not None or path is not None for identity, path in records):
            return work, result
        if vacant is None and not previous.exists():
            vacant = work, result
    if vacant is not None:
        return vacant
    raise ValueError(f"同名の作業先を区別できません。{source}")


def write_info(directory: Path, identity: str, filenames: list[str] | None = None, *, source: Path | None = None) -> None:
    data = {"素材ID": identity}
    if source is not None:
        data["素材パス"] = str(source)
    if filenames is not None:
        data["作成ファイル"] = filenames
    with tempfile.TemporaryDirectory(prefix=".素材情報_", dir=directory) as tmp:
        staged = Path(tmp) / INFO
        staged.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        staged.replace(directory / INFO)


@contextmanager
def project_lock(source: Path):
    work_root, _ = project_paths(source_path(source))
    work_root.mkdir(parents=True, exist_ok=True)
    lock = work_root / ".案件ロック"
    check_generated_file(lock)
    with rl.file_lock(lock):
        yield


def reserve_work(source: Path) -> Path:
    with project_lock(source):
        work, _ = locations(source)
        check_work_directory(work)
        work.mkdir(parents=True, exist_ok=True)
        if not read_material_info(work):
            canonical = source_path(source)
            write_info(work, path_id(canonical), source=canonical)
        return work


def publication_files(work: Path, rules: Path, basename: str) -> dict[str, Path]:
    export = work / "export"
    speakers = json.loads((rules / "speakers.json").read_text(encoding="utf-8"))["speakers"]
    defaults = json.loads((rl.RULES_DIR / "speakers.json").read_text(encoding="utf-8"))["speakers"]
    result = {
        "テロップ_全体.srt": export / f"{basename}.srt",
        "テロップ_話者別.xml": export / f"{basename}.xml",
        "テロップ_一覧.txt": work / "telops.txt",
        "テロップ_聞き直し.md": work / "listen.md",
        "テロップ_校正本文.tsv": work / "proofread.tsv",
        CHECK_REPORT: work / CHECK_REPORT,
    }
    if (work / "edits.tsv").is_file():
        result["テロップ_校正差分.tsv"] = work / "edits.tsv"
    labels = {}
    for speaker in sorted(speakers, key=lambda speaker: speaker == "unknown"):
        info = speakers[speaker]
        default = defaults.get(speaker, {})
        label = info.get("output_label") or (default.get("output_label") if info["name"] == default.get("name") else None)
        labels.setdefault(info["srt_suffix"], label or info["name"])
    for suffix, label in labels.items():
        path = export / f"{basename}_{suffix}.srt"
        if path.is_file():
            label = safe_part(label, "話者")
            name = f"テロップ_話者_{label}.srt"
            number = 2
            taken = {name_key(filename) for filename in result}
            while name_key(name) in taken:
                name = f"テロップ_話者_{label}_{number:02d}.srt"
                number += 1
            result[name] = path
    return result


def retire_previous(previous: Path, cleanup_notes: list[str] | None, *, published: bool) -> None:
    """復旧に使わない名前へ移してから整理し、次回の配置に削除途中の旧版を残さない。"""
    cleanup = previous
    try:
        retired = previous.with_name(f"{previous.name}_整理_{uuid4().hex[:12]}")
        previous.rename(retired)
        cleanup = retired
        shutil.rmtree(cleanup)
    except OSError as exc:
        if cleanup == previous and not published:
            raise
        note = f"前回の成果物の整理を保留しました。{cleanup}（{exc}）"
        if cleanup_notes is None:
            print(note, file=sys.stderr)
        else:
            cleanup_notes.append(note)


def publish(work: Path, rules: Path, name: str | None, *, cleanup_notes: list[str] | None = None) -> Path:
    data = json.loads((work / "telops.json").read_text(encoding="utf-8"))
    original = recorded_path(data.get("source"))
    if original is None:
        raise ValueError(f"文字起こしに素材パスがありません。{work}")
    source = source_path(original)
    files = publication_files(work, rules, name or output_name(data))
    for path in files.values():
        check_generated_file(path)
    with project_lock(source):
        default_work, result = locations(original)
        result.parent.mkdir(parents=True, exist_ok=True)
        previous = previous_location(result)
        sources = [original, source]
        for directory in {work, default_work}:
            _, recorded = owner(directory, work=True)
            if recorded is not None and same_source(recorded, source):
                sources.append(recorded)
        if previous.exists() and (not read_material_info(previous) or not matches_source(owner(previous), *sources)):
            raise ValueError(f"前回の成果物フォルダーの素材IDを確認できません。{previous}")
        if previous.exists() and not result.exists():
            previous.rename(result)  # 前回の切り替え途中で停止していた場合に戻す
        old = read_material_info(result)
        if not matches_source(owner(result), *sources):
            raise ValueError(f"別の素材の成果物が入っています。{result}")
        if previous.exists():
            retire_previous(previous, cleanup_notes, published=False)
        with tempfile.TemporaryDirectory(prefix=".書き出し中_", dir=result.parent) as tmp:
            staged = Path(tmp)
            if result.exists():
                generated = {name_key(filename) for filename in old.get("作成ファイル", [])}
                new_names = {name_key(filename) for filename in files}
                for item in result.iterdir():
                    if name_key(item.name) in generated or item.name == INFO:
                        continue
                    if name_key(item.name) in new_names:
                        raise ValueError(f"手元のファイルと成果物の名前が重なっています。{item}")
                    if item.is_dir() and not item.is_symlink():
                        shutil.copytree(item, staged / item.name, symlinks=True)
                    else:
                        shutil.copy2(item, staged / item.name, follow_symlinks=False)
            for filename, path in files.items():
                shutil.copy2(path, staged / filename)
            identity = source_id(source)
            write_info(staged, identity, sorted(files), source=source)
            if result.exists():
                if not old.get("素材ID") and not old.get("素材パス"):
                    # 退避の直後に中断しても、手元ファイルを含む旧版の所有者を次回確認できるようにする。
                    write_info(result, identity, old.get("作成ファイル"), source=source)
                result.rename(previous)
            try:
                staged.rename(result)
            except OSError:
                if previous.exists():
                    previous.rename(result)
                raise
            if previous.exists():
                retire_previous(previous, cleanup_notes, published=True)
    return result
