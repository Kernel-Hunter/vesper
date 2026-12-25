[English](README.md) | [简体中文](README.zh-CN.md) | [日本語](README.ja.md) | **한국어** | [Español](README.es.md) | [Português (Brasil)](README.pt-BR.md) | [Русский](README.ru.md) | [Deutsch](README.de.md) | [Français](README.fr.md) | [العربية](README.ar.md)

<div align="center">

<img src="packaging/icon.png" alt="Vesper" width="112">

# Vesper

**터미널에서 쓰는 AI 코딩 에이전트, 데스크톱 앱도 있습니다.**

Vesper는 파일을 읽고 검색하고 편집하며, 허락하면 명령도 실행합니다. 요청하면 폴더와 프로젝트를 넘나들며 작업하기도 합니다. 실행하기 전에 계획을 세울 수 있고, 긴 작업에서는 작업 목록을 관리하며, 스스로 한 편집을 되돌릴 수도 있습니다. 모든 대화가 저장되므로 나중에 이어서 할 수 있고, 에이전트가 정확히 무엇을 했는지도 볼 수 있습니다. 17개 모델 제공업체를 지원하며, Ollama를 통한 로컬 모델도 쓸 수 있습니다.

[![tests](https://github.com/Kernel-Hunter/vesper/actions/workflows/ci.yml/badge.svg)](https://github.com/Kernel-Hunter/vesper/actions/workflows/ci.yml)
[![release](https://img.shields.io/github/v/release/Kernel-Hunter/vesper?color=8b7cff)](https://github.com/Kernel-Hunter/vesper/releases/latest)
[![license: MIT](https://img.shields.io/badge/license-MIT-2dd4bf)](LICENSE)
![platforms](https://img.shields.io/badge/macOS%20%C2%B7%20Linux%20%C2%B7%20Windows-555)

<img src="docs/images/demo.gif" alt="The desktop app: two tests fail, Vesper runs them, reads the code, shows two one-line edits and waits for Allow, runs the tests again, then the change is reviewed and committed on a new branch" width="880">

</div>

> 요약 번역본입니다. 영어판 [README.md](README.md) + [docs](docs/README.md)가 전체 내용이 담긴 기준 문서입니다. Vesper는 beta 단계입니다.

## 설치

macOS와 Linux:

```bash
curl -fsSL https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.sh | bash
```

Windows (PowerShell):

```powershell
irm https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.ps1 | iex
```

이렇게 하면 `vesper` 명령을 쓸 수 있습니다. 스크립트는 [uv](https://docs.astral.sh/uv/)가 없으면 설치하고, uv가 자체 Python을 가져오므로 따로 설정할 것이 없습니다. 관리자 권한도 필요하지 않습니다.

명령과 함께 데스크톱 앱도 설치하려면 (Apple Silicon Mac, x86_64 Linux, Windows):

```bash
curl -fsSL https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.sh | bash -s -- --app
```

```powershell
$env:VESPER_APP = '1'; irm https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.ps1 | iex
```

앱 다운로드 파일은 설치 전에 릴리스의 `SHA256SUMS.txt`와 대조해 확인합니다.

Python을 직접 관리하고 싶다면 pip나 uv로도 설치할 수 있습니다 (3.11 이상):

```bash
uv tool install "vesper-agent @ https://github.com/Kernel-Hunter/vesper/archive/main.tar.gz"
# or
pip install "vesper-agent @ https://github.com/Kernel-Hunter/vesper/archive/main.tar.gz"
```

명령을 제거하려면 `uv tool uninstall vesper-agent`를 실행하세요.

### 업데이트

Vesper는 하루에 한 번 새 릴리스를 확인하고, 대부분의 앱처럼 스스로 업데이트합니다. 터미널 앱은 새 버전이 나오면 알려 주고 종료할 때 설치하므로, 다음 실행부터 새 버전이 됩니다. `vesper update`(세션 안에서는 `/update`)를 쓰면 바로 설치됩니다. 데스크톱 앱은 새 빌드를 내려받아 릴리스의 `SHA256SUMS.txt`와 대조한 뒤, 종료할 때 교체하거나 **Restart now**를 누르면 즉시 교체합니다. `/update auto off` 또는 Settings → Updates에서 끌 수 있으며, 끄더라도 새 버전이 나오면 알려 줍니다. `VESPER_NO_UPDATE_CHECK=1`을 설정하면 확인 자체를 건너뜁니다. pip나 클론으로 설치한 사본은 건드리지 않으므로, 설치한 방법 그대로 업데이트하세요.

## 빠른 시작

```bash
cd ~/projects/my-app
vesper
```

처음 실행하면 사용할 모델을 묻고, 클라우드 제공업체라면 API key를 묻습니다 (입력은 화면에 보이지 않으며 내 컴퓨터에만 저장됩니다). 그런 다음 원하는 일을 설명하세요:

```text
❯ explain how this project is organized
❯ the login test fails, find out why and fix it
❯ summarize the PDFs in ./papers
❯ add a --verbose flag to cli.py and update the README
❯ go to ~/projects/api and run its tests
```

Vesper는 답하기 전에 먼저 주변을 살핍니다. 폴더를 나열하고, 파일을 읽고, 코드를 검색하며, 파일을 바꾸거나 명령을 실행하기 전에 먼저 묻습니다. 실행한 폴더에서 시작하지만 거기에 묶여 있지 않습니다. 절대 경로와 `~`를 쓸 수 있고, `/cd ../api`를 입력하면 세션 전체가 그곳으로 옮겨 갑니다.

| 세션 안에서 | |
|---|---|
| `@path` | 파일, 폴더, 이미지를 메시지에 첨부 |
| `@https://...` | 웹 페이지를 텍스트로 첨부 |
| `!command` | 셸 명령을 직접 실행 |
| `/cd folder` | 다른 폴더나 프로젝트로 이동 |
| `/new` | 새 대화 시작 (이전 대화는 저장됨) |
| `/resume`, `/sessions` | 이전 대화로 돌아가기, 또는 목록 보기 |
| `/logs` | 이 대화에서 에이전트가 한 일 |
| `/export` | 대화를 현재 폴더에 Markdown 파일로 저장 |
| `/status` | 모델, 폴더, 세션 id, 사용한 토큰, 컨텍스트가 얼마나 찼는지 |
| `/plan` | 계획 모드 켜기/끄기: Vesper가 읽고 계획을 제안하며, 승인하면 작업 시작 |
| `/undo` | Vesper의 마지막 변경 이전 상태로 파일을 되돌림 |
| `/compact` | 대화의 오래된 부분을 요약으로 바꿔 컨텍스트 확보 |
| `/model`, `/key` | 제공업체와 모델 전환, API key 설정 |
| `/mode` 또는 `Shift+Tab` | `ask`, `auto-edit`, `yolo`, `plan` 순환 |
| `/help`, `/exit` | 도움말, 종료 |
| `Ctrl+C` | 답변과 에이전트가 시작한 명령 중지 |

원샷 모드는 답을 출력하고 종료하므로 스크립트에서 편리합니다:

```bash
vesper "list the TODO comments in src/ with file and line"
git diff | vesper "write a commit message for this diff"
vesper -C ~/notes --model ollama/llama3.2 "what did I write about the budget?"
```

원샷 모드에서는 승인 질문에 답할 사람이 없으므로 `ask` 모드는 편집과 명령을 거부합니다. 필요하면 `--mode auto-edit` 또는 `--mode yolo`를 지정하세요.

### 계획, 작업, 되돌리기

먼저 검토하고 싶은 변경에는 `/plan`(또는 `Shift+Tab`)으로 계획 모드를 켜세요. Vesper는 읽기, 검색, `git status` 같은 읽기 전용 명령은 계속 실행할 수 있지만, 모든 편집과 그 밖의 명령은 거부됩니다. 번호가 매겨진 계획을 보여 주고 `Carry out this plan?`이라고 묻습니다. 승인하면 원래 모드로 돌아가 작업합니다.

여러 단계로 이루어진 작업에서는 Vesper가 작업 목록을 두고 진행에 맞춰 갱신합니다.

파일을 바꾸기 전에 Vesper는 이전 내용의 사본을 보관합니다. `/undo`는 마지막 편집 라운드에서 건드린 모든 파일(새로 만든 파일 포함)을 되돌립니다. 되돌리기는 파일만 대상으로 하므로, 에이전트가 실행한 명령(`git commit`, 데이터베이스 마이그레이션 등)은 그대로 남습니다.

### 편집할 때마다 테스트와 lint

프로젝트에 확인 명령(예: `/check pytest -q`)을 지정하면 Vesper는 변경을 마칠 때마다 이를 실행합니다. 확인이 실패하면 출력이 에이전트에게 돌아가고, 에이전트가 원인을 고쳐 다시 시도합니다(최대 세 번). 명령은 폴더별로 `~/.vesper/config.json`에 저장되므로, 클론한 저장소가 임의로 지정할 수 없습니다.

### MCP 서버

Vesper는 [MCP](https://modelcontextprotocol.io) 서버의 도구를 사용합니다. GitHub, 데이터베이스, 브라우저, 문서 사이트 등 수없이 많습니다. 서버는 `~/.vesper/mcp.json`(또는 데스크톱 앱의 Settings, Tools)에 등록합니다. 프로젝트가 `.mcp.json` 파일로 자체 서버를 가져올 수도 있습니다. 프로젝트의 서버는 내 컴퓨터에서 프로그램을 실행하므로 각각 승인을 기다립니다(`/mcp approve`). 서버가 읽기 전용으로 표시한 도구는 자유롭게 실행되고, 나머지는 명령처럼 먼저 묻습니다.

## 세션과 로그

모든 대화는 SQLite 데이터베이스 `~/.vesper/vesper.db`에 저장됩니다. 메시지(세션이 멈춘 곳에서 그대로 이어짐)와, 모든 프롬프트, 도구 호출, 결과, 오류, 토큰 수가 담긴 활동 로그입니다.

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

각 단계는 끝나는 즉시 저장되므로, 답변 중단, 충돌, 강제 종료로 잃는 것은 실행 중이던 단계 하나뿐입니다. 데스크톱 앱도 같은 파일을 읽고 쓰므로, 터미널에서 시작한 대화를 앱에서 이어갈 수 있고 그 반대도 가능합니다.

## 데스크톱 앱

<img src="docs/images/commit.png" alt="A chat that fixed two failing tests. In the panel beside it the change is ready to commit, with a message Vesper wrote" width="880">

데스크톱 앱은 같은 일을 창 안에서 합니다. 홈 폴더에서 시작하며, 상단 바의 폴더 버튼으로 프로젝트를 고릅니다. 모든 도구 호출이 인라인으로 표시되고, 변경이 일어나기 전에 색이 입혀진 diff와 Allow, Always allow, Deny 버튼이 나타납니다. 상단 바의 Review 버튼은 대화가 바꾼 모든 파일을, 대화가 처음 손대기 전의 내용과 비교해 보여 주며, Revert file로 파일 하나를 원래대로 되돌릴 수 있습니다. 여러 대화를 각자의 폴더에서 동시에 실행할 수 있고, 사이드바에는 앱과 터미널에서 시작한 저장된 대화가 모두 나열됩니다.

`vesper app`, Launchpad나 시작 메뉴, 또는 `vesper-app`으로 실행합니다.

## 모델

| 클라우드 | 로컬 |
|---|---|
| OpenAI, Anthropic Claude, Google Gemini, DeepSeek, Mistral, Groq, OpenRouter, xAI Grok, Together AI, Fireworks AI, Cerebras, NVIDIA NIM, Hugging Face, Moonshot Kimi | Ollama, LM Studio, Colibri, any OpenAI-compatible server |

`/model`(또는 앱의 모델 버튼)로 고르거나, `--model provider/model`로 한 번만 지정합니다. 예: `--model ollama/qwen2.5:7b-instruct`. 모델 목록에는 내 key로 쓸 수 있는 모든 모델이 제공업체에서 가져와 표시되며, 입력·출력 토큰 100만 개당 가격, 컨텍스트 크기, 무료 여부도 함께 보여 줍니다.

모델은 도구 호출을 지원해야 합니다. 큰 모델일수록 에이전트로 더 낫습니다. 7B 로컬 모델은 읽기, 검색, 작은 편집은 해내지만, 긴 작업에는 호스팅 모델이 더 좋습니다.

터미널 앱과 데스크톱 앱은 key 파일(`~/.vesper/.env`) 하나와 설정 파일(`~/.vesper/config.json`) 하나를 공유합니다.

## 안전

파일을 편집하고 명령을 실행할 수 있는 에이전트는 권한에 있어 지루할 만큼 신중해야 합니다. Vesper가 그렇습니다.

- **먼저 묻습니다.** `ask` 모드(기본값)에서는 모든 편집에 diff가, 모든 명령에 정확한 명령줄이 표시되고, 승인하기 전까지는 아무 일도 일어나지 않습니다. `auto-edit`는 파일 편집을 허용하고, 명령은 샌드박스에서 실행하거나 묻습니다. `yolo`는 전혀 묻지 않으므로, 닿을 수 있는 파일을 잃어도 괜찮을 때만 쓰세요.
- **`auto-edit`의 명령은 샌드박스에서 실행됩니다.** macOS(내장 Seatbelt)와 bubblewrap이 설치된 Linux에서는, 어떤 규칙에도 해당하지 않는 명령이 질문 없이 OS 샌드박스 안에서 실행됩니다. 파일은 읽을 수 있지만 쓰기는 프로젝트와 임시 폴더에서만 가능합니다. 내 컴퓨터의 서버에는 접속할 수 있지만(Linux에서는 같은 명령이 시작한 서버만) 인터넷에는 접속할 수 없습니다. 프로젝트 안에서는 편집과 마찬가지로 파일을 바꾸거나 지울 수 있으므로 프로젝트를 git으로 관리하세요.
- **읽기 전용 명령은 묻지 않습니다.** `ls`, `pwd`, `git status`, `git diff`, `git log` 등 몇 가지는, 파이프, 리디렉션, `;`가 없는 단순한 명령 하나일 때 질문 없이 실행됩니다.
- **계획 모드는 아무것도 바꾸지 않습니다.** 계획을 승인하기 전까지 편집과 명령은 거부됩니다.
- **항상 묻는 것이 있습니다.** 디스크나 홈 폴더를 날릴 수 있는 명령(`rm -rf /`, `mkfs`, 장치로의 `dd`, `shutdown`)과 인증 정보 폴더(`~/.ssh`, `~/.aws`, `~/.gnupg` 등) 안의 편집은 어떤 모드에서든 매번 승인이 필요합니다.
- **비밀 정보는 읽지 않습니다.** 개인 키, `.pem`과 `.key` 파일, `.netrc`, `credentials` 파일, Vesper 자체의 key 파일은 대화로 읽어 들이지 않습니다.
- **읽기에는 제한이 없습니다.** 셸처럼 Vesper는 사용자 계정이 접근할 수 있는 모든 폴더를 읽고 검색할 수 있습니다. 어떤 위치에서 처음 시작할 때 이를 알리고 계속할지 묻습니다.
- **Ctrl+C는 모든 것을 멈춥니다.** 답변을 끝내고 에이전트가 시작한 명령을 종료하며, 다음 메시지 전까지는 도구가 실행되지 않습니다.
- **파일 내용은 데이터입니다.** 시스템 프롬프트는 모델에게 읽은 내용을 지시가 아니라 데이터로 다루라고 알려 줍니다. 악의적인 파일의 프롬프트 인젝션 위험을 낮추지만 완전히 면역인 모델은 없으며, 그래서 승인 질문이 있습니다.
- **key는 로컬에 둡니다.** API key는 `~/.vesper/.env`에 저장되며 사용자 본인만 읽을 수 있습니다.
- **데스크톱 엔진은 127.0.0.1에서만 대기합니다.** 실행마다 새로 만드는 token, 호스트와 origin 검사, 엄격한 Content Security Policy가 적용됩니다. Electron 창은 샌드박스 안에서 실행되며 Node.js는 비활성화되어 있습니다.

보안 문제를 발견했나요? 비공개로 알려 주세요. [SECURITY.md](SECURITY.md)를 참고하세요.

## 로드맵

다음에 할 일을 우선순위 순으로 정리한 내용은 [docs/ROADMAP.md](docs/ROADMAP.md)에 있습니다.

## 기여하기

버그 리포트, 아이디어, pull request 모두 환영합니다. [CONTRIBUTING.md](CONTRIBUTING.md)부터 읽어 보세요. `good first issue` 라벨이 붙은 issue가 시작하기 좋습니다. 코딩 에이전트를 쓴다면 [AGENTS.md](AGENTS.md)가 프로젝트 구조를 알려 줍니다.

번역을 환영합니다. 원어민의 수정도 pull request로 보내 주시면 환영합니다. 기준 문서는 영어 README입니다.

## 라이선스

[MIT](LICENSE)
