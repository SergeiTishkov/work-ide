# Arc (arc.dev)

Source `arcdev`, fetched by `tools/fetch_arcdev.py`. The contract sections of the doc (docs/sources/README.md) come with the source's contract; this file starts with how a closed posting looks, which tools/closed_signs.py and tools/link_check.py read.

## How a closed posting looks

Measured 2026-12-07 (task 0127): one GET with redirects for 13 postings of the base: the 6 first seen, 4 old ones the base held open, the 3 newest.

| Variant | What comes back |
|---|---|
| Sent on to a list | 308 from /remote-jobs/details/{slug} to the category list /remote-jobs/{category} ("Remote full-stack developer Jobs (December 2026) - Arc"), 200; 5 of the 6 first seen |

**Open:** GET: 200 at /remote-jobs/details/{slug}.

**Traps:**

- HEAD answers 404 for an open posting (GET 200). Every one of the 94 arc.dev postings of the base was stored as closed by that 404 until this date.

**The check:** GET (closed_signs: head False); a posting sent on to /remote-jobs/{anything but details} is closed.
