# 0155 A progress bar on every LinkedIn step

Source: the owner, 2026-12-07
Scope: tools, app, rules, docs

## Business
On 2026-12-07 the LinkedIn run (#355) showed "Fetch vacancies" for 2:28
with no bar: the app draws a step's bar from a progress line with a
percentage, and the walk's first one came after its first pair, which
LinkedIn's 429s held for hours. The load of the base (40 s to 7 minutes),
the save (2-3 minutes), the selection (half a minute), near-duplicates and
companies never logged one. The owner asked for a bar on every LinkedIn
step, and a rule that every new LinkedIn step has one: how exact it is
matters less than that it shows something.

## Implementation
- `progress.Progress` says 0% as it is made, so every loop with a count has
  a bar from its start; `pulse()` says a line at most every 15 s.
- The LinkedIn walk says each pair as it starts and, by pulse, the page a
  pair is on.
- Counts for the load (per vacancy), the save (per chunk of 5000),
  near-duplicates and companies (per vacancy), the selection (its parts).
- The app shows a moving bar for a running step with no percentage yet (a
  wait for the base, the AI brief).
- The rule in CLAUDE.md §5; `tests/test_pipeline_smoke.py` fails on a stage
  of the LinkedIn run that logs no percentage and is not listed as having
  nothing to count.

## Items
- DONE - 0% at the start of a count; pulse()
- DONE - The walk: each pair, the pages of a pair
- DONE - Load, save, near-duplicates, companies, selection counted
- DONE - The app's moving bar for a step with no count
- DONE - The rule (CLAUDE.md), its test, docs/sources/linkedin.md
