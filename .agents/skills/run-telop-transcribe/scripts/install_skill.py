#!/usr/bin/env python3
"""共通のテロップスキルを登録する。Claude アプリ用には登録用 ZIP を作る。"""
from __future__ import annotations

import argparse
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from layout_settings import WRAP_MODEL_FILE

SOURCE = Path(__file__).resolve().parents[1]
NAME = "run-telop-transcribe"
LOCAL_TARGETS = ("antigravity", "claude-code", "codex", "gemini-cli", "grok")
SHARED_TARGETS = {"codex", "gemini-cli", "grok"}
ZIP_MARK = b"run-telop-transcribe: install_skill.py"
PACKAGE_DIRS = {"assets": {".md", ".csv", ".json"}, "config": {".json"},
                "examples": {".md"}, "references": {".md"}, "rules": {".csv", ".json"},
                "scripts": {".py", ".ps1", ".sh"}}
MARKDOWN_LINK = re.compile(r"\[[^\]\n]+\]\((?:<([^>\n]+)>|([^\s)]+))(?:[ \t]+[^)\n]+)?\)")


def occupied(path: Path) -> bool:
    return os.path.lexists(path)


def same_source(path: Path) -> bool:
    return path.is_dir() and path.samefile(SOURCE)


def reject_copy(path: Path) -> None:
    if occupied(path) and not same_source(path):
        raise ValueError(f"別の実体が同名で登録されています。内容を確認し、既存の登録を整理してください。{path}")


def link_destination(path: Path, relative: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        target = Path(os.path.relpath(SOURCE, path.parent.resolve())) if relative else SOURCE
    except ValueError:  # Windows でドライブが異なる場合
        target = SOURCE
    try:
        path.symlink_to(target, target_is_directory=True)
    except FileExistsError:
        reject_copy(path)
    except OSError as exc:
        if os.name != "nt":
            raise
        if occupied(path):
            reject_copy(path)
            return
        # Windows のローカルドライブでは、シンボリックリンクの権限がなくてもジャンクションを利用できる。
        env = dict(os.environ, TELOP_LINK_PARENT=str(path.parent), TELOP_LINK_SOURCE=str(SOURCE))
        command = ("$ErrorActionPreference='Stop'; Set-Location -LiteralPath $env:TELOP_LINK_PARENT; "
                   "New-Item -ItemType Junction -Name 'run-telop-transcribe' "
                   "-Target $env:TELOP_LINK_SOURCE | Out-Null")
        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                                env=env, capture_output=True)
        if result.returncode != 0 or not same_source(path):
            raise OSError(f"ディレクトリのリンクを作れません。保存先の権限とドライブを確認してください。{path}") from exc


def is_checkout_stub(path: Path, workspace: Path) -> bool:
    """Windows の Git が相対リンクを通常ファイルとして取り出したときの形。"""
    return (os.name == "nt" and path in {workspace / folder / "skills" / NAME for folder in (".claude", ".grok")}
            and not path.is_symlink() and path.is_file() and path.stat().st_size < 100
            and path.read_bytes().rstrip(b"\r\n") == b"../../.agents/skills/run-telop-transcribe")


def install_link(path: Path, workspace: Path, scope: str) -> None:
    if scope == "workspace" and is_checkout_stub(path, workspace):
        with TemporaryDirectory(prefix=".telop-install-", dir=path.parent) as tmp:
            stub = path.replace(Path(tmp) / path.name)
            try:
                link_destination(path, relative=True)
            finally:
                if not occupied(path):
                    stub.replace(path)
        return
    link_destination(path, relative=scope == "workspace")


