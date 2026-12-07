# 0157 The task panel: a bar of characters, step times from the log, stopped tasks kept

Source: the owner, 2026-12-07
Scope: app, tools, rules

## Business
Three things the owner saw in the task panel on 2026-12-07:
- The bar of a step with no count yet (task 0155) was a moving band: it
  said nothing of how far. The owner asked for ten characters, a square
  for each tenth done and a dash for each to go, with the percentage on
  hover; progress by the task's action points, not a time estimate.
- After the app's restart the LinkedIn run's fetch showed 0:23 while it had
  gone on for 2:45: a log read again took its steps' start from the reading.
- "Clear finished" also cleared the stopped tasks (#352, #353): a stopped
  task is not a finished one.

## Implementation
- `progressBar` (app.js): ten characters, `data-percent`, the percentage in
  the title; ten dashes and "no count yet" for a step with no count.
- `steps.js`: a stage's start is its log line's clock (`logTime`), and a
  stage closed by the next one ends at that one's start.
- `taskq.hide` with no ids clears the done and skipped tasks only
  (`CLEARED_AS_FINISHED`); a stopped, failed or interrupted task has a
  button of its own ("Remove from the list", `hideTask`).

## Items
- DONE - The bar of characters; UI tests
- DONE - Step times from the log; unit test
- DONE - "Clear finished" keeps the stopped and failed; their own button; tests
- DONE - CLAUDE.md: the bar's form
