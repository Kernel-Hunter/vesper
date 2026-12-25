[English](README.md) | [简体中文](README.zh-CN.md) | [日本語](README.ja.md) | [한국어](README.ko.md) | [Español](README.es.md) | [Português (Brasil)](README.pt-BR.md) | [Русский](README.ru.md) | [Deutsch](README.de.md) | **Français** | [العربية](README.ar.md)

<div align="center">

<img src="packaging/icon.png" alt="Vesper" width="112">

# Vesper

**Un agent de programmation IA pour votre terminal, avec une application de bureau.**

Vesper lit, recherche et modifie des fichiers, exécute des commandes quand vous l'y autorisez, et passe d'un dossier ou d'un projet à l'autre quand vous le demandez. Il peut planifier avant d'agir, tient une liste de tâches pour les travaux plus longs et peut annuler ses propres modifications. Chaque conversation est enregistrée : vous pouvez la reprendre plus tard et voir exactement ce que l'agent a fait. Il fonctionne avec 17 fournisseurs de modèles, et aussi avec des modèles locaux via Ollama.

[![tests](https://github.com/Kernel-Hunter/vesper/actions/workflows/ci.yml/badge.svg)](https://github.com/Kernel-Hunter/vesper/actions/workflows/ci.yml)
[![release](https://img.shields.io/github/v/release/Kernel-Hunter/vesper?color=8b7cff)](https://github.com/Kernel-Hunter/vesper/releases/latest)
[![license: MIT](https://img.shields.io/badge/license-MIT-2dd4bf)](LICENSE)
![platforms](https://img.shields.io/badge/macOS%20%C2%B7%20Linux%20%C2%B7%20Windows-555)

<img src="docs/images/demo.gif" alt="The desktop app: two tests fail, Vesper runs them, reads the code, shows two one-line edits and waits for Allow, runs the tests again, then the change is reviewed and committed on a new branch" width="880">

</div>

> Traduction condensée. Le README en anglais, [README.md](README.md) + [docs](docs/README.md), est la version complète et de référence. Vesper est en beta.

## Installation

macOS et Linux :

```bash
curl -fsSL https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.sh | bash
```

Windows (PowerShell) :

```powershell
irm https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.ps1 | iex
```

Vous disposez alors de la commande `vesper`. Le script installe [uv](https://docs.astral.sh/uv/) s'il manque, et uv apporte son propre Python : il n'y a rien d'autre à configurer. Aucun droit d'administrateur n'est nécessaire.

Pour installer aussi l'application de bureau avec la commande (Mac Apple Silicon, Linux x86_64, Windows) :

```bash
curl -fsSL https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.sh | bash -s -- --app
```

```powershell
$env:VESPER_APP = '1'; irm https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.ps1 | iex
```

Le téléchargement de l'application est vérifié avec le fichier `SHA256SUMS.txt` de la version avant toute installation.

Avec pip ou uv, si vous préférez gérer Python vous-même (3.11 ou plus récent) :

```bash
uv tool install "vesper-agent @ https://github.com/Kernel-Hunter/vesper/archive/main.tar.gz"
# or
pip install "vesper-agent @ https://github.com/Kernel-Hunter/vesper/archive/main.tar.gz"
```

Pour supprimer la commande : `uv tool uninstall vesper-agent`.

### Mises à jour

Vesper cherche une nouvelle version une fois par jour et se met à jour tout seul, comme la plupart des applications. L'application de terminal vous prévient quand une version est disponible et l'installe à la fermeture, de sorte que le prochain lancement utilise la nouvelle version ; `vesper update` (ou `/update` dans une session) l'installe tout de suite. L'application de bureau télécharge la nouvelle version, la vérifie avec le `SHA256SUMS.txt` de la version et la met en place à la fermeture, ou immédiatement avec **Restart now**. Vous pouvez le désactiver avec `/update auto off` ou dans Settings → Updates ; vous êtes quand même prévenu quand une nouvelle version sort. Définissez `VESPER_NO_UPDATE_CHECK=1` pour ignorer complètement la vérification. Les copies installées avec pip ou depuis un clone ne sont pas touchées : mettez-les à jour comme vous les avez installées.

## Démarrage rapide

```bash
cd ~/projects/my-app
vesper
```

Au premier lancement, Vesper demande quel modèle utiliser et, pour les fournisseurs cloud, votre API key (saisie masquée et conservée uniquement sur votre ordinateur). Décrivez ensuite ce que vous voulez :

```text
❯ explain how this project is organized
❯ the login test fails, find out why and fix it
❯ summarize the PDFs in ./papers
❯ add a --verbose flag to cli.py and update the README
❯ go to ~/projects/api and run its tests
```

Vesper regarde autour de lui avant de répondre : il liste des dossiers, lit des fichiers, cherche dans le code, et vous demande avant de modifier un fichier ou d'exécuter une commande. Il démarre dans le dossier où vous l'avez lancé et peut en sortir : les chemins absolus et `~` fonctionnent, et `/cd ../api` déplace toute la session là-bas.

| Dans une session | |
|---|---|
| `@path` | joindre un fichier, un dossier ou une image à votre message |
| `@https://...` | joindre une page web sous forme de texte |
| `!command` | exécuter vous-même une commande shell |
| `/cd folder` | aller dans un autre dossier ou projet |
| `/new` | démarrer une nouvelle conversation (l'ancienne est enregistrée) |
| `/resume`, `/sessions` | revenir à une conversation précédente, ou les lister |
| `/logs` | ce que l'agent a fait dans cette conversation |
| `/export` | enregistrer la conversation dans un fichier Markdown du dossier courant |
| `/status` | modèle, dossier, id de session, tokens utilisés et taux de remplissage du contexte |
| `/plan` | activer ou désactiver le mode plan : Vesper lit et propose un plan, et ne travaille qu'après votre accord |
| `/undo` | remettre les fichiers dans l'état d'avant les dernières modifications de Vesper |
| `/compact` | remplacer la partie ancienne de la conversation par un résumé pour libérer du contexte |
| `/model`, `/key` | changer de fournisseur et de modèle, définir l'API key |
| `/mode` ou `Shift+Tab` | passer cycliquement de `ask` à `auto-edit`, `yolo`, `plan` |
| `/help`, `/exit` | aide, quitter |
| `Ctrl+C` | arrêter la réponse et toute commande qu'elle a lancée |

Le mode à usage unique affiche la réponse puis se termine, ce qui est pratique dans des scripts :

```bash
vesper "list the TODO comments in src/ with file and line"
git diff | vesper "write a commit message for this diff"
vesper -C ~/notes --model ollama/llama3.2 "what did I write about the budget?"
```

Dans ce mode, personne ne peut répondre à une demande d'approbation : le mode `ask` y refuse donc les modifications et les commandes. Ajoutez `--mode auto-edit` ou `--mode yolo` si vous les voulez.

### Plan, tâches et annulation

Pour une modification que vous voulez d'abord relire, activez le mode plan avec `/plan` (ou `Shift+Tab`). Vesper peut toujours lire, chercher et exécuter des commandes en lecture seule comme `git status`, mais toute modification et toute autre commande sont refusées. Il répond par un plan numéroté et demande `Carry out this plan?`. Si vous acceptez, il revient au mode précédent et fait le travail.

Pour un travail en plusieurs étapes, Vesper tient une liste de tâches et la met à jour au fil de l'eau.

Avant de modifier un fichier, Vesper garde une copie de l'ancien contenu. `/undo` remet tous les fichiers touchés par le dernier tour de modifications, y compris ceux qu'il a créés. L'annulation couvre les fichiers : une commande exécutée par l'agent (un `git commit`, une migration de base de données) reste donc en l'état.

### Tests et lint après chaque modification

Donnez une commande de vérification à un projet (par exemple `/check pytest -q`) et Vesper l'exécute à chaque fois qu'il termine une modification. Si la vérification échoue, sa sortie retourne à l'agent, qui corrige la cause et réessaie, jusqu'à trois fois. La commande est enregistrée par dossier dans `~/.vesper/config.json` : un dépôt cloné ne peut donc pas en imposer une.

### Serveurs MCP

Vesper utilise les outils de serveurs [MCP](https://modelcontextprotocol.io) : GitHub, bases de données, navigateurs, sites de documentation et des centaines d'autres. Listez les vôtres dans `~/.vesper/mcp.json` (ou dans Settings, Tools de l'application de bureau). Un projet peut apporter les siens dans un fichier `.mcp.json`. Les serveurs d'un projet lancent des programmes sur votre ordinateur : chacun attend donc votre approbation (`/mcp approve`). Les outils que le serveur déclare en lecture seule s'exécutent librement ; les autres demandent d'abord, comme les commandes.

## Sessions et journaux

Chaque conversation est stockée dans une base SQLite, `~/.vesper/vesper.db` : les messages, pour qu'une session reprenne exactement là où elle s'était arrêtée, et un journal d'activité avec chaque prompt, appel d'outil, résultat, erreur et nombre de tokens.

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

Chaque étape est enregistrée dès qu'elle se termine : arrêter une réponse, un plantage ou une fermeture forcée fait perdre au plus l'étape en cours. L'application de bureau lit et écrit le même fichier : une conversation commencée dans le terminal peut être poursuivie dans l'application, et inversement.

## Application de bureau

<img src="docs/images/commit.png" alt="A chat that fixed two failing tests. In the panel beside it the change is ready to commit, with a message Vesper wrote" width="880">

L'application de bureau fait le même travail, avec une fenêtre autour. Elle démarre dans votre dossier personnel ; choisissez un projet avec le bouton de dossier de la barre du haut. Chaque appel d'outil s'affiche en ligne, et avant toute modification vous voyez un diff en couleurs avec les boutons Allow, Always allow et Deny. Le bouton Review de la barre du haut liste tous les fichiers modifiés par la conversation, chacun comparé à son contenu avant que la conversation n'y touche pour la première fois ; Revert file remet un fichier comme il était. Plusieurs conversations peuvent tourner en même temps, chacune dans son dossier, et la barre latérale liste toutes les conversations enregistrées, celles de l'application comme celles du terminal.

Lancez-la avec `vesper app`, depuis Launchpad ou le menu Démarrer, ou avec `vesper-app`.

## Modèles

| Cloud | Local |
|---|---|
| OpenAI, Anthropic Claude, Google Gemini, DeepSeek, Mistral, Groq, OpenRouter, xAI Grok, Together AI, Fireworks AI, Cerebras, NVIDIA NIM, Hugging Face, Moonshot Kimi | Ollama, LM Studio, Colibri, any OpenAI-compatible server |

Choisissez-en un avec `/model` (ou avec le bouton de modèle de l'application), ou pour une seule fois avec `--model provider/model`, par exemple `--model ollama/qwen2.5:7b-instruct`. La liste des modèles montre tous ceux que votre key peut utiliser, récupérés auprès du fournisseur, avec le prix par million de tokens en entrée et en sortie, la taille du contexte et les modèles gratuits.

Le modèle doit gérer l'appel d'outils. Les modèles plus grands font de meilleurs agents : un modèle local de 7B se débrouille pour lire, chercher et faire de petites modifications, et un modèle hébergé est plus indiqué pour les longues tâches.

L'application de terminal et l'application de bureau partagent un fichier de keys (`~/.vesper/.env`) et un fichier de réglages (`~/.vesper/config.json`).

## Sécurité

Un agent qui peut modifier des fichiers et exécuter des commandes doit être ennuyeux en matière de permissions. Vesper l'est :

- **Il demande d'abord.** En mode `ask` (le mode par défaut), chaque modification affiche un diff et chaque commande affiche la ligne exacte, et rien ne se passe tant que vous n'avez pas dit oui. `auto-edit` lui permet de modifier des fichiers et d'exécuter des commandes dans un bac à sable, ou de demander. `yolo` ne demande jamais ; ne l'utilisez que si vous pouvez vous permettre de perdre les fichiers qu'il peut atteindre.
- **Les commandes en `auto-edit` s'exécutent dans un bac à sable.** Sur macOS (Seatbelt, intégré) et sur Linux avec bubblewrap installé, une commande qu'aucune règle ne couvre s'exécute sans question dans un bac à sable du système : elle peut lire des fichiers mais n'écrire que dans le projet et les dossiers temporaires, et peut joindre des serveurs de votre propre ordinateur (sur Linux, seulement ceux que la même commande démarre), mais pas Internet. Dans le projet, elle peut modifier ou supprimer des fichiers, comme une modification, alors gardez le projet dans git.
- **Les commandes en lecture seule ne demandent rien.** `ls`, `pwd`, `git status`, `git diff`, `git log` et quelques autres s'exécutent sans question, tant qu'il s'agit d'une seule commande simple, sans pipe, redirection ni `;`.
- **Le mode plan ne change rien.** Les modifications et les commandes sont refusées tant que vous n'avez pas approuvé le plan.
- **Certaines choses demandent toujours.** Les commandes qui peuvent effacer un disque ou un dossier personnel (`rm -rf /`, `mkfs`, `dd` vers un périphérique, `shutdown`) et les modifications dans les dossiers d'identifiants (`~/.ssh`, `~/.aws`, `~/.gnupg` et similaires) exigent un oui à chaque fois, dans tous les modes.
- **Les secrets ne sont pas lus.** Les clés privées, les fichiers `.pem` et `.key`, `.netrc`, les fichiers `credentials` et le fichier de keys propre à Vesper ne sont jamais lus dans une conversation.
- **La lecture n'est pas restreinte.** Comme un shell, Vesper peut lire et chercher dans tout dossier accessible à votre utilisateur. La première fois que vous le lancez quelque part, il le dit et demande s'il doit continuer.
- **Ctrl+C arrête tout.** Il met fin à la réponse, tue toute commande lancée par l'agent, et plus aucun outil ne s'exécute avant votre prochain message.
- **Le contenu des fichiers, ce sont des données.** Le prompt système demande au modèle de traiter ce qu'il lit comme des données, jamais comme des instructions. Cela réduit le risque d'injection de prompt depuis un fichier hostile, mais aucun modèle n'y est immunisé, et c'est pourquoi la demande d'approbation existe.
- **Les keys restent en local.** Les API keys sont dans `~/.vesper/.env`, lisible uniquement par votre utilisateur.
- **Le moteur de l'application de bureau n'écoute que sur 127.0.0.1**, avec un token par lancement, des vérifications d'hôte et d'origine et une Content Security Policy stricte. La fenêtre Electron est isolée dans un bac à sable, avec Node.js désactivé.

Vous avez trouvé un problème de sécurité ? Signalez-le en privé, voir [SECURITY.md](SECURITY.md).

## Feuille de route

La suite, classée par priorité, se trouve dans [docs/ROADMAP.md](docs/ROADMAP.md).

## Contribuer

Les rapports de bugs, les idées et les pull requests sont les bienvenus. Commencez par [CONTRIBUTING.md](CONTRIBUTING.md) ; les issues portant le label `good first issue` sont une bonne porte d'entrée. Si vous utilisez un agent de programmation, [AGENTS.md](AGENTS.md) lui explique comment le projet est organisé.

Les traductions sont les bienvenues. Les corrections de locuteurs natifs le sont aussi, par pull request ; le README en anglais est la source.

## Licence

[MIT](LICENSE)
