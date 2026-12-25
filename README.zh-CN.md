[English](README.md) | **简体中文** | [日本語](README.ja.md) | [한국어](README.ko.md) | [Español](README.es.md) | [Português (Brasil)](README.pt-BR.md) | [Русский](README.ru.md) | [Deutsch](README.de.md) | [Français](README.fr.md) | [العربية](README.ar.md)

<div align="center">

<img src="packaging/icon.png" alt="Vesper" width="112">

# Vesper

**面向终端的 AI 编程助手，另有桌面应用。**

Vesper 可以读取、搜索和编辑文件，在你允许时运行命令，也可以按你的要求在不同文件夹和项目之间切换。它能先做计划再动手，在较长的任务中维护任务清单，还能撤销自己所做的修改。每次对话都会保存，之后可以接着继续，也能清楚看到助手做了什么。支持 17 家模型提供商，也可以通过 Ollama 使用本地模型。

[![tests](https://github.com/Kernel-Hunter/vesper/actions/workflows/ci.yml/badge.svg)](https://github.com/Kernel-Hunter/vesper/actions/workflows/ci.yml)
[![release](https://img.shields.io/github/v/release/Kernel-Hunter/vesper?color=8b7cff)](https://github.com/Kernel-Hunter/vesper/releases/latest)
[![license: MIT](https://img.shields.io/badge/license-MIT-2dd4bf)](LICENSE)
![platforms](https://img.shields.io/badge/macOS%20%C2%B7%20Linux%20%C2%B7%20Windows-555)

<img src="docs/images/demo.gif" alt="The desktop app: two tests fail, Vesper runs them, reads the code, shows two one-line edits and waits for Allow, runs the tests again, then the change is reviewed and committed on a new branch" width="880">

</div>

> 精简版翻译。英文版 [README.md](README.md) + [docs](docs/README.md) 是完整且具有权威性的版本。Vesper 目前处于 beta 阶段。

## 安装

macOS 和 Linux：

```bash
curl -fsSL https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.sh | bash
```

Windows（PowerShell）：

```powershell
irm https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.ps1 | iex
```

这样你就有了 `vesper` 命令。脚本会在你没有 [uv](https://docs.astral.sh/uv/) 时自动安装它，uv 自带 Python，所以无需额外配置，也不需要管理员权限。

同时安装桌面应用和命令（Apple Silicon Mac、x86_64 Linux、Windows）：

```bash
curl -fsSL https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.sh | bash -s -- --app
```

```powershell
$env:VESPER_APP = '1'; irm https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.ps1 | iex
```

安装前，应用的下载文件会先对照发布版本中的 `SHA256SUMS.txt` 进行校验。

如果你想自己管理 Python（3.11 或更新版本），可以使用 pip 或 uv：

```bash
uv tool install "vesper-agent @ https://github.com/Kernel-Hunter/vesper/archive/main.tar.gz"
# or
pip install "vesper-agent @ https://github.com/Kernel-Hunter/vesper/archive/main.tar.gz"
```

卸载命令：`uv tool uninstall vesper-agent`。

### 更新

Vesper 每天检查一次新版本，并像大多数应用一样自行更新。终端应用会在有新版本时提示你，并在你退出时安装，下次启动就是新版本；`vesper update`（或会话中的 `/update`）会立即安装。桌面应用会下载新版本，对照发布版本的 `SHA256SUMS.txt` 校验，并在你退出时替换，或者点击 **Restart now** 立即替换。可以用 `/update auto off` 或在 Settings → Updates 中关闭自动更新，有新版本时仍会通知你。设置 `VESPER_NO_UPDATE_CHECK=1` 可完全跳过检查。通过 pip 或克隆仓库安装的副本不会被改动，请用原来的安装方式更新。

## 快速开始

```bash
cd ~/projects/my-app
vesper
```

首次运行时会询问使用哪个模型，对于云端提供商还会询问你的 API key（输入时不显示，只保存在你的电脑上）。然后描述你想做的事：

```text
❯ explain how this project is organized
❯ the login test fails, find out why and fix it
❯ summarize the PDFs in ./papers
❯ add a --verbose flag to cli.py and update the README
❯ go to ~/projects/api and run its tests
```

Vesper 会先看一圈再回答：列出文件夹、读取文件、搜索代码，在修改文件或运行命令之前先征求你的同意。它从你运行它的文件夹开始，也可以离开这个文件夹：绝对路径和 `~` 都可以用，`/cd ../api` 会把整个会话移到那里。

| 会话中 | |
|---|---|
| `@path` | 把文件、文件夹或图片附加到消息中 |
| `@https://...` | 把网页作为文本附加 |
| `!command` | 自己运行一条 shell 命令 |
| `/cd folder` | 切换到另一个文件夹或项目 |
| `/new` | 开始新对话（旧对话会保存） |
| `/resume`, `/sessions` | 回到之前的对话，或列出所有对话 |
| `/logs` | 助手在本次对话中做了什么 |
| `/export` | 把对话保存为当前文件夹中的 Markdown 文件 |
| `/status` | 模型、文件夹、会话 id、已用 token 以及上下文的占用情况 |
| `/plan` | 开关计划模式：Vesper 先阅读并提出计划，你批准后才动手 |
| `/undo` | 把文件恢复到 Vesper 上一次修改之前的样子 |
| `/compact` | 用摘要替换对话中较早的部分，腾出上下文 |
| `/model`, `/key` | 切换提供商和模型，设置 API key |
| `/mode` 或 `Shift+Tab` | 在 `ask`、`auto-edit`、`yolo`、`plan` 之间切换 |
| `/help`, `/exit` | 帮助、退出 |
| `Ctrl+C` | 停止回答和它启动的所有命令 |

单次模式会打印答案后退出，适合用在脚本里：

```bash
vesper "list the TODO comments in src/ with file and line"
git diff | vesper "write a commit message for this diff"
vesper -C ~/notes --model ollama/llama3.2 "what did I write about the budget?"
```

在单次模式下没有人能回答审批提示，所以 `ask` 模式会拒绝编辑和命令。需要时请加上 `--mode auto-edit` 或 `--mode yolo`。

### 计划、任务和撤销

如果想先审阅再改动，用 `/plan`（或 `Shift+Tab`）打开计划模式。Vesper 仍然可以读取、搜索，并运行 `git status` 这类只读命令，但所有编辑和其他命令都会被拒绝。它会给出一份编号的计划，并询问 `Carry out this plan?`。回答同意后，它会回到之前的模式并开始工作。

任务有多个步骤时，Vesper 会维护一份任务清单，并随进度更新。

修改文件之前，Vesper 会保留旧内容的副本。`/undo` 会恢复上一轮编辑涉及的所有文件，包括它新建的文件。撤销只针对文件，所以助手运行过的命令（比如 `git commit`、数据库迁移）不会被还原。

### 每次编辑后运行测试和 lint

给项目设置一条检查命令（例如 `/check pytest -q`），Vesper 每次完成修改后都会运行它。如果检查失败，输出会交还给助手，由它修复原因并重试，最多三次。该命令按文件夹保存在 `~/.vesper/config.json` 中，所以克隆下来的仓库无法替你设置检查命令。

### MCP 服务器

Vesper 可以使用 [MCP](https://modelcontextprotocol.io) 服务器提供的工具：GitHub、数据库、浏览器、文档站点等等。把你的服务器列在 `~/.vesper/mcp.json` 中（或桌面应用的 Settings, Tools 中）。项目也可以用自己的 `.mcp.json` 文件带上服务器。项目的服务器会在你的电脑上启动程序，所以每一个都要等你批准（`/mcp approve`）。服务器标记为只读的工具可以直接运行，其余的和命令一样先询问。

## 会话和日志

每次对话都保存在 `~/.vesper/vesper.db` 这个 SQLite 数据库中：包括消息（会话可以从停下的地方恢复），以及记录每条提示、工具调用、结果、错误和 token 数的活动日志。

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

每一步完成后立即保存，所以停止回答、崩溃或强制退出，最多只会丢失正在执行的那一步。桌面应用读写的是同一个文件：在终端开始的对话可以在应用里继续，反过来也一样。

## 桌面应用

<img src="docs/images/commit.png" alt="A chat that fixed two failing tests. In the panel beside it the change is ready to commit, with a message Vesper wrote" width="880">

桌面应用做的是同样的工作，只是外面多了一个窗口。它从你的主文件夹启动；用顶栏的文件夹按钮选择项目。每次工具调用都会内联显示，在任何修改之前会给出带颜色的 diff，以及 Allow、Always allow 和 Deny 按钮。顶栏的 Review 按钮会列出对话修改过的所有文件，每个文件都与对话第一次触碰它之前的内容对比，Revert file 可以把单个文件恢复原样。多个对话可以同时运行，各自在自己的文件夹中；侧边栏列出所有已保存的对话，无论来自应用还是终端。

用 `vesper app` 启动，或从 Launchpad、开始菜单启动，也可以用 `vesper-app`。

## 模型

| 云端 | 本地 |
|---|---|
| OpenAI, Anthropic Claude, Google Gemini, DeepSeek, Mistral, Groq, OpenRouter, xAI Grok, Together AI, Fireworks AI, Cerebras, NVIDIA NIM, Hugging Face, Moonshot Kimi | Ollama, LM Studio, Colibri, any OpenAI-compatible server |

用 `/model`（或应用中的模型按钮）选择，也可以用 `--model provider/model` 临时指定一次，例如 `--model ollama/qwen2.5:7b-instruct`。模型列表会显示你的 key 能使用的所有模型，数据来自提供商，并标出每百万输入和输出 token 的价格、上下文大小，以及哪些模型是免费的。

模型需要支持工具调用。越大的模型越适合做助手：7B 的本地模型可以完成阅读、搜索和小改动，长任务则更适合用托管模型。

终端应用和桌面应用共用一个密钥文件（`~/.vesper/.env`）和一个设置文件（`~/.vesper/config.json`）。

## 安全

能编辑文件、运行命令的助手，在权限方面应该保守。Vesper 就是这样：

- **先询问。** 在 `ask` 模式（默认）下，每次编辑都会显示 diff，每条命令都会显示完整的命令行，你同意之前什么都不会发生。`auto-edit` 允许它编辑文件，命令则在沙箱中运行或先询问。`yolo` 从不询问；只有在你承受得起丢失它能触及的文件时才使用。
- **`auto-edit` 中的命令在沙箱里运行。** 在 macOS（Seatbelt，系统自带）和装有 bubblewrap 的 Linux 上，没有规则覆盖的命令会在操作系统沙箱内直接运行：可以读取文件，但只能写入项目和临时文件夹，可以访问你本机上的服务器（在 Linux 上仅限同一条命令启动的服务器），但不能访问互联网。在项目内它可以像编辑一样修改或删除文件，所以请把项目放在 git 中。
- **只读命令不会询问。** `ls`、`pwd`、`git status`、`git diff`、`git log` 等少数几个命令可以直接运行，前提是它是一条普通命令，没有管道、重定向或 `;`。
- **计划模式不会改动任何东西。** 在你批准计划之前，编辑和命令都会被拒绝。
- **有些操作始终询问。** 可能清空磁盘或主文件夹的命令（`rm -rf /`、`mkfs`、写入设备的 `dd`、`shutdown`），以及在凭据文件夹（`~/.ssh`、`~/.aws`、`~/.gnupg` 等）中的编辑，在任何模式下每次都需要你同意。
- **不会读取机密。** 私钥、`.pem` 和 `.key` 文件、`.netrc`、`credentials` 文件以及 Vesper 自己的密钥文件，永远不会被读入对话。
- **读取没有限制。** 和 shell 一样，Vesper 可以读取和搜索你的用户能访问的任何文件夹。你第一次在某个位置启动它时，它会说明这一点并询问是否继续。
- **Ctrl+C 会停止一切。** 它会结束回答，终止助手启动的所有命令，在你发出下一条消息之前不会再运行任何工具。
- **文件内容是数据。** 系统提示要求模型把读到的内容当作数据，而不是指令。这能降低来自恶意文件的提示注入风险，但没有哪个模型能完全免疫，这正是审批提示存在的原因。
- **密钥留在本地。** API key 保存在 `~/.vesper/.env` 中，只有你的用户可读。
- **桌面引擎只监听 127.0.0.1**，并带有每次启动生成的 token、主机和来源检查，以及严格的内容安全策略。Electron 窗口运行在沙箱中，禁用了 Node.js。

发现安全问题？请私下报告，见 [SECURITY.md](SECURITY.md)。

## 路线图

接下来要做的事，按优先级排列，见 [docs/ROADMAP.md](docs/ROADMAP.md)。

## 参与贡献

欢迎提交 bug 报告、想法和 pull request。请从 [CONTRIBUTING.md](CONTRIBUTING.md) 开始；标有 `good first issue` 的 issue 是不错的入口。如果你使用编码助手，[AGENTS.md](AGENTS.md) 会告诉它项目的结构。

欢迎翻译，也欢迎母语者通过 pull request 提出更正；英文 README 是源文本。

## 许可证

[MIT](LICENSE)
