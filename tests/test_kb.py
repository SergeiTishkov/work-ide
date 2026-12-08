import common
import kb


def make_normalized(vid_suffix="1", company="Acme Corp", title="Senior .NET Developer"):
    return {
        "id": f"vac-{vid_suffix}",
        "source": "arbeitnow",
        "external_id": vid_suffix,
        "title": title,
        "company": company,
        "url": f"https://example.com/{vid_suffix}",
        "location_raw": "Remote",
        "remote": True,
        "tags": ["dotnet"],
        "description_text": "Maintain legacy systems.",
        "posted_at": None,
        "salary_raw": None,
    }


DUMMY_COMPUTED = {
    "score": 70,
    "score_breakdown": {
        "remote_location_fit": {},
        "legacy_enterprise_signal": {"hits": ["legacy"]},
    },
    "classification": "hot_lead",
    "dealbreakers": [],
    "needs_manual_review": False,
}


def test_merge_vacancy_creates_a_new_record(isolated_data_dir):
    vacancies = {}
    action = kb.merge_vacancy(vacancies, make_normalized(), DUMMY_COMPUTED)
    assert action == "new"
    v = vacancies["vac-1"]
    assert "manual" not in v, "the old status system is gone: feedback lives in its own columns"
    assert v["external_signals"] == {}
    assert v["first_seen"] == v["last_seen"]


def test_merge_vacancy_preserves_external_signals_on_rerun(isolated_data_dir):
    # Regression: merge_vacancy rebuilds a record from scratch on every update
    # — external_signals (a pay estimate found by hand) must not be lost.
    vacancies = {}
    kb.merge_vacancy(vacancies, make_normalized(), DUMMY_COMPUTED)
    vacancies["vac-1"]["external_signals"]["salary_estimate"] = {
        "low": 60000, "high": 80000, "period": "year", "source": "Glassdoor",
    }

    kb.merge_vacancy(vacancies, make_normalized(title="Senior .NET Developer (refetched)"), DUMMY_COMPUTED)

    assert vacancies["vac-1"]["external_signals"]["salary_estimate"]["source"] == "Glassdoor"


def test_merge_vacancy_updates_the_facts_and_keeps_first_seen(isolated_data_dir):
    vacancies = {}
    kb.merge_vacancy(vacancies, make_normalized(), DUMMY_COMPUTED)
    first_seen_before = vacancies["vac-1"]["first_seen"]

    # The second pipeline run sees the same vacancy again (same id)
    action = kb.merge_vacancy(vacancies, make_normalized(title="Senior .NET Developer (updated title)"), DUMMY_COMPUTED)

    assert action == "updated"
    v = vacancies["vac-1"]
    assert v["first_seen"] == first_seen_before, "first_seen must not move on re-discovery"
    assert v["title"] == "Senior .NET Developer (updated title)", "but the vacancy data itself is updated"


def test_a_refetched_card_keeps_what_was_learned_from_its_page(isolated_data_dir):
    """Until 2026-10-05 a re-fetch rebuilt the record from the source alone: a
    LinkedIn card comes without a description, so every run threw away the
    page read for it, scored the shortlist blind and read the page again."""
    card = {**make_normalized(), "description_text": "", "salary_raw": None,
            "employment_types": ["contract"]}
    vacancies = {}
    kb.merge_vacancy(vacancies, card, DUMMY_COMPUTED)
    learned = vacancies["vac-1"]
    learned["description_text"] = "The full page: C#, ASP.NET Core, remote across Europe."
    learned["salary_raw"] = "€60 – €70 per hour"
    learned["workplace_type"] = "remote"
    learned["employment_types"] = ["contract", "part-time"]
    learned["description_fetch"] = {"attempted_at": "2026-10-01T10:00:00+00:00", "chars": 52}
    learned["link_check"] = {"status": "alive", "checked_at": "2026-10-01T10:00:00+00:00"}
    learned["apply_channels"] = [{"kind": "careers_page", "url": "https://acme.test/jobs"}]

    kb.merge_vacancy(vacancies, card, DUMMY_COMPUTED)

    v = vacancies["vac-1"]
    assert v["description_text"].startswith("The full page")
    assert v["salary_raw"] == "€60 – €70 per hour"
    assert v["workplace_type"] == "remote"
    assert set(v["employment_types"]) == {"contract", "part-time"}
    for key in ("description_fetch", "link_check", "apply_channels"):
        assert v[key] == learned[key], key


def test_what_the_source_says_now_wins_over_an_older_fact(isolated_data_dir):
    vacancies = {}
    kb.merge_vacancy(vacancies, {**make_normalized(), "salary_raw": "£500/day"}, DUMMY_COMPUTED)
    kb.merge_vacancy(vacancies, {**make_normalized(), "salary_raw": "£550/day"}, DUMMY_COMPUTED)
    assert vacancies["vac-1"]["salary_raw"] == "£550/day"


