# Work at a Startup (Y Combinator)

Source `workatastartup`, fetched by `tools/fetch_workatastartup.py`. The contract sections of the doc (docs/sources/README.md) come with the source's contract; this file starts with how a closed posting looks, which tools/closed_signs.py and tools/link_check.py read.

## How a closed posting looks

Measured 2026-12-07 (task 0127): one GET with redirects for 13 postings of the base: the 6 first seen, 4 old ones the base held open, the 3 newest.

| Variant | What comes back |
|---|---|
| Sent on to the company | 302 to www.ycombinator.com/companies/{company}, 200 (1 of 9) |

**Open:** 200 with the posting.

**Traps:**

- A request without an Accept header naming HTML answers 406, GET and HEAD alike: 66 postings of the base were stored unknown by it. link_check sends Accept: text/html,... since this date.

**The check:** The status code; sent on to ycombinator.com/companies/ is closed.
