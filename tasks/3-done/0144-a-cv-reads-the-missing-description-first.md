# 0144 A CV reads the missing description first

Source: the owner, 2026-11-24: three vacancies in Long shots refused "Generate
CV" with "Vacancy not found, possibly outdated: it has no description".
Scope: tools

## Business
The three, read by hand the same day:
- `b964269ba623f8d24268` Senior Software Engineer (.Net) @ Infiterra,
  4dayweek: never read. 4dayweek was left out of the description step on
  2026-10-01 (the text was behind its paid "Pro" wall). On 2026-11-24 the
  old `/remote-job/` link answers 308 to `/job/`, and that page serves the
  whole description to an anonymous GET.
- `0b8b04c6a93703b2656f` (Inspira Financial) and `48d09af6895a2d8ebc7a`
  (Oovity), LinkedIn: read at 01:39 that night, 0 characters kept. The same
  pages read at midday gave 11 563 characters; LinkedIn answered 429 to the
  neighbouring requests that night. A request that failed was recorded as an
  attempt that found nothing, and an attempt holds the vacancy back for 30
  days (RETRY_AFTER_DAYS).

A vacancy with no description has a page that may well have one; the CV
refused it without asking the page.

## Implementation
- `enrich_descriptions`: a reader for 4dayweek (the "About the role" block);
  a request that failed (an HTTP error, 429 included, or no answer) is
  recorded as failed and tried again after a day, not 30.
- `enrich_descriptions.read_now(id)`: one vacancy's page read and its facts
  written into the base.
- `cv_tailor` and `cover_letter` read the page when the vacancy has no
  description, before refusing it; a page that did not answer is named as
  such ("try again later"), not as a vacancy gone, and stays out of the
  document's log so the batch tries it again.
- A page that answers 404 or 410 is a dead link, not a failed request: the
  Oovity page answered 404, and LinkedIn's guest API said "No longer
  accepting applications" for it.

## Items
- DONE - 4dayweek reader, failed requests retried after a day, the CV and the letter read the page first
- DONE - 404/410 from a page reader marks the link dead
