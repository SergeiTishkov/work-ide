# MyCareersFuture (Singapore)

Source `mycareersfuture`, fetched by `tools/fetch_mycareersfuture.py`. The contract sections of the doc (docs/sources/README.md) come with the source's contract; this file starts with how a closed posting looks, which tools/closed_signs.py and tools/link_check.py read.

## How a closed posting looks

Measured 2026-12-07 (task 0127): one GET with redirects for 13 postings of the base: the 6 first seen, 4 old ones the base held open, the 3 newest.

| Variant | What comes back |
|---|---|
| Closed in the job API | api.mycareersfuture.gov.sg/v2/jobs/{uuid}: "status": {"id": 9, "jobStatus": "Closed"}; 10 of the 13 asked, every one stored as open |
| 404 in the job API | "UUID is not found in the database." |

**Open:** The job API: "jobStatus": "Open" (id 102).

**Traps:**

- The page is a single-page app: 200 and the same 8,230 bytes for any address.

**The check:** The job API (link_check._mcf_one). Open/Re-open is open, Closed/Expired/Deleted or 404 is closed, anything else unknown.
