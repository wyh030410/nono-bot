# nono-bot

Nono bot - my own agent harness

A terminal agent harness built from scratch in Python, with no framework.

## What is here

| File | What it does |
|---|---|
| `nono/loop.py` | The loop: reason, act, observe, and repeat until the model stops calling tools or the step limit is reached |
| `nono/model.py` | The model interface, and an OpenAI-compatible implementation that uses only the standard library |
| `nono/tools.py` | The tool registry, and two read-only tools: `read_file` and `list_dir` |
| `nono/__main__.py` | The terminal entry point |
| `tests/test_loop.py` | Offline tests that use a scripted fake model |

## Run

Set three environment variables, then start it:

```bash
export NONO_API_BASE=https://your-endpoint/v1
export NONO_API_KEY=your-key
export NONO_MODEL=model-name
python -m nono
```

`python -m nono --version` prints the version and exits. Python 3.10 or newer is required.

## Test

```bash
pip install pytest
pytest
```

## Next

Saving sessions to disk, context compaction, permissions, skills, memory and
sub-agents, one at a time.
2026/12/4
