# 0149 An interrupted LinkedIn walk goes on from the pair it stopped at; every task with a count has a progress bar

Source: the owner, 2026-12-04
Scope: tools, app, docs

## Business
The LinkedIn run of sharp (#341) walks 189 (keyword, country) pairs; on 2026-12-04 it was at 32/189 after six hours with 548 answers 429, about 31 hours left by its own estimate. An interruption (a worker restarted, the machine off, a crash) starts the walk from the first pair again: everything read before is lost. The owner asks for the walk's progress to be kept so that a run started again goes on from where it stopped, and for a progress bar on the task, since the run is long. Then (the same day): a progress bar on every task
whose progress can be counted, and a task cut off started again from where
it stopped rather than from the start, where that is possible.

Measured on the last 25 pipeline logs of sharp: fetch LinkedIn up to 22 h
(8 h on average), the open-check of the unread vacancies up to 5 h, the
link check up to 2 h, the missing descriptions 43 min; the rest of the
stages under half an hour. The AI read wrote its answers at the end of the
screen: a run cut off lost every answer it had paid for. A CV/CL batch
already skips the documents made.

## Implementation
- `fetch_linkedin.fetch(checkpoint_to=, checkpoint_run=)`: the walk saved after every pair and every 10 description reads; resumed when the pairs match.
- `pipeline.fetch_linkedin_apart`: `runs/linkedin_walk.json`; a resume keeps the first run's start and coverage; older than LINKEDIN_FULL_DAYS starts anew; removed once staged, kept after a crash.
- `ai_screen.screen`: each answer upserted as it comes.
- App: a `<progress>` bar from the pipeline's "(N%)" lines on the running step, on the task while its steps are folded, and from a batch's index of total.

## Items
- DONE - Work out the plan and write it here as the next items
- DONE - The LinkedIn walk is kept as it goes and a LinkedIn run started again goes on from it
- DONE - The AI read saves each answer as it comes, so a run cut off keeps what it paid for
- DONE - A progress bar on every running task and step whose log counts its progress (the pipeline's stages, a CV/CL batch)
- DONE - The documents (ARCHITECTURE, RUNBOOK) say so
