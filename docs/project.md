# Working on a project

What Vesper does around your code: checks, memory, documents and the web.

## Tests and lint after every edit

Give a project a check command and Vesper runs it each time it finishes a change:

```text
/check pytest -q        # or npm test, cargo test, go test ./..., ruff check .
/check                  # show the command, or a suggestion from the project's files
/check off
```

If the check fails, its output goes back to the agent, which fixes the cause and tries
again, up to three times. Answers that change no files skip the check. In the desktop app
the panel beside the chat has the same setting under Checks, with a one-click suggestion. The command is
saved for the folder in `~/.vesper/config.json`, so a cloned repository cannot set one.

## Type errors right after an edit

When the agent writes or edits a file, Vesper asks the language server for that file what is
wrong with it and adds the errors the edit introduced to the result, so the agent sees a wrong
argument or a broken import at once. It uses the servers you already have: basedpyright or
pyright for Python, TypeScript 7's own server or typescript-language-server for TypeScript
and JavaScript, gopls for Go and
clangd for C and C++, found on your PATH or in the project's `.venv` or `node_modules`.
Nothing is installed for you. Errors that were in the file before the edit are left out, and
a slow or missing server adds nothing. `/diagnostics` shows which servers it found;
`/diagnostics off` turns it off.

## A second look before it finishes

Type `/review on` and, after any answer that changed files, a helper reads the diff next to
your request before Vesper says it is done. If the helper finds a real problem (a missed part
of the request, a bug, a broken test), Vesper fixes it first. It runs once per answer and
costs one extra helper call. `/review off` turns it off.

## A map of the project

Each conversation starts with a short map of the project: the files that most other files
use, with their top-level classes and functions (about 1,500 tokens, built in milliseconds).
The agent knows where things are before it searches, much like Aider's repo map. Put
`"repo_map": false` in `~/.vesper/config.json` to leave it out.

## Memory

Vesper keeps notes between conversations. When you state a lasting preference ("always use
tabs") or it learns something worth keeping about the project (how its tests run, where the
config lives), it saves a note with its `remember` tool, asking first like any edit. You can
also just say "remember that ...". Notes about the project stay with that project (a git
worktree shares its checkout's notes); notes about you apply everywhere. Every new
conversation starts with them. They are plain Markdown files in `~/.vesper/memory/`, outside
the project, so they never land in a commit. `/memory` lists them and `/memory forget N`
removes one.

## Helpers for big searches

The agent can hand a question to a helper: a second agent with a fresh context that can read,
search and browse the web but not change anything. Only the helper's findings come back, so a
search through fifty files costs the conversation a few lines instead of the files. Several
helpers run at the same time (up to four), each one's steps show live under its line, and
what they spend is counted in the answer's tokens and cost. Stopping the answer stops them too.
You don't turn this on; the agent uses helpers when a question is broad, or when you ask it to.

## Documents

`read_file` reads more than code and text. Word (`.docx`), PowerPoint (`.pptx`), Excel
(`.xlsx`), OpenDocument (`.odt`, `.ods`, `.odp`), EPUB and RTF files are turned into plain
text with headings, lists, tables, slides and sheets kept, using only the Python standard
library. Old Word `.doc` files are converted with macOS's `textutil`. Old `.xls` and `.ppt`
files and Apple iWork files need to be saved in a newer format first; Vesper says so
instead of guessing. Long documents are read a page at a time, like long code files.

## The web

`web_fetch` reads a page as plain text and `web_search` looks things up, for documentation,
an error message or anything else that is not on your computer. In `ask` mode Vesper asks
before it reads a site for the first time. Search works without a key through DuckDuckGo,
which sometimes asks automated clients for a human check; Vesper does not try to get around
that. For reliable search put a `LANGSEARCH_API_KEY`, `BRAVE_API_KEY` or `TAVILY_API_KEY` in
`~/.vesper/.env`.

## A browser for web apps

When a Chrome-family browser is installed (Chrome, Chromium, Edge, Brave, or one that
Playwright downloaded), Vesper gets a `browser` tool. It opens a page in a headless window
with a fresh profile, reads the page's text with its buttons, links and fields numbered,
clicks and types by number, goes back, and takes a screenshot that models which read images
see, to check a layout. Each result lists uncaught errors, console
errors and failed requests, so Vesper can start your dev server, try the page and fix what
breaks. It asks before it opens a site for the first time, does not click or type in `plan`
mode, and closes the browser after five idle minutes. It is tested on macOS and Linux; on
Windows it may not start yet. Set `VESPER_BROWSER` to pick a
browser binary.
