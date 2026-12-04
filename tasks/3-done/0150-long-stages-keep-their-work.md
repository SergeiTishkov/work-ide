# 0150 A long stage of a run keeps its work as it goes; a run started again goes on from there

Source: the owner, 2026-12-04
Scope: tools, docs

## Business
The owner, 2026-12-04: a task cut off should start again from where it stopped, not from the start. Measured on the last 25 pipeline logs of sharp: the open-check of the unread vacancies takes up to 5 h, the link check up to 2 h, the missing descriptions 43 min. Each writes its findings into the records in memory, and the base is saved once, at the end of the run: a run cut off loses all of it, and the next one checks and reads the same vacancies again. The link check and the description read already skip what was checked or read recently, so saving the records as they go is enough for them; the open-check of the unread asks every unread vacancy again (recheck 0 h).

## Implementation
- `pipeline.Keeper`: the records a stage changed, upserted every 120 s and at the stage's end.
- `on_done` hooks in `link_check.check_links`, `availability.check` (with the fragment's facts), `enrich_descriptions.enrich` and `read`.
- `run_unread`: LinkedIn's fragment text applied and saved as it comes; another board's vacancy found open in the last 24 h and not read since goes to the page read without a check (`opened_lately`).

## Items
- DONE - Work out the plan and write it here as the next items
- DONE - The link check and the description read of the rest run save what they changed as they go
- DONE - The open-check of the unread saves as it goes, and a run started again reads the ones found open instead of asking them again
- DONE - The documents (ARCHITECTURE, RUNBOOK) say so