def test_build_companies_from_vacancies_preserves_notes_and_first_seen(isolated_data_dir):
    vacancies = {}
    kb.merge_vacancy(vacancies, make_normalized(), DUMMY_COMPUTED)
    companies_v1 = kb.build_companies_from_vacancies(vacancies, previous_companies={})
    slug = list(companies_v1.keys())[0]
    companies_v1[slug]["notes"] = "Known to hire contractors and to pay on time."
    first_seen_v1 = companies_v1[slug]["first_seen"]

    # add a second vacancy for the same company and rebuild
    kb.merge_vacancy(vacancies, make_normalized(vid_suffix="2", company="Acme Corp"), DUMMY_COMPUTED)
    companies_v2 = kb.build_companies_from_vacancies(vacancies, previous_companies=companies_v1)

    assert companies_v2[slug]["notes"] == "Known to hire contractors and to pay on time."
    assert companies_v2[slug]["first_seen"] == first_seen_v1
    assert len(companies_v2[slug]["vacancy_ids"]) == 2


def test_build_companies_does_not_duplicate_vacancy_ids_on_rebuild(isolated_data_dir):
    vacancies = {}
    kb.merge_vacancy(vacancies, make_normalized(), DUMMY_COMPUTED)
    companies = kb.build_companies_from_vacancies(vacancies, previous_companies={})
    # rebuild once more with the same data — it must not grow without bound
    companies2 = kb.build_companies_from_vacancies(vacancies, previous_companies=companies)
    slug = list(companies2.keys())[0]
    assert len(companies2[slug]["vacancy_ids"]) == 1


def test_duplicates_and_companies_count_the_vacancies_for_the_bar(isolated_data_dir):
    """Task 0155: both steps show how far they are."""
    vacancies = {}
    kb.merge_vacancy(vacancies, make_normalized(vid_suffix="1"), DUMMY_COMPUTED)
    kb.merge_vacancy(vacancies, make_normalized(vid_suffix="2"), DUMMY_COMPUTED)
    ticks = []
    assert kb.mark_duplicates(vacancies, tick=lambda: ticks.append("d")) == 1
    kb.build_companies_from_vacancies(vacancies, {}, tick=lambda: ticks.append("c"))
    assert ticks == ["d", "d", "c", "c"]


def test_mark_duplicates_collapses_exact_title_company_repost(isolated_data_dir):
    vacancies = {}
    kb.merge_vacancy(vacancies, make_normalized(vid_suffix="1"), DUMMY_COMPUTED)
    kb.merge_vacancy(vacancies, make_normalized(vid_suffix="2"), DUMMY_COMPUTED)
    marked = kb.mark_duplicates(vacancies)
    assert marked == 1
    assert vacancies["vac-1"].get("duplicate_of") is None   # equal: the id decides
    assert vacancies["vac-2"].get("duplicate_of") == "vac-1"


def _copy(vacancies, suffix, *, text="", score=70, **facts):
    record = dict(make_normalized(vid_suffix=suffix), description_text=text, **facts)
    kb.merge_vacancy(vacancies, record, dict(DUMMY_COMPUTED, score=score))
    return f"vac-{suffix}"


def test_the_canonical_copy_is_the_best_filled_not_the_best_scored(isolated_data_dir):
    # task 0096: the score moved with the work on a copy (a stretch at -4) and
    # the read, kept copy went under the twin the model then refused
    vacancies = {}
    unread = _copy(vacancies, "1", text="short card", score=90, salary_raw="$100k")
    read = _copy(vacancies, "2", text="x" * 700, score=10)
    kb.mark_duplicates(vacancies)
    assert vacancies[read].get("duplicate_of") is None
    assert vacancies[unread]["duplicate_of"] == read
    # whatever the scoring or the model does next, the choice stays
    vacancies[read]["computed"]["score"] = 0
    vacancies[read]["_ai_screen"] = {"verdict": "reject"}
    kb.mark_duplicates(vacancies)
    assert vacancies[read].get("duplicate_of") is None


def test_among_read_copies_more_facts_then_a_longer_text_win(isolated_data_dir):
    vacancies = {}
    long_text = _copy(vacancies, "1", text="x" * 5000)
    more_facts = _copy(vacancies, "2", text="x" * 800, salary_raw="$100k", workplace_type="remote")
    kb.mark_duplicates(vacancies)
    assert vacancies[more_facts].get("duplicate_of") is None
    assert vacancies[long_text]["duplicate_of"] == more_facts
    shorter = _copy(vacancies, "3", text="x" * 700, salary_raw="$100k", workplace_type="remote")
    kb.mark_duplicates(vacancies)
    assert vacancies[shorter]["duplicate_of"] == more_facts


