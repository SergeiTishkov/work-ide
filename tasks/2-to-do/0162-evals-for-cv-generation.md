# 0162 Evals for CV generation: measure where the tailored CV falls short, and improve it only by what the measurement shows

Source: the owner, 2026-12-07
Scope: tools, config, docs

## Business
A tailored CV is made by one Opus call (`tools/cv_tailor.py`,
`config/cv_tailor_prompt.md`). Code checks its structure, its hard facts and
its length; nothing measures how well it sells the person for the vacancy.
Task 0115 tried a second model (Sonnet) as a reviewer: it missed real gaps,
changed its verdict between runs, and its revisions gained claims the parent
CV does not make. The owner dropped it (2026-12-07) and asked for evals of
the generation itself instead.

The goal of a CV, in the owner's words (2026-12-07): it presents the person
as strongly as possible for this very vacancy, without lying. Corporate
phrasing that leaves something unsaid or puts something in a better light is
allowed and wanted; a claim that is not true is not. The work is creative
and does not reduce to a set of simple rules: the agent judges by the goal.

What the owner asked for:
- Find where the CVs went wrong in the past, generate again with the current
  code, and see which errors remain. The baseline is the generation as it is
  now (its last change was 2026-11-24, `346a4cf`).
- Change the prompt and measure again. Every idea is checked: it stays only
  if it makes the CVs better on the measurement, not because it sounds
  right. No vacancy-specific rules: they make the generation worse on the
  mass of real vacancies.
- The eval is a one-off instrument to verify the change, not part of the
  tests or CI; paying for it once is accepted.
- The subscription is the $20 plan with a small five-hour limit. The real
  CVs come first; the eval runs when the queue has no CV work, and the work
  continues across limit windows on its own (state on disk).
- The owner works on other things meanwhile. They want samples in folders:
  the CV before the change and after it, above all for the CVs the agent
  found doubtful.

What is known about the data (2026-12-07):
- 650 CV generations of sharp are archived, $0.69 each on average at API
  prices (the subscription pays).
- The owner edited CVs sporadically, often sending one unedited when tired.
  An edit marks a real error, and the edited version is better; an unedited
  or sent CV is no approval.
- The CVs made with the current code are, in the owner's words, radically
  better than those made before the last changes. Errors seen in older CVs
  count only if a generation with the current code repeats them. The pairs
  old/new are a check of the judge: a judge that does not prefer the new CV
  in most of them is not trusted.
- Known error kinds so far: a must-have whose evidence is buried or cut
  (0115); claims in prose the parent CV does not make (0115's revisions);
  strong bullets pushed out by the length cut (0115, Notabene); "mixed"
  roles running to three pages (0117); the fact check's findings are mostly
  term spellings, noise of the check rather than of the CV.

Related: 0146 (an agent instead of one call, potential) can later be
measured by the same eval.

## Implementation
In outline; the items give the order.
- The error survey: the agent reads CVs against their vacancy and the parent
  CV, the owner's hand edits (the edited file against the generated
  content), the logs' messages, and the findings of 0114, 0115, 0117, 0118.
  Error kinds are named in general terms, not per vacancy.
- The eval set: vacancies of every type (engineering, ai, mixed, contract,
  a language asked for, a weak match), split once into a working part and a
  held-out part. Inputs and results outside git, as the location eval
  (`data/identities/sharp/evals/cv/`). Generations for the eval never touch
  the documents folder.
- The judge (Opus): truth first (every claim of the CV traced to the parent
  CV; an untrue claim fails the CV whatever else it does), then a blind
  pairwise "which CV sells the person better for this vacancy", both
  orders. Calibrated against the agent's own reading and the old/new pairs.
- The runner: a queue task kind that does one step and stores its state, so
  a usage limit only pauses it; it yields to CV work.
- The rounds: one general change at a time on the working part; it stays if
  it wins and adds no untrue claim; the held-out part confirms the end
  result. The production prompt changes only with the owner's yes.

## Items
- TO DO - The error survey, with the error kinds written down
- TO DO - The eval set and its split
- TO DO - The judge, its rubric, and its calibration (the agent's reading, the old/new pairs)
- TO DO - The runner as a queue task that resumes after a usage limit and yields to CV work; tests
- TO DO - Measure what fits in one limit window, and size the set and the rounds by it
- TO DO - The baseline: the current generation on the whole set
- TO DO - The prompt rounds, each change and its numbers written down here
- TO DO - Sample folders for the owner: before and after, the doubtful CVs first
- TO DO - The result to the owner; the production prompt changes on their yes
