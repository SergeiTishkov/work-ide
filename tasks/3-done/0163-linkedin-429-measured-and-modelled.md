# 0163 LinkedIn's 429: measured, its rule worked out, the waits set from it

Source: the owner, 2026-12-07
Note: first filed as 0162 (commit 7d11e35), a number another task took first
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
- The `.http` file sends the fetcher's User-Agent without the identity's
  contact (`WorkIdeJobResearchBot/1.0`).
- The limit is per address. Search and vacancy pages share it. So does any
  other LinkedIn request from the machine, a running walk included.

### From the data at hand (step 1, 2026-12-07)
24 query-stats files (2026-10-20 to 2026-12-07, sharp), split at
2026-11-14; hours are local (UTC+4), taken from the run's start plus the
seconds of the queries before.

| | up to 2026-11-13 | 2026-11-20 on |
|---|---|---|
| Pages / 429s | 83 987 / 2 814 | 16 302 / 5 676 |
| 429 per page | 0.03 | 0.35 |
| .NET, C# keywords | 0.05 | 0.39 |
| forward deployed, AI engineer | 0.02 | 0.24 |
| Hours 01-02 | 0.01 | 0.15-0.18 |
| Hours 12-19 | 0.04-0.14 | 0.41-0.56 |
| Hours 22-00 | 0.01-0.02 | 0.60-0.75 |
| Top pairs / narrower queries | 0.03 / 0.03 | 0.35 / 0.35 |

- Countries differ little (0.26-0.48 in the later period); the keyword
  and the hour differ more. The keyword's figure mixes in the hour: the
  walk reads keywords in a fixed order.