def test_the_copy_the_person_answered_stays_the_shown_one(isolated_data_dir):
    vacancies = {}
    answered = _copy(vacancies, "1", text="")
    filled = _copy(vacancies, "2", text="x" * 5000, salary_raw="$100k")
    vacancies[answered]["_feedback"] = "applied"
    kb.mark_duplicates(vacancies)
    assert vacancies[answered].get("duplicate_of") is None
    assert vacancies[filled]["duplicate_of"] == answered
    # the source serves the answered copy again in a later run
    kb.merge_vacancy(vacancies, make_normalized(vid_suffix="1"), DUMMY_COMPUTED)
    kb.mark_duplicates(vacancies)
    assert vacancies[answered].get("duplicate_of") is None


def test_a_free_board_copy_is_canonical_over_a_paid_one(isolated_data_dir):
    # task 0130: the owner cannot apply on a paid board, so the free copy is
    # the one worked on, however much better the paid copy is filled or answered
    paid = common.paid_sources()
    assert "weworkremotely" in paid and "remoteok" in paid and "linkedin" not in paid
    vacancies = {}
    on_paid = _copy(vacancies, "1", text="x" * 5000, salary_raw="$100k", source="weworkremotely")
    on_free = _copy(vacancies, "2", text="short card", source="linkedin")
    vacancies[on_paid]["_feedback"] = "applied"
    kb.mark_duplicates(vacancies)
    assert vacancies[on_free].get("duplicate_of") is None
    assert vacancies[on_paid]["duplicate_of"] == on_free


def test_among_paid_copies_the_best_filled_still_wins(isolated_data_dir):
    vacancies = {}
    card = _copy(vacancies, "1", text="short card", source="remoteok")
    read = _copy(vacancies, "2", text="x" * 700, source="weworkremotely")
    kb.mark_duplicates(vacancies)
    assert vacancies[read].get("duplicate_of") is None
    assert vacancies[card]["duplicate_of"] == read


def test_mark_duplicates_ignores_different_companies_or_titles(isolated_data_dir):
    vacancies = {}
    kb.merge_vacancy(vacancies, make_normalized(vid_suffix="1", company="Acme Corp", title="Senior .NET Developer"), DUMMY_COMPUTED)
    kb.merge_vacancy(vacancies, make_normalized(vid_suffix="2", company="Other Corp", title="Senior .NET Developer"), DUMMY_COMPUTED)
    kb.merge_vacancy(vacancies, make_normalized(vid_suffix="3", company="Acme Corp", title="Totally Different Role"), DUMMY_COMPUTED)
    marked = kb.mark_duplicates(vacancies)
    assert marked == 0
    assert all(v.get("duplicate_of") is None for v in vacancies.values())


def test_mark_duplicates_recomputes_fresh_each_call(isolated_data_dir):
    vacancies = {}
    kb.merge_vacancy(vacancies, make_normalized(vid_suffix="1", company="Acme Corp", title="Senior .NET Developer"), DUMMY_COMPUTED)
    kb.merge_vacancy(vacancies, make_normalized(vid_suffix="2", company="Acme Corp", title="Senior .NET Developer"), DUMMY_COMPUTED)
    kb.mark_duplicates(vacancies)
    assert sum(1 for v in vacancies.values() if v.get("duplicate_of")) == 1

    # if one of the duplicates "vanished" (deleted by hand, say), the mark must not stick forever
    del vacancies["vac-2"]
    kb.mark_duplicates(vacancies)
    assert vacancies["vac-1"].get("duplicate_of") is None


def test_cmd_set_salary_estimate_updates_score_immediately(isolated_data_dir):
    vacancies = {}
    normalized = make_normalized()
    normalized["description_text"] = "Great legacy .NET role, no salary mentioned in the posting."
    computed = dict(DUMMY_COMPUTED, score=0, score_breakdown={})
    kb.merge_vacancy(vacancies, normalized, computed)
    kb.save_vacancies(vacancies)

    class Args:
        id = "vac-1"
        low = 65000.0
        high = 85000.0
        period = "year"
        source = "Glassdoor"
        note = "Looked up on Glassdoor"

    kb.cmd_set_salary_estimate(Args())

    saved = kb.load_vacancies()
    v = saved["vac-1"]
    assert v["external_signals"]["salary_estimate"]["source"] == "Glassdoor"
    # the score must be recomputed at once, not only on the next pipeline.py
    assert v["computed"]["score_breakdown"]["compensation_signal"]["points"] > 0


def test_cmd_set_salary_estimate_missing_vacancy_exits(isolated_data_dir):
    import pytest as _pytest

    class Args:
        id = "does-not-exist"
        low = 1.0
        high = 2.0
        period = "year"
        source = "Glassdoor"
        note = None

    with _pytest.raises(SystemExit):
        kb.cmd_set_salary_estimate(Args())


