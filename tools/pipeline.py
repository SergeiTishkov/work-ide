"""
Orchestrates the Work IDE research cycle.

python tools/pipeline.py            -> the full cycle: fetch from every enabled
                                       source -> normalize -> merge into the
                                       knowledge base -> rescore THE WHOLE base
                                       (not only new records, so that
                                       improvements to criteria.yaml apply
                                       retroactively) -> rebuild companies.json
                                       -> the selection the app lists.

python tools/pipeline.py --top      -> the top vacancies first (the owner,
                                       2026-10-17): fetch every source but
                                       LinkedIn -> score -> read the
                                       descriptions the remote check needs ->
                                       the AI check of the top classes ->
                                       links, application channels, company
                                       facts for the top only -> the
                                       selection the app lists.
python tools/pipeline.py --linkedin -> LinkedIn, beside any other run (the
                                       owner, 2026-10-20): fetch its window
                                       without holding the base, then wait
                                       for the base, merge, and do the top
                                       run's steps on what it brought.
python tools/pipeline.py --rescore  -> the whole base rescored under the current
                                       criteria, nothing fetched, read or
                                       checked; a "rebuild" selection
                                       (task 0141).
python tools/pipeline.py --rest     -> everything the top run left: the whole
                                       base rescored, links, descriptions,
                                       the AI check of what rose to the top;
                                       a "rebuild" selection.
                                       remote_unconfirmed gets nothing more.

It never fails wholesale because one source failed: each source is wrapped in
try/except, the error lands in the identity's state file, and the pipeline
carries on.
"""
from __future__ import annotations

import argparse
import contextlib
import os
import re
import sqlite3
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402
import fetch_4dayweek  # noqa: E402
import fetch_arbeitnow  # noqa: E402
import fetch_ats  # noqa: E402
import fetch_himalayas  # noqa: E402
import fetch_hn_whoishiring  # noqa: E402
import fetch_jobicy  # noqa: E402
import fetch_linkedin  # noqa: E402
import fetch_contractoruk  # noqa: E402
import fetch_devitjobs  # noqa: E402
import fetch_jobs_ch  # noqa: E402
import fetch_jobserve  # noqa: E402
import fetch_dataart  # noqa: E402
import fetch_arcdev  # noqa: E402
import fetch_workatastartup  # noqa: E402
import fetch_justjoinit  # noqa: E402
import fetch_freelancermap  # noqa: E402
import fetch_djinni  # noqa: E402
import fetch_landing_jobs  # noqa: E402
import fetch_mycareersfuture  # noqa: E402
import fetch_outside_ir35  # noqa: E402
import fetch_reed  # noqa: E402
import fetch_remoterocketship  # noqa: E402
import fetch_rss_boards  # noqa: E402
import fetch_workingnomads  # noqa: E402
import fetch_remoteok  # noqa: E402
import fetch_remotive  # noqa: E402
import fetch_wwr  # noqa: E402
import kb  # noqa: E402
import company_intel  # noqa: E402
import apply_channels  # noqa: E402
import enrich_descriptions  # noqa: E402
import ai_brief  # noqa: E402
import ai_limit  # noqa: E402
import ai_screen  # noqa: E402
import availability  # noqa: E402
import link_check  # noqa: E402
import normalize  # noqa: E402
import score  # noqa: E402
import progress  # noqa: E402
import runstate  # noqa: E402
import selections  # noqa: E402
import taskq  # noqa: E402

FETCHERS = {
    "arbeitnow": fetch_arbeitnow.fetch,
    "remoteok": fetch_remoteok.fetch,
    "weworkremotely": fetch_wwr.fetch,
    "hn_whoishiring": fetch_hn_whoishiring.fetch,
    "remotive": fetch_remotive.fetch,
    "jobicy": fetch_jobicy.fetch,
    "himalayas": fetch_himalayas.fetch,
    "ats": fetch_ats.fetch,
    "linkedin": fetch_linkedin.fetch,
    "4dayweek": fetch_4dayweek.fetch,
    "devitjobs": fetch_devitjobs.fetch,
    "jobs_ch": fetch_jobs_ch.fetch,
    "mycareersfuture": fetch_mycareersfuture.fetch,
    "landing_jobs": fetch_landing_jobs.fetch,
    "workingnomads": fetch_workingnomads.fetch,
    "rss_boards": fetch_rss_boards.fetch,
    # The UK, added 2026-09-08. Three of the four are contract boards:
    # day rates and IR35 status rather than payrolled employment.
    "contractoruk": fetch_contractoruk.fetch,
    "reed": fetch_reed.fetch,
    "jobserve": fetch_jobserve.fetch,
    "outside_ir35": fetch_outside_ir35.fetch,
    # Filters by engagement for real — part-time and contract as a field, not
    # a phrase. Added 2026-09-13 for a search looking for side work.
    "remoterocketship": fetch_remoterocketship.fetch,
    # One employer's own vacancies, by the countries it hires from (task 0043).
    "dataart": fetch_dataart.fetch,
    # Arc's own remote requests, filtered by the residency's country code
    # (2026-10-21; its LinkedIn re-index is left out, see the module).
    "arcdev": fetch_arcdev.fetch,
    # Y Combinator startups' postings, searched by keyword, remote ones only
    # (2026-10-21).
    "workatastartup": fetch_workatastartup.fetch,
    # Remote .NET contract work on Eastern European and German boards
    # (2026-10-22, task 0047): justjoin.it's remote B2B offers, freelancermap's
    # fully remote projects, djinni's remote postings.
    "justjoinit": fetch_justjoinit.fetch,
    "freelancermap": fetch_freelancermap.fetch,
    "djinni": fetch_djinni.fetch,
}

# The classes the top run works on (the owner, 2026-10-17: "collect, check
# remoteness by script, check the remote ones with AI, polish, CVs; the rest
# afterwards"). remote_unconfirmed gets its description read once, in the run
# that brought it, and nothing more.
TOP_CLASSES = ai_screen.SCREENED_CLASSES
# How far back LinkedIn is asked for postings (linkedin_window): from the day
# of the last collection that covered it to today, both days included; the
# full window when there was none, or the base holds no LinkedIn vacancy any
# more. The owner, 2026-10-17: a first collection that asks for a day or two
# misses the long-open roles that always take CVs; one after a collection
# yesterday needs yesterday too, for what was posted after it. A week is the
# full window and the cap (the owner, 2026-10-18: a week takes hours
# already, a month is out of reach; it was 30 for a day). Before 2026-10-17
# every run asked for 7 days.
LINKEDIN_FULL_DAYS = 7
# LinkedIn is read to the end of its window in every mode, the top run
# included: the owner, 2026-10-18, had the 25-minute budget of the top run
# (2026-10-17) removed.
# The top run's budgets: pages read for the remote check, postings the AI
# reads. What is left waits for the rest run.
TOP_DESCRIPTION_LIMIT = 300
TOP_WANTED_LIMIT = 200
# The AI limit is high on purpose: the CV batch starts after this run, and a
# vacancy it picks should have been read. 2026-10-17: 462 to read, a limit of
# 400 left a long_shot unread that the batch then made a CV for; 400 took
# 5:39 at $3.14.
TOP_AI_LIMIT = 1000


def _parse_stamp(stamp) -> Optional[datetime]:
    if not stamp:
        return None
    try:
        then = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return None
    return then if then.tzinfo else then.replace(tzinfo=timezone.utc)


def linkedin_covered_to(state: dict):
    """Until when LinkedIn's postings were fetched without a gap. A fetch that
    failed leaves it where it was."""
    return (state.get("linkedin_covered_to")
            or (state.get("sources", {}).get("linkedin") or {}).get("last_success"))


def linkedin_window(state: dict, vacancies: dict, now: Optional[datetime] = None) -> int:
    """Days LinkedIn is asked for: the days from the local date of
    linkedin_covered_to to today, both included, at most LINKEDIN_FULL_DAYS;
    LINKEDIN_FULL_DAYS when nothing was collected yet or no LinkedIn vacancy
    is left in the base."""
    return linkedin_window_of(
        state, any(v.get("source") == "linkedin" for v in vacancies.values()), now)


def linkedin_window_of(state: dict, base_holds_linkedin: bool, now: Optional[datetime] = None) -> int:
    """linkedin_window, told whether the base holds a LinkedIn vacancy rather
    than handed the base (the LinkedIn run reads it before it may load it)."""
    return _window_since(linkedin_covered_to(state), base_holds_linkedin, now)


def _window_since(covered_to, base_holds_linkedin: bool, now: Optional[datetime] = None) -> int:
    """The days from the local date of `covered_to` to today, both included,
    at most LINKEDIN_FULL_DAYS; LINKEDIN_FULL_DAYS when there is none or the
    base holds no LinkedIn vacancy."""
    now = now or datetime.now(timezone.utc)
    covered = _parse_stamp(covered_to)
    if covered is None or not base_holds_linkedin:
        return LINKEDIN_FULL_DAYS
    days = (now.astimezone().date() - covered.astimezone().date()).days + 1
    return max(1, min(LINKEDIN_FULL_DAYS, days))


# Each LinkedIn pair's own coverage (the owner, 2026-12-07, task 0153):
# state["linkedin_pairs"]["<keyword> @ <country>"] = {"covered_to": ...},
# moved when the pair is merged, to the moment its read started.
LINKEDIN_PAIRS = "linkedin_pairs"


def pair_key(keyword: str, location: str) -> str:
    """A pair's name: the words its found_by names its query with."""
    return f"{keyword} @ {location}"


def pair_covered_to(state: dict, keyword: str, location: str):
    """Until when the pair's postings were read. A pair without a coverage
    of its own (read last by a run before task 0153, or never) has the
    single coverage of the whole LinkedIn run, when there is one: a pair
    added since is asked for the full window once that is a week old. Not
    `sources.linkedin.last_success`, linkedin_covered_to's own fallback:
    every pair's merge moves it to now, and the pairs not read yet would
    pass for read."""
    own = ((state.get(LINKEDIN_PAIRS) or {}).get(pair_key(keyword, location)) or {}).get("covered_to")
    if own:
        return own
    return linkedin_covered_to(state) if LINKEDIN_PAIRS not in state else state.get("linkedin_covered_to")


def pair_window(state: dict, keyword: str, location: str, base_holds_linkedin: bool,
                now: Optional[datetime] = None) -> int:
    """The days a pair is asked for: since its own coverage, both included,
    at most LINKEDIN_FULL_DAYS (linkedin_window, per pair)."""
    return _window_since(pair_covered_to(state, keyword, location), base_holds_linkedin, now)


def note_pair_covered(state: dict, keyword: str, location: str, started_at: str) -> None:
    """The pair was read from `started_at` on and merged: covered to then."""
    state.setdefault(LINKEDIN_PAIRS, {})[pair_key(keyword, location)] = {"covered_to": started_at}


