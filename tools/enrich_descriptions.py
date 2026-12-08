"""
Fetching the description for shortlist vacancies that arrived without one.

WHAT WAS BROKEN
---------------
LinkedIn's search page returns cards, and a card has no description — only
title, company and location. The fetcher enriches a capped number of them per
run (`fetch_linkedin.MAX_ENRICH`), because each description is a separate
request. Everything it does not reach keeps an empty `description_text`.

Measured 2026-08-11 over a base of 13605: **1023 cards had no description, and
251 of them were sitting in the head of the shortlist.** Every gate that reads
the text — residency, citizenship, language, industry, role complexity — was
deciding those 251 blind, on a title and a handful of tags.

That is not a small inaccuracy. The first such vacancy read by hand that day
was titled "Software Developer (Angular, .NET (C#), SQL Server stack)
PART-TIME/Remote" — an exact match for what this identity looks for, sitting in
worth_a_look at 32 because there was no text to score. Its description, once
fetched, said: "Must be US Citizen. Must be eligible to work on U.S. government
contracts." The citizenship gate would have rejected it instantly. It never saw
the words.

Both failure directions are in that one vacancy: a bullseye that scored low for
lack of text, and a hard dealbreaker that survived for the same reason.

WHY A SEPARATE STEP RATHER THAN A BIGGER CAP IN THE FETCHER
-----------------------------------------------------------
The fetcher enriches what it has just collected, guessing from the title which
cards are worth a request. This step knows something the fetcher cannot: which
cards actually reached the shortlist after full scoring. That is a far better
signal than a title, and it costs requests only for vacancies a person may
really read.

Attempts are recorded whether or not they succeed, so a page that returns
nothing is not re-fetched on every run. Same principle as link_check and
company_intel: the cache keeps the request count down.
"""
from __future__ import annotations

import html as _html
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402
import fetch_linkedin  # noqa: E402
import report  # noqa: E402

# The classes worth spending a request on: the listed ones
# (report.LISTED_CLASSES).
#
# `remote_unconfirmed` was added 2026-09-08, and its absence was the single
# largest hole in this step. That class holds more vacancies than every
# confident tier put together — 1334 against 119 — and it exists precisely
# because NOBODY SAID whether the work is remote. Reading the description is
# the one thing that could settle it, and it was the one thing never done: of
# Reed's 222 records, five had any text at all.
#
# `engagement_unconfirmed` joined 2026-09-13 for the same reason: a search for
# part-time work parks there everything nobody called part-time, and the
# vacancy page — LinkedIn's "Employment type", a schema.org employmentType —
# is where that is most often settled.
#
# `ai_unscreened` (task 0078) holds what the scripts put in the classes above
# until the model reads it; the model reads the description.
#
# `never_say_never` (task 0124): listed, so read like the rest; it comes last
# in the score order.
HEAD_CLASSES = report.LISTED_CLASSES

# No limit on how many pages a run reads (the owner, 2026-12-09, task 0168).
# Until then a run read at most 300 of the shortlist (DEFAULT_LIMIT) and 1000
# of the vacancies waiting on their stack (WANTED_LIMIT); the top run 300 and
# 200, shared out over LinkedIn's 189 pairs. Measured 2026-12-09, SHARP: of
# the LinkedIn vacancies first seen on 2026-12-07 and 08, 33 803 of 34 077
# refused had no text, 12 649 of them refused on their unread stack alone
# (`description_wanted`), and 437 of 440 in remote_unconfirmed had none.
# Since the LinkedIn walk reads a day a run (2026-12-08), a run brings a
# day's vacancies, not a week's.
#
# The second list (wanted_worklist): vacancies refused only because nobody
# had read their stack (score.STACK_UNREAD, `description_wanted`). Found
# 2026-10-01: 238 developer titles in a single run were refused on a stack no
# one had seen; they are not in the shortlist, so the first list never
# reaches them. Newest first.

# Days before an unsuccessful attempt is worth repeating. A page that gave
# nothing today usually gives nothing tomorrow; a month later it may have
# changed or been reposted.
RETRY_AFTER_DAYS = 30

