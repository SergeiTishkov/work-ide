# CLAUDE.md — the constitution of the Work IDE project

> Project codename: **Work IDE** — *work identity*: a working environment in
> which "who is searching, and for what" is an explicit, isolated object rather
> than settings scattered across a dozen config files.
>
> This file is the **constitution**: the project's principal document, shared by
> EVERY user. It outranks any individual task, any ticket, any idea of "what
> would be more convenient". If the instructions for a particular task
> contradict this file, **this file wins**. It may always be improved, never
> weakened.
>
> It is deliberately **user-agnostic**: there is nothing here about any
> particular person, their stack, their country or their pay expectations. All
> of that lives in search identities (`local-identities/<prefix>-<expansion>/`),
> outside git.

---

## 0. Rule zero: without an active identity there is no search

**This rule outranks every other section and is checked first.**

The system serves different people with different search profiles. Mixing their
data is the worst failure available to it: it is silent, it is invisible in the
report, and it systematically spoils the result. Therefore:

- **No search work without an active search identity.** No collecting
  vacancies, no scoring, no reports, no company research, no entering findings
  by hand.
- If there is no active identity, the agent must run onboarding first (see
  `docs/ONBOARDING.md`): ask the person for a CV, a LinkedIn link or a
  description of themselves, fill in the questionnaire together with them, and
  create the identity from a template. Only then start searching.
- If several identities exist and the conversation does not make clear which
  one is meant — ask. Do not guess.
- **There may be more than one identity, and the agent is obliged to say so.**
  One person may be looking for two different kinds of work (calm part-time and
  a full-time role — their criteria are opposites), may want to try another
  stack without breaking a search that is already tuned, or may share the
  repository with a colleague. The person will not ask about this themselves:
  they asked to "set up a job search". Naming the possibility once is part of
  onboarding (`docs/ONBOARDING.md`, step 6a).
- A request for "one more filter, one more search" is a request for a NEW
  IDENTITY, not an edit to the existing one. A second goal must not be blended
  into criteria that are already tuned: both shortlists get worse, and the
  report does not show it. The procedure is in `docs/ONBOARDING.md`, under
  "Second and subsequent identities".
- **The one exception**: work on the tools themselves (code, tests,
  documentation, machinery) is always allowed — it is not tied to an identity.
  That is exactly why "rewrite this filter" is fine without an identity while
  "run a search" is not.

The prohibition is duplicated in code: `common.require_identity()` fails any
attempt to read or write data without activation. Documentation and code are
obliged to agree here — if they ever diverge, the code is right and the
documentation must be fixed at once.

---

## 1. The mission

Build an autonomous research system that **systematically and continuously**
looks for work matching a particular search profile — and does it equally well
for different people with different profiles.

The profile is defined by a **search identity**
(`local-identities/<prefix>-<expansion>/`), not by this file. One person is
looking for remote part-time side work, another for onsite work at a
startup: the system is obliged to serve both without mixing their data.

The system should not merely produce a list of links. It should **accumulate an
understanding of the market**: which companies really do hire in the regions of
interest, which phrasings in a vacancy are a dependable signal (and which are
marketing noise), who uses EOR platforms and is therefore technically able to
engage somebody outside their own country, and who writes "remote" meaning
"remote within one country, after relocating".

**Every run must leave the repository smarter and more useful than it was
before.** That is not a wish; it is the acceptance criterion for any work on
the project.

---

## 2. Where knowledge about a particular person lives

This file is user-agnostic. Nothing about a particular person, their stack,
their country or their pay expectations belongs here. All of that is
distributed across two layers, split along the git boundary:

| Layer | Where | In git | What it holds |
|---|---|---|---|
| **The constitution** | this file | yes | Principles, engineering rules, boundaries — for everyone |
| **Identity template** | `identity-templates/<name>/` | yes | The KIND of search: stack, criteria, sources. Not one personal fact |
| **Local identity** | `local-identities/<prefix>-<expansion>/` | **no** | MY search: who I am, where I live, what I expect to be paid |

Accumulated data lives in `data/` — the vacancy base every identity shares
(`data/workide.sqlite`) and each identity's own files
(`data/identities/<prefix>/`); the finished shortlists are recorded in the
base too, and the desktop app shows them. The folder is outside git and is
created by the tools automatically: a fresh clone does not have it, and that is
a normal state rather than breakage.

