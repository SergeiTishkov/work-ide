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
- TO DO - The probe, A against B, numbers here
- TO DO - With the owner: change the walk or not, from the numbers
