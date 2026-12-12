#!/usr/bin/env python3
"""文字起こし環境を確かめ、足りないものを導入する。

使い方:
  python3 setup_env.py --check                 # 確認だけ（何も変えない）。足りなければ exit 1
  python3 setup_env.py --check --with-speakers # 話者分け（numpy）も必須として確かめる
  python3 setup_env.py --install               # 足りないツール・ライブラリ・モデルを導入する
  python3 setup_env.py --install --model kotoba-whisper-v2.0
  python3 setup_env.py --check --json          # 結果を JSON で出す

導入するもの:
  1. numpy（話者分けに使う）と pykakasi（学んだ直しを、読みが同じ・近い書き方にも当てる。無くても動く）。
     pip で入れる。OS が pip を拒むときは専用の venv に入れる
  2. ffmpeg と whisper-cli（macOS は Homebrew。Homebrew 自体は自動では入れない）
  3. whisper のモデル（config/engines.json の台帳。既定は large-v3-turbo）
  4. 無音区間を見分ける VAD モデル（silero）

Python 自体が無い・古いときは、このスクリプトは動かない。先に scripts/bootstrap.sh
（Windows は bootstrap.ps1）を実行する。Python を探し、無ければ入れてから、これを --install で呼ぶ。

ネットワークが必要なのは --install のときだけ。Antigravity のサンドボックスでは
ネットワークが使えないため、--install はサンドボックスの外（ターミナル）で実行する。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from envpaths import CONFIG, extend_path, tools_dir, venv_python  # noqa: E402

PY = CONFIG["python"]
extend_path()


def has_module(python: str | Path, module: str) -> bool:
    """別の Python を起こして確かめる。--user で入れた直後は、今の Python からは見えないため
    （user site のフォルダは起動時に有るときだけ sys.path に入る）。"""
    if not Path(python).exists():
        return False
    try:
        return subprocess.run([str(python), "-c", f"import {module}"], capture_output=True, timeout=120,
                              cwd=str(HERE)).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def python_with(module: str) -> str | None:
    """module を読み込める Python を返す。今の Python を優先し、無ければ専用 venv を見る。"""
    for cand in (sys.executable, venv_python()):
        if has_module(cand, module):
            return str(cand)
    return None


def models_dir() -> Path:
    raw = os.environ.get(CONFIG["models_dir_env"]) or CONFIG["models_dir_default"]
    return Path(raw).expanduser()


def os_key() -> str:
    s = platform.system().lower()
    return "darwin" if s == "darwin" else "windows" if s == "windows" else "linux"


def find_brew() -> str | None:
    # zsh の alias は subprocess から見えないので、既定の場所も探す
    for cand in (shutil.which("brew"), "/opt/homebrew/bin/brew", "/usr/local/bin/brew"):
        if cand and Path(cand).exists():
            return cand
    return None


def whisper_version(cli: str) -> str | None:
    """whisper-cli の版を返す。--version がない版もあるので Homebrew の実体パスからも読む。"""
    real = str(Path(cli).resolve())
    m = re.search(r"whisper[.-]cpp/(\d+\.\d+\.\d+)", real)
    if m:
        return m.group(1)
    try:
        out = subprocess.run([cli, "--version"], capture_output=True, text=True, timeout=20)
        m = re.search(r"(\d+\.\d+\.\d+)", out.stdout + out.stderr)
        return m.group(1) if m else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def version_ok(found: str | None, need: str) -> bool:
    if not found:
        return True  # 版が読めないときは止めずに進める（警告だけ出す）
    return tuple(map(int, found.split("."))) >= tuple(map(int, need.split(".")))


def check(model: str, with_speakers: bool = False) -> dict:
    eng = CONFIG["engine"]
    cli = shutil.which(eng["cli"])
    ver = whisper_version(cli) if cli else None
    mdir = models_dir()
    m = CONFIG["models"][model]
    mpath = mdir / m["file"]
    vpath = mdir / CONFIG["vad_model"]["file"]
    pyver = platform.python_version()
    np_py = python_with("numpy")
    kk_py = python_with("pykakasi")
    items = {
        "os": {"ok": True, "value": f"{platform.system()} {platform.machine()}"},
        "python": {"ok": version_ok(pyver, PY["min_version"]), "value": sys.executable, "version": pyver,
                   "min_version": PY["min_version"]},
        # 話者分けを使わないなら無くてもよい（required=False のときは全体の合否に入れない）
        "numpy": {"ok": bool(np_py), "value": np_py, "required": with_speakers,
                  "note": PY["packages"]["numpy"]["used_by"]},
        # 無くても動く（学んだ直しのうち、読みで照らすルールだけが効かない）
        "pykakasi": {"ok": bool(kk_py), "value": kk_py, "required": False,
                     "note": PY["packages"]["pykakasi"]["used_by"]},
        "ffmpeg": {"ok": bool(shutil.which("ffmpeg")), "value": shutil.which("ffmpeg")},
        "ffprobe": {"ok": bool(shutil.which("ffprobe")), "value": shutil.which("ffprobe")},
        "whisper-cli": {"ok": bool(cli) and version_ok(ver, eng["min_version"]), "value": cli, "version": ver,
                         "min_version": eng["min_version"]},
        "model": {"ok": mpath.exists() and mpath.stat().st_size == m["bytes"], "value": str(mpath), "name": model},
        "vad_model": {"ok": vpath.exists() and vpath.stat().st_size == CONFIG["vad_model"]["bytes"], "value": str(vpath)},
        # 無くても文字起こしはできる（時刻を音量からの推定で戻すので、語の途中で切れることがある）。whisper-cpp に同梱
        "vad-tool": {"ok": bool(shutil.which(eng["vad_tool"])), "value": shutil.which(eng["vad_tool"]), "required": False,
                     "note": "時刻を正しく戻すのに使う。無ければ whisper-cpp を入れ直す"},
    }
    return {"ok": all(v["ok"] or not v.get("required", True) for v in items.values()), "items": items}


def pip_run(python: str, *args: str) -> subprocess.CompletedProcess:
    cmd = [python, "-m", "pip", *args]
    print("実行:", " ".join(cmd), flush=True)
    r = subprocess.run(cmd, capture_output=True, text=True)
    print((r.stdout + r.stderr).strip()[-1500:], flush=True)  # 長い進捗は末尾だけ見せる
    return r


def install_package(name: str) -> None:
    """config/engines.json の python.packages にある name を入れる。conda/venv はそのまま、それ以外は --user。
    PEP 668 で拒まれたら専用 venv に入れる。"""
    pkg = PY["packages"][name]
    if python_with(pkg["import"]):
        return
    py = sys.executable
    if subprocess.run([py, "-m", "pip", "--version"], capture_output=True).returncode != 0:
        print("pip が無いので ensurepip で入れます。", flush=True)
        subprocess.run([py, "-m", "ensurepip", "--upgrade", "--user"])
    isolated = sys.prefix != sys.base_prefix or (Path(sys.prefix) / "conda-meta").exists()
    r = pip_run(py, "install", *([] if isolated else ["--user"]), pkg["pip"])
    if r.returncode == 0 and has_module(py, pkg["import"]):
        return
    # Homebrew の Python や Debian の Python は、OS の Python を守るため pip を拒む（PEP 668）。
    # --break-system-packages は使わず、スキル専用の venv を作ってそこに入れる。
    vpy = venv_python()
    print(f"この Python には入れられなかったので、専用の venv に入れます: {vpy.parent.parent}", flush=True)
    if not vpy.exists():
        mk = subprocess.run([py, "-m", "venv", str(vpy.parent.parent)], capture_output=True, text=True)
        if mk.returncode != 0:
            print(mk.stderr.strip()[-800:])
            apt = f" か `sudo apt-get install -y {pkg['apt']}`" if pkg.get("apt") else ""
            raise SystemExit(f"venv を作れませんでした。Debian/Ubuntu なら `sudo apt-get install -y python3-venv`{apt} "
                             "を実行してから、もう一度 --install を実行してください。")
    r = pip_run(str(vpy), "install", pkg["pip"])
    if r.returncode != 0 or not has_module(vpy, pkg["import"]):
        raise SystemExit(f"{name} を入れられませんでした。上の表示を見て、ネットワークと空き容量を確かめてください。")
    print(f"{name} は {vpy} に入りました。{pkg['used_by']} は、{name} が無いとき自動でこちらを使います。")


def download(url: str, dest: Path, expected: int) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "telop-skill-setup"})
    size = f"{expected / 1e9:.2f} GB" if expected >= 1e9 else f"{expected / 1e6:.0f} MB"
    print(f"取得: {url}\n  → {dest}（{size}）", flush=True)
    with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
        done, step = 0, max(expected // 20, 1)
        nxt = step
        while chunk := r.read(1 << 20):
            f.write(chunk)
            done += len(chunk)
            if done >= nxt:
                print(f"  {done * 100 // expected:3d}%", flush=True)
                nxt += step
    if part.stat().st_size != expected:
        raise SystemExit(f"サイズが合わない: {part.stat().st_size} != {expected}（{part} を消してやり直す）")
    part.rename(dest)


def run_cmd(cmd: list[str]) -> None:
    print("実行:", " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True)


def give_up(key: str, why: str) -> None:
    print(f"自動では導入できませんでした（{why}）。次の手順で入れてから、もう一度 --check を実行してください。")
    for line in CONFIG["engine"]["install"][key]:
        print("  ", line)
    raise SystemExit(1)


def install_tools_mac(need_ff: bool, need_wc: bool, state: dict) -> None:
    brew = find_brew()
    if not brew:  # Homebrew 自体は sudo とパスワードが要るので、シェルの bootstrap.sh が公式インストーラーで入れる
        give_up("darwin", "Homebrew がありません。`sh scripts/bootstrap.sh` を実行すると Homebrew から順に入れます")
    missing = [p for p, need in (("ffmpeg", need_ff), ("whisper-cpp", need_wc and not state["whisper-cli"]["value"])) if need]
    if missing:
        run_cmd([brew, "install", *missing])
    if need_wc and state["whisper-cli"]["value"]:
        run_cmd([brew, "upgrade", "whisper-cpp"])  # 入っているが古い


def sudo() -> list[str]:
    return [] if hasattr(os, "geteuid") and os.geteuid() == 0 else ["sudo"]


def install_tools_linux(need_ff: bool, need_wc: bool, state: dict) -> None:
    if need_ff:
        if not shutil.which("apt-get"):
            give_up("linux", "apt-get がありません")
        run_cmd([*sudo(), "apt-get", "install", "-y", CONFIG["engine"]["ffmpeg"]["apt"]])
    if need_wc:
        asset = CONFIG["engine"]["release"]["assets"].get(f"linux-{platform.machine().lower()}")
        if not asset:
            give_up("linux", f"{platform.machine()} 向けの whisper.cpp は配られていません")
        fetch_whisper_release(asset)


def install_tools_windows(need_ff: bool, need_wc: bool, state: dict) -> None:
    if need_ff:
        winget = shutil.which("winget")
        if not winget:
            give_up("windows", "winget がありません。Microsoft Store の「アプリ インストーラー」を入れると使えます")
        run_cmd([winget, "install", "-e", "--id", CONFIG["engine"]["ffmpeg"]["winget"],
                 "--accept-package-agreements", "--accept-source-agreements"])
    if need_wc:
        arch = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "amd64"
        fetch_whisper_release(CONFIG["engine"]["release"]["assets"][f"windows-{arch}"])


def safe_extract(archive: Path, dest: Path) -> None:
    """展開先の外に書き出す項目（絶対パス、..、外を指すリンク）があれば止める。"""
    root = dest.resolve()
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as z:
            for n in z.namelist():
                if not (root / n).resolve().is_relative_to(root):
                    raise SystemExit(f"展開先の外を指す項目があるので止めました: {n}")
            z.extractall(dest)
        return
    with tarfile.open(archive) as t:
        for mem in t.getmembers():
            target = (root / mem.name).resolve()
            # シンボリックリンクは自分の置き場所から、ハードリンクは書庫の最上位から相手をたどる
            link = (target.parent / mem.linkname if mem.issym() else root / mem.linkname if mem.islnk() else target).resolve()
            ok_type = mem.isfile() or mem.isdir() or mem.issym() or mem.islnk()
            if not (ok_type and target.is_relative_to(root) and link.is_relative_to(root)):
                raise SystemExit(f"展開先の外を指す項目か、普通でない項目があるので止めました: {mem.name}")
        t.extractall(dest)


def fetch_whisper_release(asset_name: str) -> None:
    """whisper.cpp の公式リリースから実行ファイルを取り、~/.telop-skill/tools/ に展開する。"""
    rel = CONFIG["engine"]["release"]
    api = f"https://api.github.com/repos/{rel['repo']}/releases?per_page=20"
    req = urllib.request.Request(api, headers={"User-Agent": "telop-skill-setup", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        releases = json.load(r)
    hit = next(((r["tag_name"], a) for r in releases for a in r.get("assets", []) if a["name"] == asset_name), None)
    if not hit:
        give_up(os_key(), f"直近のリリースに {asset_name} がありません")
    tag, a = hit
    archive = tools_dir() / asset_name
    download(a["browser_download_url"], archive, a["size"])
    want = (a.get("digest") or "").partition("sha256:")[2]
    if want and hashlib.sha256(archive.read_bytes()).hexdigest() != want:
        archive.unlink()
        raise SystemExit(f"{asset_name} の sha256 が公開値と合いません。取り直してください。")
    dest = tools_dir() / "whisper.cpp" / tag
    dest.mkdir(parents=True, exist_ok=True)
    safe_extract(archive, dest)
    archive.unlink()
    print(f"whisper.cpp {tag} を {dest} に展開しました（どのスクリプトも自動でここを探します）。")


def install(model: str) -> None:
    state = check(model)["items"]
    key = os_key()
    if not state["python"]["ok"]:
        raise SystemExit(f"Python {state['python']['version']} は古すぎます（{PY['min_version']} 以上が必要）。"
                         "scripts/bootstrap.sh（Windows は bootstrap.ps1）で新しい Python を入れてください。")
    for name in PY["packages"]:  # 話者分けや学んだ直しを使わない回でも入れておく（小さく、後から足すより手間が少ない）
        install_package(name)
    need_ff = not (state["ffmpeg"]["ok"] and state["ffprobe"]["ok"])
    need_wc = not state["whisper-cli"]["ok"]
    if need_ff or need_wc:
        {"darwin": install_tools_mac, "windows": install_tools_windows, "linux": install_tools_linux}[key](
            need_ff, need_wc, state)
        extend_path()  # 入れた直後の置き場所を、この実行の中でも見えるようにする
    m = CONFIG["models"][model]
    if not state["model"]["ok"]:
        download(m["url"], models_dir() / m["file"], m["bytes"])
    v = CONFIG["vad_model"]
    if not state["vad_model"]["ok"]:
        download(v["url"], models_dir() / v["file"], v["bytes"])


def report(res: dict) -> None:
    for name, it in res["items"].items():
        mark = "OK " if it["ok"] else "NG " if it.get("required", True) else "-- "
        extra = f" (版 {it.get('version')}、必要 {it['min_version']} 以上)" if "min_version" in it else ""
        if name in PY["packages"] and not it["ok"]:
            extra = f"（{it['note']}に必要）" if it["required"] else f"（{it['note']}。無くても文字起こしはできる）"
        print(f"[{mark}] {name:12} {it.get('value') or '見つからない'}{extra}")
    print("→ 準備できています" if res["ok"] else
          "→ 足りないものがあります。ターミナルで `sh scripts/bootstrap.sh`（Windows は scripts/bootstrap.ps1）を実行すると入ります")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--check", action="store_true", help="確認だけ行う")
    g.add_argument("--install", action="store_true", help="足りないものを導入する（ネットワークが必要）")
    ap.add_argument("--model", default=CONFIG["default_model"], choices=sorted(CONFIG["models"]))
    ap.add_argument("--with-speakers", action="store_true", help="話者分けに使う numpy も必須にする")
    ap.add_argument("--json", action="store_true", help="結果を JSON で出す")
    a = ap.parse_args()
    if a.install:
        install(a.model)
    res = check(a.model, a.with_speakers)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        report(res)
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
