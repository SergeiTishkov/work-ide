---
description: The fast daily cycle - the top vacancies first, about an hour
---

The fast cycle for the top vacancies (the owner, 2026-10-17: collect, check
remoteness by script, check the remote ones with AI, polish, CVs; the rest
afterwards). It runs as a task of the queue (`tools/taskq.py`, task 0056):
"Collect" in the app and `python tools/taskq.py collect <p>` add it with
LinkedIn, the rest of the base and the CVs as tasks of their own, beside it
or after it. LinkedIn is not in this command (the owner, 2026-10-20): it is
`python tools/pipeline.py --identity <p> --linkedin`, a task beside this
one.

Identity: `$ARGUMENTS` (empty means: establish it in step 1).

## The order

The worker runs the top itself, as `pipeline.py --identity <p> --top`: no
agent session, no AI needed to start (task 0148; before it, a session of
`claude -p "/top <p>"` that a failed sign-in stopped before any fetch,
2026-12-04). This command adds it and reports on it.

1. `python tools/identity.py which` — establish the identity. If several exist
   and it is unclear which is meant, ask; do not guess.
2. `python tools/taskq.py collect <p>` — add the collection, and follow it as
   the `run-task` skill says (`taskq.py wait <ids>` in the background, its log
   with `taskq.py log <id>`). Do not run the pipeline in this session.
   What the top run does, in order:
   - the identity's template checked by script (`templates.update_available`):
     a template that moved ahead is named in the log and the result, nothing
     is updated (`python tools/templates.py update --identity <p>` is the
     person's call);
   - the live contract of every source; a broken one is still fetched as
     its fetcher stands, and gets a `repair` task of its own
     (`tools/source_repair.py`: up to 3 `/source-doctor` sessions; repaired,
     the source is collected alone with `pipeline.py --source <name>` and a
     CV/CL batch follows; not repaired, a ticket in `tasks/1-triage`);
   - fetch every enabled source but LinkedIn;
   - the remote check by script: the pages of the top classes and of what
     this run brought, then a rescore of those;
   - the AI check of the top classes (`tools/ai_screen.py`, with the brief of
     `tools/ai_brief.py`), then a rescore. The AI not available (the usage
     limit, a failed sign-in): the run goes on without it, the vacancies it
     did not read stay "not processed by the AI", and an `ai` task reads
     them when the AI answers;
   - links, direct application channels and company facts of the top;
   - selection.
   If it says `SKIPPED: identity '<p>' is inactive`, the person turned the
   identity off: say so; do not turn it on.
3. A short summary from the logs: **what was collected** (the pipeline's
   `collected` line, as it is: LinkedIn is fetched by its own run), how many
   hot leads and worth-a-look there are, how many the AI check turned down,
   how many wait for the AI, the template note, what the fetch reported as
   broken or blocked and which repairs were queued.

Not in this command: the checklist read of `/run` (step 5), employer
reputation (a button on the vacancy in the app, `tools/reputation_lookup.py`),
and everything below the top classes. The whole base is
processed by `python tools/pipeline.py --identity <p> --rest`, which the
queue runs after the top and LinkedIn of the same collection. `remote_unconfirmed` gets no processing after its page
was read once.
