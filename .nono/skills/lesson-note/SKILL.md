---
description: How to write the lesson note for a roadmap stage. Use when asked to write or revise a file in docs/.
---
# Writing a lesson note

A lesson note teaches one stage of ROADMAP.md to someone who is building
their first agent harness. It lives at `docs/NN-topic.md`, where NN is the
stage number with two digits.

## Before writing

1. Read `ROADMAP.md` and find the stage's row: the feature and the concept.
2. Read the stage's code and its tests.
3. Read `docs/01-sessions.md` as the model for tone and length.

## Sections, in this order

1. **Title and one sentence**: `# Lesson N: Topic`, then what Nono can do now.
2. **The problem**: what was impossible or dangerous before this stage.
3. **The idea**: the concept in plain words, before any code. One idea at a
   time. Define each new term where it first appears.
4. **Read the code in this order**: a numbered list of files and functions,
   from the smallest piece that carries the idea outwards.
5. **Try it**: commands to run, with every part of each command explained.
6. **Exercise**: a small task for the reader. State the steps; do not give
   the solution.
7. **Check yourself**: three or four questions that the note answers.

## Rules

- Write in English, in short sentences.
- Explain the concept before the code.
- Never write the solution to the exercise.
- After writing, update the stage's status in `ROADMAP.md`.
