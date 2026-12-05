# Working on Nono

Nono is a terminal agent harness built from scratch in Python as a learning
project. The owner is learning how harnesses work by building one, a stage
at a time. Teaching matters as much as the code.

## Where things are

- `ROADMAP.md`: the stages, their dates and their status. Check it first.
- `docs/NN-*.md`: one lesson note per stage, with an exercise at the end.
- `nono/`: the harness. `tests/`: offline tests.

## Commands

```bash
python -m pytest        # run all tests; no key and no network needed
python -m nono          # start Nono (needs NONO_API_BASE, NONO_API_KEY, NONO_MODEL)
```

## Rules for the code

- Standard library first. A new dependency needs a reason, stated up front.
- Every behavior gets an offline test that uses a scripted fake model.
- Tools that change things (writing files, running commands) come only after
  the permission system of stage 2.
- Never commit keys, `.env`, session files under `.nono/`, or
  `CLAUDE.local.md`.
- Everything in the repository is written in English: code, comments,
  messages, documentation and commit messages.

## Rules for git

- One branch per stage or change. Never commit or push to `main`.
- The owner opens and merges pull requests. Do not merge for them.
- Commits are authored as the owner, with a `Co-Authored-By` line for the
  assistant.
- Do not rewrite history or change commit dates.

## Rules for teaching

- Explain the concept before the code, one idea at a time, in small steps.
- Before asking the owner to run a command, explain what each part of it does.
- The exercise in each lesson note is the owner's to write. Give hints and
  review their attempt; do not write the solution unless asked.
- After a stage, ask the "Check yourself" questions and correct the answers.
