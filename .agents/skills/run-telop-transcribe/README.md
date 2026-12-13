# テロップ作成スキルの導入と使い方

動画や音声からPremiere Pro用のSRTとXMLを作ります。
Apple Silicon（M1以降）のMac向けです。

## ZIPから動画編集用フォルダーを準備する

1. Finderで受け取ったZIPをダブルクリックします。
2. まず、展開したフォルダーを下記の使用するアプリで開きます。
3. 「初回の準備」の依頼文をAIに送ります。
4. AIが動画編集用フォルダーを用意し、スキルを配置します。
5. 導入後は、動画編集用フォルダーをアプリで開きます。

## 使う環境

Mac版をダウンロードし、`.dmg` を開きます。
アプリをFinderの「アプリケーション」へ移します。

### Antigravity

1. [配布ページ][agy]の「Antigravity App」を選びます。
   「Download for Apple Silicon」を押します。
2. アプリを開き、Googleアカウントでログインします。
3. 左の「Projects」横の `＋` を押します。
   「Add Folder」でフォルダーを追加し、「Create」。
4. 新規会話を開き、実行先は「This Computer」。
   モードが表示されたら「Local」を選びます。

### Claude Code

1. [配布ページ][claude]からmacOS版を入れます。
2. Claudeを開き、ログインして「Code」を選びます。
3. 新規セッションで「Local」を選びます。
4. フォルダーを選び、「Worktree」はオフにします。
5. 導入後、動画編集用フォルダーを開き直します。
6. 入力欄で `/run-telop-transcribe` を選びます。

Claude Codeの登録先は `.claude/skills/` です。
AIがそこにスキル本体へのリンクを作ります。
スキル本体は `.agents/skills/` に置きます。
[Claude Codeの公式資料][claude-skills]

### Codex

1. [配布ページ][codex]からApple Silicon版を入れます。
2. ChatGPTにログインし、左上で「Codex」を選びます。
3. 「プロジェクト」横の `＋` →「Local」→「次へ」。
4. 「Source folders」でフォルダーを追加します。
5. プロジェクトを作成し、ローカルのチャットを開きます。

### Grok Build

1. [配布ページ][grok]で「Mac (ARM64)」を選びます。
2. Grok Buildを開き、ログインします。
3. 「File」→「Open Folder」でフォルダーを開きます。
4. `⌘⇧P` を押し、「Open Agents Window」を選びます。
5. 「New Chat」を開き、実行先を「Local」にします。

## 初回の準備

アプリ名を置き換え、ローカル会話に送ります。

```text
このREADMEを読み、Antigravityに導入してください。
動画編集用フォルダーと成果物の保存先を聞いてください。
必要なら動画編集用フォルダーを作ってください。
そこに展開したスキル一式を配置してください。
```

### AIが最初に聞くこと

- 動画編集用フォルダーは新規で作りますか。
  既存の案件フォルダーも使えます。
  迷ったら `~/テロップ制作/` を提案します。
- 成果物はその中の `成果物/` に保存しますか。
  別の場所なら「デスクトップ」などと教えてください。

希望がなければ、AIが例の場所を提案します。
選ばれた場所を確認してから導入を始めます。

AIから許可を求められたら、内容を確認します。
Macの確認画面や管理者認証は自分で操作します。
認証が必要な場合は、AIが示す再開用コマンドを
Macのターミナルで実行し、完了をAIに伝えます。

### AIが実行する手順

1. 新規なら動画編集用フォルダーを作る。
   展開したスキル一式を、その中の次の場所へコピーする。

   ```text
   .agents/skills/run-telop-transcribe/
   ```

   同名のスキルがあれば上書き前に確認する。
2. `sh bootstrap.sh --with-speakers`
   をコピー先の `scripts/` で実行する。
   Pythonがなければ、この手順で導入する。
3. 「使う Python」で `install_skill.py` を実行。
   動画編集用フォルダー直下から表の対象に登録。
   `--target` は同じまま `--check` で検査する。
4. 認証が必要なら、再開用コマンドを1つ案内する。
   利用者の操作後はAIが検査まで再開する。
5. 素材用の `private/` と希望の保存先を作る。
   両方の保存先を `private/テロップ設定.md` に記録。
   動画編集用フォルダーのパスと検査結果を案内する。

| アプリ | `--target` |
| --- | --- |
| Antigravity | `antigravity` |
| Claude Code | `claude-code` |
| Codex | `codex` |
| Grok Build | `grok` |

## 素材を置いて依頼する

1. 案件名をAIに伝え、素材用フォルダーを作ってもらいます。
2. 案内されたフォルダーに動画や音声を置きます。
3. 編集に使う素材の名前を伝えます。
   話者別に左右が分かれた撮影素材も指定できます。

```text
run-telop-transcribe を使ってください。
private/テロップ設定.md を確認してください。
private/01_実家/本編.mp4 でテロップを作り、
設定した場所に成果物を保存してください。
```

## フォルダーと保存先を確認する

作業用は `作業/`、納品用は `成果物/` に入ります。
`private/01_実家/本編.mp4` の例です。

```text
動画編集用フォルダー/
├── .agents/
│   └── skills/
│       └── run-telop-transcribe/
├── private/
│   └── 01_実家/
│       └── 本編.mp4
├── 作業/
│   └── 案件_01_実家/
│       └── 素材_本編_MP4/
└── 成果物/
    └── 案件_01_実家/
        └── 素材_本編_MP4/
```

成果物フォルダーで次のファイルを確認します。

- `テロップ_全体.srt` と話者別SRT
- `テロップ_話者別.xml`
- `テロップ_確認結果.md`

別の保存先を選んだ場合は、書き出し後にAIが
検査済みの素材フォルダーをまとめてコピーします。
同名のファイルがあれば上書き前に確認します。
保存先の変更と設定メモの更新はAIに頼みます。
Premiere Proへの[読み込み][premiere]。

[agy]:
https://antigravity.google/download/
[claude]: https://claude.com/download
[claude-skills]:
https://code.claude.com/docs/en/skills
[codex]:
https://learn.chatgpt.com/docs/app
[grok]: https://cursor.com/download
[premiere]:
references/premiere-import.md
