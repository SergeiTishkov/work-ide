# Company ATS boards (Greenhouse, Lever, Ashby, Recruitee, Workable, SmartRecruiters)

Source `ats`, fetched by `tools/fetch_ats.py`. The contract sections of the doc (docs/sources/README.md) come with the source's contract; this file starts with how a closed posting looks, which tools/closed_signs.py and tools/link_check.py read.

## How a closed posting looks

Measured 2026-12-07 (task 0127): one GET with redirects for 13 postings of the base: the 6 first seen, 4 old ones the base held open, the 3 newest.

| Variant | What comes back |
|---|---|
| Off the company's list | the posting's id is not in the board's own list (fetch_ats._endpoint). The one variant every provider shares, and the one the check uses |
| Sent on to the board with ?error=true | job-boards.greenhouse.io and job-boards.eu.greenhouse.io: 302 to /{company}?error=true, 200 (GitLab, Anthropic, JetBrains) |
| Sent on to the company's careers list | stripe.com: 307, 307 to /careers/search?gh_jid={id}; databricks.com: 301, 301 to /company/careers/open-positions; cloudflare (boards.greenhouse.io): 301, 302, 302 to www.cloudflare.com/careers/#open-roles; all 200 |
| 404 | jobs.lever.co, jobs.ashbyhq.com, careers.nebius.com ("page not found"), tether.recruitee.com ("doesn't exist") |

**Open:** 200 at the posting's own address (Stripe /careers/listing/{slug}, Databricks /company/careers/{department}/{slug}, Nebius /job?gh_jid={id}).

**Traps:**

- toloka.ai/careers/info?jid={id} is a single-page app: the same 361 KB page for every posting, open or not. Only the list tells.
- careers.tether.io/o/{slug} answers 404 for every posting, open ones included: ai-harness-engineer-100-remote-worldwide answered 404 there and 200 on tether.recruitee.com/o/{same slug}. Only the list tells.
- JetBrains' Greenhouse board listed 3 postings; the base held 55 from it as open. Every one of the 13 asked answered ?error=true.
- SmartRecruiters' list is cut at 100 postings (limit=100), so a posting missing from it is not closed; its postings are asked by their page.

**The check:** The company's list, one request per company and run (link_check.Boards): on it is open, off it is closed. An empty or failed list decides nothing, and the page is asked then (closed_signs: ?error=true and the careers lists above).
