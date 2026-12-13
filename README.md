# 動画編集ツールキット

動画編集の準備、字幕・テロップの作成、納品前の確認を案件ごとに進めるためのプロジェクトです。原本と納品物は手元に保存し、GitHubでは共通の手順とひな形を管理します。

案件を受け取ったら、[動画編集ルーティン](docs/video-editing-routine.md)を開き、[案件チェックリスト](docs/case-checklist.md)を `work/<案件ID>/checklist.md` にコピーして使います。

## テロップ作成スキル

動画から Premiere Pro 用の SRT と XML を作れます。AIにセットアップを頼むときは、導入手順を渡して利用環境を指定してください。[テロップ作成スキルの導入](.agents/skills/run-telop-transcribe/README.md)

導入済みの場合は [実行手順](.agents/skills/run-telop-transcribe/SKILL.md#実行) を参照してください。作業データと検査済みファイルの保存先は [出力契約](.agents/skills/run-telop-transcribe/SKILL.md#出力契約) にあります。方式の選定理由や検証資料は [設計の記録](docs/transcription-skill-spec.md) にまとめています。

## 文字起こし用のサンプルデータ

`文字起こし用のサンプルデータ/` は動画を含めて約49GBあるため、Gitでは管理せず、メインのチェックアウトにだけ置きます。各ワークツリーには本体を指すシンボリックリンクを置くので、ワークツリーを増やしても容量は増えません。

- Orcaでワークツリーを作ると、`orca.yaml` の `worktree.sharedDirectories` によって自動的にリンクが作られます。Orcaはこの設定をメインのチェックアウトから読むので、メインのチェックアウトは main ブランチにしておきます。
- 予備として `orca.yaml` の setup でも同じリンクを作ります。初回はOrcaで setup の実行を承認します。
- Orca以外で作ったワークツリーや、リンクがないワークツリーでは、ルートで `bash scripts/link-sample-data.sh` を実行します。
