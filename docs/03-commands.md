# Lesson 3: Commands and search

Stage 3 of the [roadmap](../ROADMAP.md). Nono can now run shell commands and
search the project with `grep` and `glob`.

## The problem

Reading files one at a time is slow, and an agent that cannot run the tests
cannot know whether its change works. Nono needs to start other programs.
Another program is the least predictable thing a harness touches: it may
never end, print a million lines, or fail without saying a word.

## The idea

A command is a **subprocess**: a separate program that Nono starts and waits
for. Nono cannot control what it does, so it sets limits around it.

| What can go wrong | The limit |
|---|---|
| It never ends | A **timeout**. After it, the command and everything it started are stopped. |
| It prints too much | An **output limit** that keeps the start and the end and drops the middle. |
| It fails | The **exit code** is reported. 0 means success; anything else means failure. |
| It waits for typing | Its input is closed, so it reads "end of input" and moves on. |

Two details matter more than they seem:

- **Stop the whole tree.** The shell starts your program, which may start
  others. Stopping only the shell leaves the rest running. So the command
  gets its own process group, and the group is stopped as one.
- **Keep the end of the output.** A failing test run prints the error last.
  Cutting the output at the first N characters would drop exactly the part
  the model needs.

`run_command` is marked `changes=True`, so the permission system of stage 2
asks before every command. Nothing new was needed for that: the gate was
already in the one place every call passes through.

`grep` and `glob` only read, so they run without asking. They skip `.git`
and similar folders, stop at a fixed number of results, and say so when they
stop, so the model knows the list is not complete.

## Read the code in this order

1. `nono/command.py`: `run_command`. Read the `Popen` call argument by
   argument; each one is one of the limits above.
2. `nono/command.py`: `clip` and `stop_tree`.
3. `nono/tools.py`: `grep`, `glob` and the small `_walk` helper.

`tests/test_command.py` runs real commands. They all call the Python that
runs the tests, so they work the same on Windows, macOS and Linux.

## Try it

```bash
python -m nono
```

Ask: "Run the tests and tell me how many passed." Nono shows the command it
wants to run and waits for your answer. Approve it and compare its summary
with what you see when you run `python -m pytest` yourself.

Then ask: "Where is the step limit defined?" Watch it use `grep` without
asking you, because searching changes nothing.

## Exercise

`grep` is case-sensitive: searching for `todo` does not find `TODO`. Add an
optional `ignore_case` argument.

1. In `tests/test_command.py`, write
   `test_grep_can_ignore_case`. Search for a lowercase word in a file that
   holds it in uppercase, once without the argument (no match) and once with
   `"ignore_case": True` (one match).
2. In `nono/tools.py`, add the parameter to the `grep` function and pass
   `re.IGNORECASE` to `re.compile` when it is true.
3. Add the argument to the tool's JSON Schema, with a description. Without
   that, the model does not know the argument exists.

Step 3 is the one people forget. The function is for Python; the schema is
for the model.

## Check yourself

1. A command prints nothing and exits with code 1. What does the model see,
   and why is that enough for it to act?
2. Why does `clip` keep the start and the end instead of only the start?
3. What would happen to `npm install` or `python` with no arguments if the
   command's input were not closed?
4. Why do `grep` and `glob` say when they stopped early?
