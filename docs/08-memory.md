# Lesson 8: Memory

Stage 8 of the [roadmap](../ROADMAP.md). Nono can now carry a few facts
from one session to the next.

## The problem

Every new conversation starts empty. You tell Nono on Monday that the tests
must be run with a certain flag, and on Tuesday you tell it again.

`--continue` (lesson 1) is not the answer. It reopens one old conversation
with everything in it. You want a **new** conversation that still knows the
few things that matter.

## The idea

**Memory** is a small set of facts kept outside any session, one fact per
file:

```
.nono/memory/test-command.md

---
summary: Run tests with `python -m pytest -q`; the user wants no other flags.
---
Said on 2026-12-27 after a run with -v printed too much.
```

### The hard part is choosing

Writing a file is easy. The real question of this lesson is **what deserves
to be kept**. Memory is read at every start, forever, so each wrong or
stale entry is paid for again and again, and can mislead.

| Keep | Do not keep |
|---|---|
| The user's preferences and corrections | What the code or git history already says |
| Decisions, with their reasons | What `NONO.md` already says |
| Facts about the project the code does not show | The state of the task in progress |
| | Anything that will be untrue next week |

A good test: *would this change what Nono does in a later session, and
could Nono not find it out by looking?* If not, it is not a memory.

"The state of the task in progress" is the common mistake. That belongs to
the session, which already holds it. Memory is for what is true across
tasks.

### How it reaches the model

The same way skills do (lesson 7): an **index** in the system prompt, the
**full text** on demand.

| Tool | What it does | Asks first? |
|---|---|---|
| `remember` | save one fact, or replace the one with the same name | yes |
| `recall` | read the full text of one memory | no |
| `forget` | remove a memory that is wrong or stale | yes |

Two differences from skills:

- **The model writes memories; people write skills.** So `remember` and
  `forget` are marked as tools that change things, and the permission
  system (lesson 2) shows you each fact before it is kept. You are the
  editor of Nono's memory.
- **Memory is private.** It is about you, so `.nono/memory/` is not
  committed. Skills are about the project and are committed.

### The index is a snapshot

The memory index is read once, when Nono starts. A fact saved during a
session does not change the system prompt of that session. It does not need
to: the fact is already in the conversation. Leaving the prompt unchanged
also keeps prompt caching working (lesson 4). The new fact joins the prompt
at the next start.

## Read the code in this order

1. `nono/memory.py`: the opening comment, then `MemoryStore.save` and `all`.
2. `nono/memory.py`: `memory_tools`. Read the tool descriptions as carefully
   as the code: they are how the model learns when to remember.
3. `nono/memory.py`: `GUIDANCE`, and where `nono/prompt.py` uses it.
4. `nono/__main__.py`: the lines in `main` that create the store.

In `tests/test_memory.py`, read
`test_a_fact_saved_in_one_session_is_in_the_prompt_of_the_next`.

## Try it

```bash
python -m nono
```

Say: "From now on, always answer me in one sentence. Remember that." Nono
asks to run `remember` and shows you exactly what it wants to save. Approve
it, then type `/memory` to see the list, and `/exit`.

Start again **without** `--continue`:

```bash
python -m nono
```

Ask anything. The answer is one sentence, in a conversation that has never
heard the rule. Look at the file:

```bash
cat .nono/memory/*.md
```

Then say "forget the one-sentence rule" and check `/memory` again.

## Exercise

A memory does not record when it was saved, so nobody can tell a fresh fact
from a two-year-old one. Add the date.

1. In `tests/test_memory.py`, write
   `test_a_memory_records_the_day_it_was_saved`. `MemoryStore.save` will
   need a way to be told the date in a test, for example a `today`
   parameter, the same trick `build_system_prompt` uses.
2. Write a `saved: 2026-12-27` line into the front matter, next to
   `summary`.
3. Read it back in `all()` into a new field of `Memory`.
4. Decide: should the index line in the system prompt show the date? Think
   about what lesson 4 said about dates in the prompt, then choose and say
   why in your commit message.

## Check yourself

1. Why is "we are halfway through refactoring session.py" a bad memory?
2. Why does `remember` ask first while `recall` does not?
3. A fact is saved in the middle of a session. Why is the system prompt of
   that session not rebuilt?
4. What is the difference between `--continue` and memory? When would you
   use each?
