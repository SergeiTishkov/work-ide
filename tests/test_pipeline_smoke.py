"""
A smoke test of the full pipeline WITHOUT network: every fetcher is replaced by
a fake function with data prepared in advance. What is checked is that the whole
fetch -> normalize -> score -> merge -> rescore -> companies -> selection
cycle runs from end to end, does not fall over on one broken source, and really
does list what passed.
"""
import json

import re

import pytest

import common
import kb
import pipeline


def fake_ok_source(records):
    def _fetch():
        return records, None

    return _fetch


def fake_crashing_source():
    def _fetch():
        raise RuntimeError("simulated network failure")

    return _fetch


def _disable_real_link_check(monkeypatch):
    """The pipeline smoke test has to work WITHOUT network — link_check.py makes
    real HTTP requests, so in tests it is replaced with a no-op."""
    import link_check

    def fake_check_links(vacancies, **kwargs):
        return {
            "checked": 0,
            "dead": 0,
            "ok": 0,
            "unknown": 0,
            "skipped_recent_or_duplicate": len(vacancies),
        }

    monkeypatch.setattr(link_check, "check_links", fake_check_links)


def test_full_pipeline_smoke(isolated_data_dir, monkeypatch):
    _disable_real_link_check(monkeypatch)
    good_records = [
        {
            "source": "arbeitnow",
            "external_id": "job-1",
            "title": "Senior .NET Developer - Legacy Insurance Platform",
            "company": "Old Reliable Insurance Co",
            "url": "https://example.com/jobs/1",
            "location_raw": "Remote - Anywhere",
            "remote": True,
            "tags": ["dotnet", "legacy"],
            "description_html": "<p>Maintain legacy ASP.NET WebForms system. Contractor via Deel, part-time, flexible hours, no on-call.</p>",
            "posted_at_epoch": 1700000000,
            "salary_raw": "$65/hour",
        },
        {
            "source": "arbeitnow",
            "external_id": "job-2",
            "title": "Junior Crypto Web3 Rockstar Ninja",
            "company": "Hypergrowth Startup Inc",
            "url": "https://example.com/jobs/2",
            "location_raw": "On-site required",
            "remote": False,
            "tags": ["crypto", "web3"],
            "description_html": "<p>Fast-paced startup, wear many hats, move fast, on-call rotation 24/7.</p>",
            "posted_at_epoch": 1700000000,
            "salary_raw": None,
        },
        {
            # a record without required fields — normalize should discard it
            "source": "arbeitnow",
            "title": "",
            "company": "",
            "url": "",
        },
    ]

    monkeypatch.setattr(pipeline, "FETCHERS", {
        "arbeitnow": fake_ok_source(good_records),
        "remoteok": fake_ok_source([]),
        "weworkremotely": fake_crashing_source(),  # simulate a source that died
        "hn_whoishiring": fake_ok_source([]),
    })

    result = pipeline.run_pipeline()

    assert result["new_vacancies"] == 2
    assert result["total_in_kb"] == 2

    vacancies = kb.load_vacancies()
    assert len(vacancies) == 2
    scores = {v["title"]: v["computed"]["classification"] for v in vacancies.values()}
    legacy_title = "Senior .NET Developer - Legacy Insurance Platform"
    startup_title = "Junior Crypto Web3 Rockstar Ninja"
    # The fixture has no CV, so the AI check cannot run: the scripts' top
    # vacancy waits for it instead of reaching the top (task 0078).
    assert scores[legacy_title] == "ai_unscreened"
    by_title = {v["title"]: v for v in vacancies.values()}
    assert by_title[legacy_title]["computed"]["script_class"] in ("hot_lead", "worth_a_look")
    assert scores[startup_title] == "rejected"  # on-site required = hard dealbreaker

    state = common.load_json(common.STATE_PATH, default={})
    assert state["run_count"] == 1
    assert state["sources"]["weworkremotely"]["last_error"] is not None
    assert state["sources"]["weworkremotely"]["consecutive_failures"] == 1
    assert state["sources"]["arbeitnow"]["consecutive_failures"] == 0

    # What the app lists: the run's selection holds the vacancy that passed.
    assert _listed_titles(result["selection_id"]) == {legacy_title}

    companies = kb.load_companies()
    assert any(c["name"] == "Old Reliable Insurance Co" for c in companies.values())


def _listed_titles(selection_id: int) -> set:
    """The titles a selection lists — what the app shows for that run."""
    import db

    with db.session() as conn:
        rows = conn.execute(
            "SELECT DISTINCT json_extract(v.data, '$.title') FROM selection_items s "
            "JOIN vacancies v ON v.id = s.vacancy_id "
            "WHERE s.selection_id = ?", (selection_id,)).fetchall()
    return {row[0] for row in rows}


def test_pipeline_is_idempotent_and_preserves_manual_status(isolated_data_dir, monkeypatch):
    _disable_real_link_check(monkeypatch)
    record = [{
        "source": "arbeitnow",
        "external_id": "job-1",
        "title": "Senior .NET Developer",
        "company": "Acme Corp",
        "url": "https://example.com/jobs/1",
        "location_raw": "Remote - Anywhere",
        "remote": True,
        "tags": [],
        "description_html": "Legacy enterprise system maintenance, contractor, Deel.",
        "posted_at_epoch": 1700000000,
        "salary_raw": None,
    }]
    monkeypatch.setattr(pipeline, "FETCHERS", {
        "arbeitnow": fake_ok_source(record),
        "remoteok": fake_ok_source([]),
        "weworkremotely": fake_ok_source([]),
        "hn_whoishiring": fake_ok_source([]),
    })

    pipeline.run_pipeline()
    vacancies = kb.load_vacancies()
    vid = list(vacancies.keys())[0]
    vacancies[vid]["external_signals"]["salary_estimate"] = {
        "low": 60000, "high": 80000, "period": "year", "source": "Glassdoor"}
    kb.save_vacancies(vacancies)
    import db

    with db.session() as conn:     # the person's answer, written by the app
        conn.execute("UPDATE vacancy_identity SET feedback_status = 'applied', "
                     "feedback_at = '2026-07-30T10:00:00+00:00' "
                     "WHERE identity_id = ? AND vacancy_id = ?", (db.identity(), vid))

    # a second run with the same data must not create duplicates and must not
    # lose what was recorded about the vacancy in between
    result2 = pipeline.run_pipeline()
    assert result2["new_vacancies"] == 0
    assert result2["updated_vacancies"] == 1
    assert result2["total_in_kb"] == 1

    v = kb.load_vacancies()[vid]
    assert v["external_signals"]["salary_estimate"]["source"] == "Glassdoor"
    with db.session() as conn:
        assert conn.execute("SELECT feedback_status FROM vacancy_identity "
                            "WHERE identity_id = ? AND vacancy_id = ?",
                            (db.identity(), vid)).fetchone()[0] == "applied"


