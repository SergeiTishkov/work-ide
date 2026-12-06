# We Work Remotely

Source `weworkremotely`, fetched by `tools/fetch_wwr.py`. The contract sections of the doc (docs/sources/README.md) come with the source's contract; this file starts with how a closed posting looks, which tools/closed_signs.py and tools/link_check.py read.

## How a closed posting looks

Measured 2026-12-07 (task 0127): one GET with redirects for 13 postings of the base: the 6 first seen, 4 old ones the base held open, the 3 newest.

| Variant | What comes back |
|---|---|
| Sent on to the home page | GET: 301 to https://weworkremotely.com/, which answers 403 (Cloudflare); all 6 first seen |

**Open:** GET: 200 with the posting.

**Traps:**

- HEAD answers 403 without a redirect for every posting, open or not: 743 postings of the base were stored unknown by it.

**The check:** GET (closed_signs: head False); sent on to the home page is closed, whatever it answers.
