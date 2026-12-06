# JobServe

Source `jobserve`, fetched by `tools/fetch_jobserve.py`. The contract sections of the doc (docs/sources/README.md) come with the source's contract; this file starts with how a closed posting looks, which tools/closed_signs.py and tools/link_check.py read.

## How a closed posting looks

Measured 2026-12-07 (task 0127): one GET with redirects for 13 postings of the base: the 6 first seen, 4 old ones the base held open, the 3 newest.

| Variant | What comes back |
|---|---|
| 200 with a label | 302 to the mobile page /gb/en/mob/job/{id}, about 6 KB: "The job you have requested is no longer available"; all 6 first seen |

**Open:** 302 to the mobile page, 15-19 KB with the posting.

**The check:** GET; the label closes it.
