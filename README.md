# nono-bot

Nono bot - my own agent harness

A terminal agent harness built from scratch in Python, with no framework.

## What is here

| File | What it does |
|---|---|
| `nono/loop.py` | The loop: reason, act, observe, and repeat until the model stops calling tools or the step limit is reached |
| `nono/model.py` | The model interface, and an OpenAI-compatible implementation with streaming that uses only the standard library |
| `nono/tools.py` | The tool registry and the built-in tools: `read_file`, `list_dir`, `write_file`, `edit_file`, `grep`, `glob`, `run_command` |
| `nono/command.py` | Running a shell command with a timeout, an output limit and its exit code |
| `nono/permissions.py` | Permissions: allow, ask or deny, decided before a tool call runs |
| `nono/prompt.py` | The system prompt, assembled from layers: identity, the project's `NONO.md`, the environment |
| `nono/context.py` | Context management: a token estimate, trimming old tool results, compacting with a summary |
| `nono/commands.py` | Slash commands such as `/help`, `/clear` and `/compact` |
| `nono/skills.py` | Skills: an index in the system prompt, the full text read on demand |
| `nono/memory.py` | Memory: a few facts kept across sessions, saved only with the user's approval |
| `nono/session.py` | Sessions: every message is saved to disk as it happens, and a session can be picked up again |
| `nono/subagent.py` | Sub-agents: the `delegate` tool runs the loop again in a fresh context and returns only the reply |
| `nono/trace.py` | Tracing: one line per model call and tool call, with its duration |
| `nono/evals.py` | Evals: run a task in a fresh folder, then check the result instead of the agent's word |
| `nono/__main__.py` | The terminal entry point |
| `evals/` | The eval cases, one JSON file each |
| `tests/` | Offline tests that use a scripted fake model |
| `docs/` | One lesson note per stage of the [roadmap](ROADMAP.md) |

## Run

Set three environment variables, then start it:

```bash
export NONO_API_BASE=https://your-endpoint/v1
export NONO_API_KEY=your-key
export NONO_MODEL=model-name
python -m nono
```

`python -m nono --version` prints the version and exits. Python 3.10 or newer is required.

Each conversation is saved under `.nono/sessions/` in the directory Nono was
started from. To pick up the most recent one where it stopped:

```bash
python -m nono --continue
```

Tools that change things (writing a file, running a command) ask first. Nono shows the exact call and waits for
`y` (yes), `n` (no) or `a` (always, for that exact call until Nono exits).

A file named `NONO.md` in the directory Nono is started from holds the
project's own instructions. Nono reads it at every start.

When a conversation grows past the token budget, Nono removes old tool
results and, if needed, replaces the older part with a summary. The budget
is 100,000 tokens; set `NONO_CONTEXT_TOKENS` to change it.

Replies are shown as they are written. `--no-stream` waits for each reply
to be complete, for services that cannot stream. Inside Nono, `/help` lists
the commands.

A skill is a folder with a `SKILL.md` file under `.nono/skills/`. Its
description is always in the system prompt; its text is read when a task
needs it.

Nono can remember a fact for later sessions. It asks before it saves one,
and `/memory` lists what it has kept under `.nono/memory/`.

## Test

```bash
pip install pytest
pytest
```

## Measure

`python -m nono --trace` records every model call and tool call under
`.nono/traces/`, and `python -m nono.trace FILE` prints a summary of one
trace.

The evals run each case in `evals/` with your real model and report how many
passed:

```bash
python -m nono.evals evals
```

## Next

Every stage of the first roadmap is built. The plan, its dates and each
stage's lesson note are in [ROADMAP.md](ROADMAP.md).
2026/12/4
