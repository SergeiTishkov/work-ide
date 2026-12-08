# 0167 Task panel: the bar is a strip that fills again

Source: the owner, 2026-12-09
Scope: app, rules

## Business
Task 0157 (2026-12-07) made the task panel's bar ten characters, a square
for each tenth done: the app that ran then had no bar at all, and the owner
asked for any bar that showed how far. On 2026-12-09 the owner saw "AI check
of the top, 29/172 (16%)" drawn as one square and nine dashes and asked for
the bar as it was before: a strip that fills with the percentage.

## Implementation
- `progressBar` (app.js): a `<progress>` of 100 with the percentage, the
  percentage on hover, as before task 0157 (styles from task 0149).
- A step with no count yet stays still, as task 0157 asked: an empty strip
  with a dashed outline, "no count yet" on hover (not task 0155's moving
  band).
- CLAUDE.md §5 names the bar's form.

## Items
- DONE - The bar a strip filled to the percentage; the empty outlined strip for no count; UI tests
- DONE - CLAUDE.md: the bar's form
