# 0156 The LinkedIn bar counts pages, not pairs

Source: the owner, 2026-12-07
Scope: tools, rules, docs

## Business
The bar of task 0155 counted the walk by pairs: a pair is 0.5% of 189, so
the bar stood at 0% through the first two pairs, hours under 429s. The
owner: count the approximate action points, a hundredth of them is a
percent.

## Implementation
- `fetch_linkedin.walk_pairs` counts pages against an estimate per pair
  (`expected_pages`): what the pair read in the newest query stats that
  hold it (`pages_read_before`), in proportion to its days, else the median
  of the others, else 16 (`PAGES_PER_PAIR_GUESS`, the median of the walk of
  2026-12-07: 3 021 pages over 126 pairs). A page past the estimate does
  not count on; the pair's end spends what is left of it.
- The lines name the pair ("pair 37/189: ...").
- CLAUDE.md's rule: count the smallest steps there is an estimate for.

## Items
- DONE - The estimate, the count by pages, the pipeline passes it
- DONE - Tests; CLAUDE.md; docs/sources/linkedin.md
