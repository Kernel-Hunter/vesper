# Contributing to Vesper

Thanks for helping. Small, focused pull requests get merged fastest.

## Set up

```bash
git clone https://github.com/Kernel-Hunter/vesper.git && cd vesper
uv venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
uv pip install -e ".[dev]"
pytest -q
```

The tests run offline with fake models, so you need no API key. If you touch the
interface, also run:

```bash
npm --prefix apps/web install
npm --prefix apps/web run typecheck && npm --prefix apps/web test && npm --prefix apps/web run build
```

Commit the rebuilt `src/vesper/web/` together with your change; CI checks that it matches.

## Where things are

[AGENTS.md](AGENTS.md) has the map of the code and the rules the project follows. The short
version:

- Folder tools and their safety checks: `src/vesper/workspace.py`. Any new tool that writes or
  runs something must go through `_gate`, and any path must go through `resolve`.
- The agent loop: `src/vesper/coder.py`. The terminal app (`tui.py`) and the desktop engine
  (`server.py`) both draw its events, so a new event type needs both.
- A new model provider goes in `src/vesper/providers.py` only.

## Pull requests

1. One change per branch and per pull request.
2. Add or update a test for what you changed.
3. Describe what you changed and how you checked it. Screenshots help for UI changes.

## Translations

Translations of the README are welcome. Corrections from native speakers are welcome as pull requests; the English `README.md` is the source.

## Reporting bugs

Open an issue with what you ran, what you expected and what happened. Include
`vesper --version`, your operating system and the model provider. Leave API keys out of logs.

Security problems go through [SECURITY.md](SECURITY.md), not public issues.

## AI assistance

You may use AI tools, but you must say so. Every pull request has an "AI assistance" section in its description, and you must fill it in:

- Say whether AI tools helped with the pull request.
- If they did, name the tool and model, and say what it did (code, tests, text, review).
- Confirm that you read and understand every line, and that you ran the tests yourself.

You stay responsible for the change. Be ready to explain any line in review. A pull request that leaves the section out, leaves it unfilled or answers it untruthfully will be closed without review. An automated check on each pull request flags a missing or unfilled section.

The same applies to issues and comments: say when text was written by an AI tool and you have not checked it.
