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
- "No description" is decided on the group (kb.borrow_group_texts, after
  mark_duplicates): a kept copy with no text of TEXT_READ_MIN_CHARS takes the
  group's longest text into its own description_text, with description_from
  ({id, source, url} of the copy); a short own text is kept as
  description_text_own. The scorer, the model (told the board) and the card
  (a line "the text is from the same posting on <board>") read it. Not for a
  vacancy the model answered for any identity (kb.screened_ids): the new text
  would send it to the model again, which waits for the owner's yes.
- The description fetch reads a copy's page when the kept copy's cannot be
  read (no reader for its board, tried lately); the borrowing then gives the
  text to the kept copy. The engagement stays the kept copy's own page.
- "Open the vacancy link" keeps its text; a click lists every copy below it:
  the kept copy first, then each copy by board, with its site (the link's
  host), location, "paid board", and "closed" or "link not checked" (the
  link check skips copies). A click on one opens it. The owner, 2026-12-08:
  two clicks, no separate arrow; then: the button a little wider, an arrow
  on it where the posting has copies (a posting with none opens at once),
  every button one width, and the list at once. The copies come with the
  list (view_listing, index vacancy_identity_duplicate): read on the click,
  the query scanned 287 000 rows and took seconds.
- Not done: choosing the kept copy by its location field or by the group's
  countries (the measures above).

Measured after the change, 2026-12-08, SHARP, in memory (nothing saved):
89 kept copies take a copy's text (4 left out: the model answered them). With
the text, 83 rejected stay rejected and 4 of remote_unconfirmed become
rejected, now on the text's words (remote in one country 24, US or Canadian
payroll benefits 19, in-person 17, in-office 10, hybrid 9); 2 go to the AI
read for the first time (Sticker Mule, Mozilla). The missing text hid
restrictions more often than it hid reachable postings.

## Items
- DONE - the kept copy with no text takes the group's longest text; the model is told the board, the card names it
- DONE - the description fetch reads a copy's page when the kept copy's cannot be read
- DONE - "Open the vacancy link" lists every copy of the posting
- DONE - the button wider, an arrow where the posting has copies, one width for all, the copies read with the list
- TO DO - the kept copies the model already answered take the group's text and are read again: only after the owner's explicit yes