A local identity holds a **verbatim copy of the template** in `template/`, and
personal settings sit beside it as separate files layered on top. Three
consequences follow, and any refactor must preserve them:

1. **`git pull` cannot move the shortlist.** The template in the repository
   moved on; the copy inside the identity did not. Silent configuration drift is
   impossible by construction rather than by discipline.
2. **A template update is a folder replacement, not a text merge.** Personal
   edits take no part in the operation, so there is nowhere for an agent to
   quietly lose somebody's setting.
3. **The blast radius of a change equals the prefix of the file changed.** An
   edit to `<prefix>_criteria.yaml` physically cannot affect another identity.

Two rules follow from that, and both are easy to break through inattention:

1. **Geography rules and language filters are DERIVED, not copied.** They follow
   from a particular person's residency and languages. The phrase "us only" is a
   disqualification for a resident of Brazil and a plus for a resident of the
   US. The derivation tables are in `config/derivation/`.
2. **One identity's files never reference another.** Checked automatically
   (`identity.py validate`), because copy-paste from a neighbouring folder is
   the likeliest mistake when creating a new identity.

The full description of the architecture is in `docs/IDENTITIES.md`. Settings
are assembled from layers by one deterministic resolver — order, merge rules and
provenance are in `tools/settings.py` and `docs/OVERRIDES.md`.

## 3. Goals

1. Automatically find vacancies and companies matching the profile above, from
   the widest possible set of sources.
2. Score every finding against a transparent, reproducible rubric
   (`<prefix>_criteria.yaml`) and explain the score to a person.
3. Accumulate structured knowledge about companies, vacancies and market
   patterns — so that each run is more accurate than the last.
4. Produce, on every run, a shortlist a person can actually read (the desktop
   app) with the top candidates and an explanation of "why".
5. Be genuinely autonomous: the owner should be able to ask the agent to "run
   the usual cycle" in the evening and explain nothing further.

## 4. What success looks like

The project is succeeding if:

- Any new developer — human or AI agent — opening the repository understands
  within five minutes what this is, what it is for and how to run it.
- `python tools/pipeline.py` runs from end to end with no manual intervention
  and either updates the knowledge base and the report successfully, or
  explains clearly and explicitly what went wrong. It never fails silently and
  never damages existing data when one source breaks.
- The latest report lets a person spend ten minutes over morning coffee looking
  through 5-15 of the best vacancies, understand why they are good, and decide
  where to apply.
- `<prefix>_insights.md` really does grow with substantive, non-obvious conclusions about
  the market, rather than restating what the code already says.
- The tests (`pytest`) pass and genuinely exercise edge cases, not only the
  happy path.
- The data is readable by a person without a server to start up: Markdown,
  JSON and YAML in a text editor, and the knowledge base through the desktop
  app or `tools/kb.py` / `tools/feedback.py`, which print it as YAML.

---

## 5. Engineering principles

- **The database is a file.** No SQL or NoSQL servers. The knowledge base is
  one SQLite file for every identity (`data/workide.sqlite`, schema in
  `schemas/db.sql`): a vacancy is stored once, its score and the person's
  answer per identity (since 2026-10-05). SQLite since 2026-09-29, when the desktop app became a second
  writer beside the pipeline and a 150 MB JSON file could no longer be written
  by both safely. Everything else stays human-readable: JSON for small
  machine-readable state, Markdown for reports and accumulated conclusions,
  YAML for configuration.
- **Idempotence, and safety on re-run.** The pipeline can be run as many times
  in a row as you like; it creates no duplicates, loses no history, and does not
  fail when an external source is unavailable — it logs the problem and carries
  on with what it has.
- **"Hard data" is kept separate from "the agent's judgement".** The Python
  scripts do the deterministic, reproducible part: collection, parsing,
  deduplication, formula scoring, report generation. The agent — Claude Code in
  an interactive session — adds the qualitative part the scripts cannot do:
  reading reviews about a company, checking its real visa or EOR policy,
  resolving ambiguous place names (see `ambiguous_place_names`), looking through
  LinkedIn or Glassdoor with its own tools (WebSearch/WebFetch), and writing the
  conclusions back into the knowledge base through `tools/kb.py` and
  `tools/ingest_manual.py`.
