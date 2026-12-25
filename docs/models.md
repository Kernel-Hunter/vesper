# Models and cost

<img src="images/models.png" alt="The model menu: providers on the left, and models with context size and price per million tokens" width="880">

| Cloud | Local |
|---|---|
| OpenAI, Anthropic Claude, Google Gemini, DeepSeek, Mistral, Groq, OpenRouter, xAI Grok, Together AI, Fireworks AI, Cerebras, NVIDIA NIM, Hugging Face, Moonshot Kimi | Ollama, LM Studio, Colibri, any OpenAI-compatible server |

Pick one with `/model` (or the model button in the app), or once with `--model provider/model`, for example
`--model anthropic/claude-sonnet-5-5` or `--model ollama/qwen2.5:7b-instruct`.
The model list shows every model your key can use, fetched from the provider, with the price
per million input and output tokens, the context size, and which models are free. Search it,
or show only the free ones (`free` in the terminal, the Free button in the app). Where a
provider's list has no prices (OpenAI, Anthropic, Mistral and others), Vesper shows the
maker's list price as published on OpenRouter; models it cannot match show no price rather
than a guess. Models marked "no tools" cannot call tools, so they cannot work as an agent.

The model needs tool calling. Larger models make better agents: a 7B local model handles
reading, searching and small edits, and a hosted model is the better choice for long tasks.

[Colibri](https://github.com/JustVugg/colibri) runs larger mixture-of-experts models on a
laptop by reading the experts from disk as they are needed. On an Apple M5 with 16 GB, a 35B
model (Qwen3.6-35B-A3B, 4-bit) served with `coli serve --ctx 32768` ran on the GPU at about 7
tokens a second and finished a small edit-and-test task in 69 to 84 seconds in all three tries.
Start Colibri, then pick `colibri/<model id>`. Vesper uses the context size the server reports.
Vesper can also start the server for you. Add the command that serves the model to
`~/.vesper/config.json`:

```json
"local_servers": {"colibri/my-model": "~/start-my-model.sh"}
```

Vesper then starts it when you pick that model and stops it when you switch to another model
or quit. It works for any local server: the key is `provider/model`. A server that was already
running is left alone.

Small models make two mistakes that end a task early: they write a tool call as plain text,
and they copy the text for an edit with the wrong indentation. Vesper repairs the first
and accepts the second when the lines still match in exactly one place.

`/think low`, `medium` or `high` asks a reasoning model to think before it answers and to
show its thinking (Claude, OpenAI reasoning models, Ollama models that support it). `off`
sends nothing extra and leaves it to the model.

With Ollama, Vesper asks for a 16,384-token context window, because Ollama's default of
4,096 is too small for an agent. Set `VESPER_OLLAMA_CTX` to change it (more context needs
more memory).

The terminal app and the desktop app share one key file (`~/.vesper/.env`) and one settings
file (`~/.vesper/config.json`). A key you enter in one is picked up by the other without a
restart, and so is the model you pick.

## Switch models when credits run out

Automatic switching is on by default since 0.48.0. When a model runs out of credits or
quota, hits a rate limit, refuses its key or has been retired, Vesper moves to the next
model and repeats the same step, so the task goes on without an error. It does not help
with a bad request or a prompt that is too long; those stop the turn with the error. Turn
switching off with `/fallback off` in the terminal, or Settings, Models, "Switch models
automatically" in the app.

When no model can take over, or with switching off, Vesper waits for the limit to end and then
goes on by itself, if the provider says when that is. It shows the time, and you can stop the
turn. A turn waits up to six hours in all. A one-shot run (`vesper "question"`) waits up to ten
minutes, or as long as its `--max-time` allows.

After a lost connection, or when the provider is down, Vesper tries the same model again
after 2, 5, 10 and 20 seconds, and says so.

The order is built from the keys you have. Your own model comes first, then the strongest
paid model each of your other keys can use, then free models ranked from strongest to
weakest (OpenRouter `:free` models, and the free plans of Groq, Cerebras, Google, NVIDIA
and Mistral), and last a model on Ollama if it is running. `/fallback list` shows the
order. In the app you can move models up or down and remove them; "Reset to automatic
order" goes back. A model that failed waits ten minutes after a rate limit and six hours
after running out of credits before Vesper tries it again. These timers are kept in memory,
so restarting Vesper clears them.

## Several keys per provider (beta)

You can set up to 9 keys for one provider. For Groq they are `GROQ_API_KEY`,
`GROQ_API_KEY_2` up to `GROQ_API_KEY_9`; a key named `_10` is ignored. Put them in the
environment or in `~/.vesper/.env`, or in the desktop app under Settings, on a provider that
already has a key. The terminal has no command for extra keys, and `/key` sets only the
main one.

When a call fails because of a rate limit, no credits or a refused key, Vesper marks that
key, tries the next key with the same model and repeats the step. Only after every key of
that provider has failed does it change model, following the order above. Rotation happens
only after a failure. It is not load balancing, and Vesper does not go back to the first
key on its own while the second one keeps working.

## Pick the model for each request (beta)

This is optional and off by default. Turn it on with `/route on` in the terminal, or
Settings, Models, "Pick the model for each request" in the app. Vesper then reads each
request with plain rules and no extra model call. A long request, one with a code block, or
one with words such as refactor, debug, failing, security or migrate goes to the strongest
model your keys can reach. A short, quick request such as a greeting or "what is a mutex?"
goes to your `/small` model if you set one, otherwise to a fast free or local model.
Everything else stays on the model you chose. A local model you chose is never swapped out.

The "strongest" ranking is a list of model names that I keep by hand. It is a guess, not a
benchmark, and the keyword rules will sometimes guess wrong. A hard request can be sent to a
paid model, so routing can use credits. If you see it pick badly, please open an issue.

## A small model for the side work

Chat titles and summaries of long conversations don't need your best model. Point them at
a cheaper or local one with `/small ollama llama3.2` in the terminal, or Settings, Models,
Small model in the app; `/small off` goes back to the main model. The first message of a new
chat then gets a short title such as "Fix login redirect". If the small model fails, the
main model writes the summary and the chat keeps its first words as the title.

## Token use

Vesper is built to spend few tokens per step:

- The system prompt and the sixteen tool descriptions together are about 2,600 tokens. A long list of
  skills shares a fixed budget, so installing more of them does not make every request bigger.
- The prompt, the tools and the earlier conversation are read from the provider's cache, at a tenth of
  the price or less with most of them. Vesper keeps the start of a chat the same from step to step, gives each chat its own
  cache key (OpenAI, OpenRouter) and asks for caching where a model needs that (Claude, also through
  OpenRouter). The answer footer shows it: `4.1k in (3.6k cached)`, and the cost counts it.
- When the cache is gone anyway, because you took a break, changed the model or use a provider without one,
  the output of old tool calls and the text of files written long ago are no longer sent. In a chat of six
  file rewrites that halves the tokens (883,000 to 445,000). The saved conversation keeps every word.
- In a window of a million tokens, old tool output is cleared from 200,000 on, where many providers start to
  charge double.
- Tool output is capped (long command output keeps its start and end, a file is read 400
  lines at a time, a web page 12,000 characters at a time).
- Asking again for something it already has costs one short line, because the same read
  in the same turn is answered from memory.
- The model is told to ask for independent things in one step, which saves whole round
  trips.
- A long conversation is summarized when it nears the model's limit (or when you type
  `/compact`). Before that, a file that was read several times keeps only its last copy.

