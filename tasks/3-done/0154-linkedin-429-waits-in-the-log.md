# 0154 Each LinkedIn 429 wait is said in the log

Source: the owner, 2026-12-07
Scope: tools, docs

## Business
On 2026-12-07 the LinkedIn run (#355) logged nothing for an hour on its
first pair: LinkedIn answered 429, and the fetcher waited 30, 60 and 120
seconds per page without a line. Between two pairs the log is silent, and
the process neither used the CPU nor held a connection while it waited, so
the run was taken for hung (and #352 was stopped for the same reason). The
owner asked for a line on each 429.

## Implementation
- `fetch_linkedin._fetch_search_page` tells `say` of each wait (429 or a
  dropped connection) before it starts: the pair, the page, the wait, the
  try that follows, and the count in the walk.
- The walk says it on its count of pairs (`progress.Progress.say`), so the
  line keeps the pair count and its percentage, and the app keeps the step's
  bar.

## Items
- DONE - A line before each wait, on the walk's count of pairs
- DONE - Test; docs/sources/linkedin.md