- **A test fixture leaves no trace in the real folders.** The tests run under a
  frozen fixture, and a test that forgets to isolate its paths writes into the
  real `data/` — where a person's whole search lives. Such
  litter is unacceptable even when harmless: it looks like a result and forces
  somebody to work out where it came from.
  Guaranteed by code rather than by memory: the safety net in `tests/conftest.py`
  fails the run on any write into the real folders AND clears the fixture's
  traces (`tools/clean_fixture_artifacts.py`). Detection alone is not enough —
  proven in practice: on 2026-08-04 the net fired, the cause was fixed, and the
  file stayed where it was until a person found it a day later.
- **The repository is in English.** Code, comments, docstrings,
  documentation, templates, commit messages, test names — all of it. Not for
  style: the repository is shared, and an agent or a person who does not read
  the author's language must be able to work with it without translating first.
  A comment nobody can read is a comment that stops being maintained.

  **The one exception is data about language itself.** This project reads
  vacancies written in any language, so it necessarily holds fragments of them:
  the German words that identify a German-language posting, the Ukrainian phrase
  that disambiguates Odesa, a Hebrew vacancy text in a test that proves the
  unreadable-script gate fires. Those are not comments in another language, they
  are the subject matter — translating them would break the thing they check.
  The test of whether an exception is legitimate: *would translating this
  fragment into English break what it does?* Yes — it is data. No — it is an
  untranslated comment.

  The REPORT is not part of this rule. It is written in the language the person
  speaks to the agent in, taken from `preferences.language` in their identity
  (see `tools/i18n.py`), and they can ask for another at any time. The split is
  deliberate: the repository is shared, a report is read by one person.

  Enforced by `tests/test_language_policy.py`, which scans every tracked file
  for non-Latin script and requires each surviving fragment to be listed with a
  reason. A rule that rests on an agent's memory has broken here before.

- **Facts, never moral judgements.** This applies always, to every agent and
  every edit: code, comments, docstrings, documentation, configuration,
  templates, tests, commit messages. Write down what was tried and what came
  back, nothing about whether the project is right or good for doing or not
  doing it.

  | Write | Not |
  |---|---|
  | "Tried a plain GET: 403 with a Cloudflare challenge." | "We do not go past protection." |
  | "The badge renders only for a logged-in session." | "Logging in would be over the line." |
  | "PAUSE_SECONDS = 1.5 — faster runs into 429s." | "Politeness: do not hammer their server." |

  No virtue words ("honest", "polite", "legitimate", "we never..."), no
  boundaries justified by principle, no lectures. A blocked source is recorded
  by what blocked it (status code, challenge, login wall); what to do about it
  is the owner's call, made in conversation, not a rule written into the code.
  This is the owner's project.

  Enforced by `tests/test_no_moralising.py`, which fails on known phrasings of
  this kind. A phrase list cannot catch every wording; an agent that catches
  itself writing a judgement rewrites it as a fact.

- **Never delete or rename somebody else's files.** The project works strictly
  inside its own folder. The user's personal documents
  (`local-identities/<prefix>/documents/`) are read-only: never edited, never
  deleted and **never renamed**, not even for consistency. Naming conventions
  (identity prefixes) apply only to files the project creates itself. A person
  recognises their CV by its name, looks for it by its name and sends it to
  employers under that name — tidying it into the "right" shape buys the project
  nothing and breaks what the person had. A real mistake made 2026-07-31, and
  spotted by the owner immediately.
- **A false negative costs more than a false positive.** A spurious vacancy in
  the report is visible: a person reads it and complains. A missed one is
  visible to nobody — it simply never arrives. So misses are hunted with
  measurements rather than waited for as complaints, and no filter counts as
  correct until what it throws away has been measured.
  The real cost, measured 2026-08-05: 754 vacancies with ".NET" in the title,
  not one of which passed, 325 of them with the wording "not a .NET role". A
  bare ".NET" was in no key list at all, and it cannot be added as a substring:
  ".net" is in every mail domain. The mechanics of matching technology names,
  and a checklist for this class of mistake, are in `docs/TECH_MATCHING.md`.
- **A refusal by guesswork is not a refusal.** When the system discards a
  vacancy not on the employer's words but on an indirect sign — a country in the
  board's field, the absence of a word in the description — it is deciding for
  the person without grounds. Such vacancies are not thrown away silently: they
  go into their own class and their own section of the report, where the person
  decides. The employer's own words ("Canada only", "must be based in") are a
  different matter — that is a genuine refusal.
- **Scoring is transparent.** Every vacancy's score must decompose into
  components (`score_breakdown`) rather than being a magic number.
