# 0145 Task files take dated comments in their own section

Source: the owner, 2026-11-30
Scope: tasks, rules

## Business
A task file had one way to take something new: rewrite its text or add an
item. Some additions are neither: findings from a session, an idea for later,
an observation that bears on the task but is not agreed work. Rewriting the
Business with them loses who said what and when; an item makes them look
like work owed. The owner, 2026-11-30, asked for comments: a separate unit
with its date and its text, kept in its own section under the items, so the
task's own text stays as it was written. The first use was the findings of
the hand-written cover letters on 2026-11-30, added to 0125.

## Implementation
The format lives in `tasks/README.md` ("Comments"): a `## Comments` section
after the items (and the sub-tickets), a line of 72 underscores before the
section and between comments, the same separator `emergency.md` uses. Each
comment opens with a `### Comment YYYY-MM-DD` heading. `tests/test_tasks.py`
stops reading items at `## Comments`, so a comment can quote an item without
being counted as one, and checks the section's shape. A commit that only adds
a comment changes a task file only and needs no task of its own.

## Items
- DONE - The format in tasks/README.md, "Comments", and the items section no longer has to be the last
- DONE - The task skill names the comments
- DONE - tests/test_tasks.py: items end at ## Comments; the section comes after the items, opens after a separator, and every comment has a dated heading and a separator before it
