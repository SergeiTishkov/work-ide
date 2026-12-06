# DevITjobs

Source `devitjobs`, fetched by `tools/fetch_devitjobs.py`. The contract sections of the doc (docs/sources/README.md) come with the source's contract; this file starts with how a closed posting looks, which tools/closed_signs.py and tools/link_check.py read.

## How a closed posting looks

Measured 2026-12-07 (task 0127): one GET with redirects for 13 postings of the base: the 6 first seen, 4 old ones the base held open, the 3 newest.

| Variant | What comes back |
|---|---|
| Off the board's list | /api/jobsLight does not hold the id |
| Taken down | /api/job/{id} answers isPaused or isDisabledOrOutdated |

**Open:** On the list.

**Traps:**

- A single-page app: every address answers 200; a posting taken down shows "could not find this job" once JavaScript runs (2026-10-06).

**The check:** link_check._devitjobs_results: the list, then the detail API for one newly off it. Not part of the 2026-12-07 sample.
