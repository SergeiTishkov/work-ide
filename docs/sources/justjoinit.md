# Just Join IT

Source `justjoinit`, fetched by `tools/fetch_justjoinit.py`. The contract sections of the doc (docs/sources/README.md) come with the source's contract; this file starts with how a closed posting looks, which tools/closed_signs.py and tools/link_check.py read.

## How a closed posting looks

Measured 2026-12-07 (task 0127): one GET with redirects for 13 postings of the base: the 6 first seen, 4 old ones the base held open, the 3 newest.

| Variant | What comes back |
|---|---|
| 404 | no label, about 368 KB (4 of 13) |
| 200 with a label | "Offer expired" beside the title (5 of 13) |

**Open:** 200 without the label.

**Traps:**

- "zakończone" (finished) is in descriptions ("zakończone projekty"): not a label.

**The check:** GET; the status code and the label.
