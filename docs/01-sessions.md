# Lesson 1: Sessions

Stage 1 of the [roadmap](../ROADMAP.md). Nono now saves every conversation
to disk and can pick one up again.

## The problem

Until now the conversation lived in one Python list, `messages`. Close the
terminal and it is gone. An agent that works on a task for an hour cannot
afford that.

## The idea

Write each message to a file the moment it exists: one message, one line of
JSON. This format is called JSON Lines (JSONL). The file is only ever
appended to, never rewritten.

Three things follow from "append only":

- **A crash costs at most one line.** Everything written before is intact.
- **The file is the source of truth.** The list in memory is a copy that was
  read from it, so resuming is just reading the file again.
- **The file is an honest history.** Nothing in it is ever edited afterwards,
  which later stages (compaction, tracing) build on.

## Read the code in this order

1. `nono/session.py`: `append` and `load`. About 20 lines carry the idea.
2. `nono/loop.py`: the small `add()` helper and the `record` parameter. The
   loop knows nothing about files. It hands each new message to whoever
   asked for it.
3. `nono/__main__.py`: `open_session` decides between a new session and the
   latest one, and `chat` connects the session to the loop.
4. `nono/session.py`: `repair`. The API demands a result for every tool
   call. If Nono stopped mid-turn, a call can be left open, and `repair`
   closes it with a placeholder so the conversation can continue.

The tests in `tests/test_session.py` state each behavior in one short
function. Reading them first is the fastest way in.

## Try it

```bash
python -m nono
```

Tell Nono your name, then type `exit`. Look at what was saved:

```bash
ls .nono/sessions
cat .nono/sessions/*.jsonl
```

Start again and ask for your name:

```bash
python -m nono --continue
```

It answers, because the earlier messages were read back from the file. Run
it without `--continue` and it will not know.

### Experiment: fake a crash

Act out a write that was cut short. `printf` prints text without a line
break at the end, and `>>` appends it to a file. Use the file name that
`ls .nono/sessions` showed you:

```bash
printf '{"broken' >> .nono/sessions/YOUR-FILE.jsonl
python -m nono --continue
```

The session still loads, with the same number of messages as before. Say
something, exit, and `cat` the file: the broken piece sits on a line of its
own, and your new message is intact on the next one.

## Exercise

`Session.load` skips blank lines, but no test proves it. Add one.

In `tests/test_session.py`, write `test_a_blank_line_is_skipped`:

1. Save one message with `session.append(...)`.
2. Add an empty line to the file by hand. The test
   `test_a_line_cut_short_by_a_crash_is_skipped` shows how to open the file
   and write to it.
3. Save a second message.
4. Assert that `session.load()` returns exactly those two messages.

Run `pytest`. When it passes, commit the test.

## Check yourself

1. Why is the system prompt not saved in the session file?
2. What could go wrong if Nono rewrote the whole file after every message
   instead of appending one line?
3. Nono is killed while a tool is running. What is the last line of the
   file, and what does `load()` return for that conversation?
