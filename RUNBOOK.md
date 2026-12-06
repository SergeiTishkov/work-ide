# RUNBOOK — what to do on every run

This file is the concrete instruction for an agent that has opened this folder
and been told "run the usual research cycle". The philosophy and the priorities
are in [CLAUDE.md](CLAUDE.md).

In every command below, `<p>` is the active identity's prefix. If there is only
one identity, the `--identity` flag can be omitted: the tools will take the only
one present.

## Step −1 — establish the identity (MANDATORY, before anything else)

```bash
python tools/identity.py which
```

| Result | What to do |
|---|---|
| It named an identity | Work with that one; carry on with the steps |
| There is no identity | **Stop.** Searching is forbidden (CLAUDE.md, rule zero). Run onboarding per [docs/ONBOARDING.md](docs/ONBOARDING.md) |
| Several exist and none is chosen | Ask the person which one is wanted now, or work it out from the conversation. Do not guess |

Mixing two people's data is a silent failure: the report looks fine but is
wrong. So this step is never skipped.

## Step 0 — self-check (if it has been a while, or something looks odd)

```bash
python tools/doctor.py --identity <p>
```

If `.venv` is missing (a new machine or a fresh clone):

```bash
python -m venv .venv
python -m pip install -r requirements.txt
```

If there is no `local-identities/` folder, that is also normal for a fresh
clone: it is created when a template is cloned, see
[docs/ONBOARDING.md](docs/ONBOARDING.md).

## Step 1 — automatic collection and scoring

```bash
python tools/taskq.py add pipeline --identity <p>    # the queue runs: python tools/pipeline.py --identity <p>
python tools/taskq.py wait <id>                       # in the background: it runs for hours
```

