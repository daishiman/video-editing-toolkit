#!/bin/sh
# run-telop-transcribe の土台を整える（macOS / Linux）。
#
# 足りないものだけを、次の順に入れる。
#   1. Homebrew（macOS で、Python・ffmpeg・whisper-cli のどれかが無いとき。公式インストーラーを使う）
#   2. Python 3.9 以上（macOS は Homebrew、Linux は apt-get か dnf）
#   3. setup_env.py --install に渡す: numpy・pykakasi → ffmpeg と whisper-cli → whisper のモデル（約 1.6GB）
#
# 使い方（ワークツリーの最上位で、ターミナルから）:
#   sh .agents/skills/run-telop-transcribe/scripts/bootstrap.sh            # 足りないものを入れる
#   sh .agents/skills/run-telop-transcribe/scripts/bootstrap.sh --check    # 確かめるだけ（何も入れない）
#   sh .agents/skills/run-telop-transcribe/scripts/bootstrap.sh --model kotoba-whisper-v2.0
#   （--check のあとの引数も含め、残りは setup_env.py にそのまま渡す）
#
# スキルの規約では配る処理は Python で書く。ただし Python が無い環境では Python で自分を入れられないので、
# この入口だけはシェルで書き、Python が用意できたら setup_env.py に仕事を渡す。
# 最低版は config/engines.json の python.min_version と合わせる。

set -eu

HERE=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
MIN_MAJOR=3
MIN_MINOR=9
OS=$(uname -s)
MODE=--install
if [ "${1:-}" = "--check" ]; then
  MODE=--check
  shift
fi

say() { printf '%s\n' "$*"; }
die() { say "$*" >&2; exit 1; }
has() { command -v "$1" >/dev/null 2>&1; }

if [ "$(id -u)" -eq 0 ]; then SUDO=""; else SUDO="sudo"; fi

py_ok() {  # $1 が最低版以上の Python なら 0
  "$1" -c "import sys; sys.exit(0 if sys.version_info >= ($MIN_MAJOR, $MIN_MINOR) else 1)" >/dev/null 2>&1
}

find_python() {
  for c in python3 python3.13 python3.12 python3.11 python3.10 python3.9 python \
           /opt/homebrew/bin/python3 /usr/local/bin/python3 /home/linuxbrew/.linuxbrew/bin/python3; do
    p=$(command -v "$c" 2>/dev/null) || continue
    # macOS の /usr/bin/python3 は、Command Line Tools が無いと導入ダイアログを出すだけのスタブ
    if [ "$p" = /usr/bin/python3 ] && [ "$OS" = Darwin ] && ! xcode-select -p >/dev/null 2>&1; then
      continue
    fi
    if py_ok "$p"; then
      say "$p"
      return 0
    fi
  done
  return 1
}

find_brew() {
  for b in "$(command -v brew 2>/dev/null || true)" /opt/homebrew/bin/brew /usr/local/bin/brew; do
    if [ -n "$b" ] && [ -x "$b" ]; then
      say "$b"
      return 0
    fi
  done
  return 1
}

need_terminal() {  # パスワードを聞く処理は、人が見ているターミナルでしか進められない
  dependency=$1
  shift
  if [ ! -t 0 ]; then
    say "ここから先は $dependency のためにパスワードの入力が要ります。Mac または Linux のターミナルで次を実行してください。"
    printf 'sh'
    for arg in "$HERE/bootstrap.sh" "$@"; do
      printf " '%s'" "$(printf '%s' "$arg" | sed "s/'/'\\\\''/g")"
    done
    printf '\n'
    exit 1
  fi
}

add_brew_to_profile() {  # 次に開くターミナルでも brew が使えるようにする（すでに書いてあれば何もしない）
  case "${SHELL:-/bin/zsh}" in
    */bash) rc="$HOME/.bash_profile" ;;
    *) rc="$HOME/.zprofile" ;;
  esac
  line="eval \"\$($1 shellenv)\""
  if ! grep -qsF "$line" "$rc"; then
    printf '\n# Homebrew（run-telop-transcribe の bootstrap.sh が追加）\n%s\n' "$line" >> "$rc"
    say "$rc に Homebrew の PATH の設定を足しました。"
  fi
}

install_brew() {
  say "Homebrew が見つかりません。公式のインストーラー（https://brew.sh）で入れます。"
  say "途中で Mac のログインパスワードを聞かれます（管理者のアカウントが必要です）。数分かかります。"
  need_terminal "Homebrew の導入" "$@"
  has curl || die "curl が見つかりません。https://brew.sh の手順で Homebrew を入れてから、もう一度実行してください。"
  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
  BREW=$(find_brew) || die "Homebrew を入れられませんでした。表示を見て、https://brew.sh の手順で入れてください。"
  eval "$("$BREW" shellenv)"  # このシェルでも brew と、brew で入れたものが見えるようにする
  add_brew_to_profile "$BREW"
}

install_python() {
  case "$OS" in
    Darwin)
      BREW=$(find_brew) || die "Homebrew がありません。"
      say "実行: $BREW install python"
      "$BREW" install python
      ;;
    Linux)
      if has apt-get; then
        need_terminal "apt-get（sudo）" "$@"
        say "実行: $SUDO apt-get install -y python3 python3-venv python3-pip"
        $SUDO apt-get update
        $SUDO apt-get install -y python3 python3-venv python3-pip
      elif has dnf; then
        need_terminal "dnf（sudo）" "$@"
        say "実行: $SUDO dnf install -y python3 python3-pip"
        $SUDO dnf install -y python3 python3-pip
      else
        die "apt-get も dnf も見つかりません。Python $MIN_MAJOR.$MIN_MINOR 以上を入れてから、もう一度実行してください。"
      fi
      ;;
    *)
      die "この OS（$OS）は bootstrap.sh の対象外です。Windows は bootstrap.ps1 を使ってください。"
      ;;
  esac
}

# 1. Homebrew（macOS）: Python・ffmpeg・whisper-cli のどれかが無いときだけ入れる
if [ "$OS" = Darwin ]; then
  if BREW=$(find_brew); then
    # PATH に無い場所に入っているときだけ、末尾に足す（先頭に足すと、普段使う python3 より brew の版が優先されてしまう）
    has brew || PATH="$PATH:$(dirname -- "$BREW")"
  elif [ "$MODE" = --install ]; then
    if ! find_python >/dev/null || ! has ffmpeg || ! has whisper-cli; then
      install_brew "$@"
    fi
  fi
fi

# 2. Python
if ! PY=$(find_python); then
  if [ "$MODE" = --check ]; then
    die "Python $MIN_MAJOR.$MIN_MINOR 以上が見つかりません。--check を外して実行すると入れます。"
  fi
  install_python "$@"
  PY=$(find_python) || die "入れた Python が見つかりません。ターミナルを開き直して、もう一度実行してください。"
fi
say "使う Python: $PY"
if [ "$PY" != "$(command -v python3 2>/dev/null || true)" ]; then
  say "注意: この環境の python3 はそのままでは使えません。手順書の python3 は $PY に読み替えてください。"
fi

# 3. 残り（numpy・pykakasi・ffmpeg・whisper-cli・モデル）は setup_env.py が入れる
exec "$PY" "$HERE/setup_env.py" "$MODE" "$@"
