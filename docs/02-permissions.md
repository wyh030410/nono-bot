# Lesson 2: Permissions

Stage 2 of the [roadmap](../ROADMAP.md). Nono can now create and edit files,
and it asks you before it does.

## The problem

Until now Nono could only read. A mistake cost nothing. The moment a tool
can change a file, a wrong call can destroy work. The model chooses the
calls, and a model can be wrong, or can be misled by text it read in a file.
So the decision to run a call cannot belong to the model.

## The idea

Put one gate between "the model asked for a call" and "the call runs". The
gate gives every call one of three decisions:

| Decision | Meaning |
|---|---|
| allow | run it without asking |
| ask | show the exact call to the person and wait |
| deny | never run it |

Three rules make the gate trustworthy:

- **The default comes from the tool, not from the model.** Each tool states
  whether it changes anything (`changes=True`). Tools that only read are
  allowed. Tools that change things ask.
- **An approval covers one exact call.** "Yes" to writing `a.txt` is not a
  yes to writing `b.txt`. Even "always" remembers only that tool with those
  arguments, and only until Nono exits.
- **No answer means no.** If nobody can be asked (a test, a script, a closed
  terminal), a changing call is refused.

A refusal is not a crash. It goes back to the model as the tool's result, in
plain text. The model reads it and can explain, or try something else.

## Read the code in this order

1. `nono/permissions.py`: `decide` and `check`. `decide` is the table above.
   `check` is the whole gate, about 20 lines.
2. `nono/tools.py`: the `changes` field on `Tool`, and the four lines in
   `ToolRegistry.execute` that call the gate. Every call passes through that
   one place, so no tool can skip it.
3. `nono/tools.py`: `write_file` and `edit_file`. Note that `edit_file`
   refuses when the text to replace appears zero times or more than once: an
   edit must be unambiguous.
4. `nono/__main__.py`: `terminal_asker` builds the question you see.

Start with `tests/test_permissions.py`. Each test name is one rule.

## Try it

```bash
python -m nono
```

Ask Nono to create a file named `hello.txt` with one line in it. Before
anything is written you see the call and a question:

```
Nono wants to run write_file:
    path: hello.txt
    content: hello
Allow? [y]es / [n]o / [a]lways for this exact call >
```

Type `n`. Nono tells you it was refused, and the file does not exist. Ask
again and type `y`. Now it does.

Then ask Nono to read the file. It does so without a question, because
`read_file` changes nothing.

## Exercise

`edit_file` with an empty `old` text is refused, but for the wrong reason.
Try it in a test and read the message: it says the text "appears N times",
which will confuse the model.

1. In `tests/test_permissions.py`, write
   `test_edit_file_refuses_an_empty_text_to_replace`. Create a file, call
   `edit_file` with `"old": ""`, and assert that the output contains a clear
   reason such as `must not be empty`.
2. Run `pytest` and watch it fail.
3. Fix `edit_file` in `nono/tools.py` so the test passes. One `if` and one
   `raise ValueError(...)` are enough.

Write the test first. Seeing it fail proves that the test can catch the bug.

## Check yourself

1. Why does the tool, and not the model, say whether a call changes things?
2. You answered "always" to `write_file` for `a.txt`. Nono now wants to
   write `a.txt` with different content. Are you asked again? Why?
3. Why is a refusal returned to the model as text instead of raised as an
   exception that stops the turn?
4. `ToolRegistry()` with no permissions refuses changing tools. What would
   go wrong if the default were to allow them?