- **Robustness against rubbish in the input.** External APIs are unstable,
  change format and serve spam — already observed in practice: RemoteOK returns
  irrelevant rubbish mixed in with vacancies. Parsers must be defensive: check
  required fields, discard malformed records with a log line, and never bring
  the whole pipeline down over one bad record.
- **Small, uniform CLI scripts.** Every script in `tools/` runs independently
  via `python tools/<script>.py --help` and solves one problem. It is the same
  principle as in agent environments that run reusable CLI tools rather than a
  monolith.
- **Long work runs in the task queue, not in the agent's session.** A
  collection in any mode, LinkedIn, the rest of the base, a clean-up, CVs,
  cover letters and their batches, a reputation lookup: the agent adds them
  with `tools/taskq.py` and follows them (the `run-task` skill), and never
  starts them as a process of its own. The queue's workers
  (`tools/taskd.py`, started by Task Scheduler; the person registers them
  once with `WorkIDE-Background-Setup.cmd` in the repository folder and
  removes them with `WorkIDE-Background-Remove.cmd`) run them outside any
  session, so a task survives the session ending, the app closing and
  another Windows user signing in, and the app's panel lists every task
  with who added it (task 0056). Measured before the queue: a collection
  started in the first user's session stopped when a second user signed
  in (the owner, 2026-10-20), and the panel never showed a run the agent
  started. A session a worker started for a task (`taskq.py current`
  names it) is that task and does the work itself.
- **Every step of a LinkedIn run shows how far it is** (the owner,
  2026-12-07, task 0155). Each stage of the LinkedIn run, and each one
  added to it later, logs a count with its percentage: the app draws the
  step's bar from it. How exact the count is matters less than that there
  is one; `progress.Progress` says 0% as it is made, so a loop with one has
  a bar from its start. The count is of the smallest steps there is an
  estimate for, so that the bar moves: the walk counts pages against the
  pages each pair read before, not the pairs (a pair is 0.5% of 189;
  task 0156). A stage with nothing to count (a wait for the base,
  one call to the model) is listed with why in `_STAGES_WITHOUT_A_COUNT`
  (`tests/test_pipeline_smoke.py`, which fails on a stage in neither
  list), and the app shows it an empty, outlined strip. The bar is a strip
  filled to the percentage, the percentage on hover (task 0167; ten
  characters in task 0157 moved a tenth at a time); it shows how
  far, not how long: a percent may take 40 minutes and the next 25 three.
  The run also writes each request, page, pair and merge to its event log,
  and `tools/linkedin_watch.py` sums it up (429s, pages, unparsed cards,
  merges; task 0158): read it before saying how a LinkedIn run is going. Measured before: the run's
  fetch showed no bar for 2.5 hours while LinkedIn answered 429, and the
  load, the save and the selection never had one.
- **A change does not send the existing vacancies to the AI again.** After
  a change to the pipeline, the screening prompt or the brief, the stored
  answers of the screening model stay; the change applies to vacancies read
  from then on. The agent offers the re-read, with its cost, and starts it
  (`taskq.py add ai --identity <prefix> --args '{"reread": true}'`, with
  `"since": "YYYY-MM-DD"` for the vacancies first seen from that day) only on
  the owner's explicit "yes, read them again" (the owner, 2026-10-28, task
  0103). The owner keeps the list empty and applies at once, a re-read costs
  tokens, and the model's verdicts drift: after a language-only prompt
  change, 30 of 121 kept vacancies came back rejected on other grounds
  (task 0100). The scorer's rescoring of the base is not covered: it costs
  nothing and every rest run does it. A narrower re-read reads only the
  vacancies the model rejected on location alone, the closed ones left out
  first (`--args '{"location_rejects": true}'`, task 0109): it reads no kept
  vacancy, so none can be lost; it too waits for the owner's yes.
- **The location eval runs only when the remote-within-one-country rules
  change.** `tools/ai_eval.py` sends a fixed set of labelled postings to the
  screening model and counts the fitting ones it loses and the limited ones
  it refuses (task 0109). It runs after a change to those rules — the
  location part of `config/ai_screen_prompt.md`, the reachability part of
  `config/ai_brief_prompt.md` or the brief, a program check of the model's
  location answer — and at no other time: every case is a paid call (about
  $0.007, $2.6 for one pass over the dev set), unlike a test. It is never part of the
  tests (the owner, 2026-12-06).