def test_ingest_manual_merges_into_same_kb_and_selects_again(isolated_data_dir, monkeypatch):
    _disable_real_link_check(monkeypatch)
    import ingest_manual

    monkeypatch.setattr(pipeline, "FETCHERS", {
        "arbeitnow": fake_ok_source([]),
        "remoteok": fake_ok_source([]),
        "weworkremotely": fake_ok_source([]),
        "hn_whoishiring": fake_ok_source([]),
    })
    pipeline.run_pipeline()  # the database is empty, but state and a selection are created

    manual_records = [{
        "title": "Legacy VB.NET Maintenance Engineer",
        "company": "Big Slow Bank",
        "url": "https://www.linkedin.com/jobs/view/999",
        "location_raw": "Remote worldwide",
        "remote": True,
        "description_text": (
            "Maintain legacy VB.NET banking system, C# ASP.NET SQL Server. "
            "Contractor, 1099, part-time."
        ),
        "tags": ["linkedin"],
        "salary_raw": "$70/hour",
    }]

    result = ingest_manual.ingest(manual_records, source_name="linkedin")
    assert result["new_vacancies"] == 1

    vacancies = kb.load_vacancies()
    assert len(vacancies) == 1
    v = list(vacancies.values())[0]
    assert v["source"] == "linkedin"
    assert v["computed"]["classification"] == "ai_unscreened"
    assert v["computed"]["script_class"] in ("hot_lead", "worth_a_look")

    assert _listed_titles(result["selection_id"]) == {"Legacy VB.NET Maintenance Engineer"}


def test_company_enrichment_runs_for_the_shortlist(isolated_data_dir, monkeypatch):
    """Audit 2026-08-04: company_intel was written, documented and mentioned in
    the report — and called from nowhere. Of 1083 companies, 22 had a known age,
    and all of them got there through manual runs. Meanwhile the trait
    "mature company, 10+ years" is written into ideal_company_traits outright:
    the system was asking for what it did not collect."""
    import company_intel
    import pipeline

    called = {}

    def fake_enrich(companies, only_names=None, **kwargs):
        called["names"] = set(only_names or [])
        return {"checked": len(called["names"]), "found": 0, "skipped": 0}

    monkeypatch.setattr(company_intel, "enrich_companies", fake_enrich)
    monkeypatch.setattr(pipeline.link_check, "check_links", lambda *_a, **_k: {})
    # Scoring is not exercised here: it would overwrite the manually set
    # classifications, and this test is precisely about WHOSE companies get enriched.
    monkeypatch.setattr(pipeline, "rescore_all", lambda *_a, **_k: None)

    vacancies = {
        "a": {"id": "a", "company": "Shortlisted Co", "title": "Senior C# Developer",
              "url": "https://example.com/a", "source": "test",
              "computed": {"classification": "worth_a_look", "score": 40,
                           "score_breakdown": {}, "dealbreakers": [],
                           "needs_manual_review": False}},
        "b": {"id": "b", "company": "Rejected Co", "title": "Chef",
              "url": "https://example.com/b", "source": "test",
              "computed": {"classification": "rejected", "score": 0,
                           "score_breakdown": {}, "dealbreakers": ["role: no"],
                           "needs_manual_review": False}},
    }
    pipeline.finalize(vacancies, {}, {})

    assert called["names"] == {"Shortlisted Co"}, (
        "only the visible part of the shortlist is enriched: the rest are filtered "
        "out anyway, and an external API does not deserve hundreds of pointless requests"
    )


def test_the_reputation_worklist_drops_a_company_once_it_has_a_result(tmp_path, monkeypatch):
    """The worklist for looking by hand (tools/reputation.py): the shortlist's
    companies with no result. Since 2026-10-17 the pipeline no longer records
    it; a lookup is the app's button (tools/reputation_lookup.py)."""
    import reputation

    vacancies = {
        "a": {"company": "Newco", "computed": {"classification": "hot_lead"}},
    }
    companies = {"newco": {"name": "Newco"}}

    todo = reputation.worklist(vacancies, companies)
    assert [item["company"] for item in todo] == ["Newco"]

    stats = reputation.coverage(vacancies, companies)
    assert stats == {"companies": 1, "found": 0, "insufficient": 0, "unchecked": 1}

    assert reputation.mark_insufficient(companies, "Newco", "Glassdoor")
    assert reputation.coverage(vacancies, companies)["insufficient"] == 1
    assert reputation.worklist(vacancies, companies) == [], (
        "once the result is recorded the company has to leave the worklist — "
        "otherwise every run searches again for reviews that do not exist"
    )


def test_a_source_closed_for_the_identity_is_not_fetched(monkeypatch):
    monkeypatch.setattr(pipeline, "FETCHERS", {"arbeitnow": object(), "contractoruk": object(),
                                               "reed": object()})
    sources_cfg = [{"name": "arbeitnow"}, {"name": "contractoruk"},
                   {"name": "reed", "enabled": False}, {"name": "manual", "kind": "manual_ingest"},
                   {"name": "no_fetcher"}]
    criteria = {"closed_sources": {"contractoruk": "applying is blocked",
                                   "devitjobs.uk": "a website, not a source"}}
    assert [s["name"] for s in pipeline.fetched_sources(sources_cfg, criteria)] == ["arbeitnow"]
    assert [s["name"] for s in pipeline.fetched_sources(sources_cfg, {})] == ["arbeitnow", "contractoruk"]


