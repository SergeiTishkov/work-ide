# freelancermap

Source `freelancermap`, fetched by `tools/fetch_freelancermap.py`. The contract sections of the doc (docs/sources/README.md) come with the source's contract; this file starts with how a closed posting looks, which tools/closed_signs.py and tools/link_check.py read.

## How a closed posting looks

Measured 2026-12-07 (task 0127): one GET with redirects for 13 postings of the base: the 6 first seen, 4 old ones the base held open, the 3 newest.

No closed variant was seen in the sample.

**Open:** 200 with the project and its "Bewerben" button: all 12 read (one timed out).

**Traps:**

- "Das Projekt ist nicht mehr aktuell" is on every page: it is a reason in the "Projekt melden" form, not a label.
- 5 of the 9 old pages carry no JobPosting JSON-LD, which the new ones carry (validThrough six months ahead). Not shown to mean closed: those pages still offer "Bewerben".

**The check:** The status code. No closed variant was seen; the next measurement looks for one in projects older than two months.
