# Lesson 11: Hardening

Stages 0 to 10 built every part of the harness. This stage adds no new part.
It goes over the failure paths of the parts that exist, because that is
where a harness is really tested: anyone can handle the model behaving
well.

## The problem

Each fix in this stage started from one question: *what happens when this
goes wrong?* Asked of every part, it found seven answers that were not good
enough:

| What went wrong | What happened | What happens now |
|---|---|---|
| The model wrote arguments that are not valid JSON | It was told about a mystery `_raw_arguments` keyword | It is told its arguments were not valid JSON, and shown them |
| The arguments were a list, not an object | The approval prompt crashed Nono | The call is refused in one line, before anyone is asked |
| A file was longer than the output limit | The first 20,000 characters, with no way to read the rest | Whole lines, then a note: which lines, and where to read on |
| The service answered 429 or 503 | The turn ended | Tried again after 1, 2, then 4 seconds |
| The reply was cut off, or was a web page | Nono crashed | A `ModelError`, which the chat reports and survives |
| The summarizer answered with nothing | The older conversation was replaced by an empty summary | The conversation is kept as it was |
| A bug inside the harness raised an exception | Nono crashed | The turn ends with an error; the session goes on |

Four ideas are behind these fixes.

## Idea 1: Check before you ask

A tool call passes through gates, and their order matters:

```
arguments well formed?  ->  allowed?  ->  run
     (check_args)          (permissions)
```

The cheap check that needs nobody goes first. Asking the person costs their
attention; asking about a call that could never run wastes it, and in the
old order the prompt itself crashed on arguments it did not expect. Read
`check_args` in `nono/tools.py`, then `ToolRegistry.execute`.

Every refusal is still text for the model, never an exception. A good
refusal says what to do next: "save needs path" is something the model can
act on; a Python traceback is not.

## Idea 2: Retry what may pass, and only that

Some failures are about *now*: the service is busy (429), overloaded (503),
or the network dropped. The same request a moment later usually works.
Other failures are about the request: a wrong key (401), a malformed body
(400). Sending those again only fails again, more slowly.

So `OpenAICompatModel.complete` sorts failures into two kinds:
`RetryableError` is tried again, and anything else ends the call at once.
Between tries it waits longer each time (1, 2, 4 seconds), which gives a
busy service room to recover; this is called *exponential backoff*. When
the service says how long to wait, in a `Retry-After` header, that wins.

One rule overrides all of this: **a streamed reply is never retried once
text has been shown.** The person has already read the start of the
answer. A second try would print a different start under it. Retrying is
only safe while nobody has seen anything; this is the same reason a payment
form must not simply resend after a timeout.

## Idea 3: A lossy step must never lose

Compaction replaces old messages with a summary. That trade is worth it
only if the summary holds the work. An empty summary is the worst case: the
messages are gone and nothing replaced them.

The fix is a guard at the point of no return: check the summary *before*
replacing anything, and when it is empty, keep the conversation and try
again at the next call. Any step that throws information away deserves the
same guard.

## Idea 4: A bug costs one turn, not the session

The session file is written as the conversation happens (lesson 1), so at
any moment everything said is already safe on disk. That makes it cheap to
survive an unexpected error: repair the conversation the way Ctrl-C does,
say what happened, and wait for the next message. The bug still needs
fixing, but it no longer throws the person out of their work.

## Continuous integration

The repository now runs its tests on every pull request, on Linux and
Windows, with the oldest and newest Python it supports
(`.github/workflows/test.yml`). The tests need no key and no network, so CI
runs them exactly as you do. A pull request shows a green check or a red
cross before anyone merges it.

## Read the code in this order

1. `check_args` and `ToolRegistry.execute` in `nono/tools.py`
2. `read_file` in `nono/tools.py`, then `tests/test_tools.py`
3. `RetryableError`, `complete` and `_send` in `nono/model.py`, then
   `tests/test_model.py`: the fake `urlopen` plays a script of failures
4. `EmptySummary` and `ContextManager.fit` in `nono/context.py`
5. The `except Exception` branch of `chat` in `nono/__main__.py`

## Exercise

1. **Add jitter.** When many clients are rate-limited at the same moment,
   they all retry after exactly 1, 2 and 4 seconds and collide again. Add a
   small random amount to each wait in `complete`. Write the test first;
   pass a seeded `random.Random` in, so the test stays exact.
2. **Check one type.** `check_args` does not check types. Make it refuse a
   string where the schema says `integer`, with a message the model can act
   on. Which tools would this change, and could it refuse a call that works
   today?
3. **Find an eighth.** Pick one part of the harness and ask what happens
   when it goes wrong. Write the failing test before the fix.

## Check yourself

1. Why does the argument check come before the permission check, and not
   after?
2. Which of these should be retried: HTTP 400, 401, 429, 503, a dropped
   connection? Why?
3. A streamed reply drops after "The answer is". Why does Nono not try
   again, although the same failure before any text would be retried?
4. What made it safe to survive an unexpected exception in the chat, when
   it would not be safe in most programs?
5. The token estimate became about 35 times faster but gives the same
   numbers. How can you be sure of the second part?