def test_linkedin_is_asked_for_the_days_since_the_last_collection_both_included():
    from datetime import datetime, timedelta, timezone

    now = datetime(2026, 10, 17, 12, tzinfo=timezone.utc)
    local = lambda days_ago, hour: (  # noqa: E731 — a local time `days_ago` days back
        datetime.combine(now.astimezone().date() - timedelta(days=days_ago),
                         datetime.min.time()).replace(hour=hour).astimezone().isoformat())
    base = {"v1": {"source": "linkedin"}}
    full = pipeline.LINKEDIN_FULL_DAYS

    # never collected, or the base holds no LinkedIn vacancy: the full window
    assert pipeline.linkedin_window({}, base, now) == full
    assert pipeline.linkedin_window({"linkedin_covered_to": local(1, 14)}, {"v1": {"source": "reed"}}, now) == full
    # collected today: today; yesterday afternoon: yesterday and today
    assert pipeline.linkedin_window({"linkedin_covered_to": local(0, 1)}, base, now) == 1
    assert pipeline.linkedin_window({"linkedin_covered_to": local(1, 14)}, base, now) == 2
    assert pipeline.linkedin_window({"linkedin_covered_to": local(1, 23)}, base, now) == 2
    # the last full run, four days back, as last_success: five days
    state = {"sources": {"linkedin": {"last_success": local(4, 6)}}}
    assert pipeline.linkedin_window(state, base, now) == 5
    # longer ago than the full window: the full window, a week
    assert full == 7
    assert pipeline.linkedin_window({"linkedin_covered_to": local(40, 6)}, base, now) == full

    # a fetch that went through moves the coverage and leaves no gap
    before = pipeline.linkedin_covered_to(state)
    state["sources"]["linkedin"]["last_success"] = now.isoformat()
    pipeline.note_linkedin_window(state, now, before)
    assert state["linkedin_covered_to"] == now.isoformat()
    assert state["linkedin_gap"] is False
    # a failed fetch keeps the old coverage (not last_success): the next run
    # asks for those days again
    failed = {"sources": {"linkedin": {"consecutive_failures": 1, "last_success": now.isoformat()}}}
    pipeline.note_linkedin_window(failed, now, local(3, 6))
    assert failed["linkedin_covered_to"] == local(3, 6)
    assert failed["linkedin_gap"] is True
    assert pipeline.linkedin_window(failed, base, now) == 4
    assert "the fetch failed" in pipeline.collected_text(failed, 4)
    # the LinkedIn run asks the base whether it holds LinkedIn, not for the base
    assert pipeline.linkedin_window_of(failed, True, now) == 4
    assert pipeline.linkedin_window_of(failed, False, now) == full


def test_each_linkedin_pair_is_asked_for_the_days_since_its_own_read_oldest_first():
    """Task 0153: coverage per pair; a pair without one has the single
    coverage of the runs before, so the first pair-by-pair run asks no pair
    for more days than the run before it would have."""
    from datetime import datetime, timezone

    now = datetime(2026, 12, 7, 12, tzinfo=timezone.utc)
    state = {"linkedin_covered_to": "2026-12-04T12:00:00+00:00"}
    pipeline.note_pair_covered(state, "C#", "Spain", "2026-12-06T12:00:00+00:00")
    pipeline.note_pair_covered(state, "C#", "France", "2026-12-07T01:00:00+00:00")
    order = pipeline.linkedin_pairs_in_order(state, ["C#"], ["France", "Spain", "Israel"], True, now)
    assert order == [("C#", "Israel", 4), ("C#", "Spain", 2), ("C#", "France", 1)]
    assert pipeline.linkedin_pairs_in_order({}, ["C#"], ["France", "Spain"], True, now) ==         [("C#", "France", 7), ("C#", "Spain", 7)], "never read: the full window, the configured order"
    assert pipeline.linkedin_pairs_in_order(state, ["C#"], ["Spain"], False, now) == [("C#", "Spain", 7)],         "no LinkedIn vacancy in the base: the full window"


def test_the_top_subset_is_the_top_classes_and_what_this_run_brought():
    vacancies = {
        "hot": {"computed": {"classification": "hot_lead"}},
        "unconfirmed_old": {"computed": {"classification": "remote_unconfirmed"}},
        "unconfirmed_new": {"computed": {"classification": "remote_unconfirmed"}},
        "rejected": {"computed": {"classification": "rejected"}},
    }
    assert set(pipeline.top_subset(vacancies)) == {"hot"}
    assert set(pipeline.top_subset(vacancies, {"unconfirmed_new"})) == {"hot", "unconfirmed_new"}
    assert pipeline.top_subset(vacancies)["hot"] is vacancies["hot"], "the records are shared"


def test_the_top_run_end_to_end(isolated_data_dir, monkeypatch):
    import apply_channels
    import company_intel
    import enrich_descriptions

    asked = {}

    def linkedin(**params):
        asked.update(params)
        return [], None

    record = {
        "source": "arbeitnow", "external_id": "job-1",
        "title": "Senior .NET Developer", "company": "Old Reliable Insurance Co",
        "url": "https://example.com/jobs/1", "location_raw": "Remote - Anywhere", "remote": True,
        "tags": ["dotnet"], "description_html": "<p>C# and .NET, fully remote, contractor via Deel.</p>",
        "posted_at_epoch": 1700000000,
    }
    monkeypatch.setattr(pipeline, "FETCHERS", {"arbeitnow": fake_ok_source([record]), "linkedin": linkedin})
    monkeypatch.setattr(pipeline, "load_sources_config",
                        lambda: [{"name": "arbeitnow"}, {"name": "linkedin", "params": {"posted_within_days": 7}}])
    described = {}

    def fake_enrich(vacancies, **kwargs):
        described["ids"] = set(vacancies)
        described["limits"] = (kwargs.get("limit"), kwargs.get("wanted_limit"))
        return {"considered": 0}

    checked = {}

    def fake_links(vacancies, **kwargs):
        checked["ids"] = set(vacancies)
        return {"checked": 0}

    monkeypatch.setattr(enrich_descriptions, "enrich", fake_enrich)
    monkeypatch.setattr(pipeline.link_check, "check_links", fake_links)
    monkeypatch.setattr(apply_channels, "collect", lambda *_a, **_k: {"considered": 0})
    monkeypatch.setattr(company_intel, "enrich_companies", lambda *_a, **_k: {"checked": 0})

    result = pipeline.run_top()

    assert asked == {}, "LinkedIn is its own run (--linkedin), beside the top run"
    assert "LinkedIn is not in this run" in result["collected"]
    assert result["new_vacancies"] == 1
    (vid,) = kb.load_vacancies()
    assert described["ids"] == {vid} and described["limits"] == (None, None), "no page budget (task 0168)"
    state = common.load_json(common.STATE_PATH, default={})
    assert state["last_run_stats"]["mode"] == "top"
    assert state["last_top_run_at"]
    assert "linkedin_covered_to" not in state, "the top run leaves LinkedIn's window alone"
    assert state["last_run_stats"]["linkedin_days"] is None
    assert "error" in state["last_ai_screen"], "no model in tests: the AI check is skipped, the run goes on"
    assert _listed_titles(result["selection_id"]) == {"Senior .NET Developer"}


def _linkedin_card(n):
    return {"source": "linkedin", "external_id": f"https://www.linkedin.com/jobs/view/{n}",
            "title": "Senior .NET Developer", "company": f"Company {n}",
            "url": f"https://www.linkedin.com/jobs/view/{n}", "location_raw": "United Kingdom",
            "remote": None, "tags": ["market:United Kingdom"], "description_text": "",
            "posted_at": "2026-10-19"}


