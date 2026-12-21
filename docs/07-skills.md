# Lesson 7: Skills

Stage 7 of the [roadmap](../ROADMAP.md). Nono can now be taught how to do a
kind of task, with instructions it reads only when the task comes up.

## The problem

A project has procedures: how to cut a release, how to write a lesson note,
how to add a database migration. Each can be a page long.

`NONO.md` (lesson 4) is always in the system prompt. Put ten procedures
there and every request carries ten pages, although a conversation uses one
of them at most. That costs money, and it crowds the context window that
lesson 5 worked to protect.

## The idea

A **skill** is a folder with a `SKILL.md` file. The file starts with a
short block called **front matter**, between two `---` lines, and the
instructions follow:

```
.nono/skills/release/SKILL.md

---
description: How to cut a release. Use when asked to publish a version.
---
1. Run the tests.
2. Update the version number.
...
```

A skill reaches the model in two steps. This is called **progressive
disclosure**: show a little, and more only when asked.

| Step | What | Where | Cost |
|---|---|---|---|
| 1 | The **index**: name and description, one line per skill | system prompt, always | a few tokens per skill |
| 2 | The **full text** | a tool result, when the model calls `read_skill` | paid only when used |

The model reads the index, notices that the task matches a description, and
calls `read_skill` before it starts. The full text then enters the
conversation as an ordinary tool result.

Two things follow:

- **The description is the most important line.** It is all the model sees
  when it decides. Write *when to use* the skill, not only what it is.
  "Release notes" is weak. "How to cut a release. Use when asked to publish
  a version." is strong.
- **A skill needs nothing new from the harness.** The index is one more
  layer of the prompt (lesson 4). `read_skill` is one more read-only tool
  (lesson 0), so it runs without asking (lesson 2). Skills are built
  entirely from parts you already have.

Skills live in `.nono/skills/`, and unlike the rest of `.nono/` they are
committed to the repository: they are part of the project, not private.

## Read the code in this order

1. `nono/skills.py`: `parse_front_matter`, then `find_skills`.
2. `nono/skills.py`: `skills_index` and `skill_tool`.
3. `nono/prompt.py`: the skills layer in `build_system_prompt`.
4. `nono/__main__.py`: the four lines in `main` that connect them.
5. `.nono/skills/lesson-note/SKILL.md`: a real skill, for this project.

In `tests/test_skills.py`, read
`test_the_full_text_enters_the_conversation_only_when_the_model_asks`. It
states the whole lesson in one test.

## Try it

```bash
python -m nono
```

Type `/skills` to see the index. Then ask: "What are the sections of a
lesson note in this project?" Watch for the line:

```
  · read_skill {'name': 'lesson-note'}
```

Nono was not told to use the skill. It chose to, from the description.

## Exercise

Write a skill of your own for this project.

1. Pick a procedure you have repeated in this project. Ideas: how to start
   a new stage (branch, lesson note, tests, roadmap), or how to write a
   commit message here.
2. Create `.nono/skills/your-name/SKILL.md` with a `description` and the
   steps.
3. Start Nono, check `/skills`, and ask for the task **without naming the
   skill**. Does Nono call `read_skill`?
4. If it does not, the description is the problem. Rewrite it to say when
   the skill applies, and try again.

Step 4 is the real exercise. Most of the work of a skill is its
description.

## Check yourself

1. Why not put every skill's full text in `NONO.md`?
2. The model never calls `read_skill` for a skill that fits the task. What
   is the first thing you would change?
3. Which earlier lessons does a skill reuse, and what did this stage have
   to add that was truly new?
4. Why is `.nono/skills/` committed while `.nono/sessions/` is not?