def linkedin_pairs_in_order(state: dict, keywords: List[str], locations: List[str],
                            base_holds_linkedin: bool, now: Optional[datetime] = None) -> List[tuple]:
    """(keyword, country, days) for every pair, the least recently covered
    first (never covered before all), the configured order among equals: a
    run cut short is gone on from by the next, with no checkpoint."""
    oldest = datetime.min.replace(tzinfo=timezone.utc)
    pairs = [(keyword, location) for keyword in keywords for location in locations]
    pairs.sort(key=lambda pair: _parse_stamp(pair_covered_to(state, *pair)) or oldest)
    return [(keyword, location, pair_window(state, keyword, location, base_holds_linkedin, now))
            for keyword, location in pairs]


def note_linkedin_window(state: dict, started: datetime, covered_before) -> None:
    """After a LinkedIn fetch that started at `started` with the window from
    linkedin_window: moves linkedin_covered_to to `started` when it did not
    fail. Otherwise it stays at `covered_before` (linkedin_covered_to read
    before the fetch: the fallback, last_success, has just moved to now and
    would hide the gap), so the next LinkedIn run asks for those days again.
    linkedin_gap records which it was."""
    linkedin = state.get("sources", {}).get("linkedin") or {}
    if not linkedin.get("consecutive_failures"):
        state["linkedin_covered_to"] = started.isoformat()
        state["linkedin_gap"] = False
    else:
        if covered_before:
            state["linkedin_covered_to"] = covered_before
        state["linkedin_gap"] = True


def linkedin_window_text(days: int) -> str:
    """The fetch stage's words for the window; the summary repeats them."""
    text = f"LinkedIn: posted in the last {days} day{'s' if days > 1 else ''}"
    if days >= LINKEDIN_FULL_DAYS:
        text += ", the full window"
    return text


def collected_text(state: dict, days: Optional[int], linkedin_apart: bool = False) -> str:
    """What the run collected, in the words the summary to the person repeats
    (the owner, 2026-10-17: say after every collection how many days of
    vacancies were collected). linkedin_apart: the top run, which leaves
    LinkedIn to its own run."""
    if linkedin_apart:
        return ("LinkedIn is not in this run: it is fetched by its own run beside it "
                "(pipeline.py --linkedin); the other sources serve their whole current feed")
    if not days:
        return "LinkedIn not asked; the other sources serve their whole current feed"
    text = f"{linkedin_window_text(days)} - the days since the last collection, both included"
    if days >= LINKEDIN_FULL_DAYS:
        text = (f"{linkedin_window_text(days)} - no earlier collection to start from, "
                f"or it was {LINKEDIN_FULL_DAYS} days ago or more")
    if (state.get("sources", {}).get("linkedin") or {}).get("consecutive_failures"):
        text += "; the fetch failed, the next run asks for the window again"
    return text + "; the other sources serve their whole current feed"


def top_subset(vacancies: dict, extra=()) -> dict:
    """The top classes, plus the vacancies named in `extra` (what this run
    fetched); the records are shared with `vacancies`."""
    extra = set(extra)
    return {vid: v for vid, v in vacancies.items()
            if vid in extra or (v.get("computed") or {}).get("classification") in TOP_CLASSES}


def screened_subset(vacancies: dict) -> dict:
    """What the AI check may have read: the top classes and the stretches
    waiting for a read (score.STRETCH_UNREAD); taken before the rescore that
    settles the stretches."""
    return {vid: v for vid, v in vacancies.items()
            if (v.get("computed") or {}).get("classification") in TOP_CLASSES
            or (v.get("computed") or {}).get("screen_wanted")}


def _archive_raw_records(source_name: str, raw_records: list) -> None:
    """An audit trail: the source's raw data as it was at run time, before any
    normalisation or scoring. Not critical to the pipeline — a write error must
    not stop it."""
    if not raw_records:
        return
    try:
        date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        path = common.RAW_DIR / source_name / f"{date_str}.jsonl"
        common.append_jsonl(path, raw_records)
    except Exception as exc:  # noqa: BLE001 - the audit trail is optional
        common.eprint(f"[pipeline] failed to archive raw records for '{source_name}': {exc}")


def load_sources_config() -> list:
    return common.load_sources()


def fetch_params(src: dict) -> dict:
    """The arguments a fetcher will receive: the endpoint from the shared
    catalogue plus the identity's parameters.

    Before the configs were split, the `url` field in source configuration was
    dead: every fetcher hard-coded its own API_URL, and the pipeline called
    `fetch_fn()` with no arguments at all. Now configuration really does drive
    """
    params = dict(src.get("params") or {})
    # url/urls come from the catalogue, but only if the fetcher accepts them and
    # the identity did not set its own value.
    for key in ("url", "urls"):
        if key in src and key not in params:
            params[key] = src[key]
    return params


# A long stage saves the records it changed this often (task 0150).
KEEP_EVERY_SECONDS = 120


class Keeper:
    """The records a long stage changed, saved every KEEP_EVERY_SECONDS
    (task 0150): the base is otherwise saved once, at the end of the run,
    and a run cut off lost hours of link checks and page reads. What is
    saved is skipped by the next run (a link checked or a page read
    recently), so a run started again goes on from there. Upserts only
    these rows (db.save_vacancies); the run holds the base."""

    def __init__(self, every: float = KEEP_EVERY_SECONDS, save: Optional[Callable[[dict], None]] = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.every, self.clock = every, clock
        self.save = save or kb.save_vacancies
        self.pending: dict = {}
        self.last = clock()
        self.saved = 0

    def __call__(self, record: dict, *_ignored) -> None:
        if record.get("id"):
            self.pending[record["id"]] = record
        if self.clock() - self.last >= self.every:
            self.flush()

    def flush(self) -> None:
        self.last = self.clock()
        if not self.pending:
            return
        try:
            self.save(dict(self.pending))
            self.saved += len(self.pending)
        except Exception as exc:  # noqa: BLE001 - the run goes on; its final save writes them
            progress.log(f"   !! {len(self.pending)} records not saved as they go: {type(exc).__name__}: {exc}")
            return
        self.pending.clear()


def fetch_source_safely(name: str, fetch_fn, params: Optional[dict] = None):
    """Never raises — network or parsing bugs in one source must not bring down
    the whole research cycle.

    A parameter the fetcher does not know is no reason to fail: the config may
    have moved ahead of the code, or the other way round. Such a parameter is
    dropped with a log line, and collection continues with what the fetcher does
    """
    params = params or {}
    try:
        try:
            records, note = fetch_fn(**params)
        except TypeError as exc:
            if params and "unexpected keyword argument" in str(exc):
                common.eprint(
                    f"[pipeline] source '{name}' does not accept some parameters "
                    f"({exc}); calling without them"
                )
                records, note = fetch_fn()
            else:
                raise
        return records or [], note
    except Exception as exc:  # noqa: BLE001 - deliberately broad at a source boundary
        tb = traceback.format_exc(limit=3)
        common.eprint(f"[pipeline] source '{name}' crashed:\n{tb}")
        return [], f"CRASHED: {type(exc).__name__}: {exc}"


def rescore_all(vacancies: dict, criteria: dict, profile: dict, companies: Optional[dict] = None) -> None:
    """Retroactive rescoring of THE WHOLE base — if criteria.yaml or profile.yaml
    have grown smarter since the last run, old vacancies must get the current
    verdict too, not only new ones. Used both by the full pipeline and by
    tools/ingest_manual.py.

    companies is needed in order to feed employer reputation into scoring — it
    is stored per company, while score is computed per vacancy."""
    if companies:
        kb.attach_company_reputation(vacancies, companies)
    tick = progress.Progress(len(vacancies), "rescore")
    for v in vacancies.values():
        vacancy_view = {k: val for k, val in v.items() if k != "computed"}
        v["computed"] = score.score_vacancy(vacancy_view, criteria, profile)
        tick()


def _rescore_stage(vacancies: dict, criteria: dict, profile: dict,
                   companies: Optional[dict], why: str) -> None:
    with progress.stage(f"rescore the base, {why} ({progress.number(len(vacancies))} vacancies)"):
        rescore_all(vacancies, criteria, profile, companies)


def _stats_note(stats) -> str:
    """A stage's own statistics, short: "checked 812, dead 40"."""
    if not isinstance(stats, dict):
        return str(stats)
    return ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in stats.items()
                     if isinstance(v, (int, float, str)))


# The AI unavailable for this run (task 0057; a failed sign-in too since
# task 0148): the usage limit or a sign-in that failed. The run goes on
# without the AI; what it did not read waits in "not processed with AI"
# and the AI read is queued (queue_ai_read), held by the queue until the AI
# answers again. Only the AI read itself (--ai) exits with
# ai_limit.EXIT_CODE, so the queue puts it back; a run that fetched ends
# done, and its fetch is not repeated (the owner, 2026-12-04). The answers
# given are kept and not asked again.
AI_LIMIT: Optional[ai_limit.UsageLimit] = None
# True for `--ai`: the run that is the AI read (main).
AI_READ_RUN = False


def ai_check_stage(vacancies: dict, state: dict, limit: Optional[int] = None,
                   reread: bool = False, since: Optional[str] = None) -> bool:
    """The screening brief (rewritten when the CV or the identity changed),
    then the cheap model on the top classes (tools/ai_screen.py). True when
    an answer was added, so the caller rescores. Never raises; the usage
    limit is kept in AI_LIMIT. `reread`: the answers given under another
    prompt or brief are read again (task 0103), with `since` only for the
    vacancies first seen from that day."""
    global AI_LIMIT
    prefix = common.ACTIVE_IDENTITY
    if AI_LIMIT is not None:
        state["last_ai_screen"] = {"error": str(AI_LIMIT), "ai_limit": AI_LIMIT.when(), "at": kb.now_iso()}
        return False
    try:
        with progress.stage("AI brief") as st:
            brief = ai_brief.ensure(prefix)
            st.note = "written" if brief["written"] else "current"
    except ai_limit.UsageLimit as exc:
        AI_LIMIT = exc
        state["last_ai_screen"] = {"error": str(exc), "ai_limit": exc.when(), "at": kb.now_iso()}
        return False
    except Exception as exc:  # noqa: BLE001 — without a brief the check is skipped, not the run
        state["last_ai_screen"] = {"error": f"brief: {type(exc).__name__}: {exc}"}
        return False
    try:
        with progress.stage("AI check of the top") as st:
            stats = ai_screen.screen(vacancies, prefix, ai_brief.load(prefix), limit=limit,
                                       reread=reread, since=since)
            st.note = _stats_note(stats)
    except ai_limit.UsageLimit as exc:
        AI_LIMIT = exc
        stats = getattr(exc, "stats", None) or {}
        state["last_ai_screen"] = {**stats, "error": str(exc), "ai_limit": exc.when(), "at": kb.now_iso()}
        return bool(stats.get("screened"))
    except Exception as exc:  # noqa: BLE001
        state["last_ai_screen"] = {"error": f"{type(exc).__name__}: {exc}"}
        return False
    state["last_ai_screen"] = {**stats, "at": kb.now_iso()}
    return bool(stats.get("screened"))


