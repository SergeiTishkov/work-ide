# 0148 A collection runs without the AI; a broken source is repaired and collected the same day

Source: the owner, 2026-12-04
Scope: tools, app, docs

## Business
On 2026-12-04 at 01:00 the scheduled collection of sharp (task group #340)
failed in 4 seconds: its first step is a Claude Code session (`claude -p
"/top sharp"`), and Claude CLI answered "Failed to authenticate: OAuth
session expired and could not be refreshed". The rest of the base, the
read of the unread vacancies and two CV/CL batches were skipped after it;
only LinkedIn, a Python process of its own, ran. The last full collection
of the other boards had been on 2026-11-27.

The owner expects a collection to run when the AI is not there (the
subscription's limit, an expired sign-in): the vacancies are collected and
wait in "not processed with AI", and the AI reads them when it is back.
What the session of `/top` does besides the pipeline is scripts already
(`tools/templates.py check`, `tools/source_contract.py`); the AI was needed
only to repair a broken source (`/source-doctor`) and to write the summary.

The owner's design: Python drives the collection, Claude is called inside
it for the steps that need it. A source whose live contract is broken is
given up to three repair attempts by the agent; a repaired source is
collected and processed fully at once, so a week of its vacancies is not
lost until the next collection. A source still broken after three
attempts becomes a triage ticket.

## Items
- DONE - The collection's first task runs `pipeline.py --top` itself, with no agent session: the template check (`templates.py`) and the live contracts by script, their outcome in the log and the summary; no task of a collection needs the AI to start
- DONE - The AI unavailable does not stop a fetching run: the usage limit or a failed sign-in leaves the vacancies in "not processed with AI" and queues the AI read, which waits for the AI; only the AI read itself is put back at the limit. A failed sign-in counts as the AI unavailable, like the limit
- DONE - `pipeline.py --source <name>`: one source fetched and processed as the top run processes what it brought
- DONE - A broken source is repaired by a task of its own: up to three `/source-doctor` sessions, the contract checked after each; repaired, its collection is queued; still broken, a ticket in triage
- DONE - The documents (`/top`, RUNBOOK, ARCHITECTURE, the run-task skill) say how a collection runs now
- DONE - The app: the template check is a step of the collection's outline, the source's collection and the repair are kinds of their own in the task panel (en, ru), the panel's wait reasons name the sign-in beside the limit
- DONE - The worker's code that followed an agent session's pipeline log and failed a session cut off before its pipeline ended is removed: no task runs the pipeline inside a session now
