# Lesson 6: Streaming and slash commands

Stage 6 of the [roadmap](../ROADMAP.md). Nono now shows a reply while it is
being written, and it understands commands that begin with `/`.

## Part 1: Streaming

### The problem

Until now Nono waited for the complete reply and then printed it. For a
long answer that is ten or twenty seconds of an empty screen. You cannot
tell whether it is working, and you cannot stop it early when it starts in
the wrong direction.

### The idea

Ask the service to **stream**: to send the reply in small parts over one
open connection, as the model produces them. The format is called
**server-sent events** (SSE). It is plain text, one event per line:

```
data: {"choices": [{"delta": {"content": "Hel"}}]}

data: {"choices": [{"delta": {"content": "lo"}}]}

data: [DONE]
```

- A line that starts with `data:` carries one part, as JSON.
- `delta` means "what is new since the last part".
- `data: [DONE]` marks the end.

Nono does two things with each part: it prints the text at once, and it
keeps the text. At the end it joins what it kept into the same `Completion`
object the loop has always received. **The loop does not change.** It never
learns whether a reply was streamed.

### Tool calls arrive in parts too

A tool call's arguments are one JSON string, and the stream cuts that
string wherever it likes:

```
part 1:  id "c1", name "read_file", arguments ""
part 2:  arguments '{"pa'
part 3:  arguments 'th": "a.txt"}'
```

No part is valid JSON on its own. Nono joins the fragments and parses the
result only when the stream has ended. Each fragment carries an `index`,
because one reply can hold several calls and their fragments must not be
mixed.

### One small detail: flushing

`print` normally holds text back until a line is complete. Streaming prints
half a line at a time, so each piece is printed with `flush=True`, which
means "show it now".

## Part 2: Slash commands

### The problem

Some instructions are for Nono, not for the model: start over, summarize
now, leave. If you typed them as ordinary messages, the model would have to
interpret them, they would cost a model call, and they would be saved in
the conversation.

### The idea

A line that begins with `/` is handled by the harness and goes no further.
It is never sent to the model and never saved in the session.

| Command | What it does |
|---|---|
| `/help` | show the list of commands |
| `/tools` | list the tools and whether each one asks first |
| `/compact` | summarize the older part of the conversation now (lesson 5) |
| `/clear` | start a new conversation in a new session file |
| `/exit` | leave Nono |

A command is a name, a help line and a function. The function receives the
chat's state (`ChatState`) and may change it. Adding a command means adding
one function and one entry in a table.

## Read the code in this order

1. `nono/model.py`: `iter_sse`, then `read_stream`.
2. `nono/model.py`: `OpenAICompatModel.complete`. The only differences for
   streaming are `"stream": True` in the request and reading the response
   line by line.
3. `nono/loop.py`: the small `ask` helper. That is all the loop knows.
4. `nono/__main__.py`: `show_piece` and `end_line` inside `chat`.
5. `nono/commands.py`: the `COMMANDS` table and `dispatch`.

## Try it

```bash
python -m nono
```

Ask for something long, such as "explain what nono/loop.py does, step by
step". The text appears as it is written. Now compare:

```bash
python -m nono --no-stream
```

The same question gives nothing, then everything at once.

Try the commands: `/help`, then `/tools`. Tell Nono your name, type
`/clear`, and ask for your name. It does not know: `/clear` began a new
conversation. Look in `.nono/sessions`; there are two files now.

## Exercise

Add a `/context` command that reports how full the context is, with the
`usage_line` function you wrote in lesson 5.

1. In `tests/test_commands.py`, write `test_context_reports_the_usage`.
   `run_chat` already builds a chat with a context manager; type
   `/context` and assert on what is shown.
2. In `nono/commands.py`, write the function and add it to `COMMANDS`.
   `state.messages` is the conversation, and `state.context.budget` is the
   budget.
3. Run the tests. `test_help_lists_every_command` now covers your command
   too, without any change. Why?

## Check yourself

1. The loop was not changed for streaming, apart from passing `on_text`
   along. What made that possible?
2. Why can a tool call's arguments only be parsed after the stream ends?
3. You press Ctrl-C in the middle of a streamed reply. Is the half-written
   reply saved in the session? Look at when `add()` is called in the loop.
4. Why are slash commands not saved in the session file?
