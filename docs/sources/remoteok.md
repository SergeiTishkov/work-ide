# Remote OK

Source `remoteok`, fetched by `tools/fetch_remoteok.py`. The contract sections of the doc (docs/sources/README.md) come with the source's contract; this file starts with how a closed posting looks, which tools/closed_signs.py and tools/link_check.py read.

## How a closed posting looks

Measured 2026-12-07 (task 0127): one GET with redirects for 13 postings of the base: the 6 first seen, 4 old ones the base held open, the 3 newest.

| Variant | What comes back |
|---|---|
| 200 with a label | "Looks like this career opportunity is no longer available. Check more amazing opportunities below" (4 of 13, every one stored as open) |

**Open:** 200 without the label; remoteOK.com/... is sent on to remoteok.com/... first.

**The check:** GET; the label closes it.