def duplicates_stage(vacancies: dict, criteria: dict, profile: dict, companies: dict) -> None:
    """Near-duplicates marked (kb.mark_duplicates); a kept copy with no text
    takes its group's (kb.borrow_group_texts, task 0166) and is rescored
    with it."""
    with progress.stage("mark near-duplicates") as st:
        marked = kb.mark_duplicates(vacancies, tick=progress.Progress(len(vacancies), "duplicates"))
        took = kb.borrow_group_texts(vacancies, kb.screened_ids())
        if took:
            rescore_all({vid: vacancies[vid] for vid in took}, criteria, profile, companies)
        st.note = f"{marked} marked, {len(took)} took a copy's text"


def finalize(vacancies: dict, prev_companies: dict, state: dict,
             selection_kind: str = "run",
             description_classes=enrich_descriptions.HEAD_CLASSES) -> int:
    """The shared tail of the cycle: recompute companies, save KB and state,
    record the selection. Returns the selection's id.

    selection_kind is "run" for a fetch cycle and "rebuild" otherwise (see
    tools/selections.py): only a real run moves the baseline of what counts as
    a fresh vacancy, so re-selecting must not make unread vacancies look old."""
    criteria = score.load_criteria()
    profile = score.load_profile()
    # prev_companies holds the reputation gathered so far — it is passed into
    # scoring before companies.json is rebuilt.
    _rescore_stage(vacancies, criteria, profile, prev_companies, "current criteria")
    duplicates_stage(vacancies, criteria, profile, prev_companies)
    with progress.stage("check links") as st:
        keep = Keeper()
        link_stats = link_check.check_links(vacancies, on_done=keep)
        keep.flush()
        st.note = _stats_note(link_stats)
    state["last_link_check"] = link_stats
    with progress.stage("rebuild companies") as st:
        companies = kb.build_companies_from_vacancies(
            vacancies, prev_companies, tick=progress.Progress(len(vacancies), "companies"))
        st.note = f"{progress.number(len(companies))} companies"

    # Fetching descriptions for shortlist vacancies that arrived without one.
    #
    # LinkedIn returns cards, and a card has no description. Measured
    # 2026-08-11: 1023 such cards in the base, 251 of them in the head of the
    # shortlist — every gate that reads text was deciding those blind.
    #
    # This runs AFTER scoring on purpose: which cards reached the shortlist is a
    # far better signal for spending a request than guessing from a title, and
    # it is a signal the fetcher does not have. Details in
    # tools/enrich_descriptions.py.
    try:
        # A search that asks about hours also needs the page of a vacancy that
        # already has text but no stated engagement — see worklist().
        with progress.stage("fetch missing descriptions") as st:
            keep = Keeper()
            state["last_description_enrich"] = enrich_descriptions.enrich(
                vacancies, classes=description_classes,
                need_employment_types=bool(criteria.get("engagement_fit")), on_done=keep)
            keep.flush()
            st.note = _stats_note(state["last_description_enrich"])
    except Exception as exc:  # noqa: BLE001 — a description must not kill the cycle
        state["last_description_enrich"] = {"error": f"{type(exc).__name__}: {exc}"}
    else:
        # A page read for a copy gives its text to the kept copy (task 0166).
        kb.borrow_group_texts(vacancies, kb.screened_ids())
        # Rescore: the gates now have text they did not have.
        _rescore_stage(vacancies, criteria, profile, prev_companies, "with the new descriptions")

    # The cheap model reads what reached the top classes (tools/ai_screen.py).
    # Answers are kept, so a vacancy is read once per text and brief.
    if ai_check_stage(vacancies, state):
        top = screened_subset(vacancies)
        with progress.stage(f"rescore the top, with the AI check ({progress.number(len(top))} vacancies)"):
            rescore_all(top, criteria, profile, prev_companies)

    # Where a person can apply without going through the board. Last of the
    # enrichment steps and deliberately so: it needs the FINAL classification,
    # since it only spends requests on the top of the shortlist. See
    # tools/apply_channels.py — including why a board answering 200 is not a
    # board.
    try:
        with progress.stage("find direct application channels") as st:
            state["last_apply_channels"] = apply_channels.collect(
                vacancies, criteria["classification_thresholds"]["hot_lead"])
            st.note = _stats_note(state["last_apply_channels"])
    except Exception as exc:  # noqa: BLE001 — a channel must not kill the cycle
        state["last_apply_channels"] = {"error": f"{type(exc).__name__}: {exc}"}

    # Enriching shortlist companies with Wikidata facts (year founded, size).
    #
    # This module used to exist, be documented and be mentioned in the
    # Markdown report — and be called from nowhere. Audit 2026-08-04: of 1083
    # companies, 22 had a known age, and all of them got there through manual
    # runs. Meanwhile the
    # trait "mature company, 10+ years" is written into ideal_company_traits
    # outright — the system was asking for what it did not collect.
    #
    # ONLY companies in the visible part of the shortlist are enriched: the rest
    # are filtered out anyway, and Wikidata does not deserve hundreds of pointless
    # requests. A 30-day cache, on the same principle as link_check.
    shortlist_companies = {
        v.get("company")
        for v in vacancies.values()
        if (v.get("computed") or {}).get("classification") in
           ("hot_lead", "worth_a_look", "long_shot")
        and not v.get("duplicate_of") and v.get("company")
    }
    if shortlist_companies:
        try:
            with progress.stage("company facts from Wikidata") as st:
                state["last_company_intel"] = company_intel.enrich_companies(
                    companies, only_names=shortlist_companies, limit=60
                )
                st.note = _stats_note(state["last_company_intel"])
        except Exception as exc:  # noqa: BLE001 — enrichment must not kill the cycle
            state["last_company_intel"] = {"error": f"{type(exc).__name__}: {exc}"}
        # Rescore after enrichment: company age takes part in the score.
        _rescore_stage(vacancies, criteria, profile, companies, "with company facts")

    return _save_and_select(vacancies, companies, state, selection_kind)


def unscreened_count(vacancies: dict) -> int:
    """The vacancies waiting in "not processed with AI" (task 0078)."""
    return sum(1 for v in vacancies.values()
               if not v.get("duplicate_of")
               and (v.get("computed") or {}).get("classification") == ai_screen.UNSCREENED)


def queue_ai_read(vacancies: dict, state: dict, part: bool = False) -> Optional[int]:
    """When the run leaves vacancies waiting for the AI read — the model
    failed, the brief could not be written, the run's read limit was reached
    — the AI check is queued as a task of its own (`pipeline.py --ai`), so
    the task service reads them without waiting for the next collection
    (task 0078: on 2026-10-22 unread vacancies sat in the top with nothing
    to say so). With the AI unavailable (AI_LIMIT) too: the queue holds the
    read until the AI answers again (task 0148). Not for the AI read itself:
    the queue puts that one back. Returns the queued task's id.

    `part`: `vacancies` is a part of the base (one LinkedIn pair, task
    0153): the state's count of the waiting is left to the runs that see
    the whole base, and it is said on a progress line, not as a stage's
    "!!" the app takes for a failure."""
    waiting = unscreened_count(vacancies)
    if not part:
        state.setdefault("last_ai_screen", {})["waiting"] = waiting
    if not waiting:
        return None
    say = (lambda text: progress.log("   " + text)) if part else (lambda text: progress.log("!! " + text))
    if AI_LIMIT is not None:
        ai_limit.record(AI_LIMIT)   # the read waits for the AI, whoever runs it next
        if AI_READ_RUN:
            progress.log(f"-- {waiting} vacancies wait for the AI read, when the AI answers again")
            return None
        if part:
            say(f"{waiting} vacancies wait for the AI read, when the AI answers again")
            return None
    try:
        with taskq.session() as conn:
            added = taskq.add(conn, "ai", common.ACTIVE_IDENTITY, origin="auto")
    except (sqlite3.Error, OSError) as exc:
        say(f"{waiting} vacancies wait for the AI read; the AI check could not be "
            f"queued: {type(exc).__name__}: {exc}")
        return None
    task_id = added["task"]["id"]
    say(f"{waiting} vacancies wait for the AI read; the AI check is "
        + (f"queued as task #{task_id}" if added["added"] else f"already queued (task #{task_id})"))
    return task_id


def _save_and_select(vacancies: dict, companies: dict, state: dict, selection_kind: str) -> int:
    """Saves the base and the state, records the selection. Returns the
    selection's id."""
    queue_ai_read(vacancies, state)
    with progress.stage("save the knowledge base"):
        kb.save_vacancies(vacancies, tick=progress.Progress(len(vacancies), "save"))
        kb.save_companies(companies)
        common.save_json_atomic(common.STATE_PATH, state)
    # What the desktop app lists. After the save: selection rows reference
    # vacancies that must already be in the database.
    with progress.stage(f"record the selection ({selection_kind})") as st:
        selection_id = selections.record(
            vacancies, state, kind=selection_kind,
            tick=progress.Progress(selections.RECORD_PARTS, "selection", every=0))
        st.note = (f"#{selection_id}, "
                   f"{progress.number(len(selections.listed_vacancies(vacancies)))} listed")

    if not common.INSIGHTS_PATH.exists():
        common.INSIGHTS_PATH.write_text(
            "# Insights — accumulated patterns about the market\n\n"
            "_This file is maintained by hand, by the agent or the owner, from "
            "the analysis of runs and feedback. The pipeline never overwrites it._\n",
            encoding="utf-8",
        )
    return selection_id


def check_source_contracts(names: list) -> dict:
    """The live contract of every source about to be fetched that has one.

    A source can change under its fetcher without breaking it — a shorter page,
    a filter that stopped filtering — and then the only symptom is a thinner
    shortlist. Checked before the fetch, so the log says which source to
    repair (/source-doctor <source>) instead of leaving it to be guessed from
    the numbers. A broken source is still fetched: part of a harvest is better
    than none, and the fetcher's own defences keep rubbish out.
    """
    import source_contract

    results = {}
    with progress.stage("check source contracts") as st:
        for name in names:
            if source_contract.contract_of(name) is None:
                continue
            result = source_contract.check_source(name)
            results[name] = result
            progress.log(f"   {'ok' if result['status'] == 'ok' else '!!'} {name}: "
                         f"{result['status']}"
                         + (f" - {result['detail'][:200]}" if result.get("detail") else ""))
        st.note = ", ".join(f"{n} {r['status']}" for n, r in results.items()) or "none to check"
    return results


def queue_repairs(contracts: dict) -> List[int]:
    """A repair task for every source whose contract is broken (the owner,
    2026-12-04, task 0148): tools/source_repair.py gives it up to three
    /source-doctor sessions and collects it once it works, or leaves a
    ticket in triage. Queued once per source; a failure to reach the queue
    is said, never fatal. Returns the ids of the repair tasks."""
    broken = [name for name, result in contracts.items() if result.get("status") == "broken"]
    ids = []
    for name in broken:
        try:
            with taskq.session() as conn:
                added = taskq.add(conn, "repair", common.ACTIVE_IDENTITY, origin="auto", title=name,
                                  args={"source": name})
        except (sqlite3.Error, OSError, ValueError) as exc:
            progress.log(f"!! {name}: the repair could not be queued: {type(exc).__name__}: {exc}")
            continue
        ids.append(added["task"]["id"])
        progress.log(f"   {name}: the repair is " + (f"queued as task #{added['task']['id']}" if added["added"]
                                                     else f"already queued (task #{added['task']['id']})"))
    return ids