def _quiet_top(monkeypatch):
    import apply_channels
    import company_intel
    import enrich_descriptions

    seen = {}

    def fake_enrich(vacancies, **kwargs):
        seen["described"] = set(vacancies)
        return {"considered": 0}
    monkeypatch.setattr(enrich_descriptions, "enrich", fake_enrich)
    monkeypatch.setattr(pipeline.link_check, "check_links", lambda *_a, **_k: {"checked": 0})
    monkeypatch.setattr(apply_channels, "collect", lambda *_a, **_k: {"considered": 0})
    monkeypatch.setattr(company_intel, "enrich_companies", lambda *_a, **_k: {"checked": 0})
    return seen


_PAIRS_CONFIG = [{"name": "linkedin", "params": {"keywords": [".NET"],
                                                  "locations": ["United Kingdom", "Germany"]}}]


def _walk_of(cards, walks, check=None):
    """fetch_linkedin.walk_pairs, with the cards of each country given."""
    from datetime import datetime, timezone

    def fake(pairs, on_pair, **_kwargs):
        walks.append(list(pairs))
        for keyword, location, days in pairs:
            if check:
                check(keyword, location)
            failed = cards[location] is None
            on_pair(keyword, location, [_linkedin_card(n) for n in cards[location] or []],
                    {"started_at": datetime.now(timezone.utc).isoformat(), "days": days, "failed": failed,
                     "errors": [f"{keyword}/{location}: HTTPError"] if failed else []})
        return f"queries {len(pairs)}"
    return fake


def test_the_linkedin_run_merges_each_pair_as_it_is_read(isolated_data_dir, monkeypatch):
    """Task 0153 (the owner, 2026-12-07): read a pair, save it, move its
    coverage, process it; the whole-base steps wait for the end of the walk."""
    import db
    import fetch_linkedin
    import runstate

    def check(_keyword, location):
        # the walk holds LinkedIn, not the base: another run may hold the base
        assert runstate.LinkedInFetch(wait=False).path.exists()
        assert runstate.current() is None
        if location == "Germany":
            assert len(kb.load_vacancies()) == 1, "the pair read before is in the base already"

    walks = []
    monkeypatch.setattr(fetch_linkedin, "walk_pairs", _walk_of({"United Kingdom": [1], "Germany": [2]},
                                                               walks, check))
    monkeypatch.setattr(pipeline, "load_sources_config", lambda: _PAIRS_CONFIG)
    seen = _quiet_top(monkeypatch)

    walked = pipeline.walk_linkedin()
    assert walks == [[(".NET", "United Kingdom", 7), (".NET", "Germany", 7)]], \
        "no collection known: the full window"
    # each merge is in the run's event log (task 0158)
    import linkedin_watch
    events = linkedin_watch.read_events(linkedin_watch.newest_log(common.DATA_DIR / "runs"))
    merges = [e for e in events if e["kind"] == "merge"]
    assert [(e["entries"], e["new"], e["covered"]) for e in merges] == [(1, 1, 1), (1, 1, 1)]
    assert len(seen["described"]) == 1, "a pair's merge reads the pages of its own vacancies"
    state = common.load_json(common.STATE_PATH, default={})
    assert set(state["linkedin_pairs"]) == {".NET @ United Kingdom", ".NET @ Germany"}
    assert not pipeline.linkedin_pending_path().exists()
    assert not runstate.LinkedInFetch(wait=False).path.exists(), "LinkedIn is free again"

    seen.clear()
    with runstate.PipelineRun(wait=True):
        result = pipeline.finish_linkedin(walked)
    assert "described" not in seen, "the end of the walk does not read pages again"
    assert result["new_vacancies"] == 2 and len(kb.load_vacancies()) == 2
    assert "2 pairs" in result["collected"] and "2 covered" in result["collected"]
    state = common.load_json(common.STATE_PATH, default={})
    assert state["last_linkedin_stats"]["pairs_covered"] == 2
    with db.session() as conn:
        assert conn.execute("SELECT kind FROM selections").fetchall() == [("rebuild",)], \
            "a rebuild: the top run's vacancies stay fresh, LinkedIn's new ones too"

    # the next run asks each pair for the days since its own read, both included
    walks.clear()
    monkeypatch.setattr(fetch_linkedin, "walk_pairs", _walk_of({"United Kingdom": [1], "Germany": [2]}, walks))
    pipeline.walk_linkedin()
    assert [days for _k, _l, days in walks[0]] == [1, 1]


# The LinkedIn run's stages with no count of their own: the app shows them a
# moving bar (task 0155). A stage added to the run lands in neither list and
# fails the test below until it says how far it is.
_STAGES_WITHOUT_A_COUNT = {
    "wait for the base": "a wait for another run: no count to go by",
    "AI brief": "one call to the model",
}
# Faked in the test; their real loops count (link_check, apply_channels).
_STAGES_FAKED_HERE = {"check links of the top", "find direct application channels"}


def test_every_stage_of_the_linkedin_run_says_how_far_it_is(isolated_data_dir, monkeypatch):
    """The owner, 2026-12-07 (task 0155): a bar on every LinkedIn step, and
    on every LinkedIn step added later. The app draws it from a progress
    line with a percentage under the stage."""
    import fetch_linkedin
    import progress
    import runstate

    lines = []
    monkeypatch.setattr(progress, "log", lines.append)
    monkeypatch.setattr(fetch_linkedin, "walk_pairs", _walk_of({"United Kingdom": [1], "Germany": [2]}, []))
    monkeypatch.setattr(pipeline, "load_sources_config", lambda: _PAIRS_CONFIG)
    _quiet_top(monkeypatch)
    walked = pipeline.walk_linkedin()
    with runstate.PipelineRun(wait=True):
        pipeline.finish_linkedin(walked)

    counted, stage = {}, None
    for line in lines:
        if line.startswith(">> "):
            stage = re.sub(r" \(.*$", "", line[3:])
            counted[stage] = False
        elif line.startswith(("ok ", "!! ")):
            stage = None
        elif stage and re.search(r"\(\d{1,3}%\)", line):
            counted[stage] = True
    assert "fetch LinkedIn" in counted and "save the knowledge base" in counted
    silent = {name for name, said in counted.items()
              if not said and name not in _STAGES_WITHOUT_A_COUNT and name not in _STAGES_FAKED_HERE}
    assert not silent, f"stages with no percentage, so no bar in the app: {sorted(silent)}"


