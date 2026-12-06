# 0151 LinkedIn's 100-result ceiling, measured again: when it holds, and what reads past it

Source: the owner, 2026-12-06: the ceiling looked wrong; probes of 2026-12-06 and 2026-12-07
Scope: tools, docs

## Business
The LinkedIn walk of 2026-12-05 ran about 20 hours for 106 of 189 pairs;
58 pairs stopped at 100 results and were split into 198 narrower queries.
docs/sources/linkedin.md and `RESULTS_CEILING` say the guest search serves
at most 100 results per query. The owner saw it serve past 100 by hand. The
measurements below (the fetcher's own request and User-Agent, 10-15 s
apart) show the ceiling is real but not fixed, and which way of reading
past it brings the most vacancies per request.

### What the guest search does (measured 2026-12-06 and 2026-12-07)
- A query is either closed or open at a given moment. Closed: the list has
  exactly 100 positions; `start` is an exact offset (start=95 gives 5 cards,
  start=99 one), and every offset from 100 on is empty (100, 101, 105, 125,
  150, 200, 300). Open: pages go on (AI engineer / United States served
  10 cards at every offset from 100 to 450).
- An empty answer is `200`, 26 bytes (`<!DOCTYPE html><!---->`), the same
  as the real end of a short list: the answer does not say which it is.
- Not a cache: `Cache-Control: no-cache, no-store`, `CF-Cache-Status:
  DYNAMIC`. Four forms of the same URL (parameter order, `+` or `%20`,
  `position=1&pageNum=0`) and three LinkedIn fabrics (ltx1, lor1, lva1)
  gave the same answer at the same time. Cookies kept from page 0 (a
  session) changed nothing.
- The state belongs to the query and changes over hours: .NET developer /
  United States closed 8 of 8 times 00:11-01:13, open 22 of 23 times
  01:40-02:35, open at 17:51, closed 18:43 and through 23:02-00:19; C#
  developer / United States open 00:32, closed 01:09-23:53, open 00:07.
  Retrying the same query 30 s to 30 min later gave the same answer.
- Open is commoner for larger lists: AI engineer and forward deployed
  engineer / United States (LinkedIn counts 11,000+ a week) were open in
  most probes; C# developer / United Kingdom (1,000+), .NET developer /
  Germany and senior .NET engineer / United States were closed in every
  probe. In the walk logs (23 runs, 2026-10-20 to 2026-12-05), 214 of 7,052
  queries that reached 100 went deeper (3%): 183 of 2,327 top pairs, 31 of
  4,725 narrower queries. No pattern by hour of day.
- 429 answers with a JavaScript challenge page; at 8-12 s between
  requests about every second request met one, and a 60 s wait cleared it.
- The guest search honours boolean keywords loosely: "C# developer NOT
  senior" had no senior title on page 0, but "X AND senior" and "X NOT
  senior" overlap (61 of ~95 for .NET developer / Germany). Even a short
  list that ends on its own is cut by relevance: .NET developer / Norway
  ended at 37, and the AND/NOT variants found 15 more.
- `data-is-bot="true"`, named in the docs, was in none of the answers.

### What reads past a closed query, per page (.NET developer / Germany, closed)
| Query | Pages | New vacancies | New per page |
|---|---|---|---|
| .NET developer / Germany | 10 | 98 | 9.8 |
| C# developer / Germany | 10 | 9 | 0.9 |
| AND backend, AND Azure, AND remote, AND fullstack | 40 | 56 | 1.0-1.8 |
| NOT senior | 10 | 5 | 0.5 |
| Berlin (ended on its own at 48) | 5 | 39 | 7.8 |
| Bavaria | 10 | 61 | 6.1 |
| North Rhine-Westphalia | 10 | 69 | 6.9 |

Over the last 6 walks: top pairs 4.36 new per page, region queries 3.87,
"remote ..." queries 1.69.

## Implementation
In outline, for the owner to choose from:
- Split only a query that stopped right after a full page. A query whose
  last page had fewer than 10 cards ended on its own (.NET developer /
  Israel, 216 cards on 2026-12-05) and is split today all the same.
- Regions that reach 100 themselves split one level further (cities:
  Munich, Nuremberg; Cologne, Düsseldorf; ...): regions bring 4-7 times
  more per page than keyword variants.
- The "remote ..." split brings 1.69 new per page: measure what its
  vacancies became for the identity (`found_by`) before keeping or
  dropping it.
- Once the walk's pairs are done, ask start=100 once more for each top pair
  that stopped there; an open one is read to its end. One request per
  pair; it opens rarely for .NET and C# words, often for large lists.
- docs/sources/linkedin.md and the `RESULTS_CEILING` comment: the ceiling
  as measured here.

## Items
- TO DO - Work out the plan with the owner and write it here as the next items
