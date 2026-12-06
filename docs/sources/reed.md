# Reed

Source `reed`, fetched by `tools/fetch_reed.py`. The contract sections of the doc (docs/sources/README.md) come with the source's contract; this file starts with how a closed posting looks, which tools/closed_signs.py and tools/link_check.py read.

## How a closed posting looks

Measured 2026-12-07 (task 0127): one GET with redirects for 13 postings of the base: the 6 first seen, 4 old ones the base held open, the 3 newest.

| Variant | What comes back |
|---|---|
| 404 | "The job has expired", "404 - page not found" (8 of 13); one new posting answered 404 with an empty body |

**Open:** 200.

**Traps:**

- "Your session has expired. Please click on the button to reload the page." is on every page, open ones included.

**The check:** The status code. No sign of its own.
