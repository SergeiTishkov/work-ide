# 0109 A remote posting that names one country reaches the list; only a stated limit refuses it

Source: the owner, 2026-11-02
Scope: identity:sharp, config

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
- TO DO - After the next collections: where the country-named postings land against the worldwide ones in the classes, and whether the reachability bonus (30) still puts the worldwide ones first; tune it with the owner if not
- DONE - Ask the owner whether to read again the postings already rejected. The owner, 2026-11-02: yes, for the vacancies first seen since Monday 2026-10-26; from the stored texts, with no new fetch
- DONE - The re-read limited to a window: `pipeline.py --ai --reread --since YYYY-MM-DD` and the task argument `"since"` (`taskd.py`) read again only the vacancies first seen from that day, and the window's stretches are not cut by `STRETCH_LIMIT`; tests; CLAUDE.md §5 and docs/ARCHITECTURE.md
- DONE - The re-read of 2026-10-26 onwards after a rescore of the base (tasks 63 and 65; task 64 ran on a worker started before task 0103 and read nothing, task 0110). 376 read for $5.61. Of the 445 answers given before: 411 reject → reject, 20 reject → keep, 13 keep → keep, 1 keep → reject. Of the rejects, 307 on location (134 of them hybrid or onsite), 88 on CV fit. The week's top classes hold 26 vacancies (hot_lead 6, worth_a_look 10, long_shot 10), against 14 before
- TO DO - Location rejects that still rest on a named place: of 142 remote postings rejected on location, a sample of 20 held about five with no stated limit ("Location: Seattle, WA", "Work Environment Remote" in Chicago, "Outside IR35, fully remote"). Measure the share and decide with the owner whether the screening model needs a further change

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
