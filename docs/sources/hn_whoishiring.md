# Hacker News "Who is hiring"

Source `hn_whoishiring`, fetched by `tools/fetch_hn_whoishiring.py`. The contract sections of the doc (docs/sources/README.md) come with the source's contract; this file starts with how a closed posting looks, which tools/closed_signs.py and tools/link_check.py read.

## How a closed posting looks

Measured 2026-12-07 (task 0127): one GET with redirects for 13 postings of the base: the 6 first seen, 4 old ones the base held open, the 3 newest.

| Variant | What comes back |
|---|---|
| The author's edit | the comment stays, edited: "Happy to announce that this role has been filled. Thanks to all that applied." (1 of 13) |

**Open:** 200, the comment.

**Traps:**

- Asked several at a time, news.ycombinator.com answers 503: an unknown, not a closed one.

**The check:** GET; "role/position has been filled" closes it.
