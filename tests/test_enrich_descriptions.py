"""
Fetching descriptions for shortlist vacancies that arrived without one.

The gap this closes was measured, not guessed: 1023 LinkedIn cards in the base
had no description and 251 of them were in the head of the shortlist, where
every gate that reads text was deciding blind. See the module docstring of
tools/enrich_descriptions.py for the vacancy that made it visible.

No network here: the fetch is replaced, as everywhere else in this suite.
"""
from __future__ import annotations

import pytest

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import enrich_descriptions  # noqa: E402


@pytest.fixture(autouse=True)
def pauses(monkeypatch):
    """The pause between two LinkedIn pages is real time; here it is recorded
    instead of slept, so a test can check it was made."""
    made = []
    monkeypatch.setattr(enrich_descriptions.time, "sleep", made.append)
    return made


def _facts(description, workplace_type=None, salary_raw=None, closed=False):
    """What fetch_page_facts returns — one request, four facts."""
    return {"description": description, "workplace_type": workplace_type,
            "salary_raw": salary_raw, "closed": closed}


def _vacancy(score, classification, description="", url="https://x/1",
             source="linkedin", **extra):
    # The source matters now: enrichment only visits boards it has a reader
    # for, so a fixture without one would be skipped and every test below
    # would pass by doing nothing.
    record = {
        "source": source,
        "url": url,
        "description_text": description,
        "computed": {"score": score, "classification": classification},
    }
    record.update(extra)
    return record


def test_only_shortlist_vacancies_without_a_description_are_fetched():
    """The point of running after scoring: spend a request on what a person may
    actually read, not on the whole tail of the base."""
    vacancies = {
        "a": _vacancy(60, "hot_lead"),                      # wanted
        "b": _vacancy(30, "worth_a_look"),                  # wanted
        "c": _vacancy(80, "rejected"),                      # not in the shortlist
        "d": _vacancy(70, "hot_lead", description="has text"),  # already has one
        "e": _vacancy(50, "long_shot", url=None),           # nothing to fetch from
    }
    assert set(enrich_descriptions.worklist(vacancies)) == {"a", "b"}


def test_the_highest_scoring_are_fetched_first():
    """If the budget runs out it should run out on the vacancies a person is
    least likely to reach."""
    vacancies = {
        "low": _vacancy(10, "long_shot"),
        "high": _vacancy(90, "hot_lead"),
        "mid": _vacancy(50, "worth_a_look"),
    }
    assert enrich_descriptions.worklist(vacancies, limit=2) == ["high", "mid"]


def test_a_page_that_gave_nothing_is_not_refetched_every_run(monkeypatch):
    """Without this the same dead pages are requested on every single run —
    the same reasoning as link_check's cache."""
    import fetch_linkedin

    monkeypatch.setattr(fetch_linkedin, "fetch_page_facts",
                        lambda url, timeout: _facts(""))
    vacancies = {"a": _vacancy(60, "hot_lead")}

    done = []
    first = enrich_descriptions.enrich(vacancies, on_done=done.append)
    assert first["considered"] == 1 and first["empty"] == 1
    assert done == [vacancies["a"]], "told after its read (task 0150)"
    assert vacancies["a"]["description_fetch"]["chars"] == 0

    second = enrich_descriptions.enrich(vacancies)
    assert second["considered"] == 0, "an attempt already recorded must not repeat"


def test_a_fetched_description_lands_on_the_record(monkeypatch):
    import fetch_linkedin

    monkeypatch.setattr(fetch_linkedin, "fetch_page_facts",
                        lambda url, timeout: _facts("Must be US Citizen. C# and ASP.NET."))
    vacancies = {"a": _vacancy(32, "worth_a_look")}

    stats = enrich_descriptions.enrich(vacancies)

    assert stats["fetched"] == 1
    assert "US Citizen" in vacancies["a"]["description_text"], (
        "this is the whole point: the citizenship gate can only fire on text "
        "the scoring actually sees"
    )


