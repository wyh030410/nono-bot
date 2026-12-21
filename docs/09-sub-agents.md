# Lesson 9: Sub-agents

Stage 9 of the [roadmap](../ROADMAP.md). Nono can now hand a sub-task to a
second agent that works in a context of its own and returns only the answer.

## The problem

Ask "where are sessions written to disk?" and Nono may run ten searches and
read five files to find out. The answer is one sentence. But all fifteen
tool results stay in the conversation for the rest of the session. They
fill the context window (lesson 5), cost tokens on every later request, and
bury the parts that matter.

The work was needed. Keeping its details was not.

## The idea

A **sub-agent** is the same loop from lesson 0, run a second time with a
**fresh conversation**.

```
main agent                              sub-agent
----------                              ---------
calls delegate(task)   ------------->   [system prompt, task]
                                        grep, read, grep, read ...
gets one tool result   <-------------   its final reply
(the reply, nothing else)               (its conversation is thrown away)
```

To the main agent, `delegate` is an ordinary tool: it takes a string and
returns a string. Everything in between happens somewhere else and is
dropped.

Exactly two things cross the boundary:

| Direction | What crosses | Consequence |
|---|---|---|
| in | the task, as text | The sub-agent knows **nothing** else. The task must carry all the context it needs. |
| out | the final reply, as text | The main agent sees **nothing** else. The reply must be complete on its own. |

That boundary is the whole concept. A sub-agent is not a smarter agent. It
is a way to spend context in one place and keep the result in another.

### What a sub-agent may do

Nono's sub-agents are deliberately limited:

- **Only tools that read.** A sub-agent runs unattended, and "no answer
  means no" (lesson 2), so a changing tool would be refused anyway. Not
  offering it is clearer than refusing it.
- **No `delegate` tool.** A sub-agent cannot start another one, so the
  chain cannot grow without end.
- **A step limit of its own.** When it runs out, it must answer with what
  it has, exactly as in lesson 0.

### When to delegate, and when not

Delegating is not free. The sub-agent starts from zero, and may re-read
files the main agent already knows. It is worth it when the work is large
and the result is small: a broad search, a survey of many files. It is not
worth it for one read, or when the main agent needs the details themselves.

## Read the code in this order

1. `nono/subagent.py`: `delegate_tool`. The inner `delegate` function is
   four statements. Find the line where the fresh context is created and
   the line where everything but the reply is dropped.
2. `nono/subagent.py`: `SUB_SYSTEM`. Each sentence answers a way a
   sub-agent could go wrong.
3. `nono/tools.py`: `ToolRegistry.read_only`.
4. `nono/__main__.py`: where the tool is registered in `main`.

In `tests/test_subagent.py`, read the first two tests. One proves what the
sub-agent cannot see; the other proves what the main agent cannot see.

## Try it

```bash
python -m nono
```

Ask: "Use a sub-agent to find every place where the session file is written
to, and tell me the function names." You see the delegate call and, under
it, the sub-agent's own tool calls, indented:

```
  · delegate {'task': '...'}
      · grep {'pattern': '...'}
      · read_file {'path': 'nono/session.py'}
```

Read the task Nono wrote. Would it be enough for someone who knows nothing
about your conversation? That is exactly the sub-agent's position.

Then exit and open the session file. The sub-agent's searches are not in
it. Only its reply is, as the result of `delegate`.

## Exercise

The main agent cannot tell whether a sub-agent answered after one step or
gave up at the limit. Give it that information.

1. In `tests/test_subagent.py`, write
   `test_the_result_says_when_the_step_limit_was_reached`. Use
   `max_steps=2` and a script that never stops calling tools, as
   `test_a_sub_agent_that_runs_out_of_steps_still_reports` does. Assert
   that the result of `delegate` ends with a note such as
   `[The sub-agent reached its step limit; this answer may be incomplete.]`
2. In `nono/subagent.py`, add the note. `run_loop` returns a `LoopResult`;
   look at its fields in `nono/loop.py`.
3. Check that a sub-agent which finishes normally gets no note. Is there
   already a test that proves it, or do you need one more?

## Check yourself

1. What does the sub-agent know about the main conversation? What does the
   main agent learn about the sub-agent's work?
2. Why must the task text be written more carefully than a message to a
   colleague who sat in the same meeting?
3. Why can a sub-agent here not call `delegate`?
4. Give one task where delegating wastes more than it saves.
