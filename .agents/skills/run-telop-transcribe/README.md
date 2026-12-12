# run-telop-transcribe の導入

動画の音声を文字に起こし、チャンネルの校正ルールで整え、Premiere Pro 用の SRT と XML を作るスキルです。

## AIに導入を頼む

このリポジトリにアクセスできるAIエージェントに、このREADMEを添えて、使う環境を指定します。READMEだけを送る場合は、リポジトリのパスも伝えます。

```text
このREADMEに沿って、run-telop-transcribe を Claude Code に導入してください。
対象はこのリポジトリです。文字起こしの依存関係も準備し、導入後のチェック結果を教えてください。
```

`Claude Code` は `Antigravity`、`Codex`、`Grok Build`、`Gemini CLI`、`すべてのローカル環境`、`Claude DesktopのCoworkとClaude.ai` に置き換えられます。他のリポジトリでも使う場合は「ユーザー全体に導入」と伝えます。

### エージェントの導入手順

1. リポジトリ直下を作業ディレクトリにし、指定された環境に対応する `--target` を下表から選ぶ。リポジトリ内で使う場合は `--scope workspace`、ユーザー全体なら `--scope user`。別の作業フォルダーを配置先にするときは `--workspace パス` を指定する。
2. 下のコマンドで導入し、続けて同じ `--target` と `--scope` で `--check` を実行する。依存関係の準備も依頼された場合は、パソコン側のターミナルで `--setup-runtime` を付ける。Python が無ければ [初回の準備](#初回の準備) に進む。
3. 配置先、依存関係の検査結果、呼び出し方を報告する。`--target claude` は [Claude Desktop・Cowork・Claude.ai](#claude-desktopcoworkclaudeai) の手順でZIPを作成・検査する。Claudeアカウントへの導入を依頼され、管理画面を操作できる場合は、ZIPを登録し、一覧で有効になったことを確認する。端末だけを使える場合やログイン・ユーザーの承認が必要な場合は、ZIPの場所と残る操作を伝える。

次は Claude Code をこのリポジトリに配置し、依存関係も準備する例です。

```sh
python3 .agents/skills/run-telop-transcribe/scripts/install_skill.py --target claude-code --scope workspace --setup-runtime
python3 .agents/skills/run-telop-transcribe/scripts/install_skill.py --target claude-code --scope workspace --check
```

Windows では `python3` を `py -3` または利用中の `python` に読み替えます。`--target all` は表の5つのローカル環境をまとめて配置します。

## 使う環境

手順・スクリプト・ルールの正本は `.agents/skills/run-telop-transcribe/` です。配置先はすべて正本を参照します。

| 環境と `--target` | リポジトリ内 | ユーザー全体 | 会話での呼び出し |
|---|---|---|---|
| Google Antigravity `antigravity` | `.agents/skills/` | `~/.gemini/config/skills.json` から正本を参照 | `/run-telop-transcribe` |
| Claude Code `claude-code` | `.claude/skills/` | `~/.claude/skills/` | `/run-telop-transcribe` |
| OpenAI Codex `codex` | `.agents/skills/` | `~/.agents/skills/` | `$run-telop-transcribe` |
| Grok Build `grok` | Agents Window は `.agents/skills/`、Terminal UI は `.grok/skills/` | `~/.agents/skills/` | `/run-telop-transcribe` |
| Gemini CLI `gemini-cli` | `.agents/skills/` | `~/.agents/skills/` | スキル名と素材を伝え、表示される有効化を許可 |

表のスキルフォルダーでは、直下の `run-telop-transcribe` が探索されます。Antigravity を別のリポジトリで使う場合は、配置先の `.agents/skills.json` に正本のパスが登録されます。ユーザー全体では `~/.gemini/config/skills.json` に登録されます。[Antigravityの探索設定](https://antigravity.google/docs/customization-discovery/#discovery-manifests)

ユーザー全体に導入する場合は、今後も使う場所にリポジトリを置いてから実行します。同名の別スキルが見つかった場合は、表示された登録先を確認して整理した後、再実行します。

スキルの一覧や入力候補に出ない場合は、リポジトリを開き直します。Gemini CLI は `/skills list` と `/skills reload` が使えます。
Windows ではシンボリックリンクが作れない場合、インストーラーがディレクトリジャンクションを試します。どちらも使えない環境では、正本を開き、手順を直接実行するようエージェントに頼めます。

各環境の探索先と呼び出し方法は公式資料を参照してください。[Antigravity](https://antigravity.google/docs/skills/)・[Claude Code](https://code.claude.com/docs/en/skills)・[Codex](https://learn.chatgpt.com/docs/build-skills)・[Gemini CLI](https://geminicli.com/docs/cli/skills/)

Grok はローカルの Grok Build が対象です。Agents Window は「Customize → Skills」、Terminal UI は作業フォルダーで `grok inspect`（JSONは `grok inspect --json`）か `/` の候補で読み込みを確認します。一般のGrokチャット、Grok Buildのクラウド実行、チーム配布は別の利用環境です。[Grok Build Agents Window](https://docs.grok.com/build/agents-window/skills)・[Grok CLI リファレンス](https://docs.grok.com/build/cli/reference)

## Claude Desktop・Cowork・Claude.ai

パソコン側のターミナルで、Claude に登録するZIPを作成します。既定の出力先は作業フォルダーの `work/run-telop-transcribe.zip`。出力先を変えるには `--output` を付け、検査にも同じパスを渡します。この検査でZIPの構成と内容を確認できます。

```sh
python3 .agents/skills/run-telop-transcribe/scripts/install_skill.py --target claude
python3 .agents/skills/run-telop-transcribe/scripts/install_skill.py --target claude --check
```

ZIPの直下に `run-telop-transcribe/` があり、その中に `SKILL.md` と関連ファイルがあります。案件の素材、生成物、運用中のナレッジは含まれません。[ClaudeのZIP仕様](https://support.claude.com/en/articles/12512198-how-to-create-custom-skills)

1. Claude の設定でコード実行とファイル作成を有効にします。組織アカウントでは、管理者のスキル設定も確認します。
2. 「Plugins」→「Add」→「Upload plugin」からZIPを登録します。「Customize」が表示される画面では、「Skills」→「＋」→「Create skill」→「Upload a skill」を使います。
3. 一覧でスキルが有効になったことを確認し、Claudeの会話で `run-telop-transcribe` を使うよう頼みます。[Claudeの登録手順](https://support.claude.com/en/articles/12512180-use-skills-in-claude)

インストーラーはZIPを作成・検査します。アカウントへの登録はClaudeの管理画面で行います。Claude Desktop の Code モードでは、表の `claude-code` の経路を使います。

ClaudeのチャットやCoworkのコードは隔離環境で実行されます。動画の文字起こしには、素材へアクセスでき、ffmpeg・whisper.cpp とモデルが使える実行環境が必要です。パソコン側のツールを使う場合は、表のローカル環境かパソコンのターミナルで `prepare` と `finish` を実行します。ClaudeのチャットやCoworkに校正を頼む場合は、`project.md` と `review.md` を渡し、受け取った `edits.tsv` をローカルの作業フォルダーに置きます。[Coworkの実行環境](https://support.claude.com/en/articles/13345190-get-started-with-claude-cowork)・[Claudeのコード実行](https://support.claude.com/en/articles/12111783-create-and-edit-files-with-claude)

## 初回の準備

ローカル向けの `--setup-runtime` は、ffmpeg・whisper.cpp・話者判定用ライブラリ・モデルなどの不足分を導入します。Python が無ければ、リポジトリ直下からパソコンのターミナルで次を実行してください。

```sh
# macOS・Linux
sh .agents/skills/run-telop-transcribe/scripts/bootstrap.sh
```

```powershell
# Windows
powershell -ExecutionPolicy Bypass -File .agents\skills\run-telop-transcribe\scripts\bootstrap.ps1
```

- 最後の「準備できています」で確認し、インストーラーを実行します。依存関係の導入にはネット接続が必要です。
- 撮影素材の L/R から話者を分ける場合は macOS・Linux で `--with-speakers`、Windows で `-WithSpeakers` を付けます。
- モデルは `~/.whisper-models/`（`TELOP_MODELS_DIR` で変更可）、Windows・Linux のツールは `~/.telop-skill/tools/` に入ります。macOS の ffmpeg と whisper-cli は Homebrew から入ります。

## 素材を渡す

スキルを呼び出し、編集で使う動画や音声のパスと案件名を伝えます。撮影素材があれば話者判定に、台本があれば用語と文脈の照合に使います。

```text
案件09のテロップを作ってください。
入力は「文字起こし用のサンプルデータ/09_25320不実家/Main_cam.mp3」、話者判定の参照は同じフォルダの「A057C005_261006AU.MP4」です。
```

書き出し先は `work/<案件ID>/telop/export/` です。全体・話者別の SRT と XML ができます。`listen.md` で聞き直す箇所、`edits.tsv` で校正の差分を確認できます。
案件固有の用語・話者・フィラー処理は [案件ごとの上書き](references/per-video.md)、編集シーケンスへの配置は [Premiere Pro への読み込み](references/premiere-import.md) を参照してください。

## ナレッジを引き継ぐ

校正の差分は `finish` の後に学び、次の案件の下書きから使います。人が直した TXT・SRT・対応する XML も明示的に登録できます。[ナレッジの手順](references/knowledge.md)

既定の台帳は正本内の `knowledge/` です。複数の設置先やワークツリーで同じ台帳を使う場合は、各環境を起動する前に `TELOP_KNOWLEDGE_DIR` を同じ書き込み可能な絶対パスに設定します。別々の端末や別々のパスでは台帳も別に管理されます。
更新前には運用中の台帳をバックアップしてください。台帳には直した箇所の前後や編集差分が含まれます。

共通ルールの見直し手順は [保守と検証](references/steps.md#保守と検証) にあります。日常の実行手順は [SKILL.md](SKILL.md) を参照してください。