def test_pairs_read_while_the_base_is_busy_wait_and_a_failed_merge_is_an_emergency(isolated_data_dir, monkeypatch):
    """Task 0135: on 2026-11-20 a LinkedIn fetch of 22 hours was kept but not
    merged (the base's schema changed under it); `--staged` merges it."""
    import emergency
    import fetch_linkedin
    import runstate

    walks = []
    monkeypatch.setattr(fetch_linkedin, "walk_pairs", _walk_of({"United Kingdom": [1], "Germany": [2]}, walks))
    monkeypatch.setattr(pipeline, "load_sources_config", lambda: _PAIRS_CONFIG)
    _quiet_top(monkeypatch)
    assert pipeline.staged_linkedin() is None, "nothing waits"

    with runstate.PipelineRun():
        pipeline.walk_linkedin()
    assert kb.load_vacancies() == {}, "the base was busy: nothing written"
    assert len(pipeline.load_pending()) == 2

    pipeline.report_unmerged(RuntimeError("the database has schema version 12, newer than this code (11)"))
    [entry] = emergency.entries()
    assert "LinkedIn pairs kept, not merged" in entry and "2 records" in entry
    assert "schema version 12" in entry and str(pipeline.linkedin_pending_path()) in entry
    assert "--linkedin --staged" in entry

    monkeypatch.setattr(fetch_linkedin, "walk_pairs", lambda *_a, **_k: pytest.fail("walked again"))
    staged = pipeline.staged_linkedin()
    with runstate.PipelineRun(wait=True):
        result = pipeline.finish_linkedin(staged)
    assert result["new_vacancies"] == 2 and not pipeline.linkedin_pending_path().exists()
    assert result["collected"].startswith("LinkedIn: no walk")
    state = common.load_json(common.STATE_PATH, default={})
    assert set(state["linkedin_pairs"]) == {".NET @ United Kingdom", ".NET @ Germany"}, \
        "each pair covered to its own read's start, merged late"


def test_a_run_stopped_mid_pair_keeps_what_the_pair_read(isolated_data_dir, monkeypatch):
    """Task 0159 (the owner, 2026-12-07): a stop in a long pair lost every
    page of it. The walk hands over what a pair read so far; the latest part
    takes the place of the one before, the pair's end takes the place of its
    part, and a part covers nothing."""
    from datetime import datetime, timezone

    import fetch_linkedin

    class Stopped(Exception):
        pass

    def stopped_in_germany(pairs, on_pair, on_part=None, **_kwargs):
        for keyword, location, days in pairs:
            if location == "Germany":
                on_part(keyword, location, [_linkedin_card(2)])
                on_part(keyword, location, [_linkedin_card(2), _linkedin_card(3)])
                raise Stopped()
            on_part(keyword, location, [_linkedin_card(1)])
            on_pair(keyword, location, [_linkedin_card(1)],
                    {"started_at": datetime.now(timezone.utc).isoformat(), "days": days,
                     "failed": False, "errors": []})

    monkeypatch.setattr(fetch_linkedin, "walk_pairs", stopped_in_germany)
    monkeypatch.setattr(pipeline, "load_sources_config", lambda: _PAIRS_CONFIG)
    _quiet_top(monkeypatch)
    with pytest.raises(Stopped):
        pipeline.walk_linkedin()
    [part] = pipeline.load_pending()
    assert part["partial"] and part["pairs"] == [[".NET", "Germany"]] and len(part["records"]) == 2
    assert len(kb.load_vacancies()) == 1, "the United Kingdom's part gave way to its end, merged"

    walks = []
    monkeypatch.setattr(fetch_linkedin, "walk_pairs", _walk_of({"United Kingdom": [], "Germany": []}, walks))
    pipeline.walk_linkedin()
    assert len(kb.load_vacancies()) == 3, "the next run merges the part first"
    assert walks[0][0][1] == "Germany", "the stopped pair was not covered: it goes first"


def test_a_failed_pair_is_not_covered_and_goes_first_next_time(isolated_data_dir, monkeypatch):
    import fetch_linkedin
    import runstate

    walks = []
    monkeypatch.setattr(fetch_linkedin, "walk_pairs", _walk_of({"United Kingdom": None, "Germany": [2]}, walks))
    monkeypatch.setattr(pipeline, "load_sources_config", lambda: _PAIRS_CONFIG)
    _quiet_top(monkeypatch)
    common.save_json_atomic(common.STATE_PATH, {"sources": {}, "linkedin_covered_to": "2026-10-15T06:00:00+00:00"})

    walked = pipeline.walk_linkedin()
    with runstate.PipelineRun(wait=True):
        result = pipeline.finish_linkedin(walked)
    state = common.load_json(common.STATE_PATH, default={})
    assert set(state["linkedin_pairs"]) == {".NET @ Germany"}
    assert "1 covered; the others are asked for their days again" in result["collected"]

    walks.clear()
    pipeline.walk_linkedin()
    assert [location for _k, location, _d in walks[0]] == ["United Kingdom", "Germany"], \
        "the pair left on the older coverage is read first"
    assert walks[0][0][2] == pipeline.LINKEDIN_FULL_DAYS


def test_a_pairs_merge_reads_its_listed_vacancies_with_no_limit_and_leaves_the_unread_stack(
        isolated_data_dir, monkeypatch):
    """Task 0168: no share of a run's budget; the refused ones waiting on
    their stack are read after the walk (run_unread), not between pairs."""
    import enrich_descriptions
    import runstate

    monkeypatch.setattr(pipeline, "load_sources_config", lambda: _PAIRS_CONFIG)
    _quiet_top(monkeypatch)
    asked = {}

    def fake_enrich(vacancies, **kwargs):
        asked.update(kwargs, ids=set(vacancies))
        return {"considered": 0}
    monkeypatch.setattr(enrich_descriptions, "enrich", fake_enrich)
    entry = {"pairs": [[".NET", "Germany"]], "covered_to": "2026-12-07T01:00:00+00:00", "days": 1,
             "errors": [], "records": [_linkedin_card(n) for n in range(1, 4)]}
    with runstate.PipelineRun():
        counts = pipeline.merge_linkedin_pairs([entry], {})
    assert len(asked["ids"]) == 3 and asked.get("limit") is None and asked["wanted"] is False
    assert counts["new"] == 3 and counts["covered"] == 1


def test_an_identity_without_linkedin_has_nothing_to_walk(isolated_data_dir, monkeypatch):
    import fetch_linkedin

    monkeypatch.setattr(fetch_linkedin, "walk_pairs", lambda *_a, **_k: pytest.fail("walked"))
    monkeypatch.setattr(pipeline, "load_sources_config", lambda: [{"name": "linkedin", "enabled": False}])
    assert pipeline.walk_linkedin() is None