def test_merge_vacancy_keeps_every_search_that_ever_found_it(isolated_data_dir):
    # Task 0050: a later run that asked fewer searches must not make the
    # earlier ones look as if they found nothing.
    vacancies = {}
    kb.merge_vacancy(vacancies, {**make_normalized(), "found_by": ["C# @ Israel", ".NET @ Israel"]}, DUMMY_COMPUTED)
    kb.merge_vacancy(vacancies, {**make_normalized(), "found_by": [".NET @ Israel", "C# @ Cyprus"]}, DUMMY_COMPUTED)
    assert vacancies["vac-1"]["found_by"] == ["C# @ Israel", ".NET @ Israel", "C# @ Cyprus"]
    kb.merge_vacancy(vacancies, make_normalized(), DUMMY_COMPUTED)
    assert len(vacancies["vac-1"]["found_by"]) == 3


# --- task 0166: the kept copy takes its group's text --------------------------

def test_a_kept_copy_with_no_text_takes_the_longest_text_of_its_group(isolated_data_dir):
    # measured 2026-12-08: a LinkedIn card kept (the free board, task 0130),
    # its We Work Remotely twin with the text, rejected for "no description"
    vacancies = {}
    card = _copy(vacancies, "1", text="", source="linkedin", url="https://www.linkedin.com/jobs/view/1")
    wwr = _copy(vacancies, "2", text="Headquarters: Remote. " + "x" * 900, source="weworkremotely",
                url="https://weworkremotely.com/remote-jobs/1")
    short = _copy(vacancies, "3", text="x" * 650, source="remoteok")
    kb.mark_duplicates(vacancies)
    assert vacancies[card].get("duplicate_of") is None
    assert kb.borrow_group_texts(vacancies) == [card]
    assert vacancies[card]["description_text"] == vacancies[wwr]["description_text"]
    assert vacancies[card]["description_from"] == {
        "id": wwr, "source": "weworkremotely", "url": "https://weworkremotely.com/remote-jobs/1"}
    assert "description_text_own" not in vacancies[card]
    assert "description_from" not in vacancies[short] and "description_from" not in vacancies[wwr]
    # again: nothing changes, and the kept copy stays the kept one
    kb.mark_duplicates(vacancies)
    assert vacancies[card].get("duplicate_of") is None
    assert kb.borrow_group_texts(vacancies) == []


def test_a_short_text_of_its_own_is_kept_aside_and_a_read_one_is_left(isolated_data_dir):
    vacancies = {}
    snippet = _copy(vacancies, "1", text="A short card.", source="linkedin")
    _copy(vacancies, "2", text="y" * 900, source="weworkremotely")
    kb.mark_duplicates(vacancies)
    assert kb.borrow_group_texts(vacancies) == [snippet]
    assert vacancies[snippet]["description_text_own"] == "A short card."

    vacancies = {}
    read = _copy(vacancies, "1", text="z" * 700, source="linkedin")
    _copy(vacancies, "2", text="y" * 5000, source="weworkremotely")
    kb.mark_duplicates(vacancies)
    assert kb.borrow_group_texts(vacancies) == []
    assert vacancies[read]["description_text"] == "z" * 700


def test_no_text_is_borrowed_when_no_copy_has_one_to_read(isolated_data_dir):
    vacancies = {}
    card = _copy(vacancies, "1", text="", source="linkedin")
    _copy(vacancies, "2", text="x" * 300, source="weworkremotely")
    kb.mark_duplicates(vacancies)
    assert kb.borrow_group_texts(vacancies) == []
    assert vacancies[card]["description_text"] == ""


def test_a_vacancy_the_model_answered_keeps_its_text(isolated_data_dir):
    # a new text sends it to the model again: that waits for the owner's yes (task 0103)
    vacancies = {}
    card = _copy(vacancies, "1", text="", source="linkedin")
    _copy(vacancies, "2", text="x" * 900, source="weworkremotely")
    kb.mark_duplicates(vacancies)
    assert kb.borrow_group_texts(vacancies, answered=frozenset({card})) == []
    assert vacancies[card]["description_text"] == ""


def test_screened_ids_are_the_answered_vacancies_of_every_identity(isolated_data_dir):
    import db

    with db.session() as conn:
        for identity, vid in (("a", "v1"), ("b", "v1"), ("b", "v2")):
            conn.execute("INSERT INTO ai_screens (identity_id, vacancy_id, text_hash, brief_hash, result, "
                         "screened_at) VALUES (?, ?, 'h', 'b', '{}', '2026-12-08')", (identity, vid))
    assert kb.screened_ids() == frozenset({"v1", "v2"})
