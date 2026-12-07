# 0109 A remote posting that names one country reaches the list; only a stated limit refuses it

Source: the owner, 2026-11-02
Scope: identity:sharp, config, tools

## Business
In the week of 2026-10-26, the scripts passed 445 new postings to the AI
check, and it kept 14. It rejected 383 on location. Among the remote ones
it rejected on location alone, 30 fit the CV and 52 were stretch roles: for
example "Senior .NET Engineer (Banking)" (Scottsdale, AZ) and ".Net Software
Developer - Remote - £85,000" (Birmingham).

The cause is one sentence in `config/ai_brief_prompt.md`, there since the AI
check started on 2026-10-18: "a posting naming one country, without saying
it hires abroad, is not reachable". The brief written from that prompt
repeats it. The model therefore answers `location_ok: "no"` for any "Remote"
posting tied to one country, even when the text states no limit. The
scripts follow the opposite rule (2026-08-05, the owner): a named country is
not an objection, and only the employer's stated limits refuse. Before the
AI check, the scripts separated the two kinds: remote within one country,
and remote for anyone. On 2026-10-12..18 the person applied to 29
postings. Under today's rules 21 of them are rejected, 13 of these on
location.

The owner, 2026-11-02:
- The pipeline turns from negative prejudice to positive prejudice. The
  person can reject what does not fit by hand. Missing a good posting is
  much worse.
- A posting is refused on location only for a limit the text states. A
  country named with no such limit keeps the posting.
- There is no separate "unclear" status, section or mark for these
  postings. The score separates them instead: roughly 0 without a mention
  of worldwide remote, +20 with one. That figure was the owner's rough
  guide, and the plan below works out the best form.

What already exists: since 2026-10-05 the scripts add
`residency_eligibility.points` (30) when the text shows the employer engages
people abroad. That covers worldwide, "from any country", international
contractors and employers of record. The owner chose 30 then, after a
rescore of the whole base: +20 put 3 of 22 such vacancies among the first
twenty of hot_lead, +30 put 16 of 33 (`sharp_criteria.yaml`,
`remote_location_fit.residency_eligibility`). That bonus is the "+20" the
owner describes. Whether it still ranks worldwide postings first, once the
country-named ones are back, has to be measured.

