# Remotive

Source `remotive`, fetched by `tools/fetch_remotive.py`. The contract sections of the doc (docs/sources/README.md) come with the source's contract; this file starts with how a closed posting looks, which tools/closed_signs.py and tools/link_check.py read.

## How a closed posting looks

Measured 2026-12-07 (task 0127): one GET with redirects for 13 postings of the base: the 6 first seen, 4 old ones the base held open, the 3 newest.

| Variant | What comes back |
|---|---|
| 404 | "This job listing is archived, sorry!" with the posting below (2 of 9) |

**Open:** 200.

**The check:** The status code. No sign of its own.
