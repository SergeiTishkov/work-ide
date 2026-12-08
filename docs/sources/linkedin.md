# LinkedIn (guest search)

`tools/fetch_linkedin.py` reads the search LinkedIn serves to a visitor who is
not logged in: `https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search`.
It answers a plain request with HTML cards, no login needed. If it ever stops
answering an anonymous request, the contract reports the source as `blocked`.

## What the fetcher depends on

Each line is an `expect()` in `contract()` at the bottom of the fetcher.

- **The search answers with cards** for a common query.
- **Cards parse** into title, company and link (at least 80% of a page).
- **Cards carry a posting date** (`<time datetime>`, at least 80%).
- **The posted-within filter is honoured**: with `f_TPR=r604800` at most one
  card is older than the window plus two days.
- **The next page starts where this one ended**: `start` advances by the number
  of cards received (ten), and the next page brings mostly new cards.
- **A query is served its first 100 results**: `start=90` still has cards. The
  contract also notes what `start=100` returns, so the day the ceiling lifts
  shows up in the log.
- **A region query stays inside its country**: the first entry of
  `SPLIT_REGIONS` returns cards located in that country (70% or more).
- **A vacancy page carries its description** (200+ characters) **and a
  schema.org `JobPosting`**. The employment type is noted, not required:
  several country subdomains render no criteria list, and the reader falls
  back to the guest fragment `jobs-guest/jobs/api/jobPosting/<id>`.

## The knobs

Measured 2026-10-02/03.

| Parameter | Effect |
|---|---|
| `keywords`, `location` | Honoured. A location is a free-text name that LinkedIn resolves; a region is written as "Region, Country". "Washington, United States" resolves to D.C., so Seattle is used for the state |
| `start` | Honoured. Ten cards a page; the next page is `start + cards received` |
| `f_TPR=r<seconds>` | Honoured. `r604800` is a week, `r86400` a day |
| `f_WT` (remote), `f_JT` (job type), `sortBy`, `f_E` (experience) | **Ignored** by the guest search: the same cards come back with and without them |
| `geoId`, `position`, `pageNum`, `trk` | Do not lift the ceiling below |

**The ceiling.** An anonymous request is served at most 100 results per query:
`start=100` comes back empty however long the list is. The page marks such a
request `data-is-bot="true"`. LinkedIn's own counts for a week of postings,
against the 100 served:

