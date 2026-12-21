# nono-bot

[![test](https://github.com/wyh030410/nono-bot/actions/workflows/test.yml/badge.svg)](https://github.com/wyh030410/nono-bot/actions/workflows/test.yml)

**A coding agent for your terminal, built from scratch to learn how agent harnesses work.**

Nono is a small terminal agent written in plain Python. It has no framework
and no dependencies: the standard library does everything. Every part you
would find in a serious coding agent is here in a form you can read in one
sitting: the loop, tools, permissions, context management, skills, memory,
sub-agents, tracing and evals.

- **The loop is about 120 lines.** Reason, act, observe, repeat, with two ways to stop.
- **The whole harness is about 2,200 lines**, spread over one file per idea.
- **Zero dependencies.** It talks to any OpenAI-compatible endpoint with `urllib`.
- **Nothing changes without your yes.** A tool that writes a file or runs a
  command shows the exact call and waits for your answer.
- **The transcript is the source of truth.** Every message is appended to disk
  the moment it exists, so a crash or Ctrl-C loses nothing.
- **Built for the bad day.** Busy services are retried, broken replies and
  harness bugs cost one turn instead of the session, and CI runs every test
  on Linux and Windows.
- **Measured, not trusted.** Evals check the files and commands the agent left
  behind, not what it says it did.
- **Built in stages.** Each feature arrived in its own pull request, with a
  lesson note and an exercise. See the [roadmap](ROADMAP.md).

## How it fits together

```
                  you  (terminal)
                    |   a line starting with "/" stays in the harness (nono/commands.py)
                    v
   +-------------------------------------------------------------+
   |  system prompt = identity + NONO.md + skill index            |  nono/prompt.py
   |                + memory index + environment                  |  skills.py, memory.py
   +-------------------------------------------------------------+
                    |
                    v
   +---------------- the loop (nono/loop.py) --------------------+
   |   reason:   model.complete(messages, tools)    nono/model.py |
   |   act:      permissions -> tool              permissions.py  |
   |   observe:  tool result back into messages        tools.py   |
   |   repeat until no tool calls, or the step limit              |
   +-------------------------------------------------------------+
        |               |                 |                |
   session.py       context.py        subagent.py       trace.py
   every message    trim old results  delegate a task   one line per call,
   appended to      and compact when  to a fresh loop,  with its duration
   .nono/sessions/  over the budget   get its reply
```

## Quickstart

Python 3.10 or newer, and a key for any OpenAI-compatible endpoint:

```bash
git clone https://github.com/wyh030410/nono-bot && cd nono-bot

export NONO_API_BASE=https://your-endpoint/v1
export NONO_API_KEY=your-key
export NONO_MODEL=model-name

python -m nono                  # start a conversation
python -m nono --continue       # pick up the last conversation in this folder
```

There is nothing to install. On Windows PowerShell, set the variables with
`$env:NONO_API_KEY = "your-key"` instead of `export`.

**Now try it.** Start Nono inside a project and ask *"What does this project
do?"* Watch it list folders and read files before it answers. Then ask it to
*"add a test for the function you just read"*: it shows you the exact
`write_file` call and waits for `y`, `n` or `a` (always, for that exact call,
until Nono exits). Type `/help` to see what else the harness can do.

## What's inside

| Part | In one line | Code | Lesson |
|---|---|---|---|
| **Loop** | reason, act, observe; at the step limit, one last answer without tools | [loop.py](nono/loop.py) | |
| **Model** | one door to the LLM: an OpenAI-compatible client with streaming and retries, in the standard library | [model.py](nono/model.py) | [06](docs/06-streaming-and-commands.md), [11](docs/11-hardening.md) |
| **Sessions** | append-only JSON Lines on disk; `--continue` reads them back and repairs a cut-off turn | [session.py](nono/session.py) | [01](docs/01-sessions.md) |
| **Tools** | `read_file` (a long file in parts), `list_dir`, `write_file`, `edit_file`, `grep`, `glob`, `run_command`; arguments checked before anything runs | [tools.py](nono/tools.py), [command.py](nono/command.py) | [03](docs/03-commands.md), [11](docs/11-hardening.md) |
| **Permissions** | allow, ask or deny before every call; an approval covers one exact call | [permissions.py](nono/permissions.py) | [02](docs/02-permissions.md) |
| **System prompt** | built from layers, the stable ones first: identity, `NONO.md`, skills, memory, environment | [prompt.py](nono/prompt.py) | [04](docs/04-system-prompt.md) |
| **Context** | a token budget; old tool results trimmed first, then the older part summarized | [context.py](nono/context.py) | [05](docs/05-context.md) |
| **Slash commands** | `/help`, `/tools`, `/skills`, `/memory`, `/compact`, `/clear`, `/exit` | [commands.py](nono/commands.py) | [06](docs/06-streaming-and-commands.md) |
| **Skills** | an index in the prompt, the full `SKILL.md` read only when a task needs it | [skills.py](nono/skills.py) | [07](docs/07-skills.md) |
| **Memory** | a few facts kept across sessions, each saved only after you approve it | [memory.py](nono/memory.py) | [08](docs/08-memory.md) |
| **Sub-agents** | `delegate` runs the loop again in a fresh, read-only context and returns only the reply | [subagent.py](nono/subagent.py) | [09](docs/09-sub-agents.md) |
| **Tracing & evals** | a trace line per model and tool call; evals that check the result, not the claim | [trace.py](nono/trace.py), [evals.py](nono/evals.py) | [10](docs/10-tracing-and-evals.md) |

## Configure

| Setting | What it does |
|---|---|
| `NONO_API_BASE`, `NONO_API_KEY`, `NONO_MODEL` | the endpoint, key and model. Required. The key is read only from the environment. |
| `NONO_CONTEXT_TOKENS` | the context budget; 100,000 tokens by default |
| `--no-stream` | wait for each reply to be complete, for services that cannot stream |
| `--trace` | record every model call and tool call under `.nono/traces/` |
| `NONO.md` | the project's own instructions, read from the folder Nono starts in |
| `.nono/skills/<name>/SKILL.md` | a skill for this project; its description is always in the prompt |

Everything Nono saves lives under `.nono/` in the folder it started from:
sessions, memory, traces. Apart from `.nono/skills/`, that folder is private
and stays out of git.

## Test and measure

The tests run offline against a scripted fake model. They need no key and no
network, and CI runs them on every pull request:

```bash
pip install pytest
python -m pytest
```

The evals are different: they run real tasks with your real model. Each case
in [`evals/`](evals/) gives a prompt and the checks to run afterward in a
fresh folder, such as "this file equals this text" or "this command exits 0":

```bash
python -m nono.evals evals          # run every case and report how many passed
python -m nono --trace              # record a session
python -m nono.trace FILE           # summarize one trace
```

## Why build it

Claude Code, Codex and the other coding agents are products you use. Nono is
a harness you can read from top to bottom and change: why a tool call needs
a matching result, what an approval really covers, when to trim the context
and when to summarize it, what a sub-agent should and should not see. Each
answer is a few dozen lines of code with a test next to it.

## Learn it stage by stage

Nono was built one stage at a time, and the repository is laid out to be
learned the same way. For each stage in the [roadmap](ROADMAP.md):

1. Read its lesson note in [`docs/`](docs/). It explains the idea before the code.
2. Read the tests for it. Each one states one behavior in plain words.
3. Run Nono and try the feature.
4. Do the exercise at the end of the note.

[AGENTS.md](AGENTS.md) holds the rules for working on the code, for people
and coding agents alike.