def test_what_an_older_run_kept_is_merged_and_its_pairs_covered(isolated_data_dir, monkeypatch):
    """Tasks 0135 and 0149: a run before task 0153 kept its walk (cut short)
    or its fetch (not merged); the first pair-by-pair run merges them."""
    from datetime import datetime, timedelta, timezone

    import fetch_linkedin

    walks = []
    monkeypatch.setattr(fetch_linkedin, "walk_pairs", _walk_of({"United Kingdom": [], "Germany": []}, walks))
    monkeypatch.setattr(pipeline, "load_sources_config", lambda: _PAIRS_CONFIG)
    _quiet_top(monkeypatch)
    first = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    walk = pipeline.linkedin_walk_path()
    walk.parent.mkdir(parents=True, exist_ok=True)
    walk.write_text(json.dumps({"version": fetch_linkedin.CHECKPOINT_VERSION, "saved_at": first,
                                "run": {"started_at": first, "covered_before": None},
                                "pairs_done": [[".NET", "United Kingdom"]], "read": [],
                                "walk": {"records": [_linkedin_card(1)], "errors": []}}), encoding="utf-8")
    common.save_json_atomic(pipeline.linkedin_staged_path(), {"started_at": first, "records": [_linkedin_card(3)]})

    pipeline.walk_linkedin()
    assert len(kb.load_vacancies()) == 2, "both kept files merged, nothing read again"
    assert not walk.exists() and not pipeline.linkedin_staged_path().exists()
    state = common.load_json(common.STATE_PATH, default={})
    assert state["linkedin_pairs"][".NET @ United Kingdom"]["covered_to"] != first, \
        "covered to its own read in this run"
    assert [(location, days) for _k, location, days in walks[0]] == \
        [("Germany", pipeline.LINKEDIN_FULL_DAYS), ("United Kingdom", 3)], \
        "merged before the order is taken: the pair the kept walk read goes last, for the days since"

    walks.clear()
    walk.write_text(json.dumps({"version": fetch_linkedin.CHECKPOINT_VERSION, "saved_at": first,
                                "run": {"started_at": first}, "pairs_done": [[".NET", "Germany"]],
                                "walk": {"records": [], "errors": []}}), encoding="utf-8")
    common.save_json_atomic(common.STATE_PATH, {"sources": {}})
    pipeline.walk_linkedin()
    assert [(location, days) for _k, location, days in walks[0]] == \
        [("United Kingdom", pipeline.LINKEDIN_FULL_DAYS), ("Germany", 3)], \
        "a pair never read is not taken for read by the merges' last success"
    state = common.load_json(common.STATE_PATH, default={})
    assert set(state["linkedin_pairs"]) == {".NET @ United Kingdom", ".NET @ Germany"}


def test_the_rest_run_fetches_nothing(isolated_data_dir, monkeypatch):
    monkeypatch.setattr(pipeline, "FETCHERS", {"linkedin": lambda **_: pytest.fail("fetched")})
    monkeypatch.setattr(pipeline, "load_sources_config", lambda: [{"name": "linkedin"}])
    common.save_json_atomic(common.STATE_PATH, {"sources": {}, "linkedin_gap": True})
    asked = {}
    monkeypatch.setattr(pipeline, "finalize", lambda *_a, **k: asked.update(k) or 1)
    assert pipeline.run_rest()["new_vacancies"] == 0
    assert asked["read_wanted"] is False, "the unread stack is the read after the rest's (task 0168)"



def test_the_links_run_checks_the_shown_only_writes_their_verdicts_and_records_a_rebuild(
        isolated_data_dir, monkeypatch):
    import availability
    import selections
    # c is listed but never shown (remote_unconfirmed): not checked
    vacancies = {"a": {"id": "a", "computed": {"classification": "hot_lead"}}, "b": {"id": "b"},
                 "c": {"id": "c", "computed": {"classification": "remote_unconfirmed"}}}
    monkeypatch.setattr(pipeline, "_load", lambda: (vacancies, {}, {"sources": {}}))
    monkeypatch.setattr(selections, "listed_vacancies", lambda vs: [vs["a"], vs["c"]])
    common.save_json_atomic(common.STATE_PATH, {"sources": {"x": {}}, "run_count": 3})
    seen = {}

    def check(listed, minutes):
        seen.update(ids=[v["id"] for v in listed], minutes=minutes)
        return {"due": 1, "checked": 1, "ok": 0, "dead": 1, "unknown": 0, "rate_limited": 0,
                "left_for_next_run": 0, "linkedin_stopped": None,
                "changed": {"a": {"status": "dead"}}}

    monkeypatch.setattr(availability, "check", check)
    monkeypatch.setattr(availability, "save", lambda changed: seen.update(saved=changed) or len(changed))
    monkeypatch.setattr(selections, "record",
                        lambda v, s, kind: seen.update(kind=kind, state=s, selected=sorted(v)) or 7)
    monkeypatch.setattr(pipeline, "_save_and_select", lambda *_a, **_k: pytest.fail("the whole base saved"))
    result = pipeline.run_links()
    assert seen["ids"] == ["a"] and seen["minutes"] == availability.DEFAULT_MINUTES
    assert seen["saved"] == {"a": {"status": "dead"}}
    assert seen["kind"] == "rebuild" and seen["selected"] == ["a", "b", "c"]
    state = common.load_json(common.STATE_PATH)
    assert state["last_link_check"]["dead"] == 1 and state["run_count"] == 3 and "x" in state["sources"]
    assert "changed" not in state["last_link_check"]
    assert result["selection_id"] == 7 and result["new_vacancies"] == 0


def test_the_unread_vacancies_are_the_ones_without_text_not_refused_not_closed():
    vacancies = {
        "unread": {"id": "unread", "url": "u", "computed": {"classification": "remote_unconfirmed"}},
        "low": {"id": "low", "url": "u", "computed": {"classification": "low_priority"}},
        "read": {"id": "read", "url": "u", "description_text": "text",
                 "computed": {"classification": "remote_unconfirmed"}},
        "refused": {"id": "refused", "url": "u", "computed": {"classification": "rejected"}},
        "closed": {"id": "closed", "url": "u", "link_check": {"status": "dead"},
                   "computed": {"classification": "hot_lead"}},
        "twin": {"id": "twin", "url": "u", "duplicate_of": "unread",
                 "computed": {"classification": "hot_lead"}},
        "no_link": {"id": "no_link", "computed": {"classification": "hot_lead"}},
    }
    assert sorted(v["id"] for v in pipeline.unread_vacancies(vacancies)) == ["low", "unread"]
    # refused on the stack nobody read, a developer's title: read too (task 0168)
    vacancies["refused_blind"] = {"id": "refused_blind", "url": "u",
                                  "computed": {"classification": "rejected", "description_wanted": True}}
    assert sorted(v["id"] for v in pipeline.unread_vacancies(vacancies)) == ["low", "refused_blind", "unread"]