def read_manifest(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8-sig")) if occupied(path) else {}
    if not isinstance(data, dict) or not isinstance(data.get("entries", []), list):
        raise ValueError(f"既存の設定を確認してください。`entries` は配列です。{path}")
    return data


def manifest_source(path: Path, base: Path) -> dict | None:
    """正本が登録済みなら None を返す。既存の項目を保った追記案を作る。"""
    data = read_manifest(path)
    if NAME in manifest_names(data, "exclude", path):
        raise ValueError(f"このスキルが検出対象から除外されています。{path}")
    registered = False
    for entry in data.get("entries", []):
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            raise ValueError(f"既存の設定に `path` が無い項目があります。{path}")
        wanted = manifest_names(entry, "include_only", path)
        if (wanted and NAME not in wanted) or NAME in manifest_names(entry, "exclude", path):
            continue
        location = base / entry["path"]
        if location.name == "SKILL.md":
            location = location.parent
        if location.name != NAME:
            location /= NAME
        if same_source(location):
            registered = True
        elif occupied(location) or NAME in wanted:
            reject_copy(location)
            raise ValueError(f"同名の登録先が見つかりません。既存の登録を確認してください。{location}（{path}）")
    if registered:
        return None
    return {**data, "entries": [*data.get("entries", []),
                                 {"path": str(SOURCE.parent), "include_only": [NAME]}]}


def manifest_names(data: dict, key: str, path: Path) -> list[str]:
    names = data.get(key, [])
    if not isinstance(names, list) or any(not isinstance(name, str) for name in names):
        raise ValueError(f"既存の設定を確認してください。`{key}` は文字列の配列です。{path}")
    return names


def write_manifest(path: Path, base: Path) -> None:
    data = manifest_source(path, base)
    if data is None:
        return
    if path.is_symlink():
        raise ValueError(f"既存の設定がリンクです。リンク先の設定へ登録してください。{path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".telop-install-", dir=path.parent) as tmp:
        staged = Path(tmp) / path.name
        staged.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        staged.replace(path)


def locations(targets: tuple[str, ...], workspace: Path, scope: str) -> tuple[list[Path], Path | None, Path]:
    if scope == "workspace":
        shared = workspace / ".agents" / "skills" / NAME
        links = [shared] if SHARED_TARGETS.intersection(targets) else []
        if "claude-code" in targets:
            links.append(workspace / ".claude" / "skills" / NAME)
        if "grok" in targets:
            links.append(workspace / ".grok" / "skills" / NAME)
        manifest = None
        if "antigravity" in targets:
            reject_copy(shared)
            if shared == SOURCE:
                links.append(shared)
            else:
                manifest = workspace / ".agents" / "skills.json"
        return list(dict.fromkeys(links)), manifest, workspace

    home = Path.home()
    gemini = home / ".gemini"
    links = [home / ".agents" / "skills" / NAME] if SHARED_TARGETS.intersection(targets) else []
    if "claude-code" in targets:
        links.append(home / ".claude" / "skills" / NAME)
    if "gemini-cli" in targets:
        reject_copy(gemini / "skills" / NAME)
    if "grok" in targets:
        reject_copy(home / ".grok" / "skills" / NAME)
    if "antigravity" not in targets:
        return links, None, home
    base = gemini / "config"
    for folder in (base, gemini, gemini / "antigravity", gemini / "antigravity-cli"):
        reject_copy(folder / "skills" / NAME)
    return links, base / "skills.json", base


def runtime(action: str) -> int:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    scripts = SOURCE / "scripts"
    args = [sys.executable, "-B", str(scripts / "setup_env.py"), action, "--with-speakers"]
    if (action == "--install" and sys.platform == "darwin" and not shutil.which("brew")
            and not any(Path(p).is_file() for p in ("/opt/homebrew/bin/brew", "/usr/local/bin/brew"))
            and not all(shutil.which(tool) for tool in ("ffmpeg", "ffprobe", "whisper-cli"))):
        env["PATH"] = os.pathsep.join((str(Path(sys.executable).parent), env.get("PATH", "")))
        args = ["sh", str(scripts / "bootstrap.sh"), "--with-speakers"]
    return subprocess.run(args, env=env).returncode


def check_package_links(files: dict[str, Path]) -> None:
    """同梱する Markdown の相対リンクが配布先でも参照できることを調べる。"""
    missing = []
    for name, file in files.items():
        if file.suffix != ".md":
            continue
        for bracketed, plain in MARKDOWN_LINK.findall(file.read_text(encoding="utf-8")):
            link = bracketed or plain
            url = urlsplit(link)
            if url.scheme or url.netloc or not url.path:
                continue
            target = posixpath.normpath(posixpath.join(posixpath.dirname(name), unquote(url.path)))
            if target not in files:
                missing.append(f"{name} → {link}")
    if missing:
        raise ValueError("配布ファイルに含まれない参照先があります。\n" + "\n".join(missing))


def package_files() -> dict[str, Path]:
    files = [SOURCE / "SKILL.md", SOURCE / "README.md"]
    if any(not path.is_file() or path.is_symlink() for path in files):
        raise ValueError("正本の SKILL.md と README.md は通常のファイルとして用意してください。")
    for dirname, extensions in PACKAGE_DIRS.items():
        base = SOURCE / dirname
        for path in sorted(base.rglob("*")):
            if (path.suffix in extensions and path.is_file() and not path.is_symlink()
                    and path.resolve().is_relative_to(base)
                    and not any(part.startswith(".") for part in path.relative_to(base).parts)):
                files.append(path)
    package = {f"{NAME}/{path.relative_to(SOURCE).as_posix()}": path for path in files}
    for required in (WRAP_MODEL_FILE, WRAP_MODEL_FILE.with_name("LICENSE.md")):
        relative = required.relative_to(SOURCE).as_posix()
        if f"{NAME}/{relative}" not in package:
            raise ValueError(f"同梱に必要なファイルがありません。{relative}")
    check_package_links(package)
    return package


def claude_package(output: Path, check: bool) -> int:
    if output.suffix.lower() != ".zip":
        raise ValueError("Claude アプリの登録用ファイルには .zip を指定してください。")
    files = package_files()
    if check or occupied(output):
        if output.is_symlink():
            raise ValueError(f"ZIP の保存先がリンクです。別の保存先を指定してください。{output}")
        with ZipFile(output) as archive:
            names = archive.namelist()
            if archive.comment != ZIP_MARK or f"{NAME}/SKILL.md" not in names:
                raise ValueError(f"別の ZIP が既にあります。別の保存先を指定してください。{output}")
            if check and (len(names) != len(files) or set(names) != files.keys()
                          or any(archive.read(name) != path.read_bytes() for name, path in files.items())):
                raise ValueError(f"ZIP の中身が現在の正本と一致しません。作り直してください。{output}")
    if not check:
        output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".telop-install-", dir=output.parent) as tmp:
            staged = Path(tmp) / output.name
            with ZipFile(staged, "w", compression=ZIP_DEFLATED) as archive:
                archive.comment = ZIP_MARK
                for name, path in files.items():
                    archive.write(path, name)
            staged.replace(output)
    print(f"登録用 ZIP {'確認済み' if check else '作成済み'}　{output}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True, choices=(*LOCAL_TARGETS, "all", "claude"),
                        help="導入先。all はローカルの5環境")
    parser.add_argument("--scope", choices=("workspace", "user"), default="workspace", help="導入範囲（既定: 作業フォルダー）")
    parser.add_argument("--workspace", type=Path, default=Path.cwd(), help="作業フォルダー（既定: カレントディレクトリ）")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="配置・実行環境またはZIPを確認する")
    mode.add_argument("--setup-runtime", action="store_true", help="不足するローカルの実行環境も導入する")
    parser.add_argument("--output", type=Path, help="Claude アプリの ZIP 保存先")
    args = parser.parse_args(argv)
    try:
        workspace = args.workspace.expanduser().resolve(strict=True)
        if not workspace.is_dir():
            raise ValueError(f"作業フォルダーを指定してください。{workspace}")
        if args.target == "claude":
            if args.scope == "user" or args.setup_runtime:
                parser.error("Claude アプリ用の ZIP は --scope user と --setup-runtime の対象外です。")
            output = args.output.expanduser() if args.output else workspace / "work" / f"{NAME}.zip"
            return claude_package(output, args.check)
        if args.output:
            parser.error("--output は --target claude に使用します。")
        targets = LOCAL_TARGETS if args.target == "all" else (args.target,)
        links, manifest, base = locations(targets, workspace, args.scope)
        for link in links:
            if args.scope != "workspace" or not is_checkout_stub(link, workspace):
                reject_copy(link)
        needs_manifest = manifest is not None and manifest_source(manifest, base) is not None
        if needs_manifest and manifest.is_symlink():
            raise ValueError(f"既存の設定がリンクです。リンク先の設定へ登録してください。{manifest}")
        missing = [link for link in links if not same_source(link)]
        if args.check and (missing or needs_manifest):
            pending = missing + ([manifest] if needs_manifest else [])
            raise ValueError("登録が見つかりません。" + "、".join(map(str, pending)))
        if args.check:
            package_files()
        if args.setup_runtime and (status := runtime("--install")):
            return status
        for link in missing:
            install_link(link, workspace, args.scope)
        if needs_manifest:
            write_manifest(manifest, base)
        for path in links + ([manifest] if manifest else []):
            print(f"正本を確認　{path}" if path == SOURCE else f"正本を参照　{path} → {SOURCE}", flush=True)
        return runtime("--check") if args.check else 0
    except (OSError, ValueError, RuntimeError, BadZipFile) as exc:
        print(f"導入を確認してください。{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