def fetched_sources(sources_cfg: list, criteria: dict) -> list:
    """The sources this run fetches: enabled, with a fetcher, and not closed
    for this identity. A source named in the criteria's closed_sources (by its
    name; a website key names no source) is rejected on scoring anyway, so
    fetching it only fills the base (2026-10-17, contractoruk)."""
    closed = criteria.get("closed_sources") or {}
    chosen = []
    for src in sources_cfg:
        name = src.get("name")
        if not src.get("enabled", True) or src.get("kind") == "manual_ingest":
            continue
        if FETCHERS.get(name) is None:
            continue
        if name in closed:
            progress.log(f"   -- {name}: not fetched, closed for this identity: {closed[name]}")
            continue
        chosen.append(src)
    return chosen


def fetch_sources(enabled: list, vacancies: dict, state: dict, criteria: dict, profile: dict,
                  contracts: Optional[dict] = None, overrides: Optional[dict] = None,
                  prefetched: Optional[dict] = None) -> dict:
    """Fetches every source in `enabled`, merges and scores what came.
    `overrides` {source: {param: value}} replaces fetcher parameters for this
    run (the LinkedIn window). `prefetched` {source: (records, note)} is what
    was fetched already (the LinkedIn run's merge): merged without asking.
    Returns {"new", "updated", "fetched", "skipped", "touched": set of vacancy
    ids merged this run}."""
    contracts = contracts or {}
    overrides = overrides or {}
    prefetched = prefetched or {}
    new_count = updated_count = total_fetched = total_skipped = 0
    touched = set()
    for src in enabled:
        name = src.get("name")
        fetch_fn = FETCHERS[name]
        source_started = time.monotonic()
        new_before, updated_before = new_count, updated_count
        params = {**fetch_params(src), **(overrides.get(name) or {})}
        if name in prefetched:
            raw_records, err = prefetched[name]
        elif name == "linkedin":
            with runstate.LinkedInFetch():
                raw_records, err = fetch_source_safely(name, fetch_fn, params)
        else:
            raw_records, err = fetch_source_safely(name, fetch_fn, params)
        _archive_raw_records(name, raw_records)
        normalized, skipped = normalize.normalize_batch(raw_records)
        total_fetched += len(normalized)
        total_skipped += skipped

        src_state = state["sources"].setdefault(name, {"consecutive_failures": 0})
        fetch_failed = bool(err) and not normalized
        src_state["consecutive_failures"] = (
            src_state.get("consecutive_failures", 0) + 1 if fetch_failed else 0
        )
        src_state["last_error"] = err
        src_state["fetched_count"] = len(normalized)
        src_state["skipped_count"] = skipped
        src_state["last_attempt_at"] = kb.now_iso()
        if not fetch_failed:
            src_state["last_success"] = kb.now_iso()
        if name in contracts:
            src_state["contract"] = {key: contracts[name].get(key)
                                     for key in ("status", "detail", "checked_at")}

        for rec in normalized:
            computed = score.score_vacancy(rec, criteria, profile)
            action = kb.merge_vacancy(vacancies, rec, computed)
            touched.add(rec.get("id"))
            if action == "new":
                new_count += 1
            else:
                updated_count += 1

        outcome = (f"{len(normalized)} records, {new_count - new_before} new, "
                   f"{updated_count - updated_before} updated"
                   + (f", {skipped} skipped" if skipped else ""))
        if err:
            outcome += f" - {err.splitlines()[0][:160]}"
        progress.log(f"   {'!!' if fetch_failed else 'ok'} {name}: {outcome} "
                     f"- {progress.duration(time.monotonic() - source_started)}")

    return {"new": new_count, "updated": updated_count, "fetched": total_fetched,
            "skipped": total_skipped, "touched": touched}


def run_pipeline(include_manual_placeholder_note: bool = True,
                 check_contracts: bool = False) -> dict:
    common.ensure_dirs()
    sources_cfg = load_sources_config()
    criteria = score.load_criteria()
    profile = score.load_profile()

    with progress.stage("load the knowledge base") as st:
        vacancies = kb.load_vacancies(tick=progress.Progress(kb.count_vacancies(), "load"))
        prev_companies = kb.load_companies()
        st.note = (f"{progress.number(len(vacancies))} vacancies, "
                   f"{progress.number(len(prev_companies))} companies")
    state = common.load_json(common.STATE_PATH, default={"run_count": 0, "sources": {}})
    state.setdefault("sources", {})

    enabled = fetched_sources(sources_cfg, criteria)
    contracts = (check_source_contracts([s.get("name") for s in enabled])
                 if check_contracts else {})
    queue_repairs(contracts)
    names = [s.get("name") for s in enabled]
    days = linkedin_window(state, vacancies)
    covered_before = linkedin_covered_to(state)
    started_at = datetime.now(timezone.utc)
    progress.log(f">> fetch {len(enabled)} sources ({linkedin_window_text(days)}): "
                 + ", ".join(names))
    fetch_started = time.monotonic()
    counts = fetch_sources(enabled, vacancies, state, criteria, profile, contracts,
                           overrides={"linkedin": linkedin_params(days)})
    if "linkedin" in names:
        note_linkedin_window(state, started_at, covered_before)
    new_count, updated_count = counts["new"], counts["updated"]
    total_fetched, total_skipped = counts["fetched"], counts["skipped"]

    progress.log(f"ok fetch - {progress.duration(time.monotonic() - fetch_started)} "
                 f"({progress.number(total_fetched)} records, {progress.number(new_count)} new)")
    state["run_count"] = state.get("run_count", 0) + 1
    state["last_run_at"] = kb.now_iso()
    state["last_run_stats"] = {
        "new_vacancies": new_count,
        "updated_vacancies": updated_count,
        "total_fetched_this_run": total_fetched,
        "total_skipped_this_run": total_skipped,
        "linkedin_days": days if "linkedin" in names else None,
    }

    selection_id = finalize(vacancies, prev_companies, state)

    return {
        "new_vacancies": new_count,
        "updated_vacancies": updated_count,
        "total_in_kb": len(vacancies),
        "selection_id": selection_id,
        "collected": collected_text(state, days if "linkedin" in names else None),
        "source_contracts": {name: r["status"] for name, r in contracts.items()},
    }


def linkedin_params(days: int) -> dict:
    """The LinkedIn fetcher's parameters for a run: the window, and the file
    for what each query brought (fetch_linkedin.query_stats_path)."""
    return {"posted_within_days": days, "query_stats_to": fetch_linkedin.query_stats_path()}


def _load():
    common.ensure_dirs()
    with progress.stage("load the knowledge base") as st:
        vacancies = kb.load_vacancies(tick=progress.Progress(kb.count_vacancies(), "load"))
        prev_companies = kb.load_companies()
        st.note = (f"{progress.number(len(vacancies))} vacancies, "
                   f"{progress.number(len(prev_companies))} companies")
    state = common.load_json(common.STATE_PATH, default={"run_count": 0, "sources": {}})
    state.setdefault("sources", {})
    return vacancies, prev_companies, state


def run_top(check_contracts: bool = False) -> dict:
    """The top vacancies first (the owner, 2026-10-17: about an hour, daily):
    fetch every source but LinkedIn -> the remote check by script (the pages
    of the top classes and of what this run brought) -> the AI check of the
    top -> links, application channels and company facts of the top ->
    the selection. LinkedIn is its own run (run_linkedin), beside this
    one; the whole base is rescored by the rest run (run_rest)."""
    sources_cfg = load_sources_config()
    criteria = score.load_criteria()
    profile = score.load_profile()
    vacancies, prev_companies, state = _load()

    template = check_template()
    enabled = [s for s in fetched_sources(sources_cfg, criteria) if s.get("name") != "linkedin"]
    names = [s.get("name") for s in enabled]
    contracts = check_source_contracts(names) if check_contracts else {}
    queue_repairs(contracts)
    with progress.stage(f"fetch {len(enabled)} sources (LinkedIn apart)") as st:
        progress.log("   " + ", ".join(names))
        counts = fetch_sources(enabled, vacancies, state, criteria, profile, contracts)
        st.note = (f"{progress.number(counts['fetched'])} records, "
                   f"{progress.number(counts['new'])} new")
    companies = process_top(vacancies, prev_companies, state, criteria, profile, counts["touched"])

    state["run_count"] = state.get("run_count", 0) + 1
    state["last_run_at"] = state["last_top_run_at"] = kb.now_iso()
    state["last_run_stats"] = {
        "mode": "top",
        "new_vacancies": counts["new"],
        "updated_vacancies": counts["updated"],
        "total_fetched_this_run": counts["fetched"],
        "total_skipped_this_run": counts["skipped"],
        "linkedin_days": None,
    }
    selection_id = _save_and_select(vacancies, companies, state, "run")
    return {
        "new_vacancies": counts["new"],
        "updated_vacancies": counts["updated"],
        "total_in_kb": len(vacancies),
        "selection_id": selection_id,
        "collected": collected_text(state, None, linkedin_apart=True),
        "source_contracts": {name: r["status"] for name, r in contracts.items()},
        "template": template,
    }


def check_template() -> str:
    """Has the identity's template moved ahead (tools/templates.py)? Said in
    the log and the result; the update is the person's decision
    (`templates.py update`), so a run never applies it. Until 2026-12-04
    the agent's /top session checked it (task 0148). Never raises."""
    import templates

    prefix = common.ACTIVE_IDENTITY
    with progress.stage("check the identity's template") as st:
        try:
            info = templates.update_available(prefix)
        except Exception as exc:  # noqa: BLE001 — a template the check cannot read must not stop the run
            st.note = f"not checked: {type(exc).__name__}: {exc}"
            return st.note
        if not info:
            st.note = "no updates"
            return st.note
        titles = "; ".join(entry["title"] for entry in info["entries"][:5])
        st.note = (f"{info['template']} moved ahead: v{info['from']} -> v{info['to']}"
                   + (f" ({titles})" if titles else "")
                   + f"; update: python tools/templates.py update --identity {prefix}")
        return st.note


def _read_top_descriptions(top: dict, state: dict, criteria: dict, profile: dict,
                           companies: dict) -> None:
    """The remote check by script: the page of every top vacancy with no
    text, and of what this run brought into remote_unconfirmed; then the top
    rescored with what the pages said."""
    try:
        with progress.stage("remote check by the descriptions") as st:
            state["last_description_enrich"] = enrich_descriptions.enrich(
                top, limit=TOP_DESCRIPTION_LIMIT, wanted_limit=TOP_WANTED_LIMIT,
                need_employment_types=bool(criteria.get("engagement_fit")))
            st.note = _stats_note(state["last_description_enrich"])
    except Exception as exc:  # noqa: BLE001 — a description must not kill the cycle
        state["last_description_enrich"] = {"error": f"{type(exc).__name__}: {exc}"}
    with progress.stage(f"rescore the top, with the descriptions ({progress.number(len(top))} vacancies)"):
        rescore_all(top, criteria, profile, companies)


