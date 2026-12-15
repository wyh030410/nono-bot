# Lesson 10: Tracing and evals

Stage 10 of the [roadmap](../ROADMAP.md). Nono can now record what it did,
and you can now measure whether it does its job.

## The problem

You change a sentence in the system prompt. Is Nono better now? You try one
question, it looks fine, and you keep the change. A week later something
that used to work is broken, and you cannot say which change did it.

Two things are missing: a way to **see** what happened inside a turn, and a
way to **measure** results across many tasks.

## Part 1: Tracing

The session file (lesson 1) records what was **said**. A **trace** records
what **happened**: each model call and each tool call, in order, with how
long it took.

```
{"kind": "user",  "ms": 0,    "text": "fix the bug"}
{"kind": "model", "ms": 2140, "step": 1, "tool_calls": 1, "text": ""}
{"kind": "tool",  "ms": 12,   "tool": "read_file", "args": {...}, "output": "..."}
{"kind": "model", "ms": 1830, "step": 2, "tool_calls": 0, "text": "Fixed."}
```

`ms` is the time since the previous event: for `model`, how long the model
took; for `tool`, how long the tool took.

A trace answers questions a transcript cannot:

- Where did the time go: the model or the tools?
- How many steps did this simple question take, and why?
- Which tool calls failed or were refused?

**Tracing needed no change to the loop.** In lesson 0 the loop was given an
observer, a function it tells about everything it does. The terminal
display is one observer. The tracer is another. This is why the observer
was there from the first day.

## Part 2: Evals

### "Done" is not evidence

An agent ends every turn by saying the work is finished. It says so when it
is true, and sometimes when it is not. So an **eval** (short for
evaluation) ignores what the agent says about its work and checks the world
it left behind.

An eval **case** is one small, repeatable task:

```json
{
  "name": "fix-bug",
  "files": {"calc.py": "def add(a, b):\n    return a - b\n"},
  "prompt": "add() in calc.py returns the wrong result. Fix it.",
  "checks": [
    {"type": "command_succeeds",
     "command": "{python} -c \"import calc; assert calc.add(2, 3) == 5\""}
  ]
}
```

Running a case has four steps:

1. Make an empty temporary folder and write `files` into it.
2. Give the agent `prompt`, with that folder as its working directory.
3. Run every check against the folder and the reply.
4. The case passes only if every check passes.

| Check | Passes when |
|---|---|
| `file_exists` | the file is there |
| `file_contains` / `file_lacks` | the file holds, or does not hold, a text |
| `file_equals` | the file is exactly a text |
| `reply_contains` | the final reply holds a text |
| `command_succeeds` | a command exits with code 0 |

Prefer checks on the world (files, commands) over checks on the reply. The
test `test_a_case_fails_when_the_agent_only_says_it_is_done` shows why.

### From one case to a number

One case tells you little. A set of cases, run again after every change,
gives a **pass rate**: 4 of 5. That number turns "it feels better" into
"it went from 3 of 5 to 4 of 5, and `edit-one-line` is the one that still
fails".

Three habits make evals useful:

- **Add a case for every failure you see.** When Nono gets something wrong
  in real use, write it down as a case. The set becomes a record of
  everything that ever went wrong.
- **Run them before and after a change**, and compare.
- **Run a case more than once.** A model does not answer the same way every
  time. A case that passes 3 times out of 5 is telling you something a
  single run would hide.

### Nobody is there to say yes

An eval runs unattended, so the permission rules (lesson 2) are fixed in
advance: the file tools are allowed inside the temporary folder, and
`run_command` is denied. A `command_succeeds` check does run a command, and
that command may execute code the model wrote. Only use it in cases you
wrote yourself.

## Read the code in this order

1. `nono/trace.py`: `Tracer.__call__`. Then `summarize`.
2. `nono/__main__.py`: the three places `trace` appears in `chat`.
3. `nono/evals.py`: `run_case`, then `check`.
4. `evals/`: the five case files. Each is a few lines of JSON.
5. `nono/evals.py`: `report` and `main`.

## Try it

Record a trace. `--trace` turns it on:

```bash
python -m nono --trace
```

Ask Nono a question that needs a few tool calls, then exit. Print the
summary; put the file name Nono showed you at the start in place of `FILE`:

```bash
python -m nono.trace .nono/traces/FILE.jsonl
```

Now run the evals. This uses your real model and costs a few requests.
`evals` is the folder with the cases, and `--traces` asks for one trace file
per case:

```bash
python -m nono.evals evals --traces .nono/eval-traces
```

You get one line per case and a pass rate. If a case fails, open its trace
in `.nono/eval-traces/` and read what Nono actually did.

## Exercise

1. **Write a case from a real failure.** Think of something Nono got wrong
   while you used it during these lessons. Write it as a JSON file in
   `evals/`. Run the evals. Does it fail the way you remember?
2. **Add a check type.** Some answers must *not* say something, for example
   a path that does not exist. Add `reply_lacks` to `check` in
   `nono/evals.py`, with a test in `tests/test_evals.py` written first.
3. **Measure a change.** Run the evals and note the pass rate. Change one
   sentence in `IDENTITY` in `nono/prompt.py`. Run them again. Did the
   number move? Would you have known without the evals?

## Check yourself

1. What is the difference between the session file and a trace?
2. Why did tracing need no change to `nono/loop.py`?
3. A case's only check is `reply_contains: "done"`. What is wrong with it?
4. You run the same case five times and it passes three times. What do you
   conclude, and what would a single run have told you?
5. Why is `run_command` denied during an eval, although `write_file` is
   allowed?
