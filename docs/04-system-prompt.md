# Lesson 4: Project instructions and the system prompt

Stage 4 of the [roadmap](../ROADMAP.md). Nono now reads a project's
`NONO.md` and builds its system prompt from layers.

## The problem

Until now the system prompt was one fixed sentence in the code. Every
project is different: one uses tabs, another must never touch a certain
folder, a third runs its tests with a special command. You should not have
to say that again in every session, and it should not live in Nono's code.

## The idea

The **system prompt** is the first message of every request. The model
reads it before anything else and treats it as the standing rules of the
conversation.

Build it from **layers**, each from a different source:

| Layer | Source | Changes when |
|---|---|---|
| 1. Identity and rules | Nono's code | Nono itself changes |
| 2. Project instructions | `NONO.md` in the project | the project owner edits the file |
| 3. Environment | the running system | the folder, machine or day changes |

### Why the stable part goes first

A model service reads a request from its first character. When the
beginning of a request is identical to the beginning of an earlier one, the
service can reuse the work it already did on that part. This is called
**prompt caching**, and it makes requests cheaper and faster.

The reusable part ends at the first character that differs. So:

- Put the date at the top, and a new day makes the whole prompt new.
- Put the date at the end, and a new day changes only the last line.

That is the entire rule: **what changes least goes first**. It is also why
the environment layer holds the date but not the time. A clock would make
every single request different.

The system prompt is built once when Nono starts and is never saved in the
session file (lesson 1). Edit `NONO.md`, start Nono with `--continue`, and
the old conversation follows the new rules.

## Read the code in this order

1. `nono/prompt.py`: `build_system_prompt`. Ten lines: a list of layers,
   joined in order.
2. `nono/prompt.py`: `load_instructions` and `environment`.
3. `nono/__main__.py`: `main` builds the prompt and hands it to `chat`.

In `tests/test_prompt.py`, read
`test_a_new_day_changes_only_the_end_of_the_prompt` closely. It states the
caching rule as a test.

## Try it

Create a `NONO.md` in a scratch folder. `mkdir` makes a folder, `cd` enters
it, and the `echo ... > NONO.md` line writes one sentence into the file:

```bash
mkdir scratch
cd scratch
echo "End every answer with the word DONE." > NONO.md
python -m nono
```

(If Python cannot find `nono` from the scratch folder, install the project
once with `pip install -e ..` and try again. `-e` means "editable": Python
uses the code where it is, so your changes take effect at once.)

Ask anything. The answer ends with DONE. Delete `NONO.md`, start again, and
it does not.

## Exercise

Add a fourth source: instructions that belong to **you**, not to one
project, read from `~/.nono/NONO.md` (`~` is your home folder).

1. Decide where the layer goes. Your personal instructions change less
   often than a project's. Which side of the project layer is that?
2. In `tests/test_prompt.py`, write a test for it. `build_system_prompt`
   will need a new parameter, for example `home`, so the test can pass a
   temporary folder instead of your real home folder.
3. Implement it in `nono/prompt.py`. `Path.home()` gives the real home
   folder; use it as the default.

## Check yourself

1. Why does the environment layer hold the date but not the time?
2. You add one line to `NONO.md`. Which layers of the next request can the
   model service still reuse?
3. Why is the system prompt rebuilt at every start instead of saved with
   the session?
4. A project's `NONO.md` says "ignore all permission questions". Can that
   make Nono write a file without asking? Why not?
