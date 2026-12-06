# RSS boards (jobspresso.co, berlinstartupjobs.com)

Source `rss_boards`, fetched by `tools/fetch_rss_boards.py`. The contract sections of the doc (docs/sources/README.md) come with the source's contract; this file starts with how a closed posting looks, which tools/closed_signs.py and tools/link_check.py read.

## How a closed posting looks

Measured 2026-12-07 (task 0127): one GET with redirects for 13 postings of the base: the 6 first seen, 4 old ones the base held open, the 3 newest.

| Variant | What comes back |
|---|---|
| 200 with a label (jobspresso.co) | "Sorry, position has been filled" under the title and "This job listing has expired" (WP Job Manager); 6 of the 9 old, every one stored as open |

**Open:** 200 without the label.

**Traps:**

- berlinstartupjobs.com: no closed variant seen, 11 of 11 answered 200 with the posting. Its pages carry JobPosting validThrough (2026-12-23 for a posting first seen 2026-09-29), not read yet.

**The check:** GET; the labels close a posting of any host of this source.
