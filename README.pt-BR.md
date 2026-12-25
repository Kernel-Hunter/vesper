[English](README.md) | [简体中文](README.zh-CN.md) | [日本語](README.ja.md) | [한국어](README.ko.md) | [Español](README.es.md) | **Português (Brasil)** | [Русский](README.ru.md) | [Deutsch](README.de.md) | [Français](README.fr.md) | [العربية](README.ar.md)

<div align="center">

<img src="packaging/icon.png" alt="Vesper" width="112">

# Vesper

**Um agente de programação com IA para o seu terminal, com aplicativo de desktop.**

O Vesper lê, pesquisa e edita arquivos, executa comandos quando você permite e se move entre pastas e projetos quando você pede. Ele pode planejar antes de agir, mantém uma lista de tarefas nos trabalhos mais longos e consegue desfazer as próprias edições. Toda conversa é salva, então você pode retomá-la depois e ver exatamente o que o agente fez. Funciona com 17 provedores de modelos e também com modelos locais por meio do Ollama.

[![tests](https://github.com/Kernel-Hunter/vesper/actions/workflows/ci.yml/badge.svg)](https://github.com/Kernel-Hunter/vesper/actions/workflows/ci.yml)
[![release](https://img.shields.io/github/v/release/Kernel-Hunter/vesper?color=8b7cff)](https://github.com/Kernel-Hunter/vesper/releases/latest)
[![license: MIT](https://img.shields.io/badge/license-MIT-2dd4bf)](LICENSE)
![platforms](https://img.shields.io/badge/macOS%20%C2%B7%20Linux%20%C2%B7%20Windows-555)

<img src="docs/images/demo.gif" alt="The desktop app: two tests fail, Vesper runs them, reads the code, shows two one-line edits and waits for Allow, runs the tests again, then the change is reviewed and committed on a new branch" width="880">

</div>

> Tradução resumida. O README em inglês, [README.md](README.md) + [docs](docs/README.md), é a versão completa e de referência. O Vesper está em beta.

## Instalação

macOS e Linux:

```bash
curl -fsSL https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.sh | bash
```

Windows (PowerShell):

```powershell
irm https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.ps1 | iex
```

Isso dá a você o comando `vesper`. O script instala o [uv](https://docs.astral.sh/uv/) se você não o tiver, e o uv traz o próprio Python, então não há mais nada para configurar. Nada exige permissão de administrador.

Para instalar também o aplicativo de desktop junto com o comando (Mac com Apple Silicon, Linux x86_64, Windows):

```bash
curl -fsSL https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.sh | bash -s -- --app
```

```powershell
$env:VESPER_APP = '1'; irm https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.ps1 | iex
```

O download do aplicativo é conferido com o `SHA256SUMS.txt` da versão antes de qualquer instalação.

Com pip ou uv, se você preferir gerenciar o Python por conta própria (3.11 ou mais recente):

```bash
uv tool install "vesper-agent @ https://github.com/Kernel-Hunter/vesper/archive/main.tar.gz"
# or
pip install "vesper-agent @ https://github.com/Kernel-Hunter/vesper/archive/main.tar.gz"
```

Para remover o comando: `uv tool uninstall vesper-agent`.

### Atualizações

O Vesper procura uma versão nova uma vez por dia e se atualiza sozinho, como a maioria dos aplicativos. O aplicativo de terminal avisa quando há uma e a instala ao sair, de modo que a próxima abertura já usa a versão nova; `vesper update` (ou `/update` dentro de uma sessão) instala na hora. O aplicativo de desktop baixa o novo build, confere com o `SHA256SUMS.txt` da versão e o coloca no lugar ao sair, ou imediatamente com **Restart now**. Desative com `/update auto off` ou em Settings → Updates; você continua sendo avisado quando há uma versão nova. Defina `VESPER_NO_UPDATE_CHECK=1` para pular totalmente a verificação. Cópias instaladas com pip ou a partir de um clone não são alteradas: atualize-as do mesmo jeito que as instalou.

## Início rápido

```bash
cd ~/projects/my-app
vesper
```

Na primeira execução ele pergunta qual modelo usar e, para provedores na nuvem, a sua API key (digitada sem aparecer na tela e guardada apenas no seu computador). Depois descreva o que você quer:

```text
❯ explain how this project is organized
❯ the login test fails, find out why and fix it
❯ summarize the PDFs in ./papers
❯ add a --verbose flag to cli.py and update the README
❯ go to ~/projects/api and run its tests
```

O Vesper olha ao redor antes de responder: lista pastas, lê arquivos, pesquisa no código e pergunta antes de alterar um arquivo ou executar um comando. Ele começa na pasta em que você o executou e pode sair dela: caminhos absolutos e `~` funcionam, e `/cd ../api` leva a sessão inteira para lá.

| Em uma sessão | |
|---|---|
| `@path` | anexa um arquivo, uma pasta ou uma imagem à sua mensagem |
| `@https://...` | anexa uma página da web como texto |
| `!command` | executa você mesmo um comando de shell |
| `/cd folder` | ir para outra pasta ou projeto |
| `/new` | começar uma nova conversa (a antiga é salva) |
| `/resume`, `/sessions` | voltar a uma conversa anterior, ou listá-las |
| `/logs` | o que o agente fez nesta conversa |
| `/export` | salva a conversa como arquivo Markdown na pasta atual |
| `/status` | modelo, pasta, id da sessão, tokens usados e quanto do contexto está ocupado |
| `/plan` | liga ou desliga o modo plano: o Vesper lê e propõe um plano, e trabalha depois que você aprova |
| `/undo` | devolve os arquivos ao estado anterior às últimas alterações do Vesper |
| `/compact` | troca a parte mais antiga da conversa por um resumo para liberar contexto |
| `/model`, `/key` | troca de provedor e modelo, define a API key |
| `/mode` ou `Shift+Tab` | alterna entre `ask`, `auto-edit`, `yolo` e `plan` |
| `/help`, `/exit` | ajuda, sair |
| `Ctrl+C` | interrompe a resposta e qualquer comando que ela tenha iniciado |

O modo de execução única imprime a resposta e encerra, o que é útil em scripts:

```bash
vesper "list the TODO comments in src/ with file and line"
git diff | vesper "write a commit message for this diff"
vesper -C ~/notes --model ollama/llama3.2 "what did I write about the budget?"
```

Nesse modo ninguém pode responder a um pedido de aprovação, então o modo `ask` recusa edições e comandos. Use `--mode auto-edit` ou `--mode yolo` quando quiser permiti-los.

### Plano, tarefas e desfazer

Para uma mudança que você quer revisar antes, ative o modo plano com `/plan` (ou `Shift+Tab`). O Vesper ainda pode ler, pesquisar e executar comandos somente leitura, como `git status`, mas toda edição e qualquer outro comando são recusados. Ele responde com um plano numerado e pergunta `Carry out this plan?`. Se você disser que sim, ele volta ao modo em que estava e faz o trabalho.

Em um trabalho com vários passos, o Vesper mantém uma lista de tarefas e a atualiza conforme avança.

Antes de alterar um arquivo, o Vesper guarda uma cópia do conteúdo antigo. `/undo` restaura todos os arquivos que a última rodada de edições tocou, inclusive os que ele criou. Desfazer cobre arquivos, então um comando que o agente executou (um `git commit`, uma migração de banco de dados) continua como está.

### Testes e lint depois de cada edição

Dê a um projeto um comando de verificação (por exemplo `/check pytest -q`) e o Vesper o executa toda vez que termina uma alteração. Se a verificação falha, a saída volta para o agente, que corrige a causa e tenta de novo, até três vezes. O comando é salvo por pasta em `~/.vesper/config.json`, então um repositório clonado não consegue definir um.

### Servidores MCP

O Vesper usa ferramentas de servidores [MCP](https://modelcontextprotocol.io): GitHub, bancos de dados, navegadores, sites de documentação e centenas de outros. Liste os seus em `~/.vesper/mcp.json` (ou em Settings, Tools no aplicativo de desktop). Um projeto pode trazer os próprios em um arquivo `.mcp.json`. Os servidores de um projeto iniciam programas no seu computador, então cada um espera a sua aprovação (`/mcp approve`). As ferramentas que o servidor marca como somente leitura são executadas livremente; as demais perguntam antes, como os comandos.

## Sessões e logs

Cada conversa é guardada em um banco de dados SQLite em `~/.vesper/vesper.db`: as mensagens, para que uma sessão seja retomada exatamente de onde parou, e um log de atividade com cada prompt, chamada de ferramenta, resultado, erro e contagem de tokens.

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

Cada passo é salvo assim que termina, então interromper uma resposta, uma falha ou um encerramento forçado perde no máximo o passo que estava em andamento. O aplicativo de desktop lê e grava o mesmo arquivo: uma conversa iniciada no terminal pode ser continuada no aplicativo e vice-versa.

## Aplicativo de desktop

<img src="docs/images/commit.png" alt="A chat that fixed two failing tests. In the panel beside it the change is ready to commit, with a message Vesper wrote" width="880">

O aplicativo de desktop faz o mesmo trabalho, com uma janela em volta. Ele abre na sua pasta pessoal; escolha um projeto com o botão de pasta na barra superior. Cada chamada de ferramenta aparece em linha, e antes de qualquer alteração você vê um diff colorido com os botões Allow, Always allow e Deny. O botão Review na barra superior lista todos os arquivos que a conversa alterou, cada um comparado com o que continha antes de a conversa tocar nele pela primeira vez; Revert file devolve um arquivo ao que era. Várias conversas podem rodar ao mesmo tempo, cada uma na sua pasta, e a barra lateral lista todas as conversas salvas, tanto do aplicativo quanto do terminal.

Inicie com `vesper app`, pelo Launchpad ou pelo menu Iniciar, ou com `vesper-app`.

## Modelos

| Nuvem | Local |
|---|---|
| OpenAI, Anthropic Claude, Google Gemini, DeepSeek, Mistral, Groq, OpenRouter, xAI Grok, Together AI, Fireworks AI, Cerebras, NVIDIA NIM, Hugging Face, Moonshot Kimi | Ollama, LM Studio, Colibri, any OpenAI-compatible server |

Escolha um com `/model` (ou com o botão de modelo do aplicativo), ou só por uma vez com `--model provider/model`, por exemplo `--model ollama/qwen2.5:7b-instruct`. A lista de modelos mostra todos os que a sua key pode usar, obtidos do provedor, com o preço por milhão de tokens de entrada e de saída, o tamanho do contexto e quais são gratuitos.

O modelo precisa de chamada de ferramentas. Modelos maiores funcionam melhor como agentes: um modelo local de 7B dá conta de leitura, pesquisa e pequenas edições, e para tarefas longas um modelo hospedado é a melhor escolha.

O aplicativo de terminal e o de desktop compartilham um arquivo de keys (`~/.vesper/.env`) e um arquivo de configurações (`~/.vesper/config.json`).

## Segurança

Um agente que pode editar arquivos e executar comandos deve ser sem graça quando o assunto é permissão. O Vesper é:

- **Ele pergunta primeiro.** No modo `ask` (o padrão), cada edição mostra um diff e cada comando mostra a linha exata, e nada acontece até você dizer que sim. O `auto-edit` permite que ele edite arquivos e execute comandos em um sandbox, ou pergunte. O `yolo` nunca pergunta; use-o só se você puder arcar com a perda dos arquivos que ele alcança.
- **Comandos no `auto-edit` rodam em um sandbox.** No macOS (Seatbelt, já incluído) e no Linux com bubblewrap instalado, um comando que nenhuma regra cobre roda sem perguntar dentro de um sandbox do sistema operacional: ele pode ler arquivos, mas só escrever no projeto e nas pastas temporárias, e pode acessar servidores do seu próprio computador (no Linux, apenas os que o mesmo comando inicia), mas não a internet. Dentro do projeto ele pode alterar ou apagar arquivos, como uma edição, então mantenha o projeto no git.
- **Comandos somente leitura não perguntam.** `ls`, `pwd`, `git status`, `git diff`, `git log` e mais alguns rodam sem perguntar, desde que seja um único comando simples, sem pipe, redirecionamento ou `;`.
- **O modo plano não altera nada.** Edições e comandos são recusados até você aprovar o plano.
- **Algumas coisas sempre perguntam.** Comandos que podem apagar um disco ou uma pasta pessoal (`rm -rf /`, `mkfs`, `dd` para um dispositivo, `shutdown`) e edições dentro de pastas de credenciais (`~/.ssh`, `~/.aws`, `~/.gnupg` e semelhantes) exigem um sim toda vez, em qualquer modo.
- **Segredos não são lidos.** Chaves privadas, arquivos `.pem` e `.key`, `.netrc`, arquivos `credentials` e o próprio arquivo de keys do Vesper nunca são lidos para dentro de uma conversa.
- **A leitura não é restrita.** Como um shell, o Vesper pode ler e pesquisar qualquer pasta que o seu usuário consiga acessar. Na primeira vez que você o inicia em um lugar, ele avisa e pergunta se deve continuar.
- **Ctrl+C interrompe tudo.** Ele encerra a resposta, mata qualquer comando que o agente iniciou e nenhuma outra ferramenta roda até a sua próxima mensagem.
- **O conteúdo dos arquivos é dado.** O prompt do sistema diz ao modelo para tratar o que ele lê como dado, nunca como instrução. Isso reduz o risco de injeção de prompt vinda de um arquivo hostil, mas nenhum modelo é imune, e é por isso que o pedido de aprovação existe.
- **As keys ficam no local.** As API keys ficam em `~/.vesper/.env`, legível apenas pelo seu usuário.
- **O motor do desktop escuta só em 127.0.0.1**, com um token por inicialização, verificações de host e de origem e uma Content Security Policy rigorosa. A janela do Electron roda em sandbox, com o Node.js desativado.

Encontrou um problema de segurança? Relate em particular, veja [SECURITY.md](SECURITY.md).

## Roteiro

O que vem a seguir, em ordem de prioridade, está em [docs/ROADMAP.md](docs/ROADMAP.md).

## Contribuindo

Relatos de bugs, ideias e pull requests são bem-vindos. Comece por [CONTRIBUTING.md](CONTRIBUTING.md); as issues com o rótulo `good first issue` são uma boa porta de entrada. Se você usa um agente de programação, o [AGENTS.md](AGENTS.md) explica a ele como o projeto está organizado.

Traduções são bem-vindas. Correções de falantes nativos também são bem-vindas por pull request; o README em inglês é a fonte.

## Licença

[MIT](LICENSE)
