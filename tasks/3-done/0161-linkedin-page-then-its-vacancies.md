# 0161 LinkedIn: read a search page, then its vacancies, then the next page

Source: the owner, 2026-12-07
Scope: tools, docs

## Business
The walk reads a pair's search pages one after another. The vacancies'
own pages are read later, when the pair is merged
(`enrich_descriptions`). The owner's idea: after each search page, open
its ten vacancies, then go to the next search page. Two reasons:
- it looks more like a person browsing, so LinkedIn may answer 429 less
  often;
- the ten vacancies can go to processing at once, so reading and
  processing run side by side, and reading may get faster.

To measure first, before changing the walk.

Known now:
- the walk of 2026-12-07 met a 429 on about 41-44% of its search requests,
  at 1.5-12 s between requests (`_Pacer`);
- a vacancy's own page answers 429 to most automated requests, so the
  reader asks the guest fragment `jobs-guest/jobs/api/jobPosting/<id>`
  instead, 1.5 s apart (task 0127, docs/sources/linkedin.md);
- the 429 is per address, shared by search and vacancy requests.

Measured in task 0163's probes (2026-12-08, night):
- B with fragments (`with_postings`: 1.5 s, 30 s after a 429, three
  fragments a page): search 0.08-0.14 of 429s, fragments 0.16; 2.0-2.5
  search pages a minute against 4.7-5.5 for A with the same waits.
- B with vacancy pages (`with_views`: 1.5 s, 3 s after a 429, three
  `/jobs/view/` pages a page, each asked up to three times): search
  0.34-0.36, vacancy pages 0.34; 3.7 search pages a minute against 17-20
  for A with the same waits.
- A after task 0163's change (one session, 0.5 s, 3 s after a 429): 41
  search pages a minute in the probe, 30 in the walk of 2026-12-08.
So mixing in vacancy requests did not make search pages go through more
often at the new waits; the time they take comes off the search pages.
Whether processing per page is worth it on its own is a separate
question.

## Implementation
In outline:
- A probe outside the walk, run while no LinkedIn run holds the lock, on
  one large pair. It reads N search pages in two orders, with the same
  pauses:
  A. search pages only (today);
  B. a search page, then its vacancies' fragments, then the next page.
  It records the 429 share of search requests and of vacancy requests, the
  time to read N pages, and the vacancies with a description at the end.
  Runs A and B alternately, several times each, because the 429 share
  changes over the day.
- If B shows a lower 429 share or more described vacancies per hour: the
  walk reads each page's vacancies (their descriptions) as it goes, and
  hands them over for processing per page or per CHECKPOINT_PAGES.
  Merging per page needs the base each time, so the per-merge steps' cost
  has to be measured.
- The numbers in docs/sources/linkedin.md.

## Items
- DONE - The probe, A against B, numbers here (task 0163)
- DONE - With the owner: the walk stays as it is (the owner, 2026-12-08).
  At today's waits B met more 429s on search pages than A (0.34-0.36
  against 0.12-0.30) and read 2-5 times fewer search pages a minute with
  only three vacancies a page; the walk of 2026-12-08 read 32 pages a
  minute at 0.14 of 429s. Reading and processing already run side by side
  per pair (each pair merged while the walk reads the next); a merge per
  page would repeat the merge's fixed cost every page. A description for
  every new card is a separate question (task 0164 is the nearest).
