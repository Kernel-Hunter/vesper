[English](README.md) | [简体中文](README.zh-CN.md) | **日本語** | [한국어](README.ko.md) | [Español](README.es.md) | [Português (Brasil)](README.pt-BR.md) | [Русский](README.ru.md) | [Deutsch](README.de.md) | [Français](README.fr.md) | [العربية](README.ar.md)

<div align="center">

<img src="packaging/icon.png" alt="Vesper" width="112">

# Vesper

**ターミナルで使う AI コーディングエージェント。デスクトップアプリもあります。**

Vesper はファイルの読み取り、検索、編集を行い、許可すればコマンドも実行します。頼めば、フォルダやプロジェクトをまたいで作業することもできます。実行前に計画を立てられ、長い作業ではタスクリストを管理し、自分で行った編集を元に戻すこともできます。会話はすべて保存されるので、後から再開でき、エージェントが何をしたかも正確に確認できます。17 のモデルプロバイダーに対応し、Ollama を使ってローカルモデルでも動かせます。

[![tests](https://github.com/Kernel-Hunter/vesper/actions/workflows/ci.yml/badge.svg)](https://github.com/Kernel-Hunter/vesper/actions/workflows/ci.yml)
[![release](https://img.shields.io/github/v/release/Kernel-Hunter/vesper?color=8b7cff)](https://github.com/Kernel-Hunter/vesper/releases/latest)
[![license: MIT](https://img.shields.io/badge/license-MIT-2dd4bf)](LICENSE)
![platforms](https://img.shields.io/badge/macOS%20%C2%B7%20Linux%20%C2%B7%20Windows-555)

<img src="docs/images/demo.gif" alt="The desktop app: two tests fail, Vesper runs them, reads the code, shows two one-line edits and waits for Allow, runs the tests again, then the change is reviewed and committed on a new branch" width="880">

</div>

> 抜粋版の翻訳です。英語版の [README.md](README.md) + [docs](docs/README.md) が完全で正式なバージョンです。Vesper は beta 版です。

## インストール

macOS と Linux:

```bash
curl -fsSL https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.sh | bash
```

Windows (PowerShell):

```powershell
irm https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.ps1 | iex
```

これで `vesper` コマンドが使えるようになります。スクリプトは [uv](https://docs.astral.sh/uv/) が入っていなければインストールし、uv が専用の Python を用意するので、ほかの設定は要りません。管理者権限も不要です。

コマンドに加えてデスクトップアプリも入れる場合 (Apple Silicon の Mac、x86_64 の Linux、Windows):

```bash
curl -fsSL https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.sh | bash -s -- --app
```

```powershell
$env:VESPER_APP = '1'; irm https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.ps1 | iex
```

アプリのダウンロードは、インストール前にリリースの `SHA256SUMS.txt` と照合されます。

Python を自分で管理したい場合は、pip または uv も使えます (3.11 以降):

```bash
uv tool install "vesper-agent @ https://github.com/Kernel-Hunter/vesper/archive/main.tar.gz"
# or
pip install "vesper-agent @ https://github.com/Kernel-Hunter/vesper/archive/main.tar.gz"
```

コマンドを削除するには `uv tool uninstall vesper-agent` を実行します。

### アップデート

Vesper は 1 日に 1 回新しいリリースを確認し、多くのアプリと同じように自分で更新します。ターミナルアプリは新バージョンがあると知らせ、終了時にインストールするので、次回の起動から新しいバージョンになります。`vesper update` (セッション内では `/update`) を使うとすぐにインストールされます。デスクトップアプリは新しいビルドをダウンロードし、リリースの `SHA256SUMS.txt` と照合して、終了時に入れ替えます。**Restart now** を押すとすぐに入れ替わります。`/update auto off` か Settings → Updates でオフにでき、その場合も新バージョンの通知は届きます。`VESPER_NO_UPDATE_CHECK=1` を設定すると確認自体を行いません。pip で入れたもの、またはクローンから動かしているものは対象外なので、入れたときと同じ方法で更新してください。

## クイックスタート

```bash
cd ~/projects/my-app
vesper
```

初回起動時に、使うモデルと、クラウドプロバイダーの場合は API key を尋ねられます (入力は表示されず、お使いのコンピューターにだけ保存されます)。そのあと、やりたいことを書きます:

```text
❯ explain how this project is organized
❯ the login test fails, find out why and fix it
❯ summarize the PDFs in ./papers
❯ add a --verbose flag to cli.py and update the README
❯ go to ~/projects/api and run its tests
```

Vesper は答える前にまず状況を調べます。フォルダを一覧し、ファイルを読み、コードを検索し、ファイルを変更したりコマンドを実行したりする前に確認を取ります。起動したフォルダから始まりますが、そこに縛られません。絶対パスや `~` が使え、`/cd ../api` でセッション全体がそこへ移ります。

| セッション中 | |
|---|---|
| `@path` | ファイル、フォルダ、画像をメッセージに添付する |
| `@https://...` | Web ページをテキストとして添付する |
| `!command` | シェルコマンドを自分で実行する |
| `/cd folder` | 別のフォルダやプロジェクトへ移動する |
| `/new` | 新しい会話を始める (前の会話は保存されます) |
| `/resume`, `/sessions` | 以前の会話に戻る、または一覧を表示する |
| `/logs` | この会話でエージェントが何をしたか |
| `/export` | 会話を Markdown ファイルとして現在のフォルダに保存する |
| `/status` | モデル、フォルダ、セッション id、使用したトークン数、コンテキストの使用量 |
| `/plan` | プランモードのオン/オフ。Vesper は読んで計画を提案し、承認後に作業します |
| `/undo` | Vesper の直前の変更の前の状態にファイルを戻す |
| `/compact` | 会話の古い部分を要約に置き換えてコンテキストを空ける |
| `/model`, `/key` | プロバイダーとモデルの切り替え、API key の設定 |
| `/mode` または `Shift+Tab` | `ask`、`auto-edit`、`yolo`、`plan` を切り替える |
| `/help`, `/exit` | ヘルプ、終了 |
| `Ctrl+C` | 回答と、起動したコマンドを止める |

ワンショットモードは答えを表示して終了するので、スクリプトで便利です:

```bash
vesper "list the TODO comments in src/ with file and line"
git diff | vesper "write a commit message for this diff"
vesper -C ~/notes --model ollama/llama3.2 "what did I write about the budget?"
```

ワンショットモードでは承認の確認に答える人がいないため、`ask` モードでは編集とコマンドが拒否されます。必要なときは `--mode auto-edit` か `--mode yolo` を付けてください。

### プラン、タスク、取り消し

先に内容を確認したい変更では、`/plan` (または `Shift+Tab`) でプランモードにします。Vesper は読み取り、検索、`git status` のような読み取り専用コマンドの実行はできますが、編集とそれ以外のコマンドはすべて拒否されます。番号付きの計画を示して `Carry out this plan?` と尋ねます。承認すると元のモードに戻り、作業を始めます。

複数のステップがある作業では、Vesper はタスクリストを持ち、進行に合わせて更新します。

ファイルを変更する前に、Vesper は古い内容のコピーを保存します。`/undo` は直前の編集で触れたすべてのファイル (新しく作ったファイルを含む) を元に戻します。取り消しの対象はファイルなので、エージェントが実行したコマンド (`git commit` やデータベースのマイグレーションなど) はそのまま残ります。

### 編集のたびにテストと lint

プロジェクトにチェックコマンド (例: `/check pytest -q`) を設定すると、Vesper は変更を終えるたびにそれを実行します。チェックが失敗すると、その出力がエージェントに返され、原因を直して再試行します (最大 3 回)。コマンドはフォルダごとに `~/.vesper/config.json` に保存されるので、クローンしたリポジトリ側から設定されることはありません。

### MCP サーバー

Vesper は [MCP](https://modelcontextprotocol.io) サーバーのツールを使えます。GitHub、データベース、ブラウザ、ドキュメントサイトなど、数多くあります。使うサーバーは `~/.vesper/mcp.json` (またはデスクトップアプリの Settings, Tools) に登録します。プロジェクトが独自のサーバーを `.mcp.json` ファイルで持ち込むこともできます。プロジェクトのサーバーはお使いのコンピューター上でプログラムを起動するため、それぞれ承認を待ちます (`/mcp approve`)。サーバーが読み取り専用と示したツールは自由に実行され、それ以外はコマンドと同様に先に確認します。

## セッションとログ

会話はすべて SQLite データベース `~/.vesper/vesper.db` に保存されます。メッセージ (セッションは中断した位置からそのまま再開できます) と、すべてのプロンプト、ツール呼び出し、結果、エラー、トークン数を記録した活動ログです。

```bash
vesper -c                 # continue the last conversation in this folder
vesper -r                 # pick a conversation from a list
vesper -r 3f9a2c          # resume one by id (the first characters are enough)
vesper sessions           # list saved conversations, newest first
vesper sessions rm 2      # delete one (a number from the list or an id)
vesper sessions rename 2 "auth refactor"
vesper sessions export    # the latest conversation as Markdown, in this folder
vesper sessions export 3f9a2c --html -o ~/Desktop   # as a web page
vesper logs               # what the agent did in the latest conversation
vesper logs 3f9a2c --full # the same, with tool arguments and output
vesper logs --json        # one JSON object per event, for scripts
```

各ステップは終わった時点で保存されるので、回答の停止、クラッシュ、強制終了で失われるのは、実行中だった 1 ステップだけです。デスクトップアプリも同じファイルを読み書きするため、ターミナルで始めた会話をアプリで続けることも、その逆もできます。

## デスクトップアプリ

<img src="docs/images/commit.png" alt="A chat that fixed two failing tests. In the panel beside it the change is ready to commit, with a message Vesper wrote" width="880">

デスクトップアプリは同じ作業をウィンドウの中で行います。ホームフォルダで起動するので、上部バーのフォルダボタンでプロジェクトを選びます。ツール呼び出しはすべてインラインで表示され、変更の前には色付きの diff と Allow、Always allow、Deny のボタンが出ます。上部バーの Review ボタンは、会話が変更したすべてのファイルを、会話が最初に触れる前の内容と比較して一覧表示し、Revert file で 1 ファイルを元に戻せます。複数の会話をそれぞれ別のフォルダで同時に動かせます。サイドバーには、アプリとターミナルのどちらで始めたものも含め、保存済みの会話がすべて並びます。

起動は `vesper app`、Launchpad またはスタートメニュー、あるいは `vesper-app` から行います。

## モデル

| クラウド | ローカル |
|---|---|
| OpenAI, Anthropic Claude, Google Gemini, DeepSeek, Mistral, Groq, OpenRouter, xAI Grok, Together AI, Fireworks AI, Cerebras, NVIDIA NIM, Hugging Face, Moonshot Kimi | Ollama, LM Studio, Colibri, any OpenAI-compatible server |

`/model` (またはアプリのモデルボタン) で選ぶか、`--model provider/model` で一度だけ指定します。たとえば `--model ollama/qwen2.5:7b-instruct` です。モデル一覧には、お使いの key で使えるすべてのモデルがプロバイダーから取得されて表示され、入力・出力 100 万トークンあたりの価格、コンテキストサイズ、無料かどうかも分かります。

モデルにはツール呼び出し機能が必要です。大きなモデルほどエージェントに向いています。7B のローカルモデルなら読み取り、検索、小さな編集はこなせますが、長い作業にはホスト型のモデルのほうが適しています。

ターミナルアプリとデスクトップアプリは、1 つの key ファイル (`~/.vesper/.env`) と 1 つの設定ファイル (`~/.vesper/config.json`) を共有します。

## 安全性

ファイルを編集してコマンドを実行できるエージェントは、権限については堅実であるべきです。Vesper はそうなっています。

- **まず確認します。** `ask` モード (デフォルト) では、編集のたびに diff が、コマンドのたびに正確なコマンドラインが表示され、あなたが承認するまで何も起きません。`auto-edit` ではファイルの編集を許可し、コマンドはサンドボックス内で実行するか、確認します。`yolo` は一切確認しません。手が届くファイルを失っても困らない場合にだけ使ってください。
- **`auto-edit` のコマンドはサンドボックスで実行されます。** macOS (組み込みの Seatbelt) と、bubblewrap を入れた Linux では、どのルールにも当てはまらないコマンドは、確認なしで OS のサンドボックス内で実行されます。ファイルは読めますが、書き込めるのはプロジェクトと一時フォルダだけです。自分のコンピューター上のサーバーには接続できます (Linux では同じコマンドが起動したものに限ります) が、インターネットには出られません。プロジェクト内では編集と同じようにファイルを変更・削除できるので、プロジェクトは git で管理してください。
- **読み取り専用コマンドは確認しません。** `ls`、`pwd`、`git status`、`git diff`、`git log` などいくつかのコマンドは、パイプ、リダイレクト、`;` を含まない単純な 1 つのコマンドであれば、確認なしで実行されます。
- **プランモードでは何も変わりません。** 計画を承認するまで、編集とコマンドは拒否されます。
- **常に確認するものがあります。** ディスクやホームフォルダを消し去りかねないコマンド (`rm -rf /`、`mkfs`、デバイスへの `dd`、`shutdown`) や、認証情報フォルダ (`~/.ssh`、`~/.aws`、`~/.gnupg` など) 内の編集は、どのモードでも毎回承認が必要です。
- **秘密情報は読みません。** 秘密鍵、`.pem` と `.key` ファイル、`.netrc`、`credentials` ファイル、Vesper 自身の key ファイルは、会話に読み込まれることがありません。
- **読み取りは制限されません。** シェルと同じく、Vesper はあなたのユーザーがアクセスできるフォルダならどこでも読み取り・検索できます。ある場所で初めて起動したときには、そのことを伝えて続けるかどうかを尋ねます。
- **Ctrl+C はすべてを止めます。** 回答を終了させ、エージェントが起動したコマンドを終了させ、次のメッセージまでツールは実行されません。
- **ファイルの内容はデータです。** システムプロンプトは、読んだ内容を指示ではなくデータとして扱うようモデルに伝えます。悪意のあるファイルによるプロンプトインジェクションのリスクは下がりますが、完全に防げるモデルはありません。そのために承認の確認があります。
- **key はローカルに置かれます。** API key は `~/.vesper/.env` に保存され、あなたのユーザーだけが読めます。
- **デスクトップエンジンは 127.0.0.1 でのみ待ち受けます。** 起動ごとの token、ホストと origin の検査、厳格な Content Security Policy を備えています。Electron のウィンドウはサンドボックス化され、Node.js は無効です。

セキュリティ上の問題を見つけましたか。非公開で報告してください。[SECURITY.md](SECURITY.md) を参照してください。

## ロードマップ

次に取り組むことを優先順に並べたものは [docs/ROADMAP.md](docs/ROADMAP.md) にあります。

## コントリビュート

バグ報告、アイデア、pull request を歓迎します。まず [CONTRIBUTING.md](CONTRIBUTING.md) を読んでください。`good first issue` ラベルの付いた issue が入りやすい入口です。コーディングエージェントを使う場合は、[AGENTS.md](AGENTS.md) がプロジェクトの構成を教えてくれます。

翻訳を歓迎します。母語話者による修正も pull request で歓迎します。元になるのは英語の README です。

## ライセンス

[MIT](LICENSE)
