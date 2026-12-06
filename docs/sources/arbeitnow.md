# Arbeitnow

Source `arbeitnow`, fetched by `tools/fetch_arbeitnow.py`. The contract sections of the doc (docs/sources/README.md) come with the source's contract; this file starts with how a closed posting looks, which tools/closed_signs.py and tools/link_check.py read.

## How a closed posting looks

Measured 2026-12-07 (task 0127): one GET with redirects for 13 postings of the base: the 6 first seen, 4 old ones the base held open, the 3 newest.

| Variant | What comes back |
|---|---|
| 410 | "This job posting has been removed" on the page; 9 of the 10 old postings, 4 of them stored as open |

**Open:** 200 with the posting.

**The check:** The status code. No sign of its own.