def test_the_unread_run_checks_reads_the_open_ones_rescores_and_records_a_rebuild(
        isolated_data_dir, monkeypatch):
    """Task 0129: LinkedIn's open ones keep the fragment's text (no second
    request); another board's open one is read by its reader; a closed one
    is only marked."""
    import availability
    import enrich_descriptions
    vacancies = {
        "li": {"id": "li", "url": "https://www.linkedin.com/jobs/view/4000000001", "source": "linkedin",
               "computed": {"classification": "remote_unconfirmed"}},
        "gone": {"id": "gone", "url": "https://www.linkedin.com/jobs/view/4000000002", "source": "linkedin",
                 "computed": {"classification": "remote_unconfirmed"}},
        "reed": {"id": "reed", "url": "https://reed.example/1", "source": "reed",
                 "computed": {"classification": "low_priority"}},
    }
    monkeypatch.setattr(pipeline, "_load", lambda: (vacancies, {}, {"sources": {}}))
    seen = {}

    def check(unread, **kw):
        seen.update(checked=sorted(v["id"] for v in unread), **kw)
        for vid, status in (("li", "ok"), ("gone", "dead"), ("reed", "ok")):
            vacancies[vid]["link_check"] = {"status": status}
        return {"due": 3, "checked": 3, "ok": 2, "dead": 1, "unknown": 0, "rate_limited": 0,
                "left_for_next_run": 0, "linkedin_stopped": None,
                "changed": {"li": {"status": "ok"}, "gone": {"status": "dead"}, "reed": {"status": "ok"}},
                "facts": {"li": {"description": "Remote worldwide. C# and .NET.",
                                 "employment_types": ["contract"], "closed": False}}}

    monkeypatch.setattr(availability, "check", check)

    def read(records, on_done=None):
        seen["read"] = [r["id"] for r in records]
        for r in records:
            r["description_text"] = "Read by its reader"
        return enrich_descriptions.new_stats()

    monkeypatch.setattr(enrich_descriptions, "read", read)
    monkeypatch.setattr(pipeline, "rescore_all", lambda subset, *a, **k: seen.update(rescored=sorted(subset)))
    monkeypatch.setattr(pipeline, "ai_check_stage", lambda *a, **k: False)
    monkeypatch.setattr(pipeline, "_save_and_select",
                        lambda v, c, s, kind: seen.update(kind=kind, state=s) or 9)
    monkeypatch.setattr(pipeline.kb, "save_vacancies", lambda subset: None)
    result = pipeline.run_unread()
    assert seen["checked"] == ["gone", "li", "reed"]
    assert seen["newest_first"] and seen["keep_facts"] and seen["recheck_hours"] == 0
    assert seen["read"] == ["reed"]
    assert vacancies["li"]["description_text"] == "Remote worldwide. C# and .NET."
    assert "contract" in vacancies["li"]["employment_types"]
    assert not vacancies["gone"].get("description_text")
    assert seen["rescored"] == ["gone", "li", "reed"]
    assert seen["kind"] == "rebuild" and seen["state"]["last_description_enrich"]["linkedin"] == 1
    assert result["selection_id"] == 9


def _one_good_record():
    return [{
        "source": "arbeitnow", "external_id": "job-1",
        "title": "Senior .NET Developer - Legacy Insurance Platform",
        "company": "Old Reliable Insurance Co", "url": "https://example.com/jobs/1",
        "location_raw": "Remote - Anywhere", "remote": True, "tags": ["dotnet", "legacy"],
        "description_html": "<p>Maintain legacy ASP.NET WebForms system. Contractor via Deel, part-time, "
                            "flexible hours, no on-call.</p>",
        "posted_at_epoch": 1700000000, "salary_raw": "$65/hour",
    }]


def test_a_run_that_leaves_vacancies_unread_queues_the_ai_check_and_the_ai_run_reads_them(
        isolated_data_dir, monkeypatch):
    """Task 0078: the AI check failing (here: no CV for the brief) leaves the
    vacancy in "not processed with AI", queues the AI check as a task of its
    own, once; the AI run reads it and moves it to the scripts' class."""
    import ai_screen
    import taskq

    _disable_real_link_check(monkeypatch)
    monkeypatch.setattr(pipeline, "FETCHERS", {"arbeitnow": fake_ok_source(_one_good_record())})
    pipeline.run_pipeline()
    pipeline.run_pipeline()
    with taskq.session() as conn:
        queued = [t for t in taskq.tasks(conn) if t["kind"] == "ai"]
    assert [(t["identity"], t["state"], t["origin"]) for t in queued] == [("ftf", "queued", "auto")]

    (vid, record), = kb.load_vacancies().items()
    script_class = record["computed"]["script_class"]

    def read(vacancies, state, limit=None, reread=False, since=None):
        v = vacancies[vid]
        v["_ai_screen"] = {"verdict": "keep", "reason": "remote worldwide", "text_hash": ai_screen.text_hash(v)}
        return True

    monkeypatch.setattr(pipeline, "ai_check_stage", read)
    result = pipeline.run_ai()
    assert result["waiting_for_ai"] == 0
    assert kb.load_vacancies()[vid]["computed"]["classification"] == script_class


def test_the_ai_run_takes_an_answer_given_before_it_and_ends_with_none_waiting(
        isolated_data_dir, monkeypatch):
    """Task 0165: a vacancy waits with its answer already given (its class
    written by a merge that loaded the base before the answer). The AI run
    reads nothing; the answer is attached, and the run rescored, so it does
    not end failed with the vacancy still waiting."""
    import ai_screen

    _disable_real_link_check(monkeypatch)
    monkeypatch.setattr(pipeline, "FETCHERS", {"arbeitnow": fake_ok_source(_one_good_record())})
    pipeline.run_pipeline()
    (vid, record), = kb.load_vacancies().items()
    assert record["computed"]["classification"] == ai_screen.UNSCREENED

    def attached_only(vacancies, state, limit=None, reread=False, since=None):
        v = vacancies[vid]
        v["_ai_screen"] = {"verdict": "keep", "reason": "remote worldwide", "text_hash": ai_screen.text_hash(v)}
        return False   # nothing read: the answer was there

    monkeypatch.setattr(pipeline, "ai_check_stage", attached_only)
    result = pipeline.run_ai()
    assert result["waiting_for_ai"] == 0
    assert kb.load_vacancies()[vid]["computed"]["classification"] == record["computed"]["script_class"]


# --- one source, and the repairs (task 0148) -------------------------------------

def test_one_source_is_fetched_and_processed_like_the_top_run(isolated_data_dir, monkeypatch):
    seen = _quiet_top(monkeypatch)
    record = {**_one_good_record()[0], "source": "arbeitnow"}
    monkeypatch.setattr(pipeline, "FETCHERS", {"arbeitnow": fake_ok_source([record]),
                                               "jobicy": lambda **_: pytest.fail("another source fetched")})
    monkeypatch.setattr(pipeline, "load_sources_config", lambda: [{"name": "arbeitnow"}, {"name": "jobicy"}])
    result = pipeline.run_source("arbeitnow", check_contracts=False)
    assert result["new_vacancies"] == 1 and result["collected"].startswith("arbeitnow alone")
    (vid,) = kb.load_vacancies()
    assert vid in seen["described"], "what it brought is read as the top run reads it"
    assert _listed_titles(result["selection_id"])


