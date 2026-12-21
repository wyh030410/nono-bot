# Roadmap

Nono grows one feature at a time. Every stage is one pull request with three
parts: a concept to learn, the code that implements it, and a small exercise.
The dates assume 30 to 60 minutes a day and can move.

## Stages

| # | Dates | Feature added to Nono | Concept to learn | Status |
|---|---|---|---|---|
| 0 | Dec 3 | Minimal loop, model interface, tool registry | The agent loop: reason, act, observe | Done |
| 1 | Dec 5–7 | Sessions saved to disk, `--continue` | Append-only logs, JSON Lines, the transcript as the source of truth | Done |
| 2 | Dec 8–11 | Permissions, `write_file`, `edit_file` | Allow, ask or deny; an approval covers one exact call | Done |
| 3 | Dec 12–14 | `run_command`, `grep`, `glob` | Subprocesses, timeouts, exit codes, output limits | Done |
| 4 | Dec 15–16 | Project instructions (`NONO.md`) and system prompt assembly | The layers of a system prompt; why the stable part goes first | Done |
| 5 | Dec 17–20 | Context management: token budget, trimming, compaction | The context window; summarizing without losing the task | Done |
| 6 | Dec 21–23 | Streaming replies and slash commands | Server-sent events; showing text as it arrives | Done |
| 7 | Dec 24–26 | Skills | An index in the prompt, the full text read on demand | Done |
| 8 | Dec 27–29 | Memory | What should outlive a session, and what should not | Done |
| 9 | Dec 30–Jan 1 | Sub-agents | A fresh context for a sub-task that returns only its result | Done |
| 10 | Jan 2–5 | Tracing and evals | Measuring whether the agent really finished the task | Done |
| 11 | Dec 21 | Hardening: argument checks, retries, reading in parts, CI | What happens when it goes wrong; retry only what may pass | In review |

## How a stage works

1. Read the lesson note in `docs/` for the stage. It explains the concept
   and points at the code.
2. Read the pull request, starting from the tests: each test states one
   behavior in plain terms.
3. Run Nono locally and try the feature.
4. Do the exercise at the end of the lesson note and commit it.
5. Merge the pull request.

## Ground rules

- No framework. The standard library first; a dependency needs a reason.
- Every behavior has an offline test that uses a scripted fake model.
- Tools that change things come only after the permission system (stage 2).
- Session files, keys and anything else private stay out of the repository.
