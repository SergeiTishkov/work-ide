# 0127 Recheck that listed vacancies are still open

Source: the owner, 2026-11-20
Scope: tools, app, docs

## Business
The owner, 2026-11-20: the list will hold vacancies of a couple of months,
and most of the old ones will have closed. They have to be checked again,
reliably; if there is no reliable way, one has to be made.

Measured 2026-11-20, SHARP:
- The list holds 1,189 vacancies, 1,071 of them LinkedIn; 967 first seen
  in October.
- The link check (`tools/link_check.py`, HEAD then GET, 404/410 = dead)
  got 429 from LinkedIn on 1,041 of the 1,071: "unknown", which keeps
  them listed. In the whole base 118,533 LinkedIn records carry
  "unknown 429".
- A sample of 63 listed LinkedIn vacancies, read one by one with a 2.5 s
  pause, gave 38 verdicts:

  | Verdict | Count |
  |---|---|
  | "No longer accepting applications" | 13 |
  | 404 | 3 |
  | Redirected away from the posting to a LinkedIn jobs search page | 10 |
  | Open | 12 |

  The remaining 25 answered 429; LinkedIn task #296 ran at the same time.
  So 26 of the 38 with a verdict were gone.
- The owner marked 106 vacancies "expired" by hand, 89 of them LinkedIn,
  a median of 13 days after they were first seen.
- A closed posting found by the description reader
  (`enrich_descriptions`: link_check dead, "no longer accepting
  applications") is overwritten by the next link check: 12 hours later a
  HEAD gets 429 and the record becomes "unknown", listed again. Only 76
  such verdicts remain in the base.
- Every rest run calls `link_check.check_links` over the whole base: every
  record not checked in 12 hours, with 12 threads — about 120,000 LinkedIn
  requests, nearly all answered 429.

## Implementation
In outline:
- A reader of "is this posting still open" per source, with three
  verdicts and the evidence for each: open, closed, unknown. LinkedIn
  reads the posting page one by one at a measured pace. The verdicts:
  - closed: the closed marker, 404/410, or a redirect away from
    /jobs/view/;
  - open: a page with the posting;
  - unknown: 429 or anything else.
  Boards with an API (devitjobs, ATS boards) ask the API; the rest keep
  the HTTP check.
- A closed verdict is not undone by an unknown one; only an open verdict
  reopens.
- What to check and when: the listed vacancies, oldest check first, in a
  time budget per run, with intervals by age. The generic HTTP check
  stops sending LinkedIn records over the whole base.
- The queue's "links" run does it; the owner's "expired" answers serve
  as the measurement.

## Items
- DONE - The measurement above
- DONE - `tools/availability.py`: LinkedIn through the guest posting fragment (measured 2026-11-20: open = 200 with a description, closed = 200 with "No longer accepting applications", no posting = 404), one by one, paced as the collection, a 429 waited out and asked again, five in a row end LinkedIn for the run; the other boards as link_check; the oldest check first in a 45-minute budget; only `link_check` written, into the rows as they are now
- DONE - `link_check.merge`: a closed verdict is not undone by an unknown one; link_check sends LinkedIn no HEAD
- DONE - The queue's links run (`pipeline.py --links`) uses it and writes no more than the verdicts; the document batch asks the board before each document (a closed posting counts as gone)
- DONE - Tests (tests/test_availability.py, the batch, the links run); docs (ARCHITECTURE, BUILDING_BLOCKS, RUNBOOK). A live dry run from the worktree, 2026-11-20, beside LinkedIn task #296: 12 listed vacancies in 4 minutes (5 answers 429), 11 closed (7 "no longer accepting", 4 404), 1 open
- DONE - The links run checks what the app shows (`selections.shown_vacancies`). The 1,189 "listed" above counted remote_unconfirmed, which the selection keeps and the app never shows (task 0098): 967 of the 1,190 listed on 2026-11-20, nearly all LinkedIn cards never read; they would have taken LinkedIn's budget first
- DONE - How a closed posting looks on each board (the owner, 2026-12-07: "a page stays but shows 'unavailable' or 'applications closed'; one source can do it several ways"). Measured 2026-12-07 over 25 boards, 13 postings each (6 first seen, 4 old ones stored open, 3 newest), one GET with redirects; written per source into `docs/sources/<source>.md` ("How a closed posting looks", 26 files and LinkedIn's)
- DONE - `tools/closed_signs.py`: per board, the closed label on a 200 page (djinni, dataart, remoteok, justjoin.it, landing.jobs, jobserve, jobspresso, HN "role has been filled") and the list or home page a closed posting is sent on to (arc.dev, jobs.ch, workingnomads, weworkremotely, workatastartup, Greenhouse ?error=true, Stripe, Databricks, Cloudflare); `link_check.verdict` for both the rest run and the links run: an ATS posting (Greenhouse, Lever, Ashby, Recruitee, Workable) by its company's list, one request per company and run, an empty list deciding nothing; MyCareersFuture by its job API ("jobStatus": "Closed"); GET where the sign needs the page or HEAD lies (arc.dev, weworkremotely); Accept: text/html sent (workatastartup answered 406 without it)
- DONE - Two boards stored open postings as dead: jobs.ch's fetcher built the slug address, which answers 404 for every posting (907 stored dead), now /detail/<job id>/; arc.dev answers HEAD with 404 for an open posting (94 stored dead). The local base's addresses and those verdicts fixed by hand, so the next check asks again
- DONE - Tests (tests/test_link_check.py, test_availability.py, test_fetch_jobs_ch.py); CLAUDE.md §5 "Dead links", ARCHITECTURE, RUNBOOK, docs/sources/README.md
- TO DO - A real links run after the rest run, measured; a daily schedule of it for SHARP