def test_one_failing_page_does_not_stop_the_rest(monkeypatch):
    """The same principle as one source failing in the pipeline."""
    import fetch_linkedin

    def flaky(url, timeout):
        if url.endswith("boom"):
            raise RuntimeError("network")
        return _facts("C# and SQL Server.")

    monkeypatch.setattr(fetch_linkedin, "fetch_page_facts", flaky)
    vacancies = {
        "bad": _vacancy(90, "hot_lead", url="https://x/boom"),
        "good": _vacancy(80, "hot_lead", url="https://x/ok"),
    }

    stats = enrich_descriptions.enrich(vacancies)

    assert stats["errors"] == 1 and stats["fetched"] == 1
    assert vacancies["good"]["description_text"]


def test_coverage_counts_what_is_still_scored_blind():
    """The number that made the gap visible in the first place, so it can be
    watched rather than rediscovered."""
    vacancies = {
        "a": _vacancy(60, "hot_lead"),
        "b": _vacancy(50, "worth_a_look", description="text"),
        "c": _vacancy(90, "rejected"),
    }
    assert enrich_descriptions.coverage(vacancies) == {
        "in_shortlist": 2, "without_description": 1,
    }


def test_a_closed_vacancy_is_marked_dead(monkeypatch):
    """"No longer accepting applications" — found by the owner 2026-08-11 on a
    vacancy leading his shortlist at 65 (SharePoint & .NET Engineer @
    Jobstronaut).

    Recorded through link_check, which the report already filters on: the same
    treatment as a 404, and for the same reason — there is nothing on the other
    end of the link. Verified on three real pages: the marker is present for
    the closed one and absent for both open ones.
    """
    import fetch_linkedin

    monkeypatch.setattr(fetch_linkedin, "fetch_page_facts",
                        lambda url, timeout: _facts("SharePoint and .NET work.",
                                                    closed=True))
    vacancies = {"a": _vacancy(65, "hot_lead")}

    stats = enrich_descriptions.enrich(vacancies)

    assert stats["closed"] == 1
    assert vacancies["a"]["link_check"]["status"] == "dead"
    assert "no longer accepting" in vacancies["a"]["link_check"]["reason"]


def test_a_declared_remote_and_a_stated_salary_are_kept(monkeypatch):
    """Both arrive in the same response as the description, and both were being
    discarded. A salary stated in the vacancy is the highest of the three
    levels of trust (CLAUDE.md §5); TELECOMMUTE is the only positive proof of
    remoteness the guest page ever gives."""
    import fetch_linkedin

    monkeypatch.setattr(fetch_linkedin, "fetch_page_facts",
                        lambda url, timeout: _facts(
                            "C# and SQL Server.", workplace_type="remote",
                            salary_raw="CAD 80000-90000 YEAR"))
    vacancies = {"a": _vacancy(60, "hot_lead")}

    stats = enrich_descriptions.enrich(vacancies)

    assert stats["declared_remote"] == 1 and stats["salary_found"] == 1
    assert vacancies["a"]["workplace_type"] == "remote"
    assert vacancies["a"]["salary_raw"] == "CAD 80000-90000 YEAR"


def test_a_salary_already_known_is_not_overwritten(monkeypatch):
    """A board that stated the salary itself knows better than our parsing of
    somebody else's markup."""
    import fetch_linkedin

    monkeypatch.setattr(fetch_linkedin, "fetch_page_facts",
                        lambda url, timeout: _facts("C#.", salary_raw="USD 1 YEAR"))
    vacancies = {"a": _vacancy(60, "hot_lead", salary_raw="$120k-$140k")}

    enrich_descriptions.enrich(vacancies)

    assert vacancies["a"]["salary_raw"] == "$120k-$140k"


# --- one reader per source, and none at all for the rest -------------------

def test_a_source_with_no_reader_is_never_visited():
    """The trap this rule closes is silent. Sending LinkedIn's parser at a Reed
    page finds nothing, returns empty, and RECORDS AN ATTEMPT — so the vacancy
    is marked as tried and never looked at again. Reed contributes about a
    hundred vacancies a run, none of them with a description on the card.
    """
    vacancies = {
        "linkedin": _vacancy(60, "hot_lead", source="linkedin"),
        "reed": _vacancy(59, "hot_lead", source="reed"),
        "contractoruk": _vacancy(58, "hot_lead", source="contractoruk"),
        "outside": _vacancy(57, "hot_lead", source="outside_ir35"),
    }

    assert set(enrich_descriptions.worklist(vacancies)) == {"linkedin", "reed"}