| Query | LinkedIn says | Served |
|---|---|---|
| C# developer, United Kingdom | 736 | 100 |
| C# developer, Germany | 540 | 100 |
| .NET developer, United States | 4 000+ | 100 (once deeper, likely an IP warmed by a person's own browsing; not reproducible) |

A browser session gets further. A 24-hour window does not help: big pairs
reach 100 within a day.

**Splitting at the ceiling.** A query that reaches 100 is asked again in
narrower forms, each with a ceiling of its own:

- `"remote <keyword>"` in the same country: the word is matched in the text,
  so it brings country-level, remote-shaped postings (38 new ones on the
  first probe across 12 countries);
- the regions in `SPLIT_REGIONS` (US states, UK regions, German Länder,
  Canadian provinces, Dutch provinces, Australian states). Mostly local, on-site
  work, but the full list: "C# developer, United Kingdom" went from 100 to 322
  with six regions.

A region query that also reaches 100 is not split further. Vacancies found
through a region are tagged with the country (`market:<country>`), because
segments and the hiring country read that tag.

**Empty pages.** The search sometimes returns an empty page in the middle of a
list that goes on after it (10 holes in 100 pages of one deep walk). One empty
page is stepped over; two in a row end the list.

**429 and dropped connections.** Waited out briefly, longer only when they
come in a row: 3, 3, 5, 10, 20, 30, 60, then 120 seconds
(`RATE_LIMIT_BACKOFF`, task 0163), a new try after each; the page is put off,
with the rest of its query, when the last try fails too (below, "A query
given up"). Counted in the
progress line, and each wait is said before it starts, on the walk's count
("linkedin pages (estimated): 41/3 020 (1%) - 429 on C# developer /
Germany, page 2: waiting 3 s, then try 3 of 9; 41 in this walk"; task
0154). Before, the
log said nothing between two pairs: on 2026-12-07 a pair read under 429s
for an hour with no line, and the run was taken for hung and stopped.
The walk's count also says 0% as it starts and each pair as it starts
(task 0155); the app's bar of the step comes from these lines. It counts
pages, not pairs (task 0156): each pair is taken to read what it read in
the newest query stats that hold it (`pages_read_before`), in proportion to
its days, or the median of the others; a page past a pair's estimate does
not count on, and the pair's end spends what is left of it
("linkedin pages (estimated): 412/3 020 (13%) - pair 37/189: C# developer /
Germany, page 3; ..."). The walk of 2026-12-07 read 3 021 pages over 126
pairs in 7 days, a median of 16 a pair (`PAGES_PER_PAIR_GUESS`). Search pages go through one session (`_search_session`: one
connection and its cookies for the process, as a browser keeps them),
0.5 seconds apart (`SEARCH_PAUSE_SECONDS`), after a 429 too (below, "How
the 429 behaves"). The description reader
(`tools/enrich_descriptions.py`) keeps 1.5 seconds between vacancy pages.

**What each query brought.** A fetch from the pipeline or from
`fetch_linkedin.py` writes `data/identities/<p>/runs/linkedin_queries_<time>.json`,
rewritten after every pair: per query (narrower ones included) the pages,
cards, vacancies new to this fetch, 429s, whether it failed or reached the
ceiling, and seconds. The fetch's note counts the queries that brought
nothing new. It is there to choose the pairs worth asking from numbers.

**The run's event log** (task 0158). The LinkedIn run writes one JSON line
for each try of a page (`request`: the status, 200, 429, `dropped` or
`timeout`, its milliseconds, the try, the wait after it), each page read
(`page`: cards, parsed, fresh, new), each query given up, each pair
(`pair_start`, `pair_end`: its pages against the estimate, its vacancies,
its errors, its seconds) and each merge (`merge`, `merge_busy`,
`merge_failed`), to `data/identities/<prefix>/runs/linkedin_events_<time>.jsonl`;
the run's log names the file. `python tools/linkedin_watch.py --identity
<prefix> [--minutes 30] [--json]` sums up the newest: where the walk is,
the pages against the estimate, the requests by status and the share of
429s over the run and the last minutes, the seconds waited, the pages
empty or with cards none of which parsed, the vacancies found and merged.
In the app the step's bar is the stage's own count, its first: the counts
of a pair's merge inside the fetch show as the step's detail.

**A query given up** (task 0159). A page that failed all four tries
stops its query; what the pair read up to there is handed over and merged,
and the pair is not covered. Since 2026-12-07 such a pair goes to the end
of the walk and is read again there: its given-up queries go on from the
page they stopped at, and the queries that ended are not read again. Pairs
put off take turns at the end of the queue. A pair with no other to read in
between waits `LONE_RETRY_SECONDS` (120) first (`pair_waits` in the event
log). A pair read through is covered from its first read's start. A pair
that has given up `MAX_PAIR_FAILURES` (20) queries in all is left to the
next run (`pair_given_up`). Tasks 0159, 0160. Five walks before this change gave up 0-6 queries each out of
163-559, under 360-1 845 429s. The 429 is per address, so reading another
pair in the meantime does not take the limit off. It only moves the wait to
the end of the walk.

**A stop in the middle of a pair** (task 0159). The walk hands over what a
pair read every `CHECKPOINT_PAGES` (10) of its pages. The run keeps it in
the pending pairs as a part (`partial`), which covers nothing, and the pair's
end takes its place. A run stopped mid-pair leaves the part to be merged by
the next run, and the pair, uncovered, goes first. Before, a stop in a pair
of 116 pages kept none of them.

**Which searches found a vacancy.** "Nothing new" hides a pair whose
vacancies another pair found first. Each vacancy carries `found_by`, every
search that ever served it ("<keyword> @ <place>", kept across runs; since
2026-10-21, task 0050), and `tools/linkedin_yield.py --by query|keyword|country`
counts the shortlisted vacancies each search found alone: a search with none
can go without losing a shortlisted vacancy.

**One fetch at a time.** Every identity's LinkedIn fetch shares the machine's
address, and the rate limit is per address: `runstate.LinkedInFetch` lets one
run at a time and makes the next wait (a file beside the shared base,
`linkedin_fetch.lock`, refreshed every 10 seconds; one left by a killed
process is taken over after 45).

## The probe

`CONTRACT_PROBE = (".NET developer", "United Kingdom")`: a query that always
has well over 100 postings a week, so paging, the ceiling and the date filter
are all exercised; and the UK has regions to test the split with.

## How to measure

Use one identity's real words and countries, run as an independent process,
with progress in the log:

- unique vacancy ids, and how many are new to that identity's base;
- posting age (within a day, a week, older);
- requests and seconds;
- pages read per query, and how many queries hit the ceiling;
- where the new vacancies land after scoring, and how many wait for a
  description.

## How a closed posting looks

Measured 2026-11-20 (task 0127; tools/availability.py has the numbers). The
posting's own page answers 429 to most automated requests, so a LinkedIn
posting is asked through the guest posting fragment, one at a time:

| Variant | What comes back |
|---|---|
| 200 with a label | "No longer accepting applications" in the fragment |
| 404 | the number names no posting |
| Sent on to a search | the posting's page redirects to a jobs search page (10 of a sample of 63) |

**Open:** 200 with a description and no label.

**The check:** tools/availability.py (linkedin_verdict); tools/link_check.py
does not ask LinkedIn.

## History

**2026-12-07: pair by pair.** A run of 189 pairs took 8-20 hours, and
nothing it found reached the app before its end. The owner asked for each
pair to go into work as soon as it is read. Since then:

- `fetch_linkedin.walk_pairs` hands each (keyword, country) pair over
  before reading the next, each pair for the days since its own last read
  (`state.linkedin_pairs`), the least recently read first;
- the run merges each pair into the base when the base is free, and moves
  that pair's coverage (docs/ARCHITECTURE.md, "LinkedIn pair by pair");
- the walk's checkpoint (`runs/linkedin_walk.json`, 2026-12-04) is gone: a
  run cut short leaves its pairs merged and covered, and the next run reads
  the others first.

**How the 429 behaves** (task 0163, measured 2026-12-08 at night,
`tools/linkedin_probe.py`, `runs/linkedin_probe_*.jsonl`). The 429 comes
from LinkedIn behind Cloudflare (`Server: cloudflare`, any of the data
centres prod-lva1, prod-ltx1, prod-lor1), the same 24 633-byte page each
time. It is not a budget that quiet refills:
- after two to five minutes with no request at all, the first or second
  request met a 429;
- a longer pause after a page that went through brought more 429s: 7-10 s
  later 0.58 of requests, 1.5 s later 0.24; a request every 10 s 0.46;
- a request 3 s after a 429 went through in 0.94 of cases (127 in a row of
  pokes), one 30 s after in 0.72;
- random order of queries and pages, and random pauses, brought more 429s
  (0.28-0.45), not fewer;
- keyword, country and page depth move it little (0.25-0.33).
Pages that went through, per minute: 1.5 s and 30 s waits (the old waits
without the pacer) 5.5; 1.5 s and 5 s 16; 1 s and 3 s 16.8. The walk of
2026-12-07 with the doubling pacer read 1.7 a minute (846 requests, 0.41 of
them 429: the pause rose to 7-14 s, where 0.55-0.66 met a 429). One session
for all requests, against a new connection a request, met fewer 429s and
let a quicker pace through (two 10-minute blocks of each, 05:55-07:35):

| session | pause / wait after a 429 | pages a minute | 429 share |
|---|---|---|---|
| one session | 0.5 s / 3 s | 41.0-41.3 | 0.12 |
| a new connection a request | 0.5 s / 3 s | 29.9-32.9 | 0.17-0.21 |
| one session | 1.5 s / 3 s | 23.1-23.2 | 0.17 |
| a new connection a request | 1.5 s / 3 s | 16.8-20.0 | 0.21-0.30 |

Vacancy pages (`/jobs/view/`, what the description reader asks) met a 429
in 0.34 of requests at 1.5 s and 3 s, a new connection a request; not
measured with a session. Until task
0163 the pause doubled after each 429 up to 12 s and the waits were 30, 60
and 120 s.

**2026-10-20: a run of its own, and a pacer.** The 7-day run of 2026-10-20 met
a 429 on about one page in five (340 in its first 111 pairs; on 2026-10-17 one
in sixteen) and spent close to three hours in the 30-second waits, while the
other sources' vacancies, ready in half an hour, waited for it. The owner
asked for LinkedIn apart, beside the other sources, and for the fetcher to be
tuned first. Since then:

- `pipeline.py --linkedin` is LinkedIn's own run (docs/ARCHITECTURE.md,
  "LinkedIn beside the other sources"); `--top` leaves it out;
- the pacer and the waits of 30, 60 and 120 seconds above, in place of one
  retry after 30;
- the per-query numbers above, for pruning the pairs with nothing new.

**2026-10-03: read to the end of every list.** The fetcher stepped by an
assumed 25 cards and stopped when fewer came. LinkedIn serves ten, so every
(word × country) pair ended after its first page. Fixes:

- paging by cards received, up to `MAX_PAGES = 100`;
- a week's window (`posted_within_days: 7`);
- holes stepped over;
- the ceiling detected and split;
- progress every 15 seconds;
- one retry on 429 and on a dropped connection.

The fetcher no longer reads vacancy pages by title before scoring
(`enrich_limit: 0` in the templates). `enrich_descriptions.py` reads them after
scoring, by verdict, and its budgets went from 120/300 to 300/1000.

The POC used sharp's 6 words × 28 countries:

| | before | every page, last week |
|---|---|---|
| unique vacancies | 1 007 | 4 946 |
| new to the base | 168 | 4 741 |
| posted within a day | 148 | 2 168 |
| new, waiting for a description | 57 | 1 985 |
| requests / time | ~170 / 6 min | 1 389 / 53 min |

The POC had no split yet: 92 of the 168 pairs stopped at the ceiling of 10
pages. The split adds their remote and regional queries, so a full run takes
longer than 53 minutes. Its numbers belong in the next entry.

**2026-10-03: the first full runs.** With the split:

| | sharp | partsharp |
|---|---|---|
| pairs (word x country) | 168 | 140 |
| queries, at the ceiling / narrower | 446, 92 / 278 | 378, 83 / 238 |
| pages / cards | 3 401 / 33 122 | 2 937 / 28 716 |
| vacancies / new to the base | 10 045 / 9 841 | 9 598 / 9 483 |
| 429 (each retried once) | 0 | 8 |
| LinkedIn time / whole run | 2:24 / 3:40 | 2:08 / 3:18 |

Where sharp's 9 841 new ones landed after the run: 8 797 rejected, 982 in
"remote not confirmed", 9 hot leads, 5 worth a look. Of the rejected, 4 305
have a developer's title and are waiting for their page to name the stack
(`description_wanted`). The queue reads 1 000 a run, so a one-off pass read
the rest. The other rejected ones are refused for their title or language
(not a .NET/JS role, German, intern, ML, data, or platform engineering).
