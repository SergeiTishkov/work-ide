# 0168 Every vacancy waiting for its text gets it read: no page budgets

Source: the owner, 2026-12-09
Scope: tools, docs

## Business
A card from LinkedIn (and from a few other boards) has no text: it is
scored on its title and place alone. A developer's title with no named
technology is refused as "stack: no description yet" and marked
`description_wanted`, a page to read; "remote" is never stated on a card, so
a vacancy with no other objection waits in remote_unconfirmed. Pages were
read within budgets: 300 of the listed classes and 1000 waiting on their
stack a run, the top run 300 and 200, a LinkedIn run 300 and 200 shared
out over its 189 pairs (1-3 a pair).

Measured 2026-12-09 on SHARP, LinkedIn vacancies first seen on 2026-12-07
and 08: 33 803 of 34 077 refused had no text, 12 649 of them refused on the
unread stack alone; 437 of 440 in remote_unconfirmed had none. The owner:
the LinkedIn walk reads a day a run now and a week took a few hours, so the
budgets read 1.5% of what waits; remove them, read the vacancies left
unread too, and see whether each is still open while reading, since many
are old. That read waits for the running LinkedIn tasks.

## Implementation
- No page budget: `enrich_descriptions.enrich` reads everything its lists
  hold unless a limit is given; `TOP_DESCRIPTION_LIMIT`,
  `TOP_WANTED_LIMIT`, `PairBudget`, `DEFAULT_LIMIT`, `WANTED_LIMIT` gone.
  The AI limit of the top run (`TOP_AI_LIMIT`) stays.
- A LinkedIn pair's merge reads every listed vacancy's page; the refused
  ones waiting on their stack are not read between pairs (task 0161: the
  vacancy requests' time comes off the search pages). Nor by the rest run
  (`read_wanted=False`).
- The read of the unread vacancies (`pipeline.py --links --read`, task
  0129) takes the refused ones waiting on their stack too, with no time
  limit (it was 300 minutes). It asks first whether each is open: for
  LinkedIn the guest fragment says closed (its marker, 404) or gives the
  text; another board's page is read only when open. Every collection
  queues it after the rest, which waits for the LinkedIn run: the
  schedule's #410 of 2026-12-08 runs it after #408.

## Items
- DONE - No page budget in the top run, a pair's merge, the rest run; tests
- DONE - The read of the unread vacancies takes the refused ones waiting on their stack, no time limit; tests
- DONE - docs/ARCHITECTURE.md