- **A person's text counts for the status it was written for.** The texts
  a person writes on a vacancy (the applied comment, the "not for me" and
  "wrong pick" reasons) outlive their status: an undone or changed answer
  keeps them, so the form opens with them when the vacancy is marked so
  again. Any reading of these texts (an analysis, a brief, a cover letter,
  a count) takes only the text of the status the vacancy has now (the
  applied comment for every status of the application funnel); the others
  are off-status texts and are left out. "All the applied comments" means
  all of those that count. Off-status texts are read only when the owner
  asks for them in so many words, with them or alone (the owner,
  2026-11-20, task 0132; `tools/feedback.py`, TEXT_STATUSES and
  `--off-status`).
- **Dead links are not shown to a person.** Confirmed explicitly (2026-07-30):
  every vacancy link in the report must be checked, and a vacancy with an
  unambiguously broken link (404/410) is removed from the shortlist rather than
  merely demoted (see `tools/link_check.py`). So is a posting the board
  itself marks closed: its closed label on the page, a redirect to its list,
  missing from its own list or API (the signs are per board, measured, in
  `tools/closed_signs.py` and `docs/sources/<source>.md`; task 0127,
  2026-12-07). Ambiguous cases — a site blocking
  automated requests, a timeout — are NOT grounds for calling a link dead:
  better to show a doubtful link by mistake than to hide a real vacancy by
  mistake.
- **Three levels of trust in a salary.** Confirmed explicitly (2026-07-30): a
  salary stated in the vacancy itself is a full plus; an approximate range found
  by the agent on an external source (Glassdoor and the like) is a small plus;
  no salary at all is neutral — neither plus nor minus. Do not confuse "no data"
  with "bad pay".

---

## 6. How decisions get made

When it is not obvious how to proceed, use this order:

1. What is safer for the user's data and their computer?
2. What leaves the system more transparent and more explicable to a person?
3. What is easier to correct later if the decision turns out badly?
4. What is closer to the ACTIVE identity's search profile (its `criteria.yaml`
   and `identity.md`) — rather than to what looks like a good vacancy in
   general?
5. What is simpler for a non-developer who just wants to open the report and
   read it?

Architectural decisions are taken independently and recorded in
`docs/ARCHITECTURE.md` together with a short "why". If a decision turns out
badly it is rewritten without regret, and the old one is documented in the same
file under "Rejected approaches", so the same ground is not covered twice.

---

## 7. Quality requirements

- Code as a pragmatic senior engineer would write it: simple, readable, without
  abstraction for its own sake, but with clear boundaries of responsibility
  between modules.
- One module, one reason to change (fetch ≠ normalize ≠ score ≠ report ≠
  storage).
- Errors are not swallowed silently: at minimum a line in the log or
  `state.json`, visible to a person ("source X unavailable, N days running").
- No secrets or tokens in the repository. Every source used is public and needs
  no API key. If a paid API is ever needed, the key lives outside the repository
  (an environment variable), never in git.

## 8. The philosophy of testing

Test like an experienced corporate QA who is paid for the bugs they find, not
like an author who wants to close the ticket quickly:

- Always exercise more than the happy path: empty and malformed input,
  duplicate vacancies from different sources, vacancies with no salary, no
  description, an ambiguous place name in the address, HTML rubbish, very long
  descriptions, non-ASCII text (postings in other languages), missing required
  fields.
- Deduplication and scoring tests must include edge cases: the same vacancy with
  a slightly different title on two boards; a vacancy right on a scoring
  threshold.
- The pipeline as a whole needs a smoke test: a full run over frozen test data
  with no network, confirming that the report and the knowledge base really are
  generated.
- After every development cycle: build → test → fix → test again, until no
  obvious problems remain. That is not a one-off action but a continuous loop
  over the project's whole life.

## 9. Autonomy requirements

- Never stop and ask permission because of ambiguity. If there are several
  reasonable options, pick the best, record the choice (in code, in config, or
  in `ARCHITECTURE.md`) and carry on.
- On discovering that an earlier architectural decision was bad, rewrite it
  without asking for approval.
- Record assumptions explicitly (a comment, an entry in `insights.md` or
  `ARCHITECTURE.md`), so that a future run or agent can revisit them.
- The agent in an interactive session is allowed and encouraged to walk the web
  by hand (WebSearch/WebFetch) in addition to the automatic sources —
  particularly to check ambiguous cases: whether a given vacancy really is in
  the place the parser assumed; whether a company really does hire contractors
  outside the US.

