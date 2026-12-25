# Agents, plugins and tools

Everything you can add to Vesper. What was made for Claude Code works here too.

## Your own agents

An agent is a helper with instructions and tools of your choice, kept in a Markdown file:

```markdown
---
name: test-writer
description: Writes missing tests. Use it after a feature is finished.
tools: Read, Edit, Write, Bash(npm test:*)
---
Read the code first. Write small tests, run them, and report what they found.
```

Put it in `.vesper/agents/` of a project or in `~/.vesper/agents/`, or fill in the form in Settings,
Your agents. Agents made for Claude Code work as they are: Vesper also reads `.claude/agents/` in the
project and in your home folder, and the agents of installed plugins.

Vesper hands an agent a task when its description fits, or when you name it: `@test-writer cover the
parser`. Agents work in the mode of the chat and ask before the same steps, and the question says which
agent is asking. Several can work at once; their changes are made one at a time, and one Undo takes back
the whole answer. `/agents` lists them, and `/agents off NAME` puts one aside.

- `tools` limits an agent. Without that line it may edit files and run commands. `Bash(npm test:*)`
  allows that command with anything behind it, plus commands that only read. A limit Vesper cannot hold,
  such as `Edit(docs/**)`, leaves the tool out.
- `disallowedTools` takes tools away, and `maxTurns` limits the model calls for one task (50 by default).
- An agent uses the model of the chat. MCP tools, the headless browser and starting other agents are not
  available to it.

## Your own commands and skills

A Markdown file in `.vesper/commands/` (or `.claude/commands/`, so existing projects work
as they are) becomes a slash command named after the file. `$ARGUMENTS` is what you type
after it, `$1` and `$2` single words. `~/.vesper/commands/` holds commands for every project.

```markdown
---
description: Review a file for bugs
argument-hint: <file>
---
Review $ARGUMENTS for bugs. Explain each one and suggest a fix.
```

`/review src/app.py` then sends that text, and the chat shows `/review src/app.py`. Both
apps suggest your commands when you type `/`.

A skill is a folder with a `SKILL.md` whose front matter has a `name` and a `description`,
in `.vesper/skills/`, `.claude/skills/` or `.agents/skills/` of a project, or in
`~/.vesper/skills/` and `~/.agents/skills/`. The model sees only each skill's name and
description, and reads the file when a task calls for it, so many skills cost few tokens.

## Plugins

<img src="images/plugins.png" alt="Settings, Plugins: a search for review lists plugins to install" width="880">

Vesper installs plugins made for Claude Code and uses them with any model, a local one included.
The official marketplace has more than 300:

```bash
vesper plugin search database
vesper plugin install superpowers
vesper plugin marketplace add owner/repo     # any other marketplace, or a folder
vesper plugin list                           # also: update, disable, enable, remove
```

The same commands work as `/plugin ...` in a conversation, and the desktop app has them in
Settings, Plugins. A plugin's commands and skills run as `/plugin:name`, its hooks and MCP servers
join yours. Hooks and MCP servers are programs, so Vesper lists them and asks before it installs a
plugin that has any. Its agents answer to `@plugin:name`. Language servers and output styles in a plugin are not used yet;
install tells you when a plugin has some.

## MCP servers

Vesper uses tools from [MCP](https://modelcontextprotocol.io) servers: GitHub, databases,
browsers, documentation sites and hundreds more. List yours in `~/.vesper/mcp.json` (or in
Settings, Tools in the desktop app). A project can bring its own in a `.mcp.json` file, in
the same format Claude Code, Cursor and others use:

```json
{
  "mcpServers": {
    "github": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-github"],
      "env": { "GITHUB_PERSONAL_ACCESS_TOKEN": "${GITHUB_TOKEN}" }
    },
    "docs": { "url": "https://example.com/mcp", "headers": { "Authorization": "Bearer ${DOCS_TOKEN}" } }
  }
}
```

`${NAME}` is read from your environment or `~/.vesper/.env`, so keys stay out of the file.
A project's servers start programs on your computer, so each one waits for your approval
(`/mcp approve`); if someone changes its definition, it asks again. Tools that the server
marks read-only run freely; the rest ask first, like commands, and "always allow" saves a
rule for that one tool. When the servers offer many tools, the model gets two small tools
(`mcp_find` and `mcp_call`) instead of every schema, which keeps each request small.
`/mcp` shows the servers and their tools; `/mcp restart` restarts them.

## Hooks

Hooks are your own commands that run around the agent's steps: format a file after every edit,
refuse writes to a folder, run the tests before the agent may finish. They use Claude Code's
format, so existing hooks copy over. Put them in `~/.vesper/hooks.json` (for every project) or
in a project's `.vesper/hooks.json`:

```json
{"hooks": {"PostToolUse": [{"matcher": "write_file|edit_file",
                            "hooks": [{"type": "command", "command": "ruff format ."}]}]}}
```

The events are `PreToolUse` (exit code 2 blocks the step and tells the agent why),
`PostToolUse` (exit code 2 sends your message to the agent), `UserPromptSubmit` (exit code 2
blocks the message; anything printed is added to it) and `Stop` (exit code 2 sends the agent
back to work, up to three times). The hook gets the details as JSON on stdin. The matcher is a
regular expression on the tool name, and Claude Code's names (`Write`, `Edit`, `Bash`, `Read`,
...) match too. A project's hooks run only after you approve the file with `/hooks approve`,
and again after every change to it. `/hooks` lists what is configured. Commands run in your
system shell (cmd.exe on Windows).
