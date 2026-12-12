"""スキルが使うツールの置き場所をまとめる（setup_env・transcribe・label_speakers が読む）。

入れた直後のシェルでは PATH が古いままのことがある（Homebrew を入れたばかり、winget で入れたばかり）。
extend_path() は既知の置き場所を PATH の末尾に足すので、利用者が自分で入れた版が先に使われる。
標準ライブラリだけで動く。
"""
from __future__ import annotations

import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG = json.loads((HERE.parent / "config" / "engines.json").read_text(encoding="utf-8"))
BREW_BINS = ("/opt/homebrew/bin", "/usr/local/bin", "/home/linuxbrew/.linuxbrew/bin")


def home() -> Path:
    """スキル専用の置き場所（既定 ~/.telop-skill。TELOP_HOME で変えられる）。"""
    return Path(os.environ.get(CONFIG["home_env"]) or CONFIG["home_default"]).expanduser()


def venv_python() -> Path:
    """pip を拒む Python（Homebrew・Debian など）のときに numpy を入れる専用 venv の python。"""
    d = home() / "venv"
    return d / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def tools_dir() -> Path:
    return home() / "tools"


def tool_dirs() -> list[Path]:
    dirs = [Path(p) for p in BREW_BINS]
    if tools_dir().is_dir():  # 公式リリースから取った whisper.cpp（展開先の深さは版で変わるので探す）
        dirs += sorted({p.parent for p in tools_dir().rglob("whisper-cli*") if p.is_file()})
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        dirs.append(Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "WinGet" / "Links")  # winget の ffmpeg
    return [d for d in dirs if d.is_dir()]


def extend_path() -> None:
    cur = os.environ.get("PATH", "").split(os.pathsep)
    add = [str(d) for d in tool_dirs() if str(d) not in cur]
    if add:
        os.environ["PATH"] = os.pathsep.join([*cur, *add])