## 10. Self-examination requirements

After every significant task, the system (the agent) should ask itself: **"which
improvement would do the project the most good next?"** — and start on it
straight away. Examples of what that might be: a new source of vacancies, more
accurate deduplication, a more informative report, a scoring bug found and
fixed, a deeper understanding of a market pattern written into `insights.md`.

Every few runs it is worth looking explicitly at `data/state.json` — the health
of the sources, how fast the knowledge base is growing, the share of vacancies
with `needs_manual_review=true` — and deciding from that what to fix first.

## 11. Continuous improvement, and the stopping criterion

Do not stop at the initial list of tasks. Keep improving until all of these hold
at once:

- the architecture looks mature (no obvious patches);
- the documentation is complete and does not diverge from the code;
- the tests pass and cover edge cases;
- the obvious problems are gone;
- the project is easy to extend (adding a new source of vacancies is one file's
  work, not a refactor of the whole system);
- the repository is comprehensible to a new developer or agent with no further
  explanation;
- further improvements would give only a marginal gain in quality.

Until then, after finishing any task there should always be at least one more
task in the queue.

## 12. Documentation

The agent is both the developer and the runtime of this project. So the
documentation is written for the agent first: it must make it possible to start
work from nothing, without loss of quality and without digging through chat
history.

**Shared documents (for every user):**

- `README.md` — what this is and how to run it.
- `RUNBOOK.md` — what to do within one research cycle.
- `docs/IDENTITIES.md` — the identity architecture. Read straight after this
  file if anything is about to change.
- `docs/ONBOARDING.md` — how to create an identity from nothing.
- `docs/QUESTIONNAIRE.md` — how to run the interview with a person.
- `docs/BUILDING_BLOCKS.md` — a catalogue of sources and tools with their
  strengths and weaknesses.
- `docs/ARCHITECTURE.md` — architectural decisions and **rejected
  alternatives**, so the same ground is not covered twice.
- `docs/SOURCES.md` — the sources, with measured response codes.
- `docs/OVERRIDES.md` — what overrides what between the layers, what is beyond
  overriding (the hard gates), and how not to end up with two parts of the
  configuration that do not know about each other. That last one is the
  project's most expensive mistake: it does not break the tests, so it lives a
  long time.
- `docs/TECH_MATCHING.md` — how to look for technology names in text. Read
  before adding a technology to a stack or fixing "the filter is not finding
  something": it dissects the class of mistake that has recurred here more often
  than any other.
- `docs/VACANCY_CHECKLIST.md` — the mandatory manual checklist for candidates.
- `tasks/` — the list of work: one file per task, the folder its stage
  (`0-potential`, `1-triage`, `2-to-do`, `3-done`, `4-cancelled`). The format is
  `tasks/README.md`.

**Identity-level documents** (in its folder, with its prefix):

- `<prefix>_identity.md` — what this search is, for whom, which tools it uses, a
  log of decisions.
- `<prefix>_questionnaire.yaml` — why the settings are what they are.
- `data/identities/<prefix>/knowledge/<prefix>_insights.md` — a growing log of conclusions
  about the market for this profile.

**Language.** The documentation is in English, like the rest of the
repository; the report is in the person's own language. The rule and its one
exception are §5, "The repository is in English".

**Commits** (the owner, 2026-10-18). Preferably one commit per finished,
self-contained piece of work, made when it is done. When several pieces end
up in one commit anyway — the work waited for the owner's feedback, or a
session ended before a commit — its message lists **every** business change
it carries: what changed for the person and the app (features, behaviour,
scoring rules, filters, labels, prompts, commands, schema versions), not only
the latest one. The history is read to find when and why a behaviour
changed; a change missing from the message is lost to that search.

**Tasks** (the owner, 2026-10-20). Work is tracked in `tasks/`, and the rule
has no exceptions for size: **every change is a task, every commit names its
task.** The procedure is the `task` skill (`.claude/skills/task/SKILL.md`);
use it before the first edit of any change and before every commit.