def test_each_source_gets_its_own_reader():
    """LinkedIn needs its own page parser; Reed publishes schema.org markup,
    which any board doing the same can reuse without another parser."""
    import fetch_linkedin

    assert enrich_descriptions._reader_for("linkedin") is fetch_linkedin.fetch_page_facts
    assert enrich_descriptions._reader_for("reed") is enrich_descriptions._json_ld_facts
    assert enrich_descriptions._reader_for("contractoruk") is None
    assert enrich_descriptions._reader_for(None) is None


def test_the_json_ld_reader_finds_a_description_a_salary_and_telecommute(monkeypatch):
    """Measured on a real Reed page 2026-09-08: 2935 characters of description
    and a baseSalary, in markup no site-specific regex had to be written for."""
    import requests

    class FakeResponse:
        status_code = 200
        text = ('<html><script type="application/ld+json">'
                '{"@type":"JobPosting","description":"<p>Maintain a legacy '
                'ASP.NET platform in C#.</p>","jobLocationType":"TELECOMMUTE",'
                '"baseSalary":{"@type":"MonetaryAmount","currency":"GBP",'
                '"value":{"minValue":45000,"maxValue":48000,"unitText":"YEAR"}}}'
                '</script></html>')

        def raise_for_status(self):
            return None

    monkeypatch.setattr(requests, "get", lambda *a, **k: FakeResponse())

    facts = enrich_descriptions._json_ld_facts("https://x/1", 10)

    assert facts["description"] == "Maintain a legacy ASP.NET platform in C#."
    assert facts["workplace_type"] == "remote"
    assert facts["salary_raw"] == "GBP 45000-48000 YEAR"


def test_the_json_ld_reader_never_raises(monkeypatch):
    import requests

    def explode(*a, **k):
        raise RuntimeError("network")

    monkeypatch.setattr(requests, "get", explode)

    facts = enrich_descriptions._json_ld_facts("https://x/1", 10)

    assert facts == {"description": "", "workplace_type": None,
                     "salary_raw": None, "closed": False, "employment_types": [],
                     "failed": "no answer (RuntimeError)"}


# --- the second queue: refused only because nobody read the stack ------------

def _unread(first_seen, source="devitjobs", url=None, **extra):
    record = _vacancy(0, "rejected", source=source,
                      url=url or f"https://devitjobs.com/jobs/{'a' * 23}{first_seen[-1]}",
                      first_seen=first_seen, **extra)
    record["computed"]["description_wanted"] = True
    return record


def test_vacancies_waiting_for_their_stack_are_queued_newest_first():
    vacancies = {
        "old": _unread("2026-09-01T00:00:01"),
        "new": _unread("2026-09-30T00:00:02"),
        "mid": _unread("2026-09-15T00:00:03"),
        "read": _unread("2026-09-30T00:00:04", description_text="has text"),
        "unreadable": _unread("2026-09-30T00:00:05", source="jobs_ch"),
        "not_wanted": _vacancy(0, "rejected", source="devitjobs"),
    }
    assert enrich_descriptions.wanted_worklist(vacancies) == ["new", "mid", "old"]
    assert enrich_descriptions.wanted_worklist(vacancies, limit=1) == ["new"]


def test_the_shortlist_keeps_its_own_budget(monkeypatch):
    """A shared budget would always be spent on the shortlist first and never
    reach the second queue — the reason it has one of its own."""
    import fetch_linkedin

    monkeypatch.setattr(fetch_linkedin, "fetch_page_facts", lambda url, timeout: _facts("text"))
    monkeypatch.setattr(enrich_descriptions, "_devitjobs_facts", lambda url, timeout: _facts("C# text"))
    vacancies = {"h1": _vacancy(60, "hot_lead", url="https://x/1"),
                 "h2": _vacancy(50, "hot_lead", url="https://x/2"),
                 "u1": _unread("2026-09-30T00:00:01")}
    stats = enrich_descriptions.enrich(vacancies, limit=2, wanted_limit=5)
    assert stats["considered"] == 3 and stats["unread_stack"] == 1
    assert vacancies["u1"]["description_text"] == "C# text"


