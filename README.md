# 動画編集ツールキット

動画編集の準備、字幕・テロップの作成、納品前の確認を案件ごとに進めるためのプロジェクトです。原本と納品物は手元に保存し、GitHubでは共通の手順とひな形を管理します。

案件を受け取ったら、[動画編集ルーティン](docs/video-editing-routine.md)を開き、[案件チェックリスト](docs/case-checklist.md)を `work/<案件ID>/checklist.md` にコピーして使います。

## テロップ作成スキル

Antigravity・Claude Code・Codex・Grok Build などで、動画から Premiere Pro 用の SRT と XML を作れます。AIにセットアップを頼むときは、次の導入手順を渡し、利用環境を指定してください。Claude Desktop・Cowork・Claude.ai 用の登録ZIPを作る手順も載せています。[テロップ作成スキルの導入](.agents/skills/run-telop-transcribe/README.md)

## 文字起こし用のサンプルデータ

`文字起こし用のサンプルデータ/` は動画を含めて約49GBあるため、Gitでは管理せず、メインのチェックアウトにだけ置きます。各ワークツリーには本体を指すシンボリックリンクを置くので、ワークツリーを増やしても容量は増えません。

- Orcaでワークツリーを作ると、`orca.yaml` の `worktree.sharedDirectories` によって自動的にリンクが作られます。Orcaはこの設定をメインのチェックアウトから読むので、メインのチェックアウトは main ブランチにしておきます。
- 予備として `orca.yaml` の setup でも同じリンクを作ります。初回はOrcaで setup の実行を承認します。
- Orca以外で作ったワークツリーや、リンクがないワークツリーでは、ルートで `bash scripts/link-sample-data.sh` を実行します。