One-shot mode prints the answer and exits, which is handy in scripts:

```bash
vesper "list the TODO comments in src/ with file and line"
git diff | vesper "write a commit message for this diff"
vesper -C ~/notes --model ollama/llama3.2 "what did I write about the budget?"
```

In one-shot mode nobody can answer an approval prompt, so `ask` mode refuses edits and
commands there. Pass `--mode auto-edit` or `--mode yolo` when you want them.

`--json` prints one JSON object per line instead: every event as it happens (`token`,
`tool_start`, `tool_end`, `usage`, ...) and a last `{"type": "result", "ok": ..., "text":
..., "session": ..., "usage": ...}`, so a script or a CI job can follow the agent:

```bash
vesper --json --mode auto-edit "fix the failing test" | jq -c 'select(.type == "result")'
```

`--schema` makes the answer JSON that matches a [JSON Schema](https://json-schema.org), given as a
file or in place. Stdout gets only the JSON; with `--json` it is `data` in the last line. Vesper checks
the answer and has the model correct it up to twice; if it still does not match, the exit code is 1.

```bash
vesper --schema '{"type":"object","required":["risky"],"properties":{"risky":{"type":"boolean"}}}' \
  "does the last commit change how passwords are stored?" | jq .risky
```

`--read-only` is for text you do not trust, such as a pull request of a stranger: Vesper can read the
files of the folder and nothing else. No commands, no edits, no web, nothing outside the folder.

A run nobody watches can have limits. It stops between two steps, keeps the work done so far
and exits with code 3 (0 is done, 1 an error, 2 wrong use):

```bash
vesper --max-turns 30 --max-time 15m --max-cost 0.50 --mode auto-edit "fix the failing test"
```

`--max-turns` counts calls of the model. `--max-time` also ends a command that is still running. A model that does not
answer gets 15 more seconds.
`--max-cost` uses list prices, so it needs a model whose price is known. The last step can go a
little over a limit.

In every mode, an agent that repeats the same calls with the same results is told so, and
stopped when that does not help.
