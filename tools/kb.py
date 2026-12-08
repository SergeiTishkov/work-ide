"""
The knowledge base: vacancies and companies.

They live in SQLite (see tools/db.py). This file also holds the CLI for what
the agent records by hand — a salary estimate, a company's reputation — and
for looking at the base without opening the database.

An important invariant: re-fetching a vacancy must NEVER erase what was
learned about it after the fetch — the page read for its description, the
link check, the application channels, a salary estimate entered by hand. See
merge_vacancy.
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402
import db  # noqa: E402
import score  # noqa: E402

def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# --- Loading and saving ----------------------------------------------------
#
# Every function starts with require_identity(). That is rule zero implemented
# in code: without an active identity, any touch of the data must fail with a
# comprehensible explanation rather than "NoneType has no attribute 'exists'".
# Formally activate_identity() runs earlier anyway — but these functions are
# the front door to the data, and checking here is cheaper than one day writing
# one person's verdicts into another person's rows.

def load_vacancies(ids=None, tick=None) -> dict:
    """The whole base, or only the vacancies named in `ids` (db.load_vacancies)."""
    common.require_identity()
    return db.load_vacancies(ids, tick=tick)


def count_vacancies() -> int:
    common.require_identity()
    return db.count_vacancies()


def save_vacancies(vacancies: dict, tick=None) -> None:
    common.require_identity()
    db.save_vacancies(vacancies, tick=tick)


def load_companies() -> dict:
    common.require_identity()
    return db.load_companies()


def save_companies(companies: dict) -> None:
    common.require_identity()
    db.save_companies(companies)


# --- Merging vacancies -----------------------------------------------------

# What is learned about a vacancy after it was fetched, by the pipeline's own
# later stages (link_check, enrich_descriptions, apply_channels) or by the
# agent (`set-salary-estimate`). A source never sends these, so a re-fetch
# rebuilding the record from the source must carry them over.
LEARNED_KEYS = ("link_check", "description_fetch", "apply_channels", "external_signals")

# Facts a source may send empty while a later stage filled them in: a LinkedIn
# card has no description and no salary, and the page read for it had both.
# Kept when the source sends nothing; the source wins when it says something.
FILLED_LATER_KEYS = ("description_text", "salary_raw", "workplace_type")


def merge_vacancy(kb: dict, normalized: dict, computed: dict) -> str:
    """Inserts or updates a vacancy in the kb (a dict keyed by id). Returns
    "new" or "updated".

    An update takes what the source says now and keeps what was learned
    since the first fetch (LEARNED_KEYS, FILLED_LATER_KEYS). Until 2026-10-05
    it kept only `external_signals`: every re-fetch of a LinkedIn card threw
    away the description read from its page, so the shortlist was scored
    blind again and the page was read again on the next run."""
    vid = normalized["id"]
    ts = now_iso()
    existing = kb.get(vid)

    if existing is None:
        kb[vid] = {
            **normalized,
            "first_seen": ts,
            "last_seen": ts,
            "fetched_at": ts,
            "computed": computed,
            "external_signals": {},
        }
        return "new"

    record = {
        **normalized,
        "first_seen": existing.get("first_seen", ts),
        "last_seen": ts,
        "fetched_at": ts,
        "computed": computed,
    }
    for key in LEARNED_KEYS:
        if key in existing:
            record[key] = existing[key]
    # The person's answer, loaded for this run: a re-fetched copy they
    # answered stays the canonical one (mark_duplicates).
    if existing.get("_feedback"):
        record["_feedback"] = existing["_feedback"]
    for key in FILLED_LATER_KEYS:
        if not record.get(key) and existing.get(key):
            record[key] = existing[key]
    # The longer text is the page read later; a card carries a snippet.
    if len(existing.get("description_text") or "") > len(record.get("description_text") or ""):
        record["description_text"] = existing["description_text"]
    # Merged, not replaced: the card saying "contract" and the page adding
    # "part-time" are both still true (the rule enrich_descriptions follows).
    if existing.get("employment_types") or record.get("employment_types"):
        import normalize

        record["employment_types"] = normalize.employment_types(
            list(existing.get("employment_types") or [])
            + list(record.get("employment_types") or []))
    # Every search that ever served it: a later run with fewer queries, or a
    # shorter date window, must not make a query look as if it found nothing.
    if existing.get("found_by") or record.get("found_by"):
        record["found_by"] = list(dict.fromkeys(
            list(existing.get("found_by") or []) + list(record.get("found_by") or [])))
    record.setdefault("external_signals", {})
    kb[vid] = record
    return "updated"


# The facts whose presence makes one copy of a posting better filled than
# another (mark_duplicates).
FILLED_FACTS = ("salary_raw", "employment_types", "workplace_type", "posted_at",
                "apply_url", "company_url", "location_raw", "tags")


def _filled(record: dict, paid: frozenset = frozenset()) -> tuple:
    """How well a copy is filled, best first when sorted: a free board before
    a paid one (`paid`, the catalogue's paid boards), the person's own answer
    on it, a text long enough to have been read, the facts it has, the length
    of its text, the earliest seen. Nothing the scoring or the model made of
    it."""
    text = len(record.get("description_text") or "")
    return (
        record.get("source") in paid,
        not record.get("_feedback"),
        text < score.TEXT_READ_MIN_CHARS,
        -sum(1 for key in FILLED_FACTS if record.get(key)),
        -text,
        record.get("first_seen") or "",
    )


def mark_duplicates(vacancies: dict, tick=None) -> int:
    """Marks near-duplicates — the same vacancy posted twice. Observed in
    practice: We Work Remotely sometimes returns one post under two different
    URLs, and LinkedIn posts one job once for each country. Records count as
    duplicates only on an EXACT match of the normalised (company, title) pair.
    The canonical record is a free board's copy when there is one, then the
    best-filled copy (_filled); the rest get a
    top-level "duplicate_of" field and drop out of the report, the description
    fetch, the link check and the AI read: only the canonical is worked on.
    A canonical with no text reads its group's (borrow_group_texts, and the
    description fetch reads a copy's page for it; task 0166).

    The owner, 2026-10-24 (task 0096): "pick the best-filled one and work
    with it alone, whatever happens: a rescore, the AI, a stretch". Until then
    the best score chose, and the work on a copy moved the choice: a copy kept
    as a stretch lost 4 points, its twin became canonical, was read, and was
    refused; neither showed (Deel, Doit, 2026-10-21). Copies hardly differ in
    reach: of 918 groups with two read copies, 849 had the same location
    verdict, and the other 69 differed in the location field only.

    The owner, 2026-11-20 (task 0130): a free board's copy is the canonical
    one ahead of everything else, the person's answer included. A paid board
    (`paid: true` in the catalogue) takes no application without payment;
    the owner applies through the free board or finds the company's own page
    from it. Measured that day, SHARP: 21 groups had a paid canonical copy
    and a free twin (19 on We Work Remotely, 2 on RemoteOK; the free copies
    on LinkedIn, 4dayweek, Working Nomads, Remotive, an ATS board, an RSS
    board); none of the 21 was answered.
    A paid copy the person answered loses to a free twin: the free copy shows
    without the answer.

    Note: fuzzy title comparison is deliberately NOT used. On real data it
    produced serious false positives — "Software Engineer - Manchester" and
    "Software Engineer - Newcastle" (one company hiring for one role across
    several cities), or
    "(Native Danish) Support Consultant" / "(Native Finnish) Support
    Consultant" (separate vacancies for separate languages) matched at >90% and
    were wrongly collapsed into one, hiding genuinely different open positions
    from the owner. Hiding a real vacancy is far worse than occasionally
    showing a harmless exact repeat, so the threshold is deliberately strict.

    Recomputed from scratch on every run: otherwise, once a duplicate stopped
    appearing in a source's results, the mark would stay forever."""
    for v in vacancies.values():
        v.pop("duplicate_of", None)

    by_key: dict = {}
    for vid, v in vacancies.items():
        key = (
            common.normalize_company_name(v.get("company")),
            common.normalize_for_matching(v.get("title")),
        )
        by_key.setdefault(key, []).append(vid)
        if tick is not None:        # a progress.Progress over the vacancies (task 0155)
            tick()

    paid = frozenset(common.paid_sources())
    marked = 0
    for ids in by_key.values():
        if len(ids) < 2:
            continue
        ids.sort(key=lambda vid: (_filled(vacancies[vid], paid), vid))
        canonical = ids[0]
        for vid in ids[1:]:
            vacancies[vid]["duplicate_of"] = canonical
            marked += 1
    return marked


def screened_ids() -> frozenset:
    """The vacancies the screening model answered for any identity: their
    text is not changed by borrow_group_texts (task 0166)."""
    with db.session() as conn:
        return frozenset(row[0] for row in conn.execute("SELECT DISTINCT vacancy_id FROM ai_screens"))


def borrow_group_texts(vacancies: dict, answered: frozenset = frozenset()) -> list:
    """A kept copy with no text to read takes the longest text of its
    near-duplicate group; returns the ids of those that took one. Run after
    mark_duplicates. The owner, 2026-12-08 (task 0166): "'no description'
    has to be checked on every vacancy of the group".

    Measured that day, SHARP: in 93 groups the kept copy had no text of
    TEXT_READ_MIN_CHARS and another copy had one; 88 of the 93 were
    rejected, 43 only for what the text would say ("no description yet",
    "never states this is remote"). The kept copy was mostly LinkedIn (its
    page not read), the copy with the text mostly We Work Remotely: the free
    board is kept before the text (task 0130). A group is one posting: in
    400 sampled groups with two texts, 361 matched at 0.9 or more.

    The text goes into the kept copy's own `description_text`, with
    `description_from` ({id, source, url} of the copy) to say whose it is;
    a short text of its own is kept as `description_text_own`. So every
    reader of the text (the scorer, the model, the card) takes it. Not for
    a vacancy in `answered` (screened_ids): a new text sends it to the
    model again, which waits for the owner's yes (task 0103)."""
    copies: dict = {}
    for vid, v in vacancies.items():
        if v.get("duplicate_of"):
            copies.setdefault(v["duplicate_of"], []).append(vid)
    took = []
    for canonical, group in copies.items():
        record = vacancies.get(canonical)
        if record is None or canonical in answered:
            continue
        donor = (record.get("description_from") or {}).get("id")
        own = record.get("description_text") or ""
        if len(own) >= score.TEXT_READ_MIN_CHARS and not donor:
            continue
        best = max(group, key=lambda vid: (len(vacancies[vid].get("description_text") or ""), vid))
        text = vacancies[best].get("description_text") or ""
        if len(text) < score.TEXT_READ_MIN_CHARS or (best == donor and text == own):
            continue
        if own and not donor:
            record["description_text_own"] = own
        record["description_text"] = text
        record["description_from"] = {"id": best, "source": vacancies[best].get("source"),
                                      "url": vacancies[best].get("url")}
        took.append(canonical)
    return took


def build_companies_from_vacancies(vacancies: dict, previous_companies: Optional[dict] = None,
                                   tick=None) -> dict:
    """companies.json is a view derived from vacancies.json, plus per-company
    notes entered by hand. It is rebuilt whole on every run so that the
    counters (vacancy_ids, signals) can never drift away from the real state of
    the vacancy database. first_seen and notes are carried over from the
    previous version so that history is not lost."""
    companies: dict = {}
    for slug, old in (previous_companies or {}).items():
        carried = {
            "name": old.get("name", slug),
            "first_seen": old.get("first_seen"),
            "last_seen": old.get("last_seen"),
            "vacancy_ids": [],
            "signals": {
                "legacy_enterprise_hits": 0,
                "eor_or_contractor_mentioned": False,
                "worldwide_remote_seen": False,
            },
            "notes": old.get("notes", ""),
        }
        # Reputation is gathered by the agent by hand — expensive, requiring web
        # search — so it is carried over like notes and first_seen. Otherwise it
        # would be lost on every rebuild of companies.json.
        if old.get("reputation"):
            carried["reputation"] = old["reputation"]
        if old.get("intel"):
            carried["intel"] = old["intel"]
        companies[slug] = carried
    for v in vacancies.values():
        upsert_company(companies, v.get("company", "Unknown"), v)
        if tick is not None:        # a progress.Progress over the vacancies (task 0155)
            tick()
    return companies


def upsert_company(companies: dict, company_name: str, vacancy: dict) -> None:
    slug = common.normalize_company_name(company_name)
    ts = now_iso()
    entry = companies.get(slug)
    computed = vacancy.get("computed", {})
    breakdown = computed.get("score_breakdown", {})

    eor_hits = breakdown.get("remote_location_fit", {}).get("eor_or_contractor_hits", [])
    worldwide_hits = breakdown.get("remote_location_fit", {}).get("worldwide_remote_hits", [])
    legacy_hits = breakdown.get("legacy_enterprise_signal", {}).get("hits", [])

    if entry is None:
        entry = {
            "name": company_name,
            "first_seen": ts,
            "last_seen": ts,
            "vacancy_ids": [],
            "signals": {
                "legacy_enterprise_hits": 0,
                "eor_or_contractor_mentioned": False,
                "worldwide_remote_seen": False,
            },
            "notes": "",
        }
        companies[slug] = entry

    entry["last_seen"] = ts
    if vacancy["id"] not in entry["vacancy_ids"]:
        entry["vacancy_ids"].append(vacancy["id"])
    entry["signals"]["legacy_enterprise_hits"] = max(
        entry["signals"]["legacy_enterprise_hits"], len(legacy_hits)
    )
    entry["signals"]["eor_or_contractor_mentioned"] = (
        entry["signals"]["eor_or_contractor_mentioned"] or bool(eor_hits)
    )
    entry["signals"]["worldwide_remote_seen"] = (
        entry["signals"]["worldwide_remote_seen"] or bool(worldwide_hits)
    )


# --- CLI --------------------------------------------------------------

def cmd_stats(_args) -> None:
    vacancies = load_vacancies()
    if not vacancies:
        print("The knowledge base is empty. Run tools/pipeline.py.")
        return
    by_class = {}
    for v in vacancies.values():
        cls = (v.get("computed") or {}).get("classification", "not scored for this identity yet")
        by_class[cls] = by_class.get(cls, 0) + 1
    print(f"Vacancies in the database: {len(vacancies)}")
    for cls, n in sorted(by_class.items(), key=lambda kv: -kv[1]):
        print(f"  {cls}: {n}")
    review = sum(1 for v in vacancies.values() if v.get("computed", {}).get("needs_manual_review"))
    print(f"  needing manual review: {review}")
    dupes = sum(1 for v in vacancies.values() if v.get("duplicate_of"))
    print(f"  near-duplicates (hidden from the report): {dupes}")
    dead = sum(1 for v in vacancies.values() if v.get("link_check", {}).get("status") == "dead")
    print(f"  dead links (hidden from the report): {dead}")


def cmd_list(args) -> None:
    vacancies = load_vacancies()
    items = [v for v in vacancies.values() if not v.get("duplicate_of") or args.include_duplicates]
    if args.classification:
        items = [v for v in items if v.get("computed", {}).get("classification") == args.classification]
    items.sort(key=lambda v: -v.get("computed", {}).get("score", 0))
    for v in items[: args.limit]:
        c = v.get("computed", {})
        print(f"[{c.get('score'):>3}] {c.get('classification'):14} {v['company'][:30]:30} | {v['title'][:60]}")
        print(f"       id={v['id']} url={v['url']}")


def cmd_show(args) -> None:
    vacancies = load_vacancies()
    v = vacancies.get(args.id)
    if not v:
        print(f"No vacancy with id={args.id}.")
        sys.exit(1)
    import json

    print(json.dumps(v, ensure_ascii=False, indent=2))


def cmd_set_salary_estimate(args) -> None:
    """Records a pay range found by hand (on Glassdoor, say) for a vacancy that
    states no salary itself. Confirmed explicitly by the owner (2026-07-30):
    such an estimate earns a small plus — less than a rate stated in the
    vacancy itself, more than no data at all. Stored in
    vacancy.external_signals, which takes part in scoring rather than only
    being displayed."""
    vacancies = load_vacancies()
    v = vacancies.get(args.id)
    if not v:
        print(f"No vacancy with id={args.id}.")
        sys.exit(1)

    v.setdefault("external_signals", {})
    v["external_signals"]["salary_estimate"] = {
        "low": args.low,
        "high": args.high,
        "period": args.period,
        "source": args.source,
        "note": args.note or "",
    }

    # Rescore immediately, so the change is visible at once rather than after
    # the next tools/pipeline.py run.
    criteria = score.load_criteria()
    profile = score.load_profile()
    vacancy_view = {k: val for k, val in v.items() if k != "computed"}
    v["computed"] = score.score_vacancy(vacancy_view, criteria, profile)
    save_vacancies(vacancies)
    print(
        f"OK: {args.id} -> external salary estimate "
        f"{args.low}-{args.high}/{args.period} (source: {args.source}). "
        f"New score: {v['computed']['score']} ({v['computed']['classification']})"
    )


def cmd_set_company_reputation(args) -> None:
    """Records employer reputation found by the agent on external sites
    (Glassdoor, Indeed, Trustpilot). Stored at COMPANY level, so it applies to
    all of that company's vacancies at once.

    Those sites cannot be scraped by script — they answer 403 behind bot
    protection — so the agent finds the data by ordinary web search and enters
    it here, on the same principle as `set-salary-estimate`."""
    companies = load_companies()
    slug = common.normalize_company_name(args.company)
    entry = companies.get(slug)
    if entry is None:
        matches = [s for s in companies if args.company.lower().replace(" ", "-") in s]
        hint = f" Similar: {', '.join(matches[:5])}" if matches else ""
        print(f"Company '{args.company}' (slug={slug}) is not in the database.{hint}")
        sys.exit(1)

    reputation = {
        "overall_rating": args.rating,
        "work_life_balance": args.wlb,
        "source": args.source,
        # HOW the numbers were obtained. An important distinction that surfaced
        # from the owner's question (2026-07-31): "source: Glassdoor" reads as
        # "the agent opened the Glassdoor page and looked", whereas in fact
        # Glassdoor answers 403 to any script and the numbers come from SEARCH
        # RESULT SNIPPETS. That is second-hand: if a snippet is stale, or the
        # search engine pulled the number out of a different context, the agent
        # will not notice. Data must be honest about its own reliability.
        #   web_search  - from search results; the primary source was NOT opened
        #   direct      - the primary source page was actually read
        #   owner       - the owner said so personally
        "retrieval": args.retrieval,
        "review_count": args.reviews,
        "red_flags": [f.strip() for f in (args.red_flags or "").split(",") if f.strip()],
        "notes": args.notes or "",
        "checked_at": now_iso(),
    }
    entry["reputation"] = reputation
    save_companies(companies)

    # Rescore every vacancy of this company at once, so the effect is visible
    # immediately rather than after the next pipeline.py run.
    vacancies = load_vacancies()
    criteria = score.load_criteria()
    profile = score.load_profile()
    updated = 0
    for vid in entry.get("vacancy_ids", []):
        v = vacancies.get(vid)
        if not v:
            continue
        vacancy_view = {k: val for k, val in v.items() if k != "computed"}
        vacancy_view["_company_reputation"] = reputation
        v["computed"] = score.score_vacancy(vacancy_view, criteria, profile)
        updated += 1
    save_vacancies(vacancies)

    print(
        f"OK: {entry['name']} -> rating={args.rating} wlb={args.wlb} "
        f"(source: {args.source}). Vacancies rescored: {updated}"
    )


def attach_company_reputation(vacancies: dict, companies: dict) -> None:
    """Pushes company reputation into each of its vacancies before scoring.
    Called by the pipeline: reputation lives at company level, while score is
    computed per vacancy."""
    by_slug = {}
    for slug, entry in companies.items():
        payload = {}
        if entry.get("reputation"):
            payload["reputation"] = entry["reputation"]
        if entry.get("intel"):
            payload["intel"] = entry["intel"]
        if payload:
            by_slug[slug] = payload
    for v in vacancies.values():
        payload = by_slug.get(common.normalize_company_name(v.get("company")), {})
        if payload.get("reputation"):
            v["_company_reputation"] = payload["reputation"]
        else:
            v.pop("_company_reputation", None)
        if payload.get("intel"):
            v["_company_intel"] = payload["intel"]
        else:
            v.pop("_company_intel", None)


# The shortlist classes from best to worst; `dump --min-class` takes a cut.
SHORTLIST_ORDER = ("hot_lead", "worth_a_look", "long_shot")


def cmd_dump(args) -> None:
    """Full records, descriptions included, as YAML — what the checklist pass
    (RUNBOOK step 1.5) reads. It used to open the JSON file directly; the base
    is a database now, and this is the readable way into it."""
    import yaml

    vacancies = load_vacancies()
    if args.id:
        chosen = [vacancies[i] for i in args.id if i in vacancies]
    else:
        wanted = SHORTLIST_ORDER[:SHORTLIST_ORDER.index(args.min_class) + 1]
        chosen = [
            v for v in vacancies.values()
            if (v.get("computed") or {}).get("classification") in wanted
            and not v.get("duplicate_of")
            and (v.get("link_check") or {}).get("status") != "dead"
        ]
        chosen.sort(key=lambda v: -(v.get("computed") or {}).get("score", 0))
    records = []
    for v in chosen:
        c = v.get("computed") or {}
        records.append({
            "id": v["id"], "title": v.get("title"), "company": v.get("company"),
            "url": v.get("url"), "source": v.get("source"),
            "location_raw": v.get("location_raw"),
            "classification": c.get("classification"), "score": c.get("score"),
            "needs_manual_review": c.get("needs_manual_review"),
            "dealbreakers": c.get("dealbreakers") or [],
            "description_text": v.get("description_text") or "",
        })
    sys.stdout.reconfigure(encoding="utf-8")
    print(yaml.safe_dump(records, allow_unicode=True, sort_keys=False, width=100))


def cmd_refresh_views(_args) -> None:
    import selections

    count = selections.refresh_views(load_vacancies())
    print(f"OK: rendered the display rows of {count} vacancies again, in every "
          "language of the app. No selection was recorded.")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Manage the Work IDE knowledge base")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("stats", help="Summary statistics for the knowledge base"
                   ).set_defaults(func=cmd_stats)

    sub.add_parser(
        "refresh-views",
        help="Render the app's rows again (all languages) without a new selection",
    ).set_defaults(func=cmd_refresh_views)

    p_list = sub.add_parser("list", help="List vacancies, sorted by score")
    p_list.add_argument("--classification", default=None, choices=[
        "hot_lead", "worth_a_look", "long_shot", "low_priority", "rejected"
    ])
    p_list.add_argument("--limit", type=int, default=20)
    p_list.add_argument("--include-duplicates", action="store_true",
                        help="Do not hide records marked as duplicates")
    p_list.set_defaults(func=cmd_list)

    p_dump = sub.add_parser(
        "dump", help="Shortlist records with full descriptions, as YAML (the checklist pass)")
    p_dump.add_argument("--min-class", choices=SHORTLIST_ORDER, default="long_shot",
                        help="Include this class and everything above it")
    p_dump.add_argument("--id", action="append", default=None,
                        help="Dump these vacancies instead (repeatable)")
    p_dump.set_defaults(func=cmd_dump)

    p_show = sub.add_parser("show", help="The full vacancy record, by id")
    p_show.add_argument("--id", required=True)
    p_show.set_defaults(func=cmd_show)

    p_salary = sub.add_parser(
        "set-salary-estimate",
        help="Record a pay range found by hand (e.g. on Glassdoor) for a vacancy "
             "that states no rate",
    )
    p_salary.add_argument("--id", required=True)
    p_salary.add_argument("--low", type=float, required=True)
    p_salary.add_argument("--high", type=float, required=True)
    p_salary.add_argument("--period", choices=["year", "month", "hour"], default="year")
    p_salary.add_argument("--source", required=True, help="For example: Glassdoor")
    p_salary.add_argument("--note", default=None)
    p_salary.set_defaults(func=cmd_set_salary_estimate)

    p_rep = sub.add_parser(
        "set-company-reputation",
        help="Record company reputation from external sources (Glassdoor etc.)",
    )
    p_rep.add_argument("--company", required=True,
                       help="Company name as it appears in the database")
    p_rep.add_argument("--rating", type=float, default=None,
                       help="Overall rating, 1..5")
    p_rep.add_argument("--wlb", type=float, default=None, help="Work-life balance 1..5")
    p_rep.add_argument("--source", required=True,
                       help="Primary source of the data, for example: Glassdoor")
    p_rep.add_argument(
        "--retrieval",
        choices=["web_search", "direct", "owner"],
        default="web_search",
        help="HOW the numbers were obtained: web_search — from search results "
             "(the primary source was not opened, so the data is second-hand); "
             "direct — the page was actually read; owner — the owner said so",
    )
    p_rep.add_argument("--reviews", type=int, default=None,
                       help="Number of reviews")
    p_rep.add_argument("--red-flags", default=None,
                       help="Comma-separated: layoffs,toxic,...")
    p_rep.add_argument("--notes", default=None)
    p_rep.set_defaults(func=cmd_set_company_reputation)

    return p


def main(argv: Optional[list] = None) -> None:
    import identity as identity_mod

    parser = build_parser()
    identity_mod.add_identity_arg(parser)
    args = parser.parse_args(argv)
    identity_mod.activate_or_exit(getattr(args, "identity", None))
    args.func(args)


if __name__ == "__main__":
    main()