def test_a_source_the_identity_does_not_fetch_is_said_and_nothing_loaded(isolated_data_dir, monkeypatch):
    monkeypatch.setattr(pipeline, "load_sources_config", lambda: [{"name": "arbeitnow", "enabled": False}])
    monkeypatch.setattr(pipeline, "_load", lambda: pytest.fail("the base loaded"))
    assert pipeline.run_source("arbeitnow")["collected"].startswith("nothing")
    with pytest.raises(SystemExit):
        pipeline.run_source("linkedin")


def test_a_broken_contract_queues_one_repair_per_source(isolated_data_dir):
    import taskq

    contracts = {"jobicy": {"status": "broken"}, "arbeitnow": {"status": "ok"},
                 "himalayas": {"status": "broken"}, "remotive": {"status": "unreachable"}}
    first = pipeline.queue_repairs(contracts)
    again = pipeline.queue_repairs(contracts)
    assert len(first) == 2 and again == first
    with taskq.session() as conn:
        made = [taskq.get(conn, i) for i in first]
    assert [(t["kind"], t["args"]["source"], t["needs"]) for t in made] == [
        ("repair", "jobicy", ["ai"]), ("repair", "himalayas", ["ai"])]


def test_the_top_run_says_whether_the_template_moved_ahead(isolated_data_dir, monkeypatch):
    import templates

    monkeypatch.setattr(templates, "update_available", lambda prefix: {
        "template": "dotnet", "from": 3, "to": 4, "entries": [{"title": "Go added to the stack", "lines": []}]})
    note = pipeline.check_template()
    assert "dotnet moved ahead: v3 -> v4 (Go added to the stack)" in note and "templates.py update" in note
    monkeypatch.setattr(templates, "update_available", lambda prefix: None)
    assert pipeline.check_template() == "no updates"
    monkeypatch.setattr(templates, "update_available", lambda prefix: 1 / 0)
    assert pipeline.check_template().startswith("not checked")


def test_a_long_stage_saves_what_it_changed_as_it_goes(monkeypatch):
    """Task 0150: the records a stage changed are saved every
    KEEP_EVERY_SECONDS, the rest at its end; a failed save is said and the
    run goes on (its final save writes them)."""
    now = [0.0]
    saved = []
    keep = pipeline.Keeper(every=120, save=lambda subset: saved.append(sorted(subset)), clock=lambda: now[0])
    keep({"id": "a"})
    now[0] = 60
    keep({"id": "b"}, {"facts": 1})
    assert saved == []
    now[0] = 121
    keep({"id": "c"})
    assert saved == [["a", "b", "c"]]
    keep({"id": "d"})
    keep.flush()
    assert saved == [["a", "b", "c"], ["d"]]
    keep.flush()
    assert len(saved) == 2, "nothing new: nothing written"

    def broken(subset):
        raise OSError("the disk")
    failing = pipeline.Keeper(every=0, save=broken, clock=lambda: 0.0)
    failing({"id": "e"})
    assert list(failing.pending) == ["e"], "kept for the next save"


def test_an_unread_run_cut_off_goes_on_without_asking_the_open_ones_again(isolated_data_dir, monkeypatch):
    """Task 0150: the first run found reed open and was cut off before its
    page was read; the next one reads it at once and asks only the others.
    LinkedIn's text comes with the check and is saved as it comes."""
    from datetime import datetime, timedelta, timezone

    import availability
    import enrich_descriptions

    lately = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
    long_ago = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
    vacancies = {
        "reed": {"id": "reed", "url": "https://reed.example/1", "source": "reed",
                 "link_check": {"status": "ok", "checked_at": lately, "by": availability.BY},
                 "computed": {"classification": "low_priority"}},
        "old": {"id": "old", "url": "https://reed.example/2", "source": "reed",
                "link_check": {"status": "ok", "checked_at": long_ago, "by": availability.BY},
                "computed": {"classification": "low_priority"}},
        "li": {"id": "li", "url": "https://www.linkedin.com/jobs/view/4000000001", "source": "linkedin",
               "link_check": {"status": "ok", "checked_at": lately, "by": availability.BY},
               "computed": {"classification": "low_priority"}},
    }
    monkeypatch.setattr(pipeline, "_load", lambda: (vacancies, {}, {"sources": {}}))
    seen, saved = {}, []

    def check(unread, on_done=None, **kw):
        seen["checked"] = sorted(v["id"] for v in unread)
        changed, facts = {}, {}
        for v in unread:
            v["link_check"] = {"status": "ok", "checked_at": datetime.now(timezone.utc).isoformat(),
                               "by": availability.BY}
            changed[v["id"]] = v["link_check"]
            fragment = {"description": "Remote, C#."} if v["source"] == "linkedin" else None
            if fragment:
                facts[v["id"]] = fragment
            on_done(v, fragment)
            if v["source"] == "linkedin":
                assert v.get("description_text") == "Remote, C#.", "applied as it comes, not at the end"
        return {"due": len(unread), "checked": len(unread), "ok": len(unread), "dead": 0, "unknown": 0,
                "rate_limited": 0, "left_for_next_run": 0, "linkedin_stopped": None,
                "changed": changed, "facts": facts}

    def read(records, on_done=None):
        seen["read"] = sorted(r["id"] for r in records)
        for r in records:
            r["description_text"] = "Read by its reader"
            on_done(r)
        return {**enrich_descriptions.new_stats(), "fetched": len(records)}

    monkeypatch.setattr(availability, "check", check)
    monkeypatch.setattr(enrich_descriptions, "read", read)
    monkeypatch.setattr(pipeline.kb, "save_vacancies", lambda subset: saved.append(sorted(subset)))
    monkeypatch.setattr(pipeline, "rescore_all", lambda subset, *a, **k: seen.update(rescored=sorted(subset)))
    monkeypatch.setattr(pipeline, "ai_check_stage", lambda *a, **k: False)
    monkeypatch.setattr(pipeline, "_save_and_select", lambda v, c, s, kind: seen.update(state=s) or 9)
    pipeline.run_unread()
    assert seen["checked"] == ["li", "old"], "reed was found open 3 hours ago; old 3 days ago"
    assert seen["read"] == ["old", "reed"]
    assert seen["rescored"] == ["li", "old", "reed"]
    assert sorted(sum(saved, [])) == ["li", "old", "old", "reed"], "each stage saved what it changed"
    enrich = seen["state"]["last_description_enrich"]
    assert enrich["linkedin"] == 1 and enrich["fetched"] == 3, "two pages and one fragment"