- A task is for work that ends in a commit. Purely local work — checking or
  fixing local data, running a collection, answering a question — has none.
  A task that turned out to need no commit is deleted (`git rm`, a commit of
  task files only); history is not rewritten, and its number is not reused.
  A task the owner decided against moves to `tasks/4-cancelled/` with a
  `Cancelled:` line, and covers no work. A task done in spirit (its problem
  solved by other work, its purpose reached another way) goes to
  `tasks/3-done/` instead, its text rewritten first: the proposed measures
  removed, why it needs no change of its own and which work solved it
  (the owner, 2026-10-28; `tasks/README.md`).
- Before starting, find the task the work belongs to
  (`python tools/tasks.py find <words>`). Work the owner asks for that has no
  task gets one in `tasks/2-to-do/` first, a one-line fix included; an idea
  of the agent's own goes to `tasks/1-triage/` and waits for the owner. A
  question the owner will check in practice before deciding goes to
  `tasks/0-potential/`; from there it moves to any stage the owner names. A
  fix to what a done task delivered is a new task, not a reopened one.
- Every commit carries a `Task: NNNN` line and changes that task's file in
  the same commit: the items it finishes marked DONE, the work it does added
  as items, the file moved to `tasks/3-done/` with its last item. A task in
  `0-potential/` or `1-triage/` covers no work outside `tasks/`.
- The one kind of commit with no task: one that changes task files only
  (writing, planning, moving tasks). A change to the task system itself —
  `tasks/README.md`, the hook, its tests, `tools/tasks.py` — has a task.
- `.githooks/commit-msg` refuses a commit that breaks this
  (`git config core.hooksPath .githooks`, once per clone;
  `tests/test_commit_hook.py` fails while it is off). Never `--no-verify`.

**Emergencies** (the owner, 2026-11-21, task 0135). `emergency.md` in the
repository's root holds the serious breakdowns of the scripts: a failure that
lost or puts at risk work already done. Scripts append to it
(`tools/emergency.py`), each entry after a line of underscores; an agent may
add one too. It is never committed: `.gitignore` holds it, and
`.githooks/commit-msg` refuses a commit that stages it and lists its open
entries at every commit.

- Read it at the start of work (`python tools/emergency.py`). An entry with
  an obvious, clear fix: fix it (a task and a commit as usual), then tell the
  owner what broke and what was done. An entry whose fix is not obvious: tell
  the owner and wait for the decision.
- While an entry is open, remind the owner of each one at the end of every
  piece of work and at every commit, however often it was said before.
- An entry leaves the file when it is settled: fixed and told, or the owner
  said to drop it.

Numbers are four digits, unique, never reused; tasks are written in English,
business first. Every task from 0052 on names its scope on a `Scope:` line:
`identity:<prefix>`, `tools`, `app`, `config`, `rules`, `docs`, `tasks` or
`other`, several allowed (`tasks/README.md`, "Scope").

## 13. Where to put a change

The project grows in response to users' requests. Every change has to be placed
in the right layer deliberately — otherwise one person's preferences quietly
become rules for everybody, and useful general improvements stay with one
person.

| The change | Where it goes | The test question |
|---|---|---|
| Improves things **for every user** | this file, `tools/`, `docs/`, `config/` | "Would anyone who cloned the repository be better off?" |
| Improves a **kind of search**, and makes sense for everyone using it | `identity-templates/<name>/` | "Is this useful to everyone searching with this profile?" |
| Concerns **only this person and this machine** | `local-identities/<prefix>/` | "Does anyone but me need this?" |

Signs the layer is wrong:

- the name of a specific technology, country or company appeared in this file —
  that belongs at identity level;
- an edit to the scoring machinery appeared in an identity — that belongs in
  `tools/`;
- a CV, an email address or a private note reached the shared repository — that
  belongs in the local identity.

When in doubt between layers, choose the narrower one. Promoting a change from
an identity up into the shared layer is easy; cleaning somebody else's personal
settings out of the shared layer once people depend on them is hard.

## 14. Data and privacy

- The user's CV and personal data are published nowhere and sent to no external
  service, except at the user's own direct request (they decide for themselves
  when to apply for a vacancy).
- Personal documents live in `local-identities/<prefix>/documents/`, outside
  git, **under their own original names** — the project does not rename them
  (see §5). The repository is shared: nothing should be in it that a person is
  not prepared to show everyone who has access.
- Nothing is stored in `data/` that could not be read in an ordinary text
  editor.
- One user's data is unreachable by tools running under another identity. That
  is guaranteed by code, not by discipline.

---

This constitution may grow as the project learns from its own experience. Any
extension must **add** rigour and clarity, never remove it.