**Through the task queue, not in this session** (CLAUDE.md, "Long work
runs in the task queue"; the `run-task` skill). `python tools/taskq.py
current` says whether this session is already a queue task, started by a
worker: then run the pipeline here directly. The queue's workers
(`tools/taskd.py`) run a task whether the session lives or not, one per
slot (collection, LinkedIn, documents), and leave it queued with the reason
when it cannot run now: another task to end, the AI usage limit, the
owner's sign-in (Word and, under the background worker, AI). `taskq.py
list` shows the reasons, `taskq.py log <id>` the log, `taskq.py stop <id>`
stops a task. No worker beating (`taskq.py status` lists none): `python
tools	askd.py install` from an elevated PowerShell registers them with
Task Scheduler once (no password stored); until then `python tools/taskd.py
start --role desktop --idle-exit 600` starts one for this sign-in, as the
app does. The commands below are what the tasks run.

Three shorter modes split the same work (docs/ARCHITECTURE.md, "The top
vacancies first", "LinkedIn beside the other sources"): `--top` does the top
classes of every source but LinkedIn in about half an hour to an hour
("Collect" in the app and `taskq.py collect <p>` queue it; the worker runs
it itself, no agent session, task 0148);
`--linkedin` is LinkedIn alone, a task beside it in a slot of its own: it
fetches for hours without holding the base, then waits for the base and
merges; `--rest` does the whole base afterwards (queued after both, in the
same collection). Without a flag the command is the full cycle, LinkedIn
included. A LinkedIn run cut off (a worker restarted, the machine off) is
not lost: started again, it goes on from the last pair it finished
(`runs/linkedin_walk.json`, task 0149) and says so in its log. The other
long stages (the link check, the open-check of the unread, the page reads)
save what they found every two minutes, so a run started again skips it
(task 0150; docs/ARCHITECTURE.md, "A long stage keeps its work as it goes").

At the AI usage limit, or with the AI's sign-in failed, the run stops its
AI work at the first refusal and makes the rest without it
(docs/ARCHITECTURE.md, "The AI usage limit", "A collection runs without
the AI"). A run that fetches ends done and queues an `ai` task for what it
did not read; the vacancies show as not processed by the AI until it runs.
The `ai` task itself exits with code 75 and the line `AI usage limit
reached; resets at <time>`, and the queue holds it until the AI answers;
say in the summary what the AI check did not read. Do not start it again
by hand before then: every call is refused until then.

A source whose live contract fails is still fetched, and gets a `repair`
task: up to 3 `/source-doctor` sessions; repaired, the source is collected
alone (`pipeline.py --source <name>`) with a CV/CL batch after it; not
repaired, a ticket in `tasks/1-triage`.

An identity turned off (the app's Menu → Identities, or `python
tools/identity.py set-active --identity <p> off`) is not collected: every mode
prints `SKIPPED: identity '<p>' is inactive` and stops with success. Say so in
the summary; do not turn it on to get round it.

How far back it collects is decided at the start (docs/ARCHITECTURE.md, "How
far back a collection reaches"): LinkedIn, the one source with a date filter,
is asked for the days since the last collection, both included — yesterday
and today after a collection yesterday — or for the full week (also the
cap) when there was no collection or the base holds no LinkedIn vacancy. **After every
collection, tell the person how many days of vacancies were collected**: the
`collected` line the pipeline prints at the end, including a failed fetch.

This is the one command mandatory on every run. A full run takes hours
(most of it LinkedIn, links and descriptions); it reports every stage with
its duration, every source with its counts, and progress on the long loops, on
stderr and in `data/identities/<p>/runs/pipeline_<time>.log` (the desktop app shows that
file live). It:
- collects vacancies from the sources enabled in `<p>_sources.yaml`;
- never fails wholesale, even when one source is unavailable — watch the output
  (every source with its counts and its error) and each source's `last_error`
  in `data/identities/<p>/<p>_state.json`;
- rescores **the whole database** rather than only the new records, so that if
  you improved `<p>_criteria.yaml`, the old vacancies get the current verdict
  too;
- checks the links of every board but LinkedIn (`tools/link_check.py`) and
  removes from the shortlist any vacancy with a confirmed broken link
  (404/410) or the board's own closed sign (`tools/closed_signs.py`) — the counts are in the run log and in `last_link_check` of the
  state file; whether the listed vacancies, LinkedIn's included, are still
  open is the queue's `links` run (`tools/availability.py`, task 0127);
  with `--args '{"read": true}'` it takes the vacancies left without a
  description instead, and reads the open ones (task 0129);
- fetches the vacancy page for anything in the shortlist that arrived without a
  description (`tools/enrich_descriptions.py`), which also picks up the stated
  salary, whether the posting still accepts applications, and whether the
  employer declares the role remote;
- looks for somewhere to apply that is not the board
  (`tools/apply_channels.py`) — the exact vacancy on the employer's own
  applicant-tracking system, their board, or an address they wrote into the
  posting. Only for the top of the shortlist, and "nothing found" is recorded
  as a fact with a date rather than left silent;
- updates the shared base (`data/workide.sqlite`) and records the shortlist
  there as a selection (`tools/selections.py`), split by market if the
  identity configured any (`<p>_reports.yaml`; see `tools/segments.py`). The
  desktop app shows it; the folders are created automatically if absent.

  Each vacancy also carries an eligibility verdict — CONFIRMED, LIKELY, NOT
  STATED, NO — answering whether somebody contracting from this person's
  country could actually take the work. It orders every section ahead of the
  score, deliberately: a well-paid role that cannot be taken is worth less than
  a modest one that can.

## Step 1.5 — the manual candidate checklist (MANDATORY, never skipped)

Confirmed explicitly by the user (2026-07-30) after a vacancy with an outright
"ONSITE" and "ITAR: must be a U.S. person" in its text passed the automation
(score.py did not know those particular wordings). **The automatic score is not
the final word.** For every vacancy at `long_shot` and above (including
`needs_manual_review`) the agent must:

1. Read its **full** `description_text` —
   `python tools/kb.py --identity <p> dump --min-class long_shot` prints every
   such vacancy with its description (locally, no network) — not only the
   `score_breakdown` and highlights the app shows.
2. Work through [docs/VACANCY_CHECKLIST.md](docs/VACANCY_CHECKLIST.md) point by
   point, recording each result explicitly rather than by eye.
3. If a genuine inconsistency turns up — something obvious to a person but not
   caught by keyword scoring — that is a systemic problem: update
   `<p>_criteria.yaml` or `tools/score.py`, add a test for the specific case
   found, re-run `tools/pipeline.py`, and repeat the checklist for the remaining
   candidates. This is a loop rather than a one-off: almost every run of the
   checklist finds something new (see `data/identities/<p>/knowledge/<p>_insights.md`).
4. Only vacancies that pass the checklist in full count as confirmed finds.

## Step 2 — manual extension (what the scripts do not read)

The fetchers do not read Indeed, Dice and Glassdoor (see
[docs/SOURCES.md](docs/SOURCES.md)). Here the agent works itself, with its own
tools (WebSearch/WebFetch):

1. Take the vacancies marked "needs a manual check" — the badge in the app;
   `python tools/kb.py --identity <p> dump --min-class long_shot` prints them
   too (`needs_manual_review` in the record). For each such vacancy: resolve the ambiguity (is "Georgia" the country or the US
   state?) and update the record:
   ```bash
   python tools/feedback.py --identity <p> reject --id <id> --reason "why it does not fit"
   ```
   That is the same "Not for me" the person gives in the app, marked reviewed
   at once; the person sees it in the app and can take it back. If the check
   came out positive, leave the vacancy as it is.

2. Make two to four targeted web searches along the lines of:
   `site:linkedin.com/jobs "<stack keywords>" remote contractor` — across all
   the markets the identity is interested in, not only the most desirable one.
   Search for specific companies from `ideal_company_traits` that may hire
   through an EOR (Deel/Remote.com/Oyster/Papaya/Multiplier/G-P). Put the finds
   into a JSON file (the format is in the docstring of
   `tools/ingest_manual.py`) and run:
   ```bash
   python tools/ingest_manual.py --identity <p> --file <path-to-file.json> --source-name linkedin
   ```
   That puts the finds through the same normalize + score + selection path as
   the automatic sources, and records a new selection the app shows.

   One vacancy the person found and wants in the app — whatever the scripts
   would say of it — goes in by its link instead (task 0122):
   ```bash
   python tools/add_vacancy.py --identity <p> --url <link>
   ```
   It reads the page (LinkedIn by its job number, any copy in the base),
   scores that one vacancy and lists it under "Added by hand" in the latest
   selection and every later one, in seconds; no rebuild, no AI read.

3. Employer reputation is **not** a step of the cycle any more (the owner,
   2026-10-17: not worth the time of every collection). The app's
   "Collect reputation" button on a vacancy looks it up for that company
   (`tools/reputation_lookup.py`); the button shows while the company has no
   result. By hand, the commands are still there:
   `python tools/kb.py set-company-reputation ...` and
   `python tools/reputation.py mark-insufficient ...`.

4. If, for a particular promising vacancy that quotes no salary, an approximate
   range was found on an external source (Glassdoor and the like), record it (it
   gives a small but honest plus to the score):
   ```bash
   python tools/kb.py set-salary-estimate --identity <p> --id <id> --low 60000 --high 80000 --period year --source "Glassdoor" --note "..."
   ```

5. If a non-obvious pattern about the market turns up along the way (for
   instance: "companies with word X in their description are nearly always
   willing to hire a contractor outside the US"), append it to
   `data/identities/<p>/knowledge/<p>_insights.md` — appending, not rewriting the file.

## Step 3 — self-examination (see CLAUDE.md, section 10)

After steps 1-2, ask yourself "which improvement would do the project the most
good next?" and implement it straight away. Things worth looking at:
- `python tools/kb.py stats --identity <p>` — are there many
  `needs_manual_review` records or duplicates? If it has grown again, improve
  `score.py` or `kb.py` (this has happened before, see `docs/ARCHITECTURE.md` →
  "Rejected approaches").
- `data/identities/<p>/<p>_state.json` → `sources` — has a source degraded
  (`consecutive_failures` climbing)? Find out what changed in its API or feed.
- Has a new public source of vacancies appeared that is not here yet? Add
  `tools/fetch_<name>.py` following the existing ones.
- Has the `<p>_criteria.yaml` rubric become less accurate on real data? You can
  see it when plainly irrelevant vacancies reach `hot_lead`/`worth_a_look`, or
  when plainly good ones stay in `long_shot`.

## What a run must leave behind

Every run must leave the repository better than it was — even if that is only a
more accurate score or a cleaner report. If steps 1-3 turned up no obvious
improvement, that is a legitimate outcome too, but a rare one; check whether
something from "Further development" in `docs/ARCHITECTURE.md` has been missed.
