# DataArt careers

Source `dataart`, fetched by `tools/fetch_dataart.py`. The contract sections of the doc (docs/sources/README.md) come with the source's contract; this file starts with how a closed posting looks, which tools/closed_signs.py and tools/link_check.py read.

## How a closed posting looks

Measured 2026-12-07 (task 0127): one GET with redirects for 13 postings of the base: the 6 first seen, 4 old ones the base held open, the 3 newest.

| Variant | What comes back |
|---|---|
| 200 with a label | "This vacancy is no longer available. But we may still have something for you! Check out similar vacancies:"; 11 of the 12 asked, every one stored as open |

**Open:** 200, about 270 KB, no label.

**The check:** GET; the label closes it (closed_signs).
