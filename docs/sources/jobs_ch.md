# jobs.ch

Source `jobs_ch`, fetched by `tools/fetch_jobs_ch.py`. The contract sections of the doc (docs/sources/README.md) come with the source's contract; this file starts with how a closed posting looks, which tools/closed_signs.py and tools/link_check.py read.

## How a closed posting looks

Measured 2026-12-07 (task 0127): one GET with redirects for 13 postings of the base: the 6 first seen, 4 old ones the base held open, the 3 newest.

| Variant | What comes back |
|---|---|
| Sent on to a list | 301 from /en/vacancies/detail/{job id}/ to the field's list /en/vacancies/{area}/{field}/ ("218 jobs in Software Architecture / Engineering"), 200 |
| 404 | some postings |

**Open:** /en/vacancies/detail/{job id}/: 200.

**Traps:**

- The address with the title after the id (/detail/{job id}-{title}/, the API's "slug") answers 404 for an open posting, and 301 then 404 for a closed one. The fetcher built that address until this date: 907 postings of the base were stored as closed by it, all 9 asked answered 404 (the newest 3 days old). It now builds /detail/{job id}/.

**The check:** The status code, and a posting sent on to /{language}/vacancies/{anything but detail} is closed.
