# 0162 LinkedIn's 429: measured, its rule worked out, the waits set from it

Source: the owner, 2026-12-07
Scope: tools, docs

## Business
A LinkedIn run waits out every 429 with 30, 60, then 120 seconds
(`RATE_LIMIT_BACKOFF`), and the walk of 2026-12-07 waited more than an
hour in its first 1.5 hours. The owner clicked the requests of
`C:\repos\linkedin-scroll.http` in a random order. They also met 429s, but
had to wait much less. The idea: collect data and work out how LinkedIn
decides to answer 429 and when it lets requests through again. Then wait as
long as that rule needs, which may be shorter than or different from
30/60/120. The search list and the vacancy page are measured separately and
together, for different queries (.NET has given more trouble than forward
deployed engineer). One hypothesis to test: requests in a random order with
random gaps meet fewer 429s. If it holds, a walk of 20 hours might take 2-3.

Known now:
- The 429s per search page, from the runs' query stats (sharp, 24 runs,
  `runs/linkedin_queries_*.json`):

  | Run | Pages | 429s |
  |---|---|---|
  | 2026-10-22 | 7 784 | 0 |
  | 2026-10-27 | 6 542 | 415 |
  | 2026-11-05 | 4 302 | 4 |
  | 2026-11-10 (17:14) | 4 277 | 493 |
  | 2026-11-20 | 4 615 | 1 329 |
  | 2026-11-27 | 4 919 | 360 |
  | 2026-12-04 | 1 358 | 847 |
  | 2026-12-05 | 2 389 | 1 314 |
  | 2026-12-07 | 3 021 | 1 845 |

  The pacer has been the same since 2026-10-20. 429s per page: 0-0.12
  up to 2026-11-13, 0.29 on 2026-11-20, 0.07 on 2026-11-27, 0.55-0.62 in
  the three December runs.
- The walk of 2026-12-07 (#356, event log): 41-44% of its search requests
  were answered 429, at 1.5-12 s between requests (`_Pacer`). Not one page
  failed all four tries: the 30 or 60 s wait was enough.
- Task 0151 (probes of 2026-12-06/07): at 8-12 s between requests about
  every second request met a 429, and a 60 s wait cleared it. The 429
  answer is a JavaScript challenge page.
- Task 0127: a vacancy's own page (`/jobs/view/`) answers 429 to most
  automated requests: a HEAD got 429 on 1 041 of 1 071. The guest fragment
  (`jobs-guest/jobs/api/jobPosting/<id>`) is asked instead. A sample of 63
  read one by one, 2.5 s apart, while LinkedIn task #296 ran: 25 got 429.
- Task 0144: descriptions read at 01:39 at night got 429. The same pages
  read at midday were read in full.
- The fetcher and the `.http` file send the same User-Agent
  (`WorkIdeJobResearchBot/1.0`).
- The limit is per address. Search and vacancy pages share it. So does any
  other LinkedIn request from the machine, a running walk included.

## Implementation
In outline:
1. From the data at hand, no new requests: the 429 share by keyword,
   country, page depth (start), hour of day and run, from the 24 query
   stats files and the event logs (`runs/linkedin_events_*.jsonl`, per
   request since task 0158: status, ms, try, wait).
2. A probe, run while no LinkedIn run holds the lock
   (`runstate.LinkedInFetch`), each request and its answer written as one
   JSON line:
   - how a 429 ends: after a 429, the next request at 5, 10, 20, 30, 45,
     60, 90 s, in random order, many times; the share that passes at each
     wait;
   - what brings a 429: steady gaps (1.5, 5, 10 s) against random ones of
     the same mean; one query page by page against pages of different
     queries mixed; search pages only against search pages mixed with
     vacancy fragments;
   - by query: .NET developer, C# developer and forward deployed engineer
     in the same countries, in turn, so the time of day weighs on each the
     same;
   - each variant several times, in turns, at different hours: the share
     moves over the day and between days.
3. From those numbers: the waits (`RATE_LIMIT_BACKOFF`, the pacer), and
   whether a walk that mixes pages of several pairs reads faster. Mixing
   pairs delays each pair's merge (task 0153 merges a pair once it is
   read); the gain has to be weighed against that.
4. docs/sources/linkedin.md: the 429 as measured, and the reasoning behind
   the waits.

## Items
- TO DO - The 429 by keyword, country, depth, hour, from the data at hand
- TO DO - The probe; its numbers here
- TO DO - With the owner: the waits and the walk's order, from the numbers
