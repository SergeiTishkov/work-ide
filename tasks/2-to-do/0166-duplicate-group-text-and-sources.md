# 0166 A duplicate group is read through its best text and opened through any of its sources

Source: the owner, 2026-12-08 ("how do we check which vacancy is the most complete? ... I would look at remote availability"; "turn 'open the vacancy' into a dropdown with the sources"; "'no description' has to be checked on every vacancy of the group")
Scope: tools, app

## Business
Near-duplicate marking (kb.mark_duplicates, tasks 0096 and 0130) keeps one copy
of each (company, title) group, chosen by kb._filled: a free board before a
paid one (WWR), no owner feedback, a text long enough to read, more filled
facts, a longer text, the earliest seen. The copies are not fetched, not
link-checked and not read by the AI. Measured on the base 2026-12-08:

- 33 686 groups, 80 656 copies.
- A group is one posting: in 400 sampled groups with two texts, the texts
  match at 0.9 or more in 361, at 0.7 or more in 393. The rest are, for
  example, Palantir Warsaw and New York, Jobot Columbus and Minneapolis.
- 93 groups: the kept copy has no text (under the read minimum), another copy
  has one. 88 of the 93 are rejected; 43 of them only for what is missing
  ("no description yet", "never states this is remote"). The kept copy is
  mostly LinkedIn (its vacancy page not read, the 429 of task 0164), the copy
  with the text mostly WWR: the free board wins before the text. Examples:
  Carrot, ClickHouse, Pinterest, Elation Health, Dropbox (kept on 4dayweek).
- The location field is no remote evidence: a WWR copy whose field says
  "Anywhere" restricts the place in its own text in 79% of 685 read; jobicy
  49%, remoteok 50%, arbeitnow 43%, arc.dev, himalayas, workingnomads 12%.
  A copy's field is wider than the kept copy's in 316 groups only.
- The AI rejected the kept copy on location in 445 groups; in 268 the posting
  is in several countries. In the examples read this is mostly no evidence of
  hiring abroad (GitLab: all countries in EMEA; Capital One: US cities); in
  some the text says so (Kake: "Work globally, get paid globally"), which the
  text itself carries.

## Implementation
- The kept copy stays the one kb._filled chooses (0130 unchanged: the free
  board is where to apply).
- "No description" is decided on the group: when the kept copy has no text to
  read, the AI reads the group's best text, and the card says which source the
  text comes from. When no copy has a text, the description fetch takes the
  group's other copies too (today it skips every copy).
- "Open the vacancy link" keeps its text; when the group has other copies, a
  click opens a list below it with every source: the kept copy first, then
  each copy with its board and location. A copy's link is not link-checked
  (the check skips copies); the list says so, or the check takes the copies
  of the shown vacancies. To decide during the work: whether the button opens
  the kept copy on click and the list from a separate arrow, so the usual
  open stays one click.
- Not done: choosing the kept copy by its location field or by the group's
  countries (the measures above).

## Items
- TODO - the AI reads the group's best text when the kept copy has none; the card names the text's source
- TODO - the description fetch takes a group's copies when no copy has a text
- TODO - "Open the vacancy link" lists every source of the group
- TODO - re-read the 43 rejected only for missing text: only after the owner's explicit yes
