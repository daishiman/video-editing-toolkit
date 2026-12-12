#!/usr/bin/env bash
# 文字起こし用のサンプルデータを、いま開いているワークツリーから参照できるようにする。
#
# データ本体(動画を含めて約49GB)はメインのチェックアウトにだけ置き、Gitでは管理しない。
# 各ワークツリーには本体を指すシンボリックリンクを置くので、ワークツリーを増やしても容量は増えない。
# Orca でワークツリーを作ると orca.yaml の scripts.setup から自動で実行される。手動で実行してもよい。
# 何度実行しても結果は同じになる。
set -euo pipefail

NAME="文字起こし用のサンプルデータ"

git_dir="$(git rev-parse --path-format=absolute --git-dir)"
common_dir="$(git rev-parse --path-format=absolute --git-common-dir)"
worktree_root="$(git rev-parse --show-toplevel)"
main_root="$(dirname "$common_dir")"
source_dir="$main_root/$NAME"
link_path="$worktree_root/$NAME"

# メインのチェックアウトにはデータ本体があるので、何もしない。
if [ "$git_dir" = "$common_dir" ]; then
  echo "メインのチェックアウトのため、リンクは不要です: $source_dir"
  exit 0
fi

# データがない環境(別のPCなど)でも、ワークツリーの作成は止めない。
if [ ! -d "$source_dir" ]; then
  echo "警告: サンプルデータが見つかりません: $source_dir" >&2
  echo "メインのチェックアウトに「$NAME」フォルダを置いてから、もう一度実行してください。" >&2
  exit 0
fi

if [ -L "$link_path" ]; then
  if [ "$(readlink "$link_path")" = "$source_dir" ]; then
    echo "リンク済みです: $link_path -> $source_dir"
    exit 0
  fi
  # 古い場所を指すリンクは、本体の場所へ張り直す。
  ln -sfn "$source_dir" "$link_path"
  echo "リンクを張り直しました: $link_path -> $source_dir"
elif [ -e "$link_path" ]; then
  # 実体のフォルダやファイルがある場合は、上書きせずに知らせる。
  echo "警告: 同じ名前のファイルかフォルダが既にあるため、リンクを作りませんでした: $link_path" >&2
  exit 0
else
  ln -s "$source_dir" "$link_path"
  echo "リンクを作りました: $link_path -> $source_dir"
fi
