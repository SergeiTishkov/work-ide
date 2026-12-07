# 0153 LinkedIn's vacancies reach the app pair by pair, during the walk

Source: the owner, 2026-12-07
Scope: tools, app, docs

## Business
A LinkedIn run walks 189 (keyword, country) pairs and takes 8-20 hours
(2026-12-05: 106 pairs in 20 hours, 1 314 answers 429). Until the walk
ends nothing it found is in the base: the app shows LinkedIn's vacancies a
day after the run started, and a run stopped half way (2026-12-06, 7 374
vacancies) leaves them in a file only. The owner wants them in the app
during the day, as each pair is read.

The owner's order, per pair: read the pair, save it, move its coverage,
process it. Coverage moves per pair (the owner, 2026-12-07, against moving
one LinkedIn coverage at the end of the walk): a pair read is covered up to
the moment its read started, whatever happens to the pairs after it.

Measured before the change, on the merges of 2026-11-21 and 2026-11-27: the
whole-base steps cost 5-8 minutes per merge whatever was merged (loading the
base 1-2.5 min, saving it 1-2 min, rescoring the top 1 min three to four
times, recording the selection 15-20 s). Done for each of 189 pairs that
would add 15-25 hours of holding the base, so a pair's processing touches
only its own vacancies.

## Implementation
- Coverage per pair in the identity's state (`linkedin_pairs`): each pair's
  window is the days since its own coverage, both included, at most
  LINKEDIN_FULL_DAYS; a pair with none falls back to the old single
  coverage, then to the full window. The walk reads the least recently
  covered pairs first, so a run cut short goes on where it stopped without a
  checkpoint of its own.
- Per pair: the pair's walk (query, splits) is added to a pending file;
  when the base is free (PipelineRun without waiting) every pending pair is
  merged: only its vacancies loaded and saved (upsert), scored, the pages of
  its top and new remote_unconfirmed vacancies read (a share of the run's
  budget), its listed vacancies added to the latest selection, the AI read
  queued, the pair's coverage moved. A busy base does not stop the walk:
  pairs wait in the pending file for the next free moment.
- At the end of the walk: the pending pairs merged (waiting for the base),
  then the whole-base steps the merge did before (near-duplicates, links,
  companies, application channels, company facts, AI check, a rebuild
  selection), without reading descriptions again.

## Items
- DONE - Coverage per pair, the window per pair, the walk ordered by coverage
- DONE - The pair's merge on its own vacancies: load, score, read pages, save, list, queue the AI, move its coverage
- DONE - Pending pairs when the base is busy; merged at the next free moment and at the end
- DONE - The end of the walk: the whole-base steps, no second description read
- DONE - The walk checkpoint (task 0149) replaced by the coverage per pair
- DONE - Tests; docs/sources/linkedin.md and docs/ARCHITECTURE.md

## Notes
- A pair without a coverage of its own falls back to `linkedin_covered_to`
  (not only while no pair has one): otherwise the first pair merged would
  put every other pair on the full window and at the head of the walk.
- `enrich_descriptions` takes a limit of 0 for no limit, so a pair's merge
  chooses its pages itself and reads none once the run's budget is spent.
- The full cycle (`pipeline.py` with no flag) still reads LinkedIn inline
  and moves `linkedin_covered_to` only.
- Not checked on the real walk: task #352 (started before this change)
  holds LinkedIn until it ends; the next LinkedIn run is the first one pair
  by pair.
- The page budget is shared out by pairs, not by pending entries: an entry
  adopted from an older run's walk holds many pairs (126 on 2026-12-07).
- The run merges what an older run kept before it takes the order of the
  pairs (the first run, #353 on 2026-12-07, took the order first and set out
  to read again the 126 pairs it had just merged).
- A pair without its own coverage does not fall back to
  `sources.linkedin.last_success` once any pair has one: each pair's merge
  moves it to now, so the pairs not read yet passed for read.
- The merge's log line names up to three pairs, else counts them (the
  first adopted walk listed 126).
