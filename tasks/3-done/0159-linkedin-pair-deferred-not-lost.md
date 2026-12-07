# 0159 A LinkedIn pair with a query given up is read again, not lost

Source: the owner, 2026-12-07
Scope: tools, docs

## Business
The owner was worried that a pair such as "forward deployed engineer" would
be lost entirely after a 120-second wait and one more 429. They asked for the
pair to be put off while another pair is read, instead of dropped.

Measured before the change, over five walks: 0-6 queries given up per walk
(out of 163-559, under 360-1 845 429s). What the pair had read before giving
up was merged. The pair stayed uncovered and was read again by the next run,
from page 1. A stop in the middle of a pair lost everything that pair had
read: the walk of 2026-12-07 was in a pair of ~116 pages.

## Implementation
- `fetch_linkedin.walk_pairs`: a pair with a query given up is handed to
  on_pair as failed, then read again after the other pairs, up to
  `DEFER_ROUNDS` (2) times. Its given-up queries go on from the page they
  stopped at, and its ended queries are not asked again. `started_at` stays
  that of the first read. Events: `query_resumed`, `pair_given_up`, and
  `round` and `deferred` on the pair events.
- `on_part`: a pair's vacancies so far, every `CHECKPOINT_PAGES` (10) pages.
  `pipeline.walk_linkedin` keeps them as one `partial` pending entry per
  pair. That entry covers nothing, and the pair's end replaces it.
- `linkedin_watch`: a pair read again counts once. The summary shows the
  pairs to be read again, the pairs given up, and the queries resumed.
- `pages_read_before`: a pair's queries that appear twice in one stats file
  add up.
- docs/sources/linkedin.md.

## Items
- DONE - Defer and resume given-up queries; tests
- DONE - Checkpoint a pair's vacancies every ten pages; pipeline smoke test
- DONE - The watcher counts a re-read pair once; test
- DONE - Docs