class _Response:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


def test_devitjobs_is_read_from_the_api_its_page_calls(monkeypatch):
    import requests

    asked = []

    def fake_get(url, headers=None, timeout=None):
        asked.append(url)
        return _Response({
            "description": "<p>We maintain an ERP.</p>",
            "requirementsMustTextArea": "- C# and ASP.NET\n- SQL Server",
            "requirementsNiceTextArea": "",
            "responsibilitiesTextArea": "- Keep it running",
            "workplace": "remote", "jobType": "Full-Time",
            "isDisabledOrOutdated": False, "isPaused": False,
        })

    monkeypatch.setattr(requests, "get", fake_get)
    monkeypatch.setattr(enrich_descriptions, "DEVITJOBS_PAUSE_SECONDS", 0)
    facts = enrich_descriptions._devitjobs_facts(
        "https://devitjobs.uk/jobs/6ab43e4a59a9dc5c1ffe09f7", 10)
    assert asked == ["https://devitjobs.uk/api/job/6ab43e4a59a9dc5c1ffe09f7"]
    assert "We maintain an ERP." in facts["description"]
    assert "Requirements: - C# and ASP.NET" in facts["description"]
    assert "Nice to have" not in facts["description"], "an empty section is left out"
    assert facts["workplace_type"] == "remote"
    assert facts["employment_types"] == ["full-time"]
    assert facts["closed"] is False


def test_a_devitjobs_link_of_another_shape_is_not_requested(monkeypatch):
    import requests

    monkeypatch.setattr(requests, "get", lambda *a, **k: pytest.fail("no request expected"))
    facts = enrich_descriptions._devitjobs_facts("https://devitjobs.com/jobs/some-slug", 10)
    assert facts["description"] == ""


def test_linkedin_pages_are_read_with_a_pause_between_them(monkeypatch, pauses):
    """A full walk of LinkedIn's search leaves a thousand vacancies to read;
    a reader without a pause would ask for them back to back (2026-10-03)."""
    import fetch_linkedin

    monkeypatch.setattr(fetch_linkedin, "fetch_page_facts",
                        lambda url, timeout: _facts("C# and ASP.NET."))
    vacancies = {k: _vacancy(60, "hot_lead", url=f"https://x/{k}") for k in "abc"}
    enrich_descriptions.enrich(vacancies)
    assert pauses == [enrich_descriptions.READ_PAUSE_SECONDS["linkedin"]] * 3


def test_a_board_read_once_a_vacancy_gets_no_pause(monkeypatch, pauses):
    """The pause is for a search walked page by page, not every board."""
    monkeypatch.setattr(enrich_descriptions, "_json_ld_facts",
                        lambda url, timeout: _facts("C# and ASP.NET."))
    vacancies = {"a": _vacancy(60, "hot_lead", source="reed")}
    assert enrich_descriptions.enrich(vacancies)["fetched"] == 1
    assert pauses == []


def test_with_no_limit_given_every_page_waiting_is_read_and_wanted_false_reads_the_shortlist_only(monkeypatch):
    """Task 0168: no page budget (it was 300 and 1000; the top run 300 and
    200 over 189 LinkedIn pairs). `wanted=False`: the refused ones waiting on
    their stack are left to the read of the unread vacancies."""
    import fetch_linkedin

    monkeypatch.setattr(fetch_linkedin, "fetch_page_facts", lambda url, timeout: _facts("text"))
    monkeypatch.setattr(enrich_descriptions, "_devitjobs_facts", lambda url, timeout: _facts("C# text"))

    def base():
        head = {f"h{n}": _vacancy(60 - n % 50, "hot_lead", url=f"https://x/{n}") for n in range(450)}
        wanted = {f"u{n}": _unread(f"2026-09-30T00:{n // 60:02d}:{n % 60:02d}") for n in range(1200)}
        return {**head, **wanted}

    assert not hasattr(enrich_descriptions, "DEFAULT_LIMIT") and not hasattr(enrich_descriptions, "WANTED_LIMIT")
    stats = enrich_descriptions.enrich(base())
    assert stats["considered"] == 1650 and stats["unread_stack"] == 1200
    stats = enrich_descriptions.enrich(base(), wanted=False)
    assert stats["considered"] == 450 and stats["unread_stack"] == 0