Measured 2026-12-06 (comment below): after the prompt change the model
still rejects about a third of the remote postings it refuses on location
(146 of 458 that fit the CV) for a named place alone. The prompt says the
opposite; Haiku does not follow it. The owner, 2026-12-06: the screening
stays on Haiku for its price; the prompts are engineered against an eval
set until the share of good postings lost is as small as it can be made.
The eval measures what the pipeline does (the model's answer and the
program's checks after it), on frozen postings with known answers, so a
prompt change is judged by numbers before it reaches the base.

The owner, 2026-12-06, on how the eval judges a posting:
- First priority: no posting that fits is removed. Second: the postings
  that do not fit are removed, never at the cost of the first. Not "let
  everything through": about 20 postings a month fit, against about 300
  remote-within-one-country ones; the person cannot read them all.
- The answer comes from the sum of the signs, not from one rule. A
  location field such as "Canada (Remote)" or "USA - Remote" with nothing
  else said may go either way ("Remote (country)" usually means remote
  within that country, but a director once wrote about an applied posting
  marked "Office" that was in fact remote worldwide). With "occasional
  trips to the office" next to it, it goes. Removing these is welcome but
  is not the first goal: an earlier tightening cut fitting postings along
  with them, more than once.
- Remote within one country said in words ("remote-first across the UK",
  "a remote role in Canada", "join our team in Canada") is removed, with
  the same care.
- IR35 is not a rule. Outside IR35 makes a posting less likely to fit,
  not refused; with signs of hiring abroad it stays. Inside IR35 pays
  through UK payroll.
- Up to 10 rounds of prompt changes against the eval. The eval is run
  only when the rules that judge remote-within-a-country change; it costs
  money, unlike the unit tests, and is not run for its own sake.

So the eval has three kinds of case: "keep" (no stated limit and a sign
the person can be hired: anywhere, Europe or EMEA, a time zone they cover,
an exception for people elsewhere, a preference only), "refuse" (a limit
in words), and "either" (a country or city in the location field or the
board's tags, nothing else said; IR35 alone). Lost = a "keep" answered
"no"; caught = a "refuse" answered "no"; the share of "either" removed is
reported beside them and counts for the second priority only.

The rule in `tasks/README.md` and CLAUDE.md §5 (task 0103) still holds:
answers already given are not read again without the owner's explicit yes.
The change acts on postings the AI check reads after it.

## Implementation
`config/ai_brief_prompt.md` loses the "naming one country" sentence. It
then names what does refuse:
- "only" or "must be based/reside in" a place;
- a right to work or a clearance;
- "Remote (US)", "Remote UK";
- the board's "Remote from: <place>";
- US or Canadian payroll benefits such as 401(k) or RRSP;
- a list of states;
- a time zone the person does not cover.

`config/ai_screen_prompt.md` → `location_ok` says the same: "no" for a
stated limit only, and a country in the location fields alone is not a
limit. After that the brief is rewritten (`tools/ai_brief.py --identity
sharp --force`).

## Items
- DONE - `config/ai_brief_prompt.md` and `config/ai_screen_prompt.md`: location refuses only on a limit the text states; the sentence on naming one country goes; a country with no stated limit is `location_ok` "unclear", which does not reject; tests
- DONE - The principle (positive prejudice: keep when in doubt, the person rejects by hand) written at the top of both prompts and in the sharp template's description ("Keep when in doubt", V35; hard disqualifier 2 now says "a residency requirement the posting states")
- DONE - Rewrite the sharp brief and check that it no longer says a named country is unreachable (the brief written 2026-12-04 says a remote posting that merely names one country or city, with no limit stated, stays reachable; checked 2026-12-06)
- DONE - After the next collections: where the country-named postings land against the worldwide ones in the classes, and whether the reachability bonus (30) still puts the worldwide ones first; tune it with the owner if not. Measured 2026-12-06: the bonus keeps the postings the scripts recognise first (92-100% in the top two classes, against 43% for country-named ones); the 30 needs no change. Part of the worldwide postings is not recognised by the scripts (comment 2026-12-06)
- DONE - Ask the owner whether to read again the postings already rejected. The owner, 2026-11-02: yes, for the vacancies first seen since Monday 2026-10-26; from the stored texts, with no new fetch
- DONE - The re-read limited to a window: `pipeline.py --ai --reread --since YYYY-MM-DD` and the task argument `"since"` (`taskd.py`) read again only the vacancies first seen from that day, and the window's stretches are not cut by `STRETCH_LIMIT`; tests; CLAUDE.md §5 and docs/ARCHITECTURE.md
- DONE - The re-read of 2026-10-26 onwards after a rescore of the base (tasks 63 and 65; task 64 ran on a worker started before task 0103 and read nothing, task 0110). 376 read for $5.61. Of the 445 answers given before: 411 reject → reject, 20 reject → keep, 13 keep → keep, 1 keep → reject. Of the rejects, 307 on location (134 of them hybrid or onsite), 88 on CV fit. The week's top classes hold 26 vacancies (hot_lead 6, worth_a_look 10, long_shot 10), against 14 before
- DONE - Location rejects that still rest on a named place: of 142 remote postings rejected on location, a sample of 20 held about five with no stated limit ("Location: Seattle, WA", "Work Environment Remote" in Chicago, "Outside IR35, fully remote"). Measure the share and decide with the owner whether the screening model needs a further change. Measured 2026-12-06: 146 of 458 (comment below). The owner: yes, through an eval on Haiku (the items below)

### DONE - Eval of the location answer
- DONE - The eval set: frozen cases outside git (`data/identities/sharp/evals/location/`), each the exact message the model reads (`ai_screen.model_message`) and its kind, "keep", "refuse" or "either" (Business). Seeded from the 458 rejects read by hand on 2026-12-06, the postings the person applied to, and kept postings checked for a stated limit, so a prompt that keeps everything shows as wrong. Frozen 2026-12-06: 534 cases, keep 153 (30 from the rejects, 123 kept or applied postings whose text says the hiring reaches abroad; 54 "hard": the location field names one country or city), refuse 177, either 204
- DONE - The owner checks the labels. The owner, 2026-12-06: the agent's labels stand; the agent reads the borderline cases again and asks only where unsure (answered the same day: location-field labels, remote within one country in words, IR35)
- DONE - Split: two thirds to work the prompts on, one third held out and run only to confirm a change; the split fixed once, by vacancy (duplicates on one side). By a hash of the duplicate group: dev 369 (keep 99, refuse 128, either 142), holdout 165 (keep 54, refuse 49, either 62)
- DONE - The runner (`tools/ai_eval.py`): the same `call_model` and the same program checks as the pipeline, every case run twice (Haiku's answers vary) for the baseline and the final check, once in the rounds between, writes per-case answers and the totals: lost ("keep" answered "no"), caught ("refuse" answered "no"), the share of "either" removed, flips between the two runs, cost. Results stay outside git; tests with a fake model
- DONE - Baseline: the current prompts on the whole set, before any change, every case twice. Dev: lost 23/188 answers (12.2%), caught 228/254 (89.8%), either removed 195/296 (65.9%). Holdout: lost 8/104 (7.7%), caught 85/100 (85%), either removed 87/126 (69%). $9.90 (about $0.007 a call)
- DONE - The program check of a location "no" (`ai_screen.location_limit_holds`, used by `score.py` and the eval): the model names the words of the limit (`location_limit`) and their kind (`location_limit_kind`); the program lifts the reject when the words are not the employer's (only the location field or a tag, or not in the text), are a preference or a benefit for one country's staff, an exclusion of other countries, a region holding the person without a right-to-work word, hours the person keeps (UTC+4, 07:00-24:00: a zone 6 hours behind to 3 ahead, the hours of overlap asked for, a named shift), or a board list the employer's text widens ("anywhere in Europe"). Lifted rejects are marked `location_no_lifted` in the score breakdown. Answers without the two fields keep their "no"; tests
- DONE - The prompt work, change by change against the working part, at most 10 rounds, each change and its numbers written down: the location rules in `config/ai_screen_prompt.md` and the brief; the model naming the words that state the limit and the program turning a "no" without such words (empty, not in the text, or only a location field or a board tag) into "unclear". Target (the owner, 2026-12-06): on the held-out part about 1% lost, at least 80% of refuses still refused; fewer losses are worth more postings let through, but not ten times more. Done in 5 rounds (comment "prompt rounds"): r5 is `config/ai_screen_prompt.md` and the two fields are in `ai_screen.SCHEMA`; r5 on the whole set, once: dev lost 0/94, caught 112/127 (88.2%), either removed 21/148 (14.2%); holdout lost 0/52, caught 43/50 (86%), either removed 13/63 (20.6%); $3.77
- DONE - The rule on when the eval runs, in CLAUDE.md §5 and the runner's help: only when the rules that judge remote within a country change (the screening prompt's location part, the brief's, the program's checks of the answer); never as part of the tests
- DONE - The program refuses a limit in the posting's own words, whatever the model answered (`ai_screen.stated_limit`, used by `score.py` and the eval): the board's "remote work allowed from" list without the person's place, "inside IR35" without "outside IR35", a security vetting level (SC, DV, NV1), remote work within one country in words (the countries of `config/derivation/countries.yaml` but the person's own); never when the employer's text has a word of hiring abroad or opens a region holding the person. A quote of two sentences is checked sentence by sentence; a quote asking the person to be in a place ("this role will be based in") is a limit whatever kind the model named. On the stored r5 answers: dev lost 0/94, caught 117/127 (92.1%); holdout lost 0/52, caught 45/50 (90%); either removed unchanged. On the base: 14 vacancies the model kept are refused (11 board lists, 2 remote within one country, 1 inside IR35); of the 109 in the application funnel, one ("Dotnet Developer", inside IR35, applied 2026-10-16) would be; tests
- DONE - Ask the owner whether to read again the postings the old answers rejected, once the change is in. The owner, 2026-12-07: yes, the full check, and the closed ones checked first, a closed posting often keeping its page with a label (that research is task 0127)
- DONE - The re-read of the location rejects (`pipeline.py --ai --location-rejects [--since]`, queued as `taskq.py add ai --args '{"location_rejects": true}'`): `ai_screen.location_rejects` takes the answers that rejected a remote posting on location alone ("no" on location, the CV not "no", a job posting) given before the two limit fields existed, not duplicates nor stored closed; `availability.check` asks each open or closed; the ones not closed are read again (`ai_screen.screen(only=...)`), rescored, and a selection recorded. Only rejects are read, so no kept vacancy can be lost. CLAUDE.md §5; tests
- DONE - Run it and report (queue task 351, 2026-12-07, 2:13): 651 rejects; the liveness check reached 188 (38 open, 150 closed: these stay rejected and are not read), the LinkedIn budget ended for the other 463, which are read as open; 501 read again: 412 rejected (country or region 201, a named place 87, time zone 34, work authorization 22, payroll benefits 9, other 16, clearance 2, no kind 41), 89 kept (LinkedIn 45, jobicy 14, djinni 8, 22 from other boards; location "yes" 49, "unclear" 37, "no" 3 whose limit the program lifts); $3.65 (about $0.007 a call). Selection #117, 767 listed. Task 350 before it, on a stale worker, read 1 posting for $0.014 (task 0110)

________________________________________________________________________

## Comments

### Comment 2026-12-06
Measured over the screening model's answers given after the prompt change
(screened from 2026-11-02T14:00Z, identity sharp, model haiku).

Location rejects (last item). 761 answers were `work_arrangement` remote
and `location_ok` "no"; 458 of them `cv_fit` fits or stretch. Read by their
`quote` (the regex groups by hand, the 169 the regexes did not place one by
one):
- 226 a stated limit ("only", "must be based in", "Remote from: <place>",
  "Remote UK", a list of states, a time zone, a right to work);
- 146 a named place only: "location: United States", the board tag
  "market:United States", "Location: Canada – Fully Remote", "Saint Paul,
  MN (Remote)", "Outside IR35" excluded. 112 distinct title+company, 81
  fits, role_fit good 91 / partial 52. Among them "Location: Global, fully
  remote", "Anywhere in the World", "Work globally, get paid globally",
  "remote work allowed from: Europe", hours overlapping Dubai, and "unable
  to process applications from candidates located in Belarus or Russia"
  (the person lives in Georgia). Some reasons say it outright: "contract
  role with hourly USD rate typically implies US", "No statement of
  international hiring or EOR support mentioned";
- 43 a language requirement, 9 a quote on another ground (both would be
  rejected anyway);
- 20 a UK or US contractor tax status alone (Outside/Inside IR35, 1099, W2);
- 14 borderline ("hiring primarily within the US, with occasional
  exception", "Canada (Remote)" as the location field, Canadian pension
  benefits).
So about a third of these rejects (146 of 458) rest on a named place, as
the old rule did; the prompt line "a country ... with no such limit stated
is not no" is not followed by haiku in those cases.

Reachability bonus (the item before it). 329 kept answers, duplicates
excluded, grouped by the AI's `location_ok` and the scripts'
`residency_eligibility`:
- scripts "likely" (the +30): 46, 92-100% in hot_lead or worth_a_look,
  median score 33-48;
- scripts "unknown", AI "unclear" (country named or nothing said): 126, 43%
  in the top two classes, median 23;
- scripts "unknown", AI "yes": 145, 34% in the top two, median 21.
The bonus still puts the postings the scripts recognise first. The AI's
"yes" does not separate worldwide postings: a sample of 30 holds real ones
the scripts miss ("You do not need to be located in the U.S. ... global"
at 25, "can be executed globally" at 0, "177 countries" at 15) and many
that only say "remote, no restriction stated", which the prompt files under
"unclear".

________________________________________________________________________

### Comment 2026-12-06, prompt rounds
Prompts and runs are in `data/identities/sharp/evals/location/` (prompts/,
runs/). Numbers are counted with the program check as it stands at this
commit; "lost" counts answers, not cases.
- r1 (dev, once): the location rules rewritten (preferences, benefits for one
  country's staff, exclusions of other countries, working hours for UTC+4, a
  location label weighed with the other signs). Lost 17/94 (18.1%), caught
  92.1%. Haiku still answered "no" on a label, on Europe or EMEA (reading
  them as not holding Georgia) and on CET hours, also against the program's
  "is inside it" line.
- r2 (dev, stopped at the usage limit after 117 answers): Georgia named as
  inside Europe and EMEA; the two new fields asked for. From here the
  program decides on the quoted words.
- r3 (dev, once): "UK-based" and "based in X" are a country limit; a bare
  place is place_named. Lost 0/94, caught 113/127 (89%), either removed
  12.8%.
- r4 (whole set, twice): a country label with trips to the office is a
  country limit. Dev: lost 0/188, caught 229/254 (90.2%), either removed
  42/296 (14.2%). Holdout: lost 0/104, caught 88/100 (88%), either removed
  26/126 (20.6%). $6.22.
Eight labels were changed while reading the answers (field `relabelled`):
among them a remote role with "occasional travel to the Castelldefels
office" and "Location: EU", both keep to either by the owner's rules.
- r5 (whole set, once): r4 with the person's facts taken out of the
  shared prompt (Georgia in Europe, UTC+4, Sydney: the brief and the
  program hold them), the person's day from 07:00 and named shifts.
  Dev: lost 0/94, caught 112/127 (88.2%), either removed 21/148 (14.2%).
  Holdout: lost 0/52, caught 43/50 (86%), either removed 13/63 (20.6%).
  $3.77. Promoted to `config/ai_screen_prompt.md`. Among the refuses let
  through: limits the model paraphrased ("requires US work authorization
  for government contracts", not the posting's words) and two sentences
  quoted as one; the program lifts a quote not found in the text.
- Program refusals (no model call, counted on the stored r5 answers):
  `ai_screen.stated_limit` and the two fixes to the quote check. Dev:
  lost 0/94, caught 117/127 (92.1%). Holdout: lost 0/52, caught 45/50
  (90%). The rules are general (any country of countries.yaml, any word
  of hiring abroad stops them), checked on the 109 postings of the
  application funnel: one hit, an inside-IR35 contract applied to on
  2026-10-16, before the owner's IR35 rule.
  The owner, 2026-12-07: the rule stays; an application is not proof a
  posting fits (some are sent at random, some in hope).
- r6 (whole set, once): r5 plus "read to the end before yes" and "copy
  one passage character for character, the employer's text over the
  location field". Dev: lost 0/94, caught 118/127 (92.9%), either
  removed 25/148. Holdout: lost 0/52, caught 45/50 (90%). $3.76. Not
  promoted: the gain is one case, within Haiku's own variation (cases
  moved both ways between r5 and r6). What r5 and the program still let
  through is mostly the model's judgement on single postings; further
  rules written for them would fit this set rather than the base.
The holdout is not clean: the program's rules were tuned after reading its
r4 answers (a night shift, Sydney's overlap, an exclusion of Belarus and
Russia). A clean check needs postings collected after this change.
The "either" postings removed fell from about two thirds to 14-21%: a
country label alone is kept now, as the owner allowed. That is about 2.5
times more of them shown, not ten.

________________________________________________________________________

### Comment 2026-12-06, IR35
The base holds 790 postings that mention IR35 (UK rules for a contractor
working through their own company: inside means taxed as an employee,
through an umbrella company on UK payroll; outside means the contractor's
company takes the pay). 486 say inside, 282 outside. None of them offers
remote work from anywhere: the 13 that contain "worldwide", "globally" or
"outside the UK" use them for the company, its customers, data transfer,
or "must not have been outside of the UK for more than 6 months". Of the
132 remote outside-IR35 postings, 40 also say UK-based or ask for UK
residence in words.

Advisers' pages (Grant Thornton, Pinsent Masons, ContractorCalculator,
Kingsbridge) agree that IR35 concerns UK-resident contractors: a contractor
who is not UK tax resident and works wholly abroad is outside its scope,
and no UK employment taxes are due. An outside-IR35 posting therefore
expects a UK contractor's company, but the words do not refuse one
abroad; an inside-IR35 posting pays through UK payroll.

