# Lesson 5: Context management

Stage 5 of the [roadmap](../ROADMAP.md). Nono now notices when a
conversation is getting too long, and makes room without losing the task.

## The problem

A model reads a limited amount of text per request. That limit is its
**context window**, measured in **tokens** (a token is a piece of a word;
English text averages about four characters per token).

Every request sends the whole conversation again. Each file Nono reads and
each command it runs adds to it. After enough work the request is larger
than the window, and the service refuses it. The session is dead exactly
when the task is deepest.

## The idea

Before every model call, estimate the size of the conversation. If it is
over a **budget**, make room. There are two ways, and the cheap one goes
first.

### Step 1: trim

Most of the bulk is old tool results: a 4,000-character file the model read
twenty messages ago. The model already used it, and it can read the file
again. So replace the content of old, long tool results with one line:

```
[This old tool result was removed to save space. Run the tool again if you need it.]
```

The message itself stays. The API requires every tool call to have a
result, so a result can be emptied but never deleted.

### Step 2: compact

If trimming is not enough, ask the model to **summarize** the older part of
the conversation, and replace that part with the summary. The most recent
messages are kept word for word, because that is where the work is.

```
before:  [system] [m1] [m2] ... [m40] [m41] ... [m50]
after:   [system] [summary of m1..m40] [m41] ... [m50]
```

The summary is only as good as its instructions. Read
`SUMMARY_INSTRUCTIONS` in the code: it asks for the user's goal, the
decisions, the files, and what is still to do. A summary that says "we
discussed the code" would lose the task.

### Three rules

- **Do nothing while there is room.** Changing old messages changes the
  beginning of the request, which ends prompt caching (lesson 4). Pay that
  price only when you must.
- **Never split a call from its result.** If the kept part would begin with
  a tool result, the cut moves back to include the call it answers.
- **The file is still append-only.** A compaction adds one line to the
  session file. The line says: from here on, the conversation is this
  summary plus the last N messages. The old lines stay, so the history is
  complete for a person, and `--continue` rebuilds the compacted view.

### About the estimate

Nono has no tokenizer (that would be a dependency), so `estimate_tokens`
guesses from the character count. It is not exact. That is fine for a
budget, as long as the budget leaves a margin below the real window.

## Read the code in this order

1. `nono/context.py`: `estimate_tokens`, then `trim`.
2. `nono/context.py`: `ContextManager.fit` and `compact`. Find the `while`
   loop that keeps a result with its call.
3. `nono/loop.py`: the `prepare` parameter, called before each model call.
4. `nono/session.py`: `record_compaction` and `apply_compaction`.
5. `nono/__main__.py`: `make_room` inside `chat` connects them.

## Try it

Set a very small budget so that compaction happens quickly. `export` sets an
environment variable for the programs started from this terminal:

```bash
export NONO_CONTEXT_TOKENS=1500
python -m nono
```

Ask Nono to read two or three files, one question at a time. Soon you see:

```
  · the conversation was long, so its older part was summarized
```

Ask "what was the first thing I asked you?" to see how well the summary
kept it. Then exit and look at the session file: the old messages are all
still there, followed by a `"compaction"` line.

Remove the small budget when you are done:

```bash
unset NONO_CONTEXT_TOKENS
```

## Exercise

Write a function that reports how full the context is. The next lesson's
exercise will turn it into a slash command.

1. In `tests/test_context.py`, write a test for
   `usage_line(messages, budget)`. For a conversation estimated at about
   250 tokens and a budget of 1,000, it should return a string that
   contains the number of messages, the estimate and `25%`.
2. Implement `usage_line` in `nono/context.py` with `estimate_tokens`.
3. Decide what it returns when the estimate is above the budget, and write
   a second test for that.

## Check yourself

1. Why is an old tool result replaced with a note instead of deleted?
2. Why does Nono not trim on every turn, to keep the conversation small all
   the time?
3. The session file is never rewritten. How does `--continue` still load
   the compacted conversation?
4. What is lost when a conversation is compacted, and how do the summary
   instructions try to limit that?
