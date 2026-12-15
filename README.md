# nono-bot

Nono bot - my own agent harness

A terminal agent harness built from scratch in Python, with no framework.

## What is here

| File | What it does |
|---|---|
| `nono/loop.py` | The loop: reason, act, observe, and repeat until the model stops calling tools or the step limit is reached |
| `nono/model.py` | The model interface, and an OpenAI-compatible implementation that uses only the standard library |
| `nono/tools.py` | The tool registry and the file tools: `read_file`, `list_dir`, `write_file`, `edit_file` |
| `nono/permissions.py` | Permissions: allow, ask or deny, decided before a tool call runs |
| `nono/session.py` | Sessions: every message is saved to disk as it happens, and a session can be picked up again |
| `nono/__main__.py` | The terminal entry point |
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

Tools that change files ask first. Nono shows the exact call and waits for
`y` (yes), `n` (no) or `a` (always, for that exact call until Nono exits).

## Test

```bash
pip install pytest
pytest
```

## Next

Running commands, context compaction, skills, memory and sub-agents, one at
a time. The plan and its dates are in [ROADMAP.md](ROADMAP.md).
2026/12/4