def process_top(vacancies: dict, prev_companies: dict, state: dict, criteria: dict,
                profile: dict, touched, read_descriptions: bool = True) -> dict:
    """The top run's steps after its fetch, on the top classes and what the
    fetch brought (`touched`); the end of the LinkedIn run does the same,
    without reading pages (`read_descriptions`): its pairs read theirs as
    they were merged. Returns the rebuilt companies."""
    # The remote check by script: the page of every top vacancy with no text,
    # and of what this run brought into remote_unconfirmed — for a LinkedIn
    # card the page is what says "remote". Older remote_unconfirmed is not
    # read again (the owner, 2026-10-17).
    top = top_subset(vacancies, touched)
    with progress.stage(f"rescore the top ({progress.number(len(top))} vacancies)"):
        rescore_all(top, criteria, profile, prev_companies)
    if read_descriptions:
        _read_top_descriptions(top, state, criteria, profile, prev_companies)

    if ai_check_stage(vacancies, state, limit=TOP_AI_LIMIT):
        top = screened_subset(vacancies)
        with progress.stage(f"rescore the top, with the AI check ({progress.number(len(top))} vacancies)"):
            rescore_all(top, criteria, profile, prev_companies)

    duplicates_stage(vacancies, criteria, profile, prev_companies)
    with progress.stage("check links of the top") as st:
        state["last_link_check"] = link_check.check_links(top_subset(vacancies))
        st.note = _stats_note(state["last_link_check"])
    with progress.stage("rebuild companies") as st:
        companies = kb.build_companies_from_vacancies(
            vacancies, prev_companies, tick=progress.Progress(len(vacancies), "companies"))
        st.note = f"{progress.number(len(companies))} companies"
    try:
        with progress.stage("find direct application channels") as st:
            state["last_apply_channels"] = apply_channels.collect(
                vacancies, criteria["classification_thresholds"]["hot_lead"])
            st.note = _stats_note(state["last_apply_channels"])
    except Exception as exc:  # noqa: BLE001
        state["last_apply_channels"] = {"error": f"{type(exc).__name__}: {exc}"}
    shortlist_companies = {v.get("company") for v in top_subset(vacancies).values()
                           if not v.get("duplicate_of") and v.get("company")}
    if shortlist_companies:
        try:
            with progress.stage("company facts from Wikidata") as st:
                state["last_company_intel"] = company_intel.enrich_companies(
                    companies, only_names=shortlist_companies, limit=60)
                st.note = _stats_note(state["last_company_intel"])
        except Exception as exc:  # noqa: BLE001
            state["last_company_intel"] = {"error": f"{type(exc).__name__}: {exc}"}
        top = top_subset(vacancies)
        with progress.stage(f"rescore the top, with company facts ({progress.number(len(top))} vacancies)"):
            rescore_all(top, criteria, profile, companies)
    return companies


def linkedin_pending_path() -> Path:
    """The LinkedIn pairs read and not merged yet (task 0153): the base was
    busy when they were read, or the run stopped before it got it. Merged
    first by the next LinkedIn run, or alone by `--linkedin --staged`."""
    return common.DATA_DIR / "runs" / "linkedin_pending.json"


def linkedin_staged_path() -> Path:
    """What a LinkedIn run before task 0153 fetched and kept until its merge
    at the end of the walk (task 0135); merged as pending pairs."""
    return common.DATA_DIR / "runs" / "linkedin_fetched.json"


def linkedin_walk_path() -> Path:
    """The walk a LinkedIn run before task 0153 kept while it fetched (task
    0149); merged as pending pairs."""
    return common.DATA_DIR / "runs" / "linkedin_walk.json"


def load_pending() -> List[dict]:
    """The pending pairs: [{pairs: [[keyword, country]], covered_to, days,
    errors, records}], in the order read."""
    kept = common.load_json(linkedin_pending_path(), default=None) or {}
    return list(kept.get("entries") or [])


def save_pending(entries: List[dict]) -> None:
    path = linkedin_pending_path()
    if entries:
        common.save_json_atomic(path, {"entries": entries})
    else:
        path.unlink(missing_ok=True)


def drop_merged(count: int) -> None:
    """The first `count` pending entries merged. Entries are only appended
    (by the walk) and only dropped from the front under the base's lock, so
    what a walk appended during the merge stays."""
    save_pending(load_pending()[count:])


def adopt_older_linkedin_files(now: Optional[datetime] = None) -> int:
    """What a LinkedIn run before task 0153 kept and never merged — its walk
    cut short (linkedin_walk_path) or its fetch kept unmerged
    (linkedin_staged_path) — added to the pending pairs, so its vacancies
    are merged rather than read again. The pairs of a cut walk are covered
    to the start of that walk when it is no older than LINKEDIN_FULL_DAYS
    and met no error; a kept fetch names no pairs and moves no coverage.
    Called holding LinkedIn (runstate.LinkedInFetch), so no older run is
    still writing them. Returns the records adopted."""
    now = now or datetime.now(timezone.utc)
    entries, adopted = load_pending(), 0
    walk = fetch_linkedin.read_checkpoint(linkedin_walk_path())
    if walk is not None:
        kept = walk.get("walk") or {}
        started = (walk.get("run") or {}).get("started_at")
        when = _parse_stamp(started)
        fresh = (when is not None and now - when <= timedelta(days=LINKEDIN_FULL_DAYS)
                 and not kept.get("errors"))
        records = [rec for rec in kept.get("records") or [] if isinstance(rec, dict)]
        entries.append({"pairs": [list(pair) for pair in walk.get("pairs_done") or []] if fresh else [],
                        "covered_to": started if fresh else None, "days": None, "errors": [],
                        "records": records})
        adopted += len(records)
        progress.log(f"   the walk an older run kept ({walk.get('saved_at')}): "
                     f"{len(walk.get('pairs_done') or [])} pairs, {len(records)} vacancies, to be merged")
    staged = linkedin_staged_path()
    if staged.exists():
        kept = common.load_json(staged, default={}) or {}
        records = [rec for rec in kept.get("records") or [] if isinstance(rec, dict)]
        entries.append({"pairs": [], "covered_to": None, "days": kept.get("days"), "errors": [],
                        "records": records})
        adopted += len(records)
        progress.log(f"   the fetch an older run kept ({kept.get('started_at')}): "
                     f"{len(records)} vacancies, to be merged")
    if walk is not None or staged.exists():
        save_pending(entries)
        linkedin_walk_path().unlink(missing_ok=True)
        staged.unlink(missing_ok=True)
    return adopted


