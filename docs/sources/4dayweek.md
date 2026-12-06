# 4 Day Week (4dayweek.io)

Source `4dayweek`, fetched by `tools/fetch_4dayweek.py`. The contract sections of the doc (docs/sources/README.md) come with the source's contract; this file starts with how a closed posting looks, which tools/closed_signs.py and tools/link_check.py read.

## How a closed posting looks

Measured 2026-12-07 (task 0127): one GET with redirects for 13 postings of the base: the 6 first seen, 4 old ones the base held open, the 3 newest.

| Variant | What comes back |
|---|---|
| 404 after a redirect | 308 to the canonical /job/{slug}, then 404 with the page "This job is no longer listed. It may have been filled or removed." (5 of the 6 first seen) |

**Open:** 308 to the canonical /job/{slug}, then 200 with the posting.

**The check:** The status code (HEAD, redirects followed). No sign of its own in closed_signs.py.