# Days before a request that FAILED is made again: an HTTP error or no
# answer says nothing about the page. Measured 2026-11-24 (task 0144): two
# LinkedIn pages read at 01:39 gave nothing while LinkedIn answered 429 to the
# requests around them; read at midday, one gave 11 563 characters. Kept as
# "tried" for 30 days, they reached the CV with no description.
RETRY_FAILED_AFTER_DAYS = 1

# The answers that mean the page is gone, not that the request failed.
DEAD_ANSWERS = ("HTTP 404", "HTTP 410")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _attempted_recently(record: dict, days: int = RETRY_AFTER_DAYS) -> bool:
    attempt = record.get("description_fetch") or {}
    stamp = attempt.get("attempted_at")
    if attempt.get("failed"):
        days = min(days, RETRY_FAILED_AFTER_DAYS)
    if not stamp:
        return False
    try:
        when = datetime.fromisoformat(stamp)
    except ValueError:
        return False
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - when).days < days


# Which sources have a page worth reading, and who reads it.
#
# A source absent from here is not enriched at all — deliberately. Sending a
# LinkedIn parser at a Reed page finds nothing, returns empty, and RECORDS AN
# ATTEMPT, so the vacancy is marked as tried and never looked at again. Silence
# of that kind is the expensive kind.
#
# Measured 2026-09-08:
#   linkedin      a full page reader, plus salary, closure and TELECOMMUTE
#   reed          schema.org JobPosting: 2935 characters of description
#   contractoruk  the detail page repeats the card's summary; nothing to gain
#   outside_ir35  no structured data, no fuller text
# Measured 2026-09-13:
#   remoterocketship  schema.org JobPosting with the full text and
#                     employmentType; the card holds a two-line summary
# Measured 2026-10-01:
#   devitjobs     a single-page app, the page is an empty shell; the detail
#                 API its own front end calls has the full text (_devitjobs_facts)
#   4dayweek      the description is behind a paid "Pro" wall
#   jobs_ch       detail links of the search API answer 404
# Measured 2026-11-24 (task 0144):
#   4dayweek      the site changed: /remote-job/<slug> answers 308 to
#                 /job/<slug>, which serves the whole text to an anonymous GET
#                 under "About the role"; no JobPosting markup (_4dayweek_facts)
READABLE_SOURCES = ("linkedin", "reed", "remoterocketship", "devitjobs", "4dayweek")

_DEVITJOBS_URL = r"https://(devitjobs\.(?:com|uk))/jobs/([0-9a-f]{24})$"

# Between two detail requests to devitjobs: hundreds a run go to one server.
DEVITJOBS_PAUSE_SECONDS = 0.5

# Between two vacancy pages of a source whose reader does not pause itself.
# LinkedIn's had none: harmless at a hundred pages a run, not at the thousand
# a full walk of its search brings (2026-10-03). The same pause as its fetcher.
READ_PAUSE_SECONDS = {"linkedin": fetch_linkedin.PAUSE_SECONDS}