class PairBudget:
    """The LinkedIn run's pages to read (TOP_DESCRIPTION_LIMIT of the top,
    TOP_WANTED_LIMIT of the unread stack), shared out over its pairs as they
    are merged: a pair is given its part of what is left, and what it does
    not use goes to the pairs after it."""

    def __init__(self, pairs: int, head: int = TOP_DESCRIPTION_LIMIT,
                 wanted: int = TOP_WANTED_LIMIT) -> None:
        self.pairs, self.head, self.wanted = max(int(pairs), 0), head, wanted

    def share(self, pairs: int) -> tuple:
        left = max(self.pairs, pairs, 1)
        return (-(-self.head * pairs // left), -(-self.wanted * pairs // left))

    def spend(self, pairs: int, stats: dict) -> None:
        wanted = int(stats.get("unread_stack") or 0)
        head = max(int(stats.get("considered") or 0) - wanted, 0)
        self.pairs = max(self.pairs - pairs, 0)
        self.head, self.wanted = max(self.head - head, 0), max(self.wanted - wanted, 0)


def merge_linkedin_pairs(entries: List[dict], budget: PairBudget, totals: dict) -> dict:
    """Merges pairs read by the walk (the owner's order, 2026-12-07, task
    0153: read, save, cover, process), holding the base. Only their
    vacancies are loaded and saved: scored, their pages read (the budget's
    share), listed in the latest selection, the AI read queued for them; each
    pair that met no error is covered to its read's start. The steps over the
    whole base (near-duplicates, links, companies) wait for the end of the
    walk (finish_linkedin). `totals` is added to. Returns the merge's counts."""
    criteria, profile = score.load_criteria(), score.load_profile()
    linkedin = [s for s in fetched_sources(load_sources_config(), criteria) if s.get("name") == "linkedin"]
    records = [rec for entry in entries for rec in entry.get("records") or []]
    errors = [err for entry in entries for err in entry.get("errors") or []]
    state = common.load_json(common.STATE_PATH, default={"run_count": 0, "sources": {}})
    state.setdefault("sources", {})
    normalized, _ = normalize.normalize_batch([dict(rec) for rec in records])
    vacancies = kb.load_vacancies({rec["id"] for rec in normalized})
    companies = kb.load_companies()

    counts = fetch_sources(linkedin or [{"name": "linkedin"}], vacancies, state, criteria, profile,
                           prefetched={"linkedin": (records, "; ".join(errors) or None)})
    rescore_all(vacancies, criteria, profile, companies)
    # an entry an older run kept holds many pairs: its share is theirs
    weight = sum(max(len(entry.get("pairs") or []), 1) for entry in entries)
    head, wanted = budget.share(weight)
    need_types = bool(criteria.get("engagement_fit"))
    # The pages are chosen here: to enrich_descriptions a limit of 0 is no
    # limit, and a spent budget must read none.
    chosen = enrich_descriptions.worklist(vacancies, limit=head, need_employment_types=need_types) if head else []
    chosen += [vid for vid in (enrich_descriptions.wanted_worklist(vacancies, wanted) if wanted else [])
               if vid not in chosen]
    try:
        read = (enrich_descriptions.enrich({vid: vacancies[vid] for vid in chosen}, limit=0, wanted_limit=0,
                                           need_employment_types=need_types)
                if chosen else {"considered": 0, "unread_stack": 0})
    except Exception as exc:  # noqa: BLE001 — a description must not stop the walk
        read = {"error": f"{type(exc).__name__}: {exc}"}
    budget.spend(weight, read)
    if read.get("considered"):
        rescore_all(vacancies, criteria, profile, companies)
    kb.save_vacancies(vacancies)
    selections.list_in_latest(vacancies)
    queue_ai_read(vacancies, state, part=True)
    covered = 0
    for entry in entries:
        if entry.get("covered_to") and not entry.get("errors"):
            for keyword, location in entry.get("pairs") or []:
                note_pair_covered(state, keyword, location, entry["covered_to"])
                covered += 1
    state["last_linkedin_merge_at"] = kb.now_iso()
    common.save_json_atomic(common.STATE_PATH, state)

    totals["pairs"] = totals.get("pairs", 0) + sum(len(e.get("pairs") or []) for e in entries)
    totals["covered"] = totals.get("covered", 0) + covered
    totals["new"] = totals.get("new", 0) + counts["new"]
    totals["updated"] = totals.get("updated", 0) + counts["updated"]
    totals.setdefault("touched", set()).update(counts["touched"])
    totals["pages_read"] = totals.get("pages_read", 0) + int(read.get("considered") or 0)
    return {**counts, "read": read, "covered": covered}


def merge_pending(budget: PairBudget, totals: dict, log_path: Optional[Path] = None,
                  wait: bool = False) -> bool:
    """The pending pairs merged when the base is free; with wait=False a busy
    base leaves them pending and the walk goes on. True when nothing is
    left pending. A failed merge keeps them pending and raises."""
    entries = load_pending()
    if not entries:
        return True
    names = [pair_key(*pair) for entry in entries for pair in entry.get("pairs") or []]
    with contextlib.ExitStack() as held:
        run = runstate.PipelineRun(log_path=log_path, wait=wait)
        try:
            if wait:
                with progress.stage("wait for the base"):
                    held.enter_context(run)
            else:
                held.enter_context(run)
        except runstate.AlreadyRunningError:
            progress.log(f"   the base is busy: {len(entries)} read pair(s) wait for it")
            return False
        counts = merge_linkedin_pairs(entries, budget, totals)
        drop_merged(len(entries))
    said = (", ".join(names) if 0 < len(names) <= 3 else f"{len(names)} pairs" if names
            else "what an older run kept")
    progress.log(f"   merged {said}: "
                 f"{counts['new']} new, {counts['updated']} updated, "
                 f"{int(counts['read'].get('considered') or 0)} pages read, {counts['covered']} covered")
    return True


def walk_linkedin(log_path: Optional[Path] = None) -> Optional[dict]:
    """The LinkedIn run's walk, pair by pair (task 0153), without holding the
    base: each pair is read for the days since its own coverage, kept in the
    pending file, and merged at once when the base is free
    (merge_linkedin_pairs). The least recently covered pairs go first, so
    a run cut short is gone on from by the next. One LinkedIn walk at a time
    on the machine (runstate.LinkedInFetch). None when this identity does
    not fetch LinkedIn; else what finish_linkedin needs."""
    import db

    criteria = score.load_criteria()
    linkedin = [s for s in fetched_sources(load_sources_config(), criteria) if s.get("name") == "linkedin"]
    if not linkedin:
        return None
    params = fetch_params(linkedin[0])
    keywords, locations = fetch_linkedin.plan_pairs(params.get("keywords"), params.get("locations"),
                                                    params.get("skip_locations"))
    budget, totals, failed = PairBudget(len(keywords) * len(locations)), {}, []
    # Every request, page, pair and merge, one JSON line each (task 0158):
    # tools/linkedin_watch.py sums it up.
    events = fetch_linkedin.EventLog(fetch_linkedin.events_path())
    progress.log(f"   LinkedIn events: {events.path} (python tools/linkedin_watch.py "
                 f"--identity {common.ACTIVE_IDENTITY})")

    def merge_now() -> None:
        # A failed merge leaves the pairs pending and the walk going: the
        # merge at the end tries again and says why it fails.
        if failed:
            return
        waiting = len(load_pending())
        if not waiting:
            return
        before = {k: totals.get(k, 0) for k in ("new", "updated", "covered", "pages_read")}
        started = time.monotonic()
        try:
            merged = merge_pending(budget, totals, log_path)
        except Exception as exc:  # noqa: BLE001
            failed.append(exc)
            events("merge_failed", entries=waiting, error=f"{type(exc).__name__}: {exc}"[:300])
            progress.log(f"   the merge of the read pairs failed ({type(exc).__name__}: "
                         f"{exc}); they wait for the end of the walk")
            return
        if not merged:
            events("merge_busy", entries=waiting)
            return
        events("merge", entries=waiting, seconds=round(time.monotonic() - started),
               **{k: totals.get(k, 0) - v for k, v in before.items()})

    with runstate.LinkedInFetch():
        # What an earlier run read is merged, and its pairs covered, before
        # the order is taken: the pairs it read go after the others.
        adopt_older_linkedin_files()
        merge_now()
        state = common.load_json(common.STATE_PATH, default={})
        pairs = linkedin_pairs_in_order(state, keywords, locations, db.any_from_source("linkedin"))
        days = sorted({d for _k, _l, d in pairs})
        with progress.stage(f"fetch LinkedIn ({len(pairs)} pairs, each for the days since its own "
                            f"collection: {days[0] if days else 0}-{days[-1] if days else 0})") as st:
            def own_parts(entries, keyword, location):
                return [e for e in entries
                        if not (e.get("partial") and e.get("pairs") == [[keyword, location]])]

            def on_part(keyword, location, records):
                # What a pair read so far, kept for a run stopped mid-pair;
                # covers nothing, and on_pair takes its place (task 0159).
                entries = own_parts(load_pending(), keyword, location)
                entries.append({"pairs": [[keyword, location]], "partial": True, "covered_to": None,
                                "errors": [], "records": records})
                save_pending(entries)

            def on_pair(keyword, location, records, info):
                entries = own_parts(load_pending(), keyword, location)
                entries.append({"pairs": [[keyword, location]], "covered_to": info["started_at"],
                                "days": info["days"], "errors": info["errors"], "records": records})
                save_pending(entries)
                merge_now()

            note = fetch_linkedin.walk_pairs(
                pairs, on_pair, max_pages=params.get("max_pages", fetch_linkedin.MAX_PAGES),
                split_at_ceiling=params.get("split_at_ceiling", True),
                query_stats_to=fetch_linkedin.query_stats_path(),
                expected_pages=fetch_linkedin.estimate_pages(
                    pairs, fetch_linkedin.pages_read_before(common.DATA_DIR / "runs")),
                events=events, on_part=on_part)
            st.note = (f"{progress.number(totals.get('new', 0))} new, "
                       f"{totals.get('covered', 0)} of {len(pairs)} pairs covered")
    return {"pairs": len(pairs), "days": days, "note": note, "budget": budget, "totals": totals}


def finish_linkedin(walked: dict) -> dict:
    """The end of the LinkedIn run, holding the base (the caller holds it):
    the pairs still pending merged, then the steps over the whole base the
    merge at the end of the walk did before task 0153 — the top rescored,
    the AI check, near-duplicates, links, companies, application channels,
    company facts — without reading pages again, and a "rebuild" selection
    (the baseline of what is fresh stays the top run's)."""
    budget = walked.get("budget") or PairBudget(len(load_pending()))
    totals = walked.setdefault("totals", {})
    entries = load_pending()
    if entries:
        with progress.stage(f"merge LinkedIn's vacancies ({len(entries)} pending)"):
            counts = merge_linkedin_pairs(entries, budget, totals)
            drop_merged(len(entries))
            progress.log(f"   {counts['new']} new, {counts['updated']} updated")
    criteria, profile = score.load_criteria(), score.load_profile()
    vacancies, prev_companies, state = _load()
    companies = process_top(vacancies, prev_companies, state, criteria, profile,
                            totals.get("touched") or set(), read_descriptions=False)
    state["last_linkedin_run_at"] = kb.now_iso()
    state["last_linkedin_stats"] = {"new_vacancies": totals.get("new", 0),
                                    "updated_vacancies": totals.get("updated", 0),
                                    "pairs": walked.get("pairs"), "pairs_covered": totals.get("covered", 0),
                                    "linkedin_days": walked.get("days"), "note": walked.get("note")}
    selection_id = _save_and_select(vacancies, companies, state, "rebuild")
    return {"new_vacancies": totals.get("new", 0), "updated_vacancies": totals.get("updated", 0),
            "total_in_kb": len(vacancies), "selection_id": selection_id,
            "collected": linkedin_collected_text(walked)}


def staged_linkedin() -> Optional[dict]:
    """`--linkedin --staged`: the pending pairs (and what an older run kept)
    merged without walking. None when nothing waits. A walk going on merges
    them itself, so the LinkedIn lock is asked without waiting."""
    try:
        with runstate.LinkedInFetch(wait=False):
            adopt_older_linkedin_files()
    except runstate.AlreadyRunningError as exc:
        raise runstate.AlreadyRunningError(
            f"a LinkedIn walk is going; it merges the pending pairs itself ({exc})") from exc
    entries = load_pending()
    if not entries:
        return None
    return {"pairs": None, "budget": PairBudget(sum(max(len(e.get("pairs") or []), 1) for e in entries)),
            "totals": {}}


def linkedin_collected_text(walked: dict) -> str:
    """The LinkedIn run's words for the summary: how many pairs were read and
    covered, for how many days each."""
    totals = walked.get("totals") or {}
    days = walked.get("days") or []
    if walked.get("pairs") is None:
        return "LinkedIn: no walk, the pairs an earlier run read and did not merge were merged"
    span = (f"{days[0]}" if len(days) == 1 else f"{days[0]}-{days[-1]}") if days else "0"
    text = (f"LinkedIn: {walked['pairs']} pairs, each for the days since its own collection "
            f"({span} days); {totals.get('covered', 0)} covered")
    if totals.get("covered", 0) < walked["pairs"]:
        text += "; the others are asked for their days again by the next run"
    return text + "; the other sources serve their whole current feed"


def report_unmerged(exc: BaseException) -> None:
    """LinkedIn pairs read and kept but not merged: an entry in the emergency
    file (task 0135). The next LinkedIn run merges them first; `--staged`
    merges them alone."""
    import emergency

    entries = load_pending()
    count = sum(len(entry.get("records") or []) for entry in entries)
    if not count:
        return
    emergency.report(
        f"LinkedIn pairs kept, not merged ({common.ACTIVE_IDENTITY})",
        f"The LinkedIn run read {len(entries)} pair(s) with {count} records and failed merging them: "
        f"{type(exc).__name__}: {exc}\n\n"
        f"Kept in {linkedin_pending_path()}. Merge without reading again, after the cause is fixed:\n"
        f"`python tools/taskq.py add linkedin --identity {common.ACTIVE_IDENTITY} --args '{{\"staged\": true}}'` "
        f"(or `python tools/pipeline.py --identity {common.ACTIVE_IDENTITY} --linkedin --staged`). "
        f"The next LinkedIn run merges them first too.")


def run_source(name: str, check_contracts: bool = True) -> dict:
    """One source fetched and processed as the top run processes what it
    brought (process_top): its contract, its fetch, the remote check, the AI
    read, links, application channels and company facts. For a source
    repaired after a collection (tools/source_repair.py, task 0148), so its
    vacancies are not left until the next collection. A "rebuild"
    selection, as LinkedIn's merge: the baseline of what is fresh stays the
    top run's."""
    if name == "linkedin":
        raise SystemExit("LinkedIn has its own run: pipeline.py --linkedin")
    sources_cfg = load_sources_config()
    criteria = score.load_criteria()
    profile = score.load_profile()
    chosen = [s for s in fetched_sources(sources_cfg, criteria) if s.get("name") == name]
    if not chosen:
        progress.log(f"-- {name}: not a source this identity fetches (disabled, closed or unknown)")
        return {"new_vacancies": 0, "collected": f"nothing: {name} is not a source this identity fetches"}
    vacancies, prev_companies, state = _load()
    contracts = check_source_contracts([name]) if check_contracts else {}
    with progress.stage(f"fetch {name}") as st:
        counts = fetch_sources(chosen, vacancies, state, criteria, profile, contracts)
        st.note = (f"{progress.number(counts['fetched'])} records, "
                   f"{progress.number(counts['new'])} new")
    companies = process_top(vacancies, prev_companies, state, criteria, profile, counts["touched"])
    selection_id = _save_and_select(vacancies, companies, state, "rebuild")
    return {"new_vacancies": counts["new"], "updated_vacancies": counts["updated"],
            "total_in_kb": len(vacancies), "selection_id": selection_id,
            "waiting_for_ai": unscreened_count(vacancies),
            "collected": f"{name} alone: its whole current feed",
            "source_contracts": {n: r["status"] for n, r in contracts.items()}}


def run_rest() -> dict:
    """What the top run left: the full tail (finalize) — the whole
    base rescored, every link, the pages of the top classes
    (remote_unconfirmed no more), the AI check of what rose to the top. A
    "rebuild" selection, so what the top run marked fresh stays fresh.

    It fetched LinkedIn's window again after a failed fetch until 2026-10-20;
    LinkedIn has its own run since, and a failed one leaves the coverage
    where it was, so the next asks for those days (note_linkedin_window)."""
    vacancies, prev_companies, state = _load()
    selection_id = finalize(
        vacancies, prev_companies, state, selection_kind="rebuild",
        description_classes=tuple(c for c in enrich_descriptions.HEAD_CLASSES if c != "remote_unconfirmed"))
    return {"new_vacancies": 0, "total_in_kb": len(vacancies), "selection_id": selection_id,
            "collected": "nothing: the rest run fetches nothing"}


def run_rescore() -> dict:
    """The whole base rescored under the current criteria and profile, alone
    (the owner, 2026-11-24, task 0141: a change to the scoring or to an
    identity's settings shows at once, without waiting for a rest run).
    Near-duplicates marked again, a "rebuild" selection; nothing fetched,
    no link checked, no page read. What rose into the classes the AI reads
    is queued for its first read by the save (queue_ai_read)."""
    vacancies, companies, state = _load()
    criteria, profile = score.load_criteria(), score.load_profile()
    _rescore_stage(vacancies, criteria, profile, companies, "by hand")
    duplicates_stage(vacancies, criteria, profile, companies)
    selection_id = _save_and_select(vacancies, companies, state, "rebuild")
    return {"new_vacancies": 0, "total_in_kb": len(vacancies), "selection_id": selection_id,
            "waiting_for_ai": unscreened_count(vacancies),
            "collected": "nothing: the rescore fetches nothing"}


def run_ai(reread: bool = False, since: Optional[str] = None) -> dict:
    """The AI check alone (task 0078): the vacancies waiting for the read
    ("not processed with AI") and the stretches, then the top rescored with
    the answers and a "rebuild" selection. Queued by queue_ai_read when a
    run left vacancies unread. Nothing fetched; the base is not rescored.
    `reread`: the answered ones are read again under the current prompt and
    brief, only when the owner asked for it (task 0103); `since`
    (YYYY-MM-DD) keeps that to the vacancies first seen from that day."""
    vacancies, companies, state = _load()
    criteria, profile = score.load_criteria(), score.load_profile()
    # Rescored also when nothing was read: a vacancy can wait with its answer
    # already given, its class written by a run that loaded the base before
    # the answer (a LinkedIn pair's merge beside an AI run, task 0165); the
    # check attaches the answer, the rescore takes it.
    if ai_check_stage(vacancies, state, reread=reread, since=since) or unscreened_count(vacancies):
        top = screened_subset(vacancies)
        with progress.stage(f"rescore the top, with the AI check ({progress.number(len(top))} vacancies)"):
            rescore_all(top, criteria, profile, companies)
    selection_id = _save_and_select(vacancies, companies, state, "rebuild")
    return {"new_vacancies": 0, "total_in_kb": len(vacancies), "selection_id": selection_id,
            "waiting_for_ai": unscreened_count(vacancies),
            "collected": "nothing: the AI run fetches nothing"}


# The open-check's budget in the re-read of the location rejects: about 460
# vacancies on 2026-12-07, half of them LinkedIn at its pace (2-3 s each).
REREAD_REJECTS_MINUTES = 120


def run_reread_location_rejects(since: Optional[str] = None,
                                minutes: float = REREAD_REJECTS_MINUTES) -> dict:
    """The vacancies the screening model rejected on location alone, read
    again under the current prompt, the closed ones first left out (the
    owner, 2026-12-07, task 0109): ai_screen.location_rejects, checked open
    or closed by tools/availability.py; those not found closed (open, or
    unknown: a 429 is not "closed") are read again; then they are rescored
    and a "rebuild" selection recorded. Only rejects are read, so no kept
    vacancy can be lost. Queued with taskq.py add ai --args
    '{"location_rejects": true, "since": "YYYY-MM-DD"}' on the owner's yes."""
    vacancies, companies, state = _load()
    criteria, profile = score.load_criteria(), score.load_profile()
    rejects = [vacancies[vid] for vid in ai_screen.location_rejects(vacancies, since)]
    with progress.stage(f"check that the location rejects are open "
                        f"({progress.number(len(rejects))} rejects)") as st:
        stats = availability.check(rejects, minutes=minutes)
        availability.save(stats.pop("changed"))
        st.note = availability.note(stats)
    state["last_link_check"] = stats
    alive = [v["id"] for v in rejects if (v.get("link_check") or {}).get("status") != "dead"]
    state["last_location_reread"] = {"rejects": len(rejects), "closed": len(rejects) - len(alive),
                                     "read_again": len(alive), "since": since, "at": kb.now_iso()}
    global AI_LIMIT
    screened = False
    if AI_LIMIT is None and alive:
        try:
            with progress.stage(f"AI read of the open rejects ({progress.number(len(alive))})") as st:
                ai_stats = ai_screen.screen(vacancies, common.ACTIVE_IDENTITY,
                                            ai_brief.load(common.ACTIVE_IDENTITY), only=alive)
                st.note = _stats_note(ai_stats)
            state["last_ai_screen"] = {**ai_stats, "at": kb.now_iso()}
            screened = bool(ai_stats.get("screened"))
        except ai_limit.UsageLimit as exc:
            AI_LIMIT = exc
            ai_stats = getattr(exc, "stats", None) or {}
            state["last_ai_screen"] = {**ai_stats, "error": str(exc), "ai_limit": exc.when(), "at": kb.now_iso()}
            screened = bool(ai_stats.get("screened"))
    if screened:
        top = {vid: vacancies[vid] for vid in alive}
        with progress.stage(f"rescore the read rejects ({progress.number(len(top))})"):
            rescore_all(top, criteria, profile, companies)
    selection_id = _save_and_select(vacancies, companies, state, "rebuild")
    return {"new_vacancies": 0, "total_in_kb": len(vacancies), "selection_id": selection_id,
            "location_rejects": state["last_location_reread"],
            "links": availability.note(stats), "collected": "nothing: the re-read fetches nothing"}


def run_links(minutes: float = availability.DEFAULT_MINUTES) -> dict:
    """The vacancies the app shows checked again, open or closed (task 0127; a
    schedule's "re-check of the shortlist's links", task 0061): see
    tools/availability.py — the oldest check first, within `minutes`. Only
    the checked vacancies' `link_check` is written, into their rows as they
    are in the base now: a LinkedIn merge running beside this one keeps what
    it wrote. A closed one leaves the list with the "rebuild" selection.
    Nothing fetched, nothing rescored."""
    vacancies, _companies, _state = _load()
    # What the app shows: remote_unconfirmed, 967 of the 1 190 listed on
    # 2026-11-20 and never shown, would spend LinkedIn's budget first.
    shown = selections.shown_vacancies(vacancies)
    with progress.stage(f"check that the shown vacancies are open "
                        f"({progress.number(len(shown))} shown)") as st:
        stats = availability.check(shown, minutes=minutes)
        availability.save(stats.pop("changed"))
        st.note = availability.note(stats)
    state = common.load_json(common.STATE_PATH, default={"run_count": 0, "sources": {}})
    state["last_link_check"] = stats
    common.save_json_atomic(common.STATE_PATH, state)
    with progress.stage("record the selection (rebuild)") as st:
        selection_id = selections.record(vacancies, state, kind="rebuild")
        st.note = f"#{selection_id}, {progress.number(len(selections.listed_vacancies(vacancies)))} listed"
    return {"new_vacancies": 0, "total_in_kb": len(vacancies), "selection_id": selection_id,
            "links": availability.note(stats), "collected": "nothing: the links run fetches nothing"}


# The time the unread vacancies' check may take (run_unread): about 2,300 on
# 2026-11-20, a request each at LinkedIn's pace (2-3 s), about two hours.
UNREAD_MINUTES = 300


def unread_vacancies(vacancies: dict) -> list:
    """The vacancies left unread: no description, not refused by the
    scripts (rejected: a title or a country on the card said no), not a
    near-duplicate, not known to be closed."""
    return [
        v for v in vacancies.values()
        if not v.get("duplicate_of") and v.get("url")
        and not (v.get("description_text") or "").strip()
        and (v.get("link_check") or {}).get("status") != "dead"
        and (v.get("computed") or {}).get("classification") != "rejected"
    ]


# How long a vacancy found open by a cut-off open-check counts as open
# without asking again (task 0150).
UNREAD_OPEN_HOURS = 24


def opened_lately(vacancy: dict, now: Optional[datetime] = None) -> bool:
    """Found open by the open-check (availability) in the last
    UNREAD_OPEN_HOURS, its page not read since: an open-check cut off
    between its two stages. Not LinkedIn's (their text comes with the
    check), not one whose page read was tried recently and failed."""
    check = vacancy.get("link_check") or {}
    if (check.get("by") != availability.BY or check.get("status") != "ok"
            or vacancy.get("source") == "linkedin" or link_check.is_linkedin_url(vacancy.get("url") or "")
            or enrich_descriptions._attempted_recently(vacancy)):
        return False
    checked = _parse_stamp(check.get("checked_at"))
    now = now or datetime.now(timezone.utc)
    return checked is not None and now - checked <= timedelta(hours=UNREAD_OPEN_HOURS)


def run_unread(minutes: float = UNREAD_MINUTES) -> dict:
    """The vacancies left unread, read (task 0129): each asked first whether
    it is still open (tools/availability.py, newest first). LinkedIn: one
    request to the guest fragment, which says closed (the marker, 404) or
    gives the text and the employment types, kept as the page's would be;
    the full page is not read, since the score does not take LinkedIn's
    schema.org workplace (sources.catalog.yaml, workplace_hidden) and reads
    remote work from the text. Other boards: the open ones' pages read as the
    descriptions step reads them. Those read are rescored, the AI check
    reads what rose to the top, and a "rebuild" selection lists the result.
    Holds the base like the other runs."""
    vacancies, companies, state = _load()
    criteria, profile = score.load_criteria(), score.load_profile()
    unread = unread_vacancies(vacancies)
    # Found open by a run cut off before it read their pages (task 0150):
    # read now, not asked again. LinkedIn's are asked again: their text
    # comes with the check (the fragment), not from a page read.
    waiting = [v for v in unread if opened_lately(v)]
    asked = [v for v in unread if not opened_lately(v)]
    if waiting:
        progress.log(f"   {progress.number(len(waiting))} found open by a run cut off before their pages "
                     f"were read: read now, not checked again")
    read = enrich_descriptions.new_stats()
    read["linkedin"] = 0
    keep = Keeper()
    applied: set = set()

    def apply_fragment(vacancy: dict, facts: Optional[dict]) -> None:
        if facts and vacancy["id"] not in applied and (vacancy.get("link_check") or {}).get("status") == "ok":
            applied.add(vacancy["id"])
            enrich_descriptions.apply_facts(vacancy, facts, read)
            read["linkedin"] += 1

    def checked_one(vacancy: dict, facts: Optional[dict]) -> None:
        # an open LinkedIn posting's text, kept at once (task 0150)
        apply_fragment(vacancy, facts)
        keep(vacancy)

    with progress.stage(f"check that the unread vacancies are open "
                        f"({progress.number(len(asked))} unread)") as st:
        checked = availability.check(asked, minutes=minutes, recheck_hours=0,
                                     newest_first=True, keep_facts=True, on_done=checked_one)
        fragments = checked.pop("facts")
        changed = checked.pop("changed")
        for vid, facts in fragments.items():
            apply_fragment(vacancies[vid], facts)
        keep.flush()
        st.note = availability.note(checked)
    state["last_link_check"] = checked
    opened = [vacancies[vid] for vid, verdict in changed.items()
              if verdict.get("status") == "ok" and vid not in fragments] + waiting
    with progress.stage(f"fetch missing descriptions of the open ones "
                        f"({progress.number(len(opened) + read['linkedin'])})") as st:
        pages = enrich_descriptions.read(opened, on_done=keep)
        keep.flush()
        for key, value in pages.items():
            if isinstance(value, (int, float)) and key != "linkedin":
                read[key] = read.get(key, 0) + value
        st.note = _stats_note(read)
    state["last_description_enrich"] = read
    touched = {vid: vacancies[vid] for vid in [*changed, *(v["id"] for v in waiting)]}
    with progress.stage(f"rescore the base, with the new descriptions "
                        f"({progress.number(len(touched))} vacancies)"):
        rescore_all(touched, criteria, profile, companies)
    if ai_check_stage(vacancies, state):
        top = screened_subset(vacancies)
        with progress.stage(f"rescore the top, with the AI check ({progress.number(len(top))} vacancies)"):
            rescore_all(top, criteria, profile, companies)
    selection_id = _save_and_select(vacancies, companies, state, "rebuild")
    return {"new_vacancies": 0, "total_in_kb": len(vacancies), "selection_id": selection_id,
            "links": availability.note(checked), "descriptions": _stats_note(read),
            "waiting_for_ai": unscreened_count(vacancies),
            "collected": "nothing: the unread vacancies' pages only"}


def _run_mode(args, staged: Optional[dict]) -> dict:
    if args.ai and args.location_rejects:
        return run_reread_location_rejects(since=args.since)
    if args.ai:
        return run_ai(reread=args.reread, since=args.since)
    if args.links and args.read:
        return run_unread()
    if args.links:
        return run_links()
    if args.linkedin:
        return finish_linkedin(staged)
    if args.top:
        return run_top(check_contracts=not args.skip_contracts)
    if args.rest:
        return run_rest()
    if args.rescore:
        return run_rescore()
    if args.source:
        return run_source(args.source, check_contracts=not args.skip_contracts)
    return run_pipeline(check_contracts=not args.skip_contracts)


def main() -> None:
    import identity as identity_mod

    global AI_LIMIT, AI_READ_RUN
    AI_LIMIT = None

    parser = argparse.ArgumentParser(description="The full Work IDE research cycle")
    identity_mod.add_identity_arg(parser)
    parser.add_argument("--skip-contracts", action="store_true",
                        help="do not check the sources' live contracts before fetching "
                             "(when they were just checked with tools/source_contract.py)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--top", action="store_true",
                      help="the top vacancies first, in about an hour (see run_top)")
    mode.add_argument("--rest", action="store_true",
                      help="what the top run left: the whole base (see run_rest)")
    mode.add_argument("--linkedin", action="store_true",
                      help="LinkedIn alone, beside any other run: walked pair by pair without "
                           "holding the base, each pair merged when the base is free (see walk_linkedin)")
    mode.add_argument("--links", action="store_true",
                      help="only the links of the shortlist checked again (see run_links)")
    mode.add_argument("--ai", action="store_true",
                      help="only the AI check of what waits for it (see run_ai)")
    mode.add_argument("--rescore", action="store_true",
                      help="only the whole base rescored under the current criteria (see run_rescore)")
    mode.add_argument("--source", metavar="NAME",
                      help="one source fetched and processed as the top run processes what it "
                           "brought (see run_source, task 0148)")
    parser.add_argument("--staged", action="store_true",
                        help="with --linkedin: merge the pairs an earlier LinkedIn run read and did "
                             "not merge, without walking again (tasks 0135, 0153)")
    parser.add_argument("--read", action="store_true",
                        help="with --links: the vacancies left unread instead, checked open "
                             "and the open ones read (see run_unread, task 0129)")
    parser.add_argument("--reread", action="store_true",
                        help="with --ai: read again the answers given under another prompt or brief "
                             "(only when the owner asked for it, task 0103)")
    parser.add_argument("--location-rejects", action="store_true",
                        help="with --ai: the location rejects checked open and the open ones read "
                             "again (see run_reread_location_rejects; only when the owner asked "
                             "for it, task 0109)")
    parser.add_argument("--since", metavar="YYYY-MM-DD",
                        help="with --reread or --location-rejects: only the vacancies first seen "
                             "on or after that day")
    args = parser.parse_args()
    if args.reread and not args.ai:
        parser.error("--reread goes with --ai")
    if args.location_rejects and not args.ai:
        parser.error("--location-rejects goes with --ai")
    if args.location_rejects and args.reread:
        parser.error("--location-rejects and --reread are two different re-reads")
    if args.read and not args.links:
        parser.error("--read goes with --links")
    if args.staged and not args.linkedin:
        parser.error("--staged goes with --linkedin")
    if args.since and not (args.reread or args.location_rejects):
        parser.error("--since goes with --reread or --location-rejects")
    if args.since and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", args.since):
        parser.error("--since is a date, YYYY-MM-DD")
    AI_READ_RUN = bool(args.ai)
    prefix = identity_mod.activate_or_exit(args.identity)
    if identity_mod.skip_if_inactive(prefix):
        return

    # Mirrored into a file, so a run started by the agent or the app can be
    # followed from outside: tail -f data/identities/<prefix>/runs/pipeline_<time>.log
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    log_path = progress.open_log(common.DATA_DIR / "runs" / f"pipeline_{stamp}.log")
    started = time.monotonic()
    mode_name = ("top" if args.top else "rest" if args.rest else "linkedin" if args.linkedin
                 else "links" if args.links else "ai" if args.ai else "rescore" if args.rescore
                 else "source" if args.source else "full")
    # The queue task it runs under, on the first line: the worker follows the
    # logs of its own task only, and fails a task whose log stops short of
    # "pipeline finished" (tools/taskd.py, task 0088).
    own = os.environ.get(taskq.TASK_ENV) or ""
    tag = f" (queue task {own})" if own.isdigit() else ""
    progress.log(f"pipeline ({mode_name}) for '{common.ACTIVE_IDENTITY}' started{tag}; log: {log_path}")
    # Listed in the task queue like any other task (tools/taskq.py), whoever
    # started it; under the queue's worker it is that task already.
    kind = mode_name if mode_name in ("rest", "linkedin", "links", "ai", "rescore", "source") else "pipeline"
    with taskq.Registered(kind, common.ACTIVE_IDENTITY, log_path=log_path,
                          args={"mode": mode_name} if kind == "pipeline"
                          else {"source": args.source} if kind == "source" else None):
        try:
            staged = None
            if args.linkedin and args.staged:
                staged = staged_linkedin()
            elif args.linkedin:
                staged = walk_linkedin(log_path)
            # Marks the run as going in the database (the app's indicator), and
            # refuses to start while another run is alive — of any identity: the
            # base is shared. The LinkedIn run waits for it instead: its walk
            # is done, and what is left of its merge takes minutes.
            if args.linkedin and staged is None:
                result = {"collected": "nothing: this identity does not fetch LinkedIn"
                          if not args.staged else "nothing: no LinkedIn pairs wait for their merge"}
            else:
                try:
                    with contextlib.ExitStack() as held:
                        run = runstate.PipelineRun(log_path=log_path, wait=args.linkedin)
                        if args.linkedin:
                            with progress.stage("wait for the base"):
                                held.enter_context(run)
                        else:
                            held.enter_context(run)
                        result = _run_mode(args, staged)
                except Exception as exc:
                    # hours of fetching are kept on disk; say so where it is seen (task 0135)
                    if args.linkedin:
                        report_unmerged(exc)
                    raise
        except runstate.AlreadyRunningError as exc:
            progress.log(f"!! not started: {exc}")
            progress.close_log()
            sys.exit(2)
        finally:
            if AI_LIMIT is not None:
                ai_limit.record(AI_LIMIT)
                if AI_READ_RUN:
                    # the line the task queue looks for (tools/taskd.py): it puts the read back
                    progress.log(f"!! {ai_limit.mark(AI_LIMIT)}; the AI work of this run stopped there")
                else:
                    progress.log(f"!! the AI is not available ({AI_LIMIT.text[:200]}; until "
                                 f"{AI_LIMIT.when()}): the AI work of this run stopped there, the "
                                 f"rest ran without it; the AI read waits for the AI")
            progress.log(f"pipeline finished in {progress.duration(time.monotonic() - started)}")
            progress.close_log()
        print("Pipeline finished:")
        for k, v in result.items():
            print(f"  {k}: {v}")
        # Same idea as the feedback reminder below: what needs a repair is said in
        # the output, with the command that repairs it.
        statuses = result.get("source_contracts") or {}
        broken = [n for n, status in statuses.items() if status == "broken"]
        blocked = [n for n, status in statuses.items() if status == "blocked"]
        if broken:
            print(f"  sources answering differently than their fetchers expect: {', '.join(broken)}"
                  f" — repair with /source-doctor <source>")
        if blocked:
            print(f"  sources now refusing anonymous requests: {', '.join(blocked)}"
                  f" — tell the owner")
        # A reminder that lives in the output rather than in somebody's memory:
        # feedback left in the app is a bug report against the filter.
        import feedback

        pending = feedback.count()
        if pending["bugged"] or pending["rejected"]:
            print(f"  pending feedback: {pending['bugged']} wrong picks, "
                  f"{pending['rejected']} not for me — review with /feedback "
                  f"(python tools/feedback.py --identity {common.ACTIVE_IDENTITY} collect)")
        if AI_LIMIT is not None and AI_READ_RUN:
            print(f"  {ai_limit.mark(AI_LIMIT)}")
            print(f"  the AI check stopped; run again when the AI answers: "
                  f"the answers given are kept")
            sys.exit(ai_limit.EXIT_CODE)
        if AI_LIMIT is not None:
            print(f"  the AI is not available (until {AI_LIMIT.when()}): what this run did not read "
                  f"waits in \"not processed with AI\"; the AI read is queued and waits for it")
        if args.ai and result.get("waiting_for_ai"):
            # A failure the task list shows; the next run reads them again.
            sys.exit(1)


if __name__ == "__main__":
    main()