- The walk of 2026-12-07 (#356, 583 requests, 16:20-20:00 UTC): 11-13
  429s in every 10 minutes whatever the number of requests in them
  (19-37). Between two 429s a median of one page went through (mean
  1.37, at most 12). The try after a 30 s wait went through 175 times of
  204, after 60 s 23 of 30, after 120 s 4 of 7. The first try after a
  page that went through met a 429 in 205 of 340.
- Other LinkedIn requests from the machine, from the base (each LinkedIn
  record keeps only its last link check and its last description read,
  so these are lower bounds): on 2026-11-13 the rest run's link check
  sent 115 642 HEAD requests to /jobs/view/, 429 to all but 2 468 (task
  0127 stopped it on 2026-11-20). Since then, by day: 30-860 posting
  checks (availability, guest fragment) and 300-1 600 description reads,
  up to 528 of them failed (2026-12-04). Description reads and
  availability checks do not take the LinkedIn lock: they run beside a
  walk, on the same address. The high-429 period began with the first
  walk after 2026-11-13, but 2026-11-27 was low (0.07), so this does not
  explain it on its own.
- So the walk's pace is its own cycle: a 429, 30 s, one page, the next
  request meets a 429. Whether a shorter wait goes through as often is
  what the probe measures first.

## The first probe (2026-12-08, 01:25-03:46 local, sharp)
Seven strategies, two cycles of 10-minute blocks in random order, 1 408
requests (`runs/linkedin_probe_2026-12-08_012421.jsonl`). Search pages that
went through per minute, and the 429 share of search requests:

| strategy | pause after 200 / wait after 429 | pages/min | 429 share |
|---|---|---|---|
| walk (today's waits, no pacer) | 1.5 s / 30 s | 5.49 | 0.24 |
| wait10 | 1.5 s / 10 s | 10.76 | 0.25 |
| wait5 | 1.5 s / 5 s | 15.98 | 0.24 |
| slow | 8 s / 15 s | 3.21 | 0.40 |
| mixed (random query and page) | 1.5 s / 30 s | 4.47 | 0.28 |
| chaos (random pages, random pauses) | 1-8 s / 5-20 s | 3.83 | 0.45 |
| with_postings (3 fragments a page) | 1.5 s / 30 s | 2.51 | 0.08 (fragments 0.16) |

What the requests show:
- The 429 share stays about 0.25 from 6 to 21 requests a minute; the pages
  that go through grow with the pace. Waiting 30 s after a 429 bought
  nothing: the request after a 5 s wait went through as often (0.75) as
  after 30 s (0.72).
- Slower is worse, not better: after a 200, a request 7-10 s later met a
  429 in 0.58 of cases, one 1.5 s later in 0.24. Random order and random
  pauses (mixed, chaos) brought more 429s, not fewer.
- The chance of a 429 grows with the run of 200s before it: 0.19 after 2,
  0.37 after 4, 0.51 after 6, 0.74 after 7; and with the time since the
  last 429: 0.20 under 15 s, 0.52 at 20-30 s. No cycle tied to the clock
  (shares by phase of 10 s to 10 min are flat).
- Keyword and country: .NET developer 0.30, C# developer 0.28, AI engineer
  0.27, forward deployed engineer 0.25; Netherlands 0.33, others 0.25. Page
  depth 1-10: flat (0.18-0.32).
- A 429 answers faster (median 375 ms against 593 ms for a 200) and is the
  same 24 633-byte page every time. Runs of 429s are short: 182 single,
  64 of two, 16 of three or more.
- The 429 comes from LinkedIn behind Cloudflare: `Server: cloudflare`,
  `X-Li-Fabric` prod-lva1 or prod-ltx1 (two data centres), a `__cf_bm`
  cookie set. The fetcher asks with a new connection and no cookies every
  time; a browser keeps both.

## The second probe (2026-12-08, 03:47-05:55 local, sharp)
Six experiments, two cycles of 10-minute blocks, 1 127 requests
(`runs/linkedin_probe_2026-12-08_034658.jsonl`):

| experiment | pages/min | 429 share |
|---|---|---|
| poke (1 s after a 200, every 3 s after a 429) | 16.8 | 0.44 |
| steady5 (a request every 5 s, whatever the answer) | 5.85-6.2 | 0.44-0.47 |
| steady10 | 3.15-3.18 | 0.45-0.46 |
| steady20 | 1.76-1.81 | 0.40-0.42 |
| cross (0.5 s after a 429, one other target) | 2.6 | 0.53 |
| burst (60-300 s quiet, then a request a second) | 0.3-0.4 | 0.54-0.60 |

- A steady pace of 5, 10 or 20 s meets a 429 equally often: no pace slow
  enough to go through.
- Quiet buys nothing: after 60, 120 and 300 s with no request, 0 or 1
  requests went through before the first 429 (seven bursts).
- Right after a 429 the limit still holds, a few seconds later it does
  not: 0.5 s after it, the same page went through 2 times of 15, another
  page of the query 5 of 10, another query 3 of 5, a vacancy fragment 6 of
  8; over all requests after a 429: under 3 s 0.42 went through, 3-6 s
  0.93, 6-12 s 0.92, 12-25 s 1.0 (25), 25-35 s 0.86.
- poke: 233 of 250 pokes went through at the first, 3 s after the 429.
- The 429s came from all three data centres (prod-lva1, prod-ltx1,
  prod-lor1).
- A model from the first probe's pass rates by the status before and the
  gap (after a 200: 0.76 at 1.5 s; after a 429: 0.75 at 5 s) gives 15.7
  pages a minute for 1.5 s / 5 s, against 16.0 measured; for 1.5 s / 3 s it
  gives about 20.

## The third probe (2026-12-08, 05:55-07:35 local, sharp)
3 181 requests (`runs/linkedin_probe_2026-12-08_055505.jsonl`), two cycles:

| strategy | session | pause / wait | pages/min | 429 share |
|---|---|---|---|---|
| session_fast | one session | 0.5 s / 3 s | 40.97, 41.32 | 0.124, 0.124 |
| fast | new connection | 0.5 s / 3 s | 32.9, 29.87 | 0.171, 0.21 |
| session3 | one session | 1.5 s / 3 s | 23.18, 23.13 | 0.166, 0.168 |
| retry3 | new connection | 1.5 s / 3 s | 20.03, 16.84 | 0.209, 0.303 |
| with_views | new connection | 1.5 s / 3 s, 3 vacancy pages a search page | 3.68, 3.68 | search 0.34-0.36, vacancy pages 0.34 |

- One session (connection and cookies kept) met fewer 429s at either pace.
- A quicker pace met fewer 429s, not more, at 0.5 s as at 1.5 s.
- No drift inside a block or between the two cycles of session_fast.
- 429s by data centre: prod-lor1 0.19, prod-ltx1 0.22, prod-lva1 0.22.
- The walk started 07:35 with the second commit's waits (a new connection,
  1.5 s, 3 s after a 429) read 11.7 pages a minute in its first 15 minutes,
  0.45 of requests 429 (page depth 10-20 of forward deployed engineer).

## The change (2026-12-08)
The pause between pages stays 1.5 s (the doubling pacer is gone); a 429 is
waited out 3, 3, 5, 10, 20, 30, 60, then 120 s. The same for availability
checks, which used the pacer and the waits. Expected: about 16-20 pages a
minute against 1.7 of the walk of 2026-12-07.
Then, after the third probe: search pages through one session for the
process, 0.5 s apart (`SEARCH_PAUSE_SECONDS`); vacancy pages (descriptions,
availability) keep 1.5 s (`PAUSE_SECONDS`), not measured faster.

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
- DONE - The 429 by keyword, country, hour, from the data at hand (above; depth is not in the stats)
- DONE - `tools/linkedin_probe.py`: strategies in blocks, each request a JSON line, a summary per strategy; tests
- DONE - The probe's targeted experiments (what the limit keys on, a steady pace, a burst after quiet, pokes after a 429) and the 429's headers; tests
- DONE - The first probe run (strategies); its numbers above
- DONE - The third probe's strategies: a 3 s wait, a 0.5 s pace, a session (connection and cookies kept) against a new connection, the data centre of every answer; test
- DONE - The pacer gone, short waits after a 429 (fetch_linkedin, availability); tests; docs/sources/linkedin.md "How the 429 behaves"
- DONE - The probe's with_views: a search page, then its vacancy pages (/jobs/view/, as the description reader asks them) asked again after a 429; test
- DONE - The second probe and the third; their numbers above
- DONE - Search pages through one session, 0.5 s apart; test; docs
- DONE - The first walk with the session and 0.5 s (#362, 2026-12-08 07:54-08:06 local): 30.1 search pages a minute, 0.21 of 448 requests 429, against 1.7 on 2026-12-07
- DONE - The waits and the walk's order: the owner allowed the change ahead (2026-12-08, night: "the final fix too, if you are sure"); remarks become new tasks. Vacancy pages: task 0164; page then its vacancies: task 0161