def _json_ld_facts(url: str, timeout: int) -> dict:
    """The same four facts, from schema.org markup rather than a site's HTML.

    Generic on purpose: any board that publishes a JobPosting can be added to
    READABLE_SOURCES without another parser.
    """
    import json as _json
    import re as _re

    import requests

    facts = {"description": "", "workplace_type": None,
             "salary_raw": None, "closed": False, "employment_types": []}
    try:
        resp = requests.get(url, headers={"User-Agent": common.USER_AGENT},
                            timeout=timeout)
        resp.raise_for_status()
    except Exception as error:  # noqa: BLE001
        facts["failed"] = fetch_linkedin.request_failure(error)
        return facts

    body = resp.text
    for block in _re.findall(
            r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', body, _re.S):
        try:
            data = _json.loads(block)
        except Exception:  # noqa: BLE001
            continue
        for node in (data if isinstance(data, list) else [data]):
            if not isinstance(node, dict) or "JobPosting" not in str(node.get("@type")):
                continue
            description = _re.sub(r"<[^>]+>", " ", str(node.get("description") or ""))
            description = " ".join(_html.unescape(description).split())
            if description and len(description) > len(facts["description"]):
                facts["description"] = description
            if node.get("jobLocationType") == "TELECOMMUTE":
                facts["workplace_type"] = "remote"
            # "PART_TIME", ["FULL_TIME", "CONTRACTOR"] — schema.org allows both
            # a string and a list; normalize reads either.
            if node.get("employmentType") and not facts["employment_types"]:
                import normalize

                facts["employment_types"] = normalize.employment_types(
                    node.get("employmentType"))
            base = node.get("baseSalary")
            if isinstance(base, dict) and not facts["salary_raw"]:
                value = base.get("value")
                if isinstance(value, dict):
                    low = value.get("minValue") or value.get("value")
                    if low is not None:
                        high = value.get("maxValue")
                        amount = f"{low}-{high}" if high and high != low else f"{low}"
                        facts["salary_raw"] = " ".join(
                            str(part) for part in
                            (base.get("currency"), amount, value.get("unitText"))
                            if part)
    return facts


def _devitjobs_facts(url: str, timeout: int) -> dict:
    """The facts of a devitjobs vacancy, from the detail API (/api/job/<id>)
    its own front end calls: the list the fetcher reads ("jobsLight") has no
    text, and the page is a shell that JavaScript fills in.

    The text is the description plus the requirement and responsibility
    lists, which the board keeps in fields of their own — that is where the
    stack usually is. `workplace` is the employer's own structured answer;
    only "remote" is taken, as everywhere in this step."""
    import re as _re
    import time

    import requests

    facts = {"description": "", "workplace_type": None,
             "salary_raw": None, "closed": False, "employment_types": []}
    match = _re.match(_DEVITJOBS_URL, url or "")
    if not match:
        return facts
    host, job_id = match.groups()
    time.sleep(DEVITJOBS_PAUSE_SECONDS)
    resp = requests.get(f"https://{host}/api/job/{job_id}",
                        headers={"User-Agent": common.USER_AGENT}, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    parts = [
        ("", data.get("description")),
        ("Requirements: ", data.get("requirementsMustTextArea")),
        ("Nice to have: ", data.get("requirementsNiceTextArea")),
        ("Responsibilities: ", data.get("responsibilitiesTextArea")),
    ]
    text = "\n\n".join(label + common.strip_html(str(value)).strip()
                       for label, value in parts if str(value or "").strip())
    facts["description"] = text
    if str(data.get("workplace") or "").lower() == "remote":
        facts["workplace_type"] = "remote"
    if data.get("jobType"):
        import normalize

        facts["employment_types"] = normalize.employment_types(data.get("jobType"))
    facts["closed"] = bool(data.get("isDisabledOrOutdated") or data.get("isPaused"))
    return facts


# The "About the role" block of a 4dayweek page: its <section> holds the
# heading and an <article class="prose ..."> with the text.
_4DAYWEEK_ROLE_RE = re.compile(
    r'<section[^>]*aria-labelledby="job-role-heading"[^>]*>.*?<article[^>]*>(.*?)</article>',
    re.S)


def _4dayweek_facts(url: str, timeout: int) -> dict:
    """The description of a 4dayweek vacancy, from its page (task 0144).
    The page states no workplace or engagement in markup: the card's own
    fields already carry them."""
    import requests

    facts = {"description": "", "workplace_type": None,
             "salary_raw": None, "closed": False, "employment_types": []}
    try:
        resp = requests.get(url, headers={"User-Agent": common.USER_AGENT}, timeout=timeout)
        resp.raise_for_status()
    except Exception as error:  # noqa: BLE001
        facts["failed"] = fetch_linkedin.request_failure(error)
        return facts
    return {**facts, **page_facts_4dayweek(resp.text)}


def page_facts_4dayweek(body: str) -> dict:
    """What a 4dayweek page's HTML states, with no request."""
    match = _4DAYWEEK_ROLE_RE.search(body or "")
    return {"description": common.strip_html(match.group(1)) if match else ""}


def _reader_for(source: str):
    """The right page reader for a source, or None if there is none."""
    if source == "devitjobs":
        return _devitjobs_facts
    if source == "4dayweek":
        return _4dayweek_facts
    if source == "linkedin":
        return fetch_linkedin.fetch_page_facts
    if source in READABLE_SOURCES:
        return _json_ld_facts
    return None


def _group_copies(vacancies: dict) -> dict:
    """{kept copy's id: [its near-duplicates' ids]} (kb.mark_duplicates)."""
    copies: dict = {}
    for key, record in vacancies.items():
        if record.get("duplicate_of"):
            copies.setdefault(record["duplicate_of"], []).append(key)
    return copies


def _page_to_read(key: str, vacancies: dict, copies: dict) -> Optional[str]:
    """The page to read for a kept copy: its own, else one of its group's
    copies (task 0166: the owner, 2026-12-08, "'no description' has to be
    checked on every vacancy of the group"); kb.borrow_group_texts then
    gives the copy's text to the kept one. Measured that day, SHARP: in 38
    groups with no text anywhere the kept copy's board had no reader and a
    copy's had. None when no page of the group can be read now.

    No reader, no request: sending the wrong parser at a page wastes a
    request AND marks the vacancy as tried, which is worse than leaving it
    alone. See READABLE_SOURCES."""
    for candidate in [key] + sorted(copies.get(key, ())):
        record = vacancies[candidate]
        if (record.get("url") and record.get("source") in READABLE_SOURCES
                and not _attempted_recently(record)):
            return candidate
    return None


def worklist(vacancies: dict, classes=HEAD_CLASSES, limit: Optional[int] = None,
             need_employment_types: bool = False) -> list:
    """Shortlist vacancies with no description and no recent attempt; for a
    kept copy whose own page cannot be read, a copy's (_page_to_read).

    With `need_employment_types`, also those that HAVE a description but no
    stated engagement. A search that asks about hours (an `engagement_fit`
    block) needs the page for that fact alone: the first part-time run held 73
    LinkedIn vacancies in remote_unconfirmed, 69 of them with a description
    fetched at collection time and 47 with no employment type — the one thing
    the page would have settled.

    Ordered by score, highest first: a run cut off, or a limit given, leaves
    the vacancies a person is least likely to reach.
    """
    todo = []
    copies = _group_copies(vacancies)
    for key, record in vacancies.items():
        if record.get("duplicate_of"):
            continue
        has_text = bool((record.get("description_text") or "").strip())
        wants_type = need_employment_types and not record.get("employment_types")
        if has_text and not wants_type:
            continue
        computed = record.get("computed") or {}
        if computed.get("classification") not in classes:
            continue
        # The engagement is the kept copy's own fact: only its page. A
        # missing text is the group's: a copy's page gives it too.
        page = _page_to_read(key, vacancies, copies if not has_text else {})
        if page is not None:
            todo.append((computed.get("score") or 0, page))
    todo.sort(reverse=True)
    keys = [key for _, key in todo]
    return keys[:limit] if limit else keys


def wanted_worklist(vacancies: dict, limit: Optional[int] = None) -> list:
    """Vacancies whose verdict waits on their description (score.STACK_UNREAD),
    newest first. No limit given (None or 0): all of them."""
    todo = []
    copies = _group_copies(vacancies)
    for key, record in vacancies.items():
        if record.get("duplicate_of"):
            continue
        if not (record.get("computed") or {}).get("description_wanted"):
            continue
        if (record.get("description_text") or "").strip():
            continue
        page = _page_to_read(key, vacancies, copies)
        if page is not None:
            todo.append((str(record.get("first_seen") or ""), page))
    todo.sort(reverse=True)
    keys = [key for _, key in todo]
    return keys[:limit] if limit else keys


def enrich(vacancies: dict, classes=HEAD_CLASSES, limit: Optional[int] = None,
           need_employment_types: bool = False,
           wanted_limit: Optional[int] = None, wanted: bool = True,
           on_done: Optional[Callable[[dict], None]] = None) -> dict:
    """Fetches the missing descriptions: the shortlist's (worklist), then,
    with `wanted`, the vacancies waiting on their stack (wanted_worklist).
    A limit of None or 0 is no limit (task 0168). Mutates `vacancies` in
    place; `on_done` is told of each record read (task 0150).

    Never raises: a description is an improvement, and failing to get one must
    not stop a research cycle. One vacancy failing must not stop the rest
    either — the same reasoning as one source failing in the pipeline.
    """
    import progress

    stats = new_stats()
    keys = list(worklist(vacancies, classes, limit, need_employment_types))
    head = set(keys)
    stacks = ([key for key in wanted_worklist(vacancies, wanted_limit) if key not in head]
              if wanted else [])
    stats["unread_stack"] = len(stacks)
    keys += stacks
    tick = progress.Progress(len(keys), "descriptions")
    for key in keys:
        tick()
        read_one(vacancies[key], stats)
        if on_done is not None:
            on_done(vacancies[key])
    return stats


def read_one(record: dict, stats: dict) -> None:
    """Reads one vacancy's page with its source's reader and keeps what it
    states (apply_facts). Never raises."""
    stats["considered"] += 1
    facts = {"description": "", "workplace_type": None,
             "salary_raw": None, "closed": False}
    reader = _reader_for(record.get("source"))
    try:
        if reader is not None:
            facts = reader(record.get("read_url") or record["url"],
                           common.DEFAULT_TIMEOUT)
    except Exception as error:  # noqa: BLE001 — one page must not stop the rest
        stats["errors"] += 1
        facts = {**facts, "failed": fetch_linkedin.request_failure(error)}
    if reader is not None and READ_PAUSE_SECONDS.get(record.get("source")):
        time.sleep(READ_PAUSE_SECONDS[record["source"]])
    apply_facts(record, facts, stats)


def apply_facts(record: dict, facts: dict, stats: dict) -> None:
    """Keeps what a vacancy's page states: the description, the declared
    workplace, the employment types, a salary, the closed marker. `stats`
    counts them as enrich() does."""
    text = facts.get("description") or ""
    record["description_fetch"] = {
        "attempted_at": _now(),
        "chars": len(text),
    }
    # A 404 or 410 is the page's answer, not a failure: the link is dead
    # (CLAUDE.md §5). Measured 2026-11-24 (task 0144): a LinkedIn page that
    # answered 404 had "No longer accepting applications" in its guest API.
    dead = facts.get("failed") in DEAD_ANSWERS
    # any other failure is tried again after RETRY_FAILED_AFTER_DAYS
    if facts.get("failed") and not dead:
        record["description_fetch"]["failed"] = facts["failed"]
    if text.strip():
        record["description_text"] = text
        stats["fetched"] += 1
    else:
        stats["empty"] += 1

    # The employer's own declaration, where there is one. Only ever set to
    # "remote": silence is not evidence of onsite, and the scoring has a
    # class of its own for "nobody said".
    if facts.get("workplace_type"):
        record["workplace_type"] = facts["workplace_type"]
        stats["declared_remote"] += 1
    # The engagement as the page states it. Merged rather than replaced: a
    # board's card may already have said "contract", and the page adding
    # "part-time" does not make the first statement untrue.
    if facts.get("employment_types"):
        import normalize

        record["employment_types"] = normalize.employment_types(
            list(record.get("employment_types") or []) + list(facts["employment_types"]))
        stats["employment_type_found"] = stats.get("employment_type_found", 0) + 1
    # A salary stated in the vacancy is the highest level of trust there
    # is (CLAUDE.md §5) and it was being discarded on every LinkedIn card.
    if facts.get("salary_raw") and not record.get("salary_raw"):
        record["salary_raw"] = facts["salary_raw"]
        stats["salary_found"] += 1
    # A posting that no longer accepts applications is not a candidate.
    # Recorded through link_check, which the report already filters on —
    # the same treatment as a 404, and for the same reason: there is
    # nothing on the other end of the link. Found by the owner 2026-08-11,
    # leading the shortlist at 65.
    if facts.get("closed") or dead:
        record["link_check"] = {
            "status": "dead",
            "reason": f"the page answers {facts['failed']}" if dead else "no longer accepting applications",
            "checked_at": _now(),
        }
        stats["closed"] += 1


def new_stats() -> dict:
    return {"considered": 0, "fetched": 0, "empty": 0, "errors": 0,
            "closed": 0, "declared_remote": 0, "salary_found": 0}


def read(records: list, on_done: Optional[Callable[[dict], None]] = None) -> dict:
    """Reads the pages of the given vacancies, those whose source has a
    reader (READABLE_SOURCES), with no worklist and no limit: the caller
    chose them (pipeline.py --links --read, task 0129)."""
    import progress

    stats = new_stats()
    todo = [r for r in records if r.get("url") and _reader_for(r.get("source")) is not None]
    tick = progress.Progress(len(todo), "descriptions")
    for record in todo:
        tick()
        read_one(record, stats)
        if on_done is not None:
            on_done(record)
    return stats


# What a page read can change on a vacancy (apply_facts).
PAGE_FIELDS = ("description_text", "description_fetch", "workplace_type",
               "employment_types", "salary_raw", "link_check")


def read_now(vacancy_id: str) -> Optional[dict]:
    """Reads one vacancy's page now and writes what it states into the base
    (task 0144: a CV asked for a vacancy with no description reads its page
    before refusing it). Returns the record as read, None when the base has
    no such vacancy. Never raises on the page; a source with no reader is
    left as it is."""
    import db

    record = db.load_vacancy(vacancy_id)
    if not record or not record.get("url") or _reader_for(record.get("source")) is None:
        return record
    before = {field: record.get(field) for field in PAGE_FIELDS}
    read_one(record, new_stats())
    changed = {field: record[field] for field in PAGE_FIELDS
               if field in record and record[field] != before[field]}
    if changed:
        # into the row as it is now: a run beside this one keeps what it wrote
        with db.session() as conn:
            row = conn.execute("SELECT data FROM vacancies WHERE id = ?", (vacancy_id,)).fetchone()
            if row:
                data = json.loads(row[0])
                data.update(changed)
                conn.execute("UPDATE vacancies SET data = ? WHERE id = ?", (db.dumps(data), vacancy_id))
    return record


def coverage(vacancies: dict, classes=HEAD_CLASSES) -> dict:
    """How much of the shortlist is still being scored blind."""
    total = blind = 0
    for record in vacancies.values():
        if record.get("duplicate_of"):
            continue
        if (record.get("computed") or {}).get("classification") not in classes:
            continue
        total += 1
        if not (record.get("description_text") or "").strip():
            blind += 1
    return {"in_shortlist": total, "without_description": blind}


def main() -> None:
    import argparse

    import identity as identity_mod
    import kb

    parser = argparse.ArgumentParser(
        description="Fetch descriptions for shortlist vacancies that arrived without one")
    identity_mod.add_identity_arg(parser)
    parser.add_argument("--limit", type=int, default=0, help="at most this many pages (0: all)")
    parser.add_argument("--coverage", action="store_true",
                        help="Only report how many are scored blind, fetch nothing")
    args = parser.parse_args()
    identity_mod.activate_or_exit(args.identity)

    vacancies = kb.load_vacancies()
    if args.coverage:
        stats = coverage(vacancies)
        print("In the shortlist: %d, of them without a description: %d"
              % (stats["in_shortlist"], stats["without_description"]))
        return

    stats = enrich(vacancies, limit=args.limit, wanted_limit=args.limit)
    kb.save_vacancies(vacancies)
    print("Considered %(considered)d, fetched %(fetched)d, "
          "came back empty %(empty)d, errors %(errors)d" % stats)
    print("Rescore to apply them: python tools/pipeline.py --identity "
          + common.ACTIVE_IDENTITY)


if __name__ == "__main__":
    main()
