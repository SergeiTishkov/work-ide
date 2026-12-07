# 0160 A LinkedIn pair put off is tried up to twenty times

Source: the owner, 2026-12-07
Scope: tools, docs

## Business
Task 0159 brought a pair with a query given up back at the end of the
walk, two times at most. The owner does not want to lose its vacancies:
a pair alone at the end is tried up to 20 times with 120 seconds between
tries. Pairs put off take turns at the end of the queue. A pair that has
failed 20 times in all is dropped from this run and left to the next one,
as before.

## Implementation
- `fetch_linkedin.walk_pairs`: one queue of pairs put off in place of
  `DEFER_ROUNDS`. A pair goes back to the end of the queue while it has
  given up fewer than `MAX_PAIR_FAILURES` (20) queries in all. If the pair
  read last is the same pair, it waits `LONE_RETRY_SECONDS` (120) first.
  Events: `pair_waits`, and `pair_given_up` with its failures.
- docs/sources/linkedin.md.

## Items
- DONE - The queue, the limit, the lone wait; tests
- DONE - Docs
