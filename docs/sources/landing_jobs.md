# Landing.jobs

Source `landing_jobs`, fetched by `tools/fetch_landing_jobs.py`. The contract sections of the doc (docs/sources/README.md) come with the source's contract; this file starts with how a closed posting looks, which tools/closed_signs.py and tools/link_check.py read.

## How a closed posting looks

Measured 2026-12-07 (task 0127): one GET with redirects for 13 postings of the base: the 6 first seen, 4 old ones the base held open, the 3 newest.

| Variant | What comes back |
|---|---|
| 410 | "has been closed" (1 of 13) |
| 200 with a label | "Heads up: this job position has expired. If you were already in process, no worries; it will still proceed as normal." (1 of 13) |

**Open:** 200 without the label.

**The check:** GET; the status code and the label.
