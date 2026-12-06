# Outside IR35 Jobs

Source `outside_ir35`, fetched by `tools/fetch_outside_ir35.py`. The contract sections of the doc (docs/sources/README.md) come with the source's contract; this file starts with how a closed posting looks, which tools/closed_signs.py and tools/link_check.py read.

## How a closed posting looks

Measured 2026-12-07 (task 0127): one GET with redirects for 13 postings of the base: the 6 first seen, 4 old ones the base held open, the 3 newest.

No closed variant was seen in the sample.

**Open:** 200 with the title, all 12 asked (the oldest seen 2026-09-29).

**The check:** The status code. No closed variant was seen and the page carries no status; the next measurement looks for one in postings older than three months.