# --- task 0144: a failed request, 4dayweek, one vacancy read now ---------------

def test_a_request_that_failed_is_tried_again_after_a_day_not_a_month(monkeypatch):
    """2026-11-24: two LinkedIn pages read while LinkedIn answered 429 kept no
    text and were held back for 30 days; read at midday one gave 11 563
    characters."""
    import fetch_linkedin

    monkeypatch.setattr(fetch_linkedin, "fetch_page_facts",
                        lambda url, timeout: {**_facts(""), "failed": "HTTP 429"})
    vacancies = {"a": _vacancy(60, "hot_lead")}
    enrich_descriptions.enrich(vacancies)
    assert vacancies["a"]["description_fetch"]["failed"] == "HTTP 429"
    assert enrich_descriptions.worklist(vacancies) == []   # not twice in one day
    vacancies["a"]["description_fetch"]["attempted_at"] = "2026-01-01T00:00:00+00:00"
    assert enrich_descriptions.worklist(vacancies) == ["a"]


def test_a_reader_that_raises_counts_as_a_failed_request(monkeypatch):
    import fetch_linkedin

    def boom(url, timeout):
        raise RuntimeError("network")

    monkeypatch.setattr(fetch_linkedin, "fetch_page_facts", boom)
    vacancies = {"a": _vacancy(60, "hot_lead")}
    enrich_descriptions.enrich(vacancies)
    assert vacancies["a"]["description_fetch"]["failed"].startswith("no answer")


def test_the_linkedin_reader_names_the_http_error(monkeypatch):
    import requests

    import fetch_linkedin

    class Limited:
        status_code = 429
        text = ""

        def raise_for_status(self):
            raise requests.HTTPError("429", response=self)

    monkeypatch.setattr(requests, "get", lambda *a, **k: Limited())
    facts = fetch_linkedin.fetch_page_facts("https://www.linkedin.com/jobs/view/1", 10)
    assert facts["failed"] == "HTTP 429" and facts["description"] == ""


FOUR_DAY_PAGE = """<html><body><nav>Jobs Companies Pro Sign in</nav>
<section aria-labelledby="job-role-heading"><h2 id="job-role-heading">About the role</h2>
<div class="mt-4"><article class="prose prose-slate"><p>Join Infiterra.</p>
<ul><li><p>Develop .NET web applications (.NET Framework 4.8 and .NET 10).</p></li>
<li><p>SQL Server &amp; clean code.</p></li></ul></article></div></section>
<section aria-labelledby="company-heading"><article class="prose">About the company</article></section>
</body></html>"""


def test_a_4dayweek_page_gives_the_about_the_role_text_alone():
    """2026-11-24: the board's old /remote-job/ links answer 308 to /job/,
    which serves the whole text with no "Pro" wall and no JobPosting markup."""
    text = enrich_descriptions.page_facts_4dayweek(FOUR_DAY_PAGE)["description"]
    assert text.startswith("Join Infiterra.")
    assert ".NET Framework 4.8" in text and "SQL Server & clean code." in text
    assert "About the company" not in text and "Sign in" not in text
    assert enrich_descriptions.page_facts_4dayweek("<html>a shell</html>")["description"] == ""


def test_4dayweek_vacancies_are_read_with_their_own_reader(monkeypatch):
    monkeypatch.setattr(enrich_descriptions, "_4dayweek_facts",
                        lambda url, timeout: _facts("C# and SQL Server."))
    vacancies = {"a": _vacancy(60, "long_shot", source="4dayweek")}
    assert enrich_descriptions.enrich(vacancies)["fetched"] == 1
    assert vacancies["a"]["description_text"] == "C# and SQL Server."


