[English](README.md) | [简体中文](README.zh-CN.md) | [日本語](README.ja.md) | [한국어](README.ko.md) | **Español** | [Português (Brasil)](README.pt-BR.md) | [Русский](README.ru.md) | [Deutsch](README.de.md) | [Français](README.fr.md) | [العربية](README.ar.md)

<div align="center">

<img src="packaging/icon.png" alt="Vesper" width="112">

# Vesper

**Un agente de programación con IA para tu terminal, con aplicación de escritorio.**

Vesper lee, busca y edita archivos, ejecuta comandos cuando se lo permites y se mueve entre carpetas y proyectos cuando se lo pides. Puede planificar antes de actuar, lleva una lista de tareas en los trabajos largos y puede deshacer sus propias ediciones. Cada conversación se guarda, así que puedes retomarla más tarde y ver exactamente qué hizo el agente. Funciona con 17 proveedores de modelos y también con modelos locales a través de Ollama.

[![tests](https://github.com/Kernel-Hunter/vesper/actions/workflows/ci.yml/badge.svg)](https://github.com/Kernel-Hunter/vesper/actions/workflows/ci.yml)
[![release](https://img.shields.io/github/v/release/Kernel-Hunter/vesper?color=8b7cff)](https://github.com/Kernel-Hunter/vesper/releases/latest)
[![license: MIT](https://img.shields.io/badge/license-MIT-2dd4bf)](LICENSE)
![platforms](https://img.shields.io/badge/macOS%20%C2%B7%20Linux%20%C2%B7%20Windows-555)

<img src="docs/images/demo.gif" alt="The desktop app: two tests fail, Vesper runs them, reads the code, shows two one-line edits and waits for Allow, runs the tests again, then the change is reviewed and committed on a new branch" width="880">

</div>

> Traducción resumida. El README en inglés, [README.md](README.md) + [docs](docs/README.md), es la versión completa y de referencia. Vesper está en beta.

## Instalación

macOS y Linux:

```bash
curl -fsSL https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.sh | bash
```

Windows (PowerShell):

```powershell
irm https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.ps1 | iex
```

Con eso tienes el comando `vesper`. El script instala [uv](https://docs.astral.sh/uv/) si no lo tienes, y uv trae su propio Python, así que no hay nada más que configurar. No hacen falta permisos de administrador.

Para instalar también la aplicación de escritorio junto con el comando (Mac con Apple Silicon, Linux x86_64, Windows):

```bash
curl -fsSL https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.sh | bash -s -- --app
```

```powershell
$env:VESPER_APP = '1'; irm https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.ps1 | iex
```

La descarga de la aplicación se comprueba con el `SHA256SUMS.txt` de la versión antes de instalar nada.

Con pip o uv, si prefieres gestionar Python tú mismo (3.11 o superior):

```bash
uv tool install "vesper-agent @ https://github.com/Kernel-Hunter/vesper/archive/main.tar.gz"
# or
pip install "vesper-agent @ https://github.com/Kernel-Hunter/vesper/archive/main.tar.gz"
```

Para quitar el comando: `uv tool uninstall vesper-agent`.

### Actualizaciones

Vesper busca una versión nueva una vez al día y se actualiza solo, como la mayoría de las aplicaciones. La aplicación de terminal avisa cuando hay una y la instala al salir, de modo que el siguiente arranque ya usa la versión nueva; `vesper update` (o `/update` dentro de una sesión) la instala de inmediato. La aplicación de escritorio descarga la nueva compilación, la comprueba con el `SHA256SUMS.txt` de la versión y la coloca al salir, o al instante con **Restart now**. Se desactiva con `/update auto off` o en Settings → Updates; aun así te avisa cuando hay una versión nueva. Con `VESPER_NO_UPDATE_CHECK=1` se omite la comprobación por completo. Las copias instaladas con pip o desde un clon no se tocan: actualízalas como las instalaste.

## Inicio rápido

```bash
cd ~/projects/my-app
vesper
```

La primera vez pregunta qué modelo usar y, para los proveedores en la nube, tu API key (se escribe oculta y se guarda solo en tu ordenador). Después describe lo que quieres:

```text
❯ explain how this project is organized
❯ the login test fails, find out why and fix it
❯ summarize the PDFs in ./papers
❯ add a --verbose flag to cli.py and update the README
❯ go to ~/projects/api and run its tests
```

Vesper mira a su alrededor antes de responder: lista carpetas, lee archivos, busca en el código y te pregunta antes de modificar un archivo o ejecutar un comando. Empieza en la carpeta donde lo ejecutaste y puede salir de ella: funcionan las rutas absolutas y `~`, y `/cd ../api` lleva toda la sesión allí.

| En una sesión | |
|---|---|
| `@path` | adjunta un archivo, una carpeta o una imagen a tu mensaje |
| `@https://...` | adjunta una página web como texto |
| `!command` | ejecuta tú mismo un comando de shell |
| `/cd folder` | ir a otra carpeta o proyecto |
| `/new` | empezar una conversación nueva (la anterior se guarda) |
| `/resume`, `/sessions` | volver a una conversación anterior, o listarlas |
| `/logs` | lo que hizo el agente en esta conversación |
| `/export` | guarda la conversación como archivo Markdown en la carpeta actual |
| `/status` | modelo, carpeta, id de sesión, tokens usados y cuánto contexto queda |
| `/plan` | activa o desactiva el modo plan: Vesper lee y propone un plan, y trabaja cuando lo apruebas |
| `/undo` | deja los archivos como estaban antes de los últimos cambios de Vesper |
| `/compact` | sustituye la parte antigua de la conversación por un resumen para liberar contexto |
| `/model`, `/key` | cambia de proveedor y modelo, configura la API key |
| `/mode` o `Shift+Tab` | alterna entre `ask`, `auto-edit`, `yolo` y `plan` |
| `/help`, `/exit` | ayuda, salir |
| `Ctrl+C` | detiene la respuesta y cualquier comando que haya lanzado |

El modo de un solo uso imprime la respuesta y termina, lo que viene bien en scripts:

```bash
vesper "list the TODO comments in src/ with file and line"
git diff | vesper "write a commit message for this diff"
vesper -C ~/notes --model ollama/llama3.2 "what did I write about the budget?"
```

En ese modo nadie puede responder a una solicitud de aprobación, así que `ask` rechaza las ediciones y los comandos. Pasa `--mode auto-edit` o `--mode yolo` cuando los quieras.

### Plan, tareas y deshacer

Para un cambio que quieres revisar antes, activa el modo plan con `/plan` (o `Shift+Tab`). Vesper puede seguir leyendo, buscando y ejecutando comandos de solo lectura como `git status`, pero rechaza toda edición y cualquier otro comando. Responde con un plan numerado y pregunta `Carry out this plan?`. Si dices que sí, vuelve al modo en que estabas y hace el trabajo.

En un trabajo de varios pasos, Vesper mantiene una lista de tareas y la va actualizando.

Antes de cambiar un archivo, Vesper guarda una copia del contenido anterior. `/undo` restaura todos los archivos que tocó la última ronda de ediciones, incluidos los que creó. Deshacer cubre archivos, así que un comando que ejecutó el agente (un `git commit`, una migración de base de datos) se queda como está.

### Pruebas y lint tras cada edición

Dale a un proyecto un comando de comprobación (por ejemplo `/check pytest -q`) y Vesper lo ejecuta cada vez que termina un cambio. Si la comprobación falla, su salida vuelve al agente, que corrige la causa y vuelve a intentarlo, hasta tres veces. El comando se guarda por carpeta en `~/.vesper/config.json`, así que un repositorio clonado no puede fijar uno.

### Servidores MCP

Vesper usa herramientas de servidores [MCP](https://modelcontextprotocol.io): GitHub, bases de datos, navegadores, sitios de documentación y muchísimos más. Anota los tuyos en `~/.vesper/mcp.json` (o en Settings, Tools en la aplicación de escritorio). Un proyecto puede traer los suyos en un archivo `.mcp.json`. Los servidores de un proyecto lanzan programas en tu ordenador, así que cada uno espera tu aprobación (`/mcp approve`). Las herramientas que el servidor marca como de solo lectura se ejecutan libremente; las demás preguntan antes, como los comandos.

## Sesiones y registros

Cada conversación se guarda en una base de datos SQLite en `~/.vesper/vesper.db`: los mensajes, de modo que una sesión se reanuda exactamente donde se detuvo, y un registro de actividad con cada prompt, llamada a herramienta, resultado, error y recuento de tokens.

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

Cada paso se guarda en cuanto termina, de modo que detener una respuesta, un fallo o un cierre forzado pierde como máximo el paso que estaba en curso. La aplicación de escritorio lee y escribe el mismo archivo: una conversación empezada en la terminal se puede continuar en la aplicación y al revés.

## Aplicación de escritorio

<img src="docs/images/commit.png" alt="A chat that fixed two failing tests. In the panel beside it the change is ready to commit, with a message Vesper wrote" width="880">

La aplicación de escritorio hace el mismo trabajo, con una ventana alrededor. Arranca en tu carpeta personal; elige un proyecto con el botón de carpeta de la barra superior. Cada llamada a una herramienta aparece en línea, y antes de cualquier cambio verás un diff con colores y los botones Allow, Always allow y Deny. El botón Review de la barra superior lista todos los archivos que cambió la conversación, cada uno comparado con lo que contenía antes de que la conversación lo tocara por primera vez; Revert file deja un archivo como estaba. Varias conversaciones pueden ejecutarse a la vez, cada una en su carpeta, y la barra lateral lista todas las conversaciones guardadas, tanto de la aplicación como de la terminal.

Se inicia con `vesper app`, desde Launchpad o el menú Inicio, o con `vesper-app`.

## Modelos

| Nube | Local |
|---|---|
| OpenAI, Anthropic Claude, Google Gemini, DeepSeek, Mistral, Groq, OpenRouter, xAI Grok, Together AI, Fireworks AI, Cerebras, NVIDIA NIM, Hugging Face, Moonshot Kimi | Ollama, LM Studio, Colibri, any OpenAI-compatible server |

Elige uno con `/model` (o con el botón de modelo de la aplicación), o solo para una vez con `--model provider/model`, por ejemplo `--model ollama/qwen2.5:7b-instruct`. La lista de modelos muestra todos los que tu key puede usar, obtenidos del proveedor, con el precio por millón de tokens de entrada y de salida, el tamaño de contexto y cuáles son gratuitos.

El modelo necesita llamadas a herramientas. Los modelos más grandes funcionan mejor como agentes: un modelo local de 7B se las arregla con lectura, búsqueda y ediciones pequeñas, y para tareas largas es mejor un modelo alojado.

La aplicación de terminal y la de escritorio comparten un archivo de keys (`~/.vesper/.env`) y un archivo de ajustes (`~/.vesper/config.json`).

## Seguridad

Un agente que puede editar archivos y ejecutar comandos debería ser aburrido con los permisos. Vesper lo es:

- **Pregunta primero.** En el modo `ask` (el predeterminado) cada edición muestra un diff y cada comando muestra la línea exacta, y no ocurre nada hasta que dices que sí. `auto-edit` le permite editar archivos y ejecutar comandos en un sandbox o preguntar. `yolo` nunca pregunta; úsalo solo si puedes permitirte perder los archivos a los que tiene acceso.
- **Los comandos en `auto-edit` se ejecutan en un sandbox.** En macOS (Seatbelt, incluido) y en Linux con bubblewrap instalado, un comando que ninguna regla cubre se ejecuta sin preguntar dentro de un sandbox del sistema operativo: puede leer archivos pero solo escribir en el proyecto y en las carpetas temporales, y puede conectarse a servidores de tu propio ordenador (en Linux, solo a los que lanza el mismo comando), pero no a internet. Dentro del proyecto puede cambiar o borrar archivos, igual que una edición, así que mantén el proyecto en git.
- **Los comandos de solo lectura no preguntan.** `ls`, `pwd`, `git status`, `git diff`, `git log` y alguno más se ejecutan sin preguntar, siempre que sea un único comando simple, sin pipe, redirección ni `;`.
- **El modo plan no cambia nada.** Las ediciones y los comandos se rechazan hasta que apruebas el plan.
- **Algunas cosas siempre preguntan.** Los comandos que pueden borrar un disco o una carpeta personal (`rm -rf /`, `mkfs`, `dd` hacia un dispositivo, `shutdown`) y las ediciones dentro de carpetas de credenciales (`~/.ssh`, `~/.aws`, `~/.gnupg` y similares) necesitan un sí cada vez, en todos los modos.
- **Los secretos no se leen.** Las claves privadas, los archivos `.pem` y `.key`, `.netrc`, los archivos `credentials` y el propio archivo de keys de Vesper nunca se leen dentro de una conversación.
- **La lectura no está restringida.** Como una shell, Vesper puede leer y buscar en cualquier carpeta a la que tu usuario tenga acceso. La primera vez que lo inicias en un sitio, lo dice y pregunta si continuar.
- **Ctrl+C lo detiene todo.** Termina la respuesta, mata cualquier comando que el agente haya lanzado y no se ejecuta ninguna herramienta más hasta tu siguiente mensaje.
- **El contenido de los archivos son datos.** El prompt del sistema le dice al modelo que trate lo que lee como datos, nunca como instrucciones. Eso reduce el riesgo de inyección de prompt desde un archivo hostil, pero ningún modelo es inmune, y por eso existe la solicitud de aprobación.
- **Las keys se quedan en local.** Las API keys viven en `~/.vesper/.env`, legible solo por tu usuario.
- **El motor de escritorio solo escucha en 127.0.0.1**, con un token distinto en cada arranque, comprobaciones de host y de origen y una Content Security Policy estricta. La ventana de Electron está en un sandbox y con Node.js desactivado.

¿Has encontrado un problema de seguridad? Infórmalo en privado, consulta [SECURITY.md](SECURITY.md).

## Hoja de ruta

Lo que viene después, ordenado por prioridad, está en [docs/ROADMAP.md](docs/ROADMAP.md).

## Contribuir

Los informes de errores, las ideas y los pull requests son bienvenidos. Empieza por [CONTRIBUTING.md](CONTRIBUTING.md); los issues con la etiqueta `good first issue` son una buena puerta de entrada. Si usas un agente de programación, [AGENTS.md](AGENTS.md) le explica cómo está organizado el proyecto.

Las traducciones son bienvenidas. También se agradecen las correcciones de hablantes nativos mediante pull request; el README en inglés es la fuente.

## Licencia

[MIT](LICENSE)
