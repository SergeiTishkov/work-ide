# Working Nomads

Source `workingnomads`, fetched by `tools/fetch_workingnomads.py`. The contract sections of the doc (docs/sources/README.md) come with the source's contract; this file starts with how a closed posting looks, which tools/closed_signs.py and tools/link_check.py read.

## How a closed posting looks

Measured 2026-12-07 (task 0127): one GET with redirects for 13 postings of the base: the 6 first seen, 4 old ones the base held open, the 3 newest.

| Variant | What comes back |
|---|---|
| Sent on to a list | 302 to /remote-{category}-jobs ("remote-development-jobs"), 200; all 10 old, every one stored as open |

**Open:** 302 to /job/confirm-location/{slug}, or to the employer's apply page (me.lemon.io).

**The check:** The redirect; sent on to /remote-{category}-jobs is closed.
