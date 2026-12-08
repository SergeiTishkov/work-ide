# 0164 LinkedIn vacancy pages: a short retry after a 429, and one session

Source: agent, from task 0163's probe, 2026-12-08
Scope: tools, docs

## Business
A vacancy's description is read from its own page (`/jobs/view/<id>/`,
`fetch_linkedin.fetch_page_facts`, used by `enrich_descriptions` and the
walk's description loop). A 429 there is not asked again: the vacancy
keeps no description, and the stack gate then judges it by its card alone
(three quarters rejected without a description, measured 447 of 621).

Measured in task 0163's third probe (2026-12-08, 06:35-07:05 local,
`with_views`, a new connection a request, 1.5 s apart): 0.34 of vacancy page
requests met a 429 (113 of 331). For search pages the same probe measured
that a request 3 s after a 429 goes through in 0.93 of cases, and that one
session (connection and cookies kept) met fewer 429s than a new connection
a request (0.12 against 0.17-0.21 at 0.5 s).

## Implementation
In outline:
- fetch_page_facts: after a 429, ask again after 3 s, a few times
  (`RATE_LIMIT_BACKOFF`'s start), before "failed";
- the same session as search pages (`_search_session`), or a measurement
  first that it helps vacancy pages too (a probe block, while no LinkedIn
  run holds the lock);
- the pause between vacancy pages (`PAUSE_SECONDS`, 1.5 s): measured faster
  only for search pages so far.

## Items
- TO DO - Probe: vacancy pages through one session, 0.5 and 1.5 s, against a new connection
- TO DO - fetch_page_facts asks again after a 429; tests
- TO DO - docs/sources/linkedin.md
