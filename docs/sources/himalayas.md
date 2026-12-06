# Himalayas

Source `himalayas`, fetched by `tools/fetch_himalayas.py`. The contract sections of the doc (docs/sources/README.md) come with the source's contract; this file starts with how a closed posting looks, which tools/closed_signs.py and tools/link_check.py read.

## How a closed posting looks

Measured 2026-12-07 (task 0127): one GET with redirects for 13 postings of the base: the 6 first seen, 4 old ones the base held open, the 3 newest.

No closed variant was seen in the sample.

**Traps:**

- GET answers 403 with a Cloudflare challenge (about 5.6 KB) for every posting, open or not; HEAD answers 200. The base holds 5 postings closed by an earlier 404 and 155 unknown by 429.

**The check:** The status code (HEAD). No closed variant was seen through the challenge.