def test_read_now_writes_the_page_into_the_base_and_keeps_the_rest(isolated_data_dir, monkeypatch):
    import db
    import fetch_linkedin
    import kb

    kb.save_vacancies({"v1": {"id": "v1", "source": "linkedin", "url": "https://x/v1", "title": "Dev",
                              "description_text": "", "note": "kept",
                              "computed": {"score": 19, "classification": "long_shot"}}})
    monkeypatch.setattr(fetch_linkedin, "fetch_page_facts",
                        lambda url, timeout: _facts("C# and SQL Server. " * 10, workplace_type="remote"))
    record = enrich_descriptions.read_now("v1")
    assert record["description_text"].startswith("C# and SQL Server.")
    stored = db.load_vacancy("v1")
    assert stored["description_text"].startswith("C# and SQL Server.")
    assert stored["workplace_type"] == "remote" and stored["note"] == "kept"
    assert stored["computed"]["score"] == 19
    assert enrich_descriptions.read_now("nope") is None


def test_a_page_that_answers_404_is_a_dead_link_not_a_failed_request(monkeypatch):
    """2026-11-24: the Oovity page answered 404; LinkedIn's guest API said
    "No longer accepting applications". 404 and 410 are dead (CLAUDE.md §5)."""
    import fetch_linkedin

    monkeypatch.setattr(fetch_linkedin, "fetch_page_facts",
                        lambda url, timeout: {**_facts(""), "failed": "HTTP 404"})
    vacancies = {"a": _vacancy(60, "hot_lead")}
    enrich_descriptions.enrich(vacancies)
    assert "failed" not in vacancies["a"]["description_fetch"]
    assert vacancies["a"]["link_check"]["status"] == "dead"
    assert vacancies["a"]["link_check"]["reason"] == "the page answers HTTP 404"


# --- task 0166: "no description" is the group's -------------------------------

def test_a_kept_copy_with_no_reader_is_read_through_a_copy_that_has_one():
    vacancies = {
        "kept": _vacancy(60, "hot_lead", source="weworkremotely_free"),   # no reader
        "copy-b": _vacancy(0, "rejected", source="reed", url="https://reed/1", duplicate_of="kept"),
        "copy-a": _vacancy(0, "rejected", source="nowhere", url="https://n/1", duplicate_of="kept"),
        "alone": _vacancy(50, "hot_lead", source="nowhere"),
    }
    assert enrich_descriptions.worklist(vacancies) == ["copy-b"]
    # a copy tried lately is not asked again, and the next readable one is not there
    vacancies["copy-b"]["description_fetch"] = {"attempted_at": enrich_descriptions._now(), "chars": 0}
    assert enrich_descriptions.worklist(vacancies) == []


def test_the_kept_copy_s_own_page_comes_before_a_copy_s():
    vacancies = {
        "kept": _vacancy(60, "hot_lead", source="linkedin"),
        "copy": _vacancy(0, "rejected", source="reed", url="https://reed/1", duplicate_of="kept"),
    }
    assert enrich_descriptions.worklist(vacancies) == ["kept"]
    vacancies["kept"]["description_fetch"] = {"attempted_at": enrich_descriptions._now(), "chars": 0,
                                              "failed": "429"}
    assert enrich_descriptions.worklist(vacancies) == ["copy"]


def test_the_engagement_is_read_on_the_kept_copy_s_page_only():
    vacancies = {
        "kept": _vacancy(60, "hot_lead", description="has text", source="nowhere"),
        "copy": _vacancy(0, "rejected", source="reed", url="https://reed/1", duplicate_of="kept"),
    }
    assert enrich_descriptions.worklist(vacancies, need_employment_types=True) == []


def test_a_wanted_description_is_read_through_a_copy_too():
    vacancies = {
        "kept": _vacancy(20, "rejected", source="nowhere", first_seen="2026-12-08",
                         computed={"classification": "rejected", "description_wanted": True}),
        "copy": _vacancy(0, "rejected", source="reed", url="https://reed/1", duplicate_of="kept"),
    }
    assert enrich_descriptions.wanted_worklist(vacancies) == ["copy"]
