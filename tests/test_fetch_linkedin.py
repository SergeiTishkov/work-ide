"""
Tests for the LinkedIn parser.

This is the project's only HTML source: the guest page is undocumented and can
change any day. So what is checked is not only "it parses correct markup" but
— more importantly — "with changed markup it returns ZERO and an error rather
than a stream of rubbish". A silently poisoned database is worse than an empty one.
"""
import json

import pytest

import fetch_linkedin


# A snapshot of the real markup, taken 2026-08-04 (cut down to two cards).
SNAPSHOT = """
<li>
  <div class="base-card relative job-search-card">
    <a class="base-card__full-link" href="https://il.linkedin.com/jobs/view/dotnet-developer-at-ravendb-4123456789?trk=guest">
    </a>
    <div class="base-search-card__info">
      <h3 class="base-search-card__title">
        Dotnet Developer
      </h3>
      <h4 class="base-search-card__subtitle">
        <a class="hidden-nested-link" href="https://il.linkedin.com/company/ravendb">RavenDB</a>
      </h4>
      <div class="base-search-card__metadata">
        <span class="job-search-card__location">Hadera, Haifa District, Israel</span>
        <time class="job-search-card__listdate" datetime="2026-08-01">2 days ago</time>
      </div>
    </div>
  </div>
</li>
<li>
  <div class="base-card relative job-search-card">
    <a class="base-card__full-link" href="https://ch.linkedin.com/jobs/view/net-engineer-at-acme-9876543210?trk=guest">
    </a>
    <div class="base-search-card__info">
      <h3 class="base-search-card__title">.NET Engineer</h3>
      <h4 class="base-search-card__subtitle">
        <a class="hidden-nested-link" href="https://ch.linkedin.com/company/acme">Acme AG</a>
      </h4>
      <div class="base-search-card__metadata">
        <span class="job-search-card__location">Z&uuml;rich, Switzerland</span>
      </div>
    </div>
  </div>
</li>
"""

# What arrives if LinkedIn changes its markup: cards in place, classes different.
CHANGED_LAYOUT = """
<li><div class="jobCard"><span class="jobCard__heading">Dotnet Developer</span>
<span class="jobCard__org">RavenDB</span></div></li>
<li><div class="jobCard"><span class="jobCard__heading">.NET Engineer</span>
<span class="jobCard__org">Acme AG</span></div></li>
"""


def _parse(page_html, location="Israel"):
    return [rec for card in fetch_linkedin._CARD_RE.findall(page_html)
            for rec in [fetch_linkedin._card_to_common_schema(card, location)]
            if rec is not None]


def test_snapshot_parses_into_complete_records():
    records = _parse(SNAPSHOT)
    assert len(records) == 2

    first = records[0]
    assert first["title"] == "Dotnet Developer"
    assert first["company"] == "RavenDB"
    assert first["url"].startswith("https://il.linkedin.com/jobs/view/")
    assert "?" not in first["url"], "tracking parameters must not reach the id"
    assert first["location_raw"] == "Hadera, Haifa District, Israel"
    assert first["posted_at"] == "2026-08-01"
    # NOT True. Measured 2026-08-11: the guest search ignores f_WT entirely —
    # the same job id comes back under "on-site", "remote" and "hybrid" alike —
    # so claiming remoteness from the query was a fabrication, and it was
    # clearing the remote gate for every LinkedIn vacancy in the base.
    assert first["remote"] is None, "a card says nothing about the arrangement"
    assert first["workplace_type"] is None, "only the vacancy page can say"


def test_html_entities_are_decoded():
    """Otherwise «Z&uuml;rich» and «&amp;» would go into the report instead of text."""
    records = _parse(SNAPSHOT, location="Switzerland")
    assert records[1]["location_raw"] == "Zürich, Switzerland"


def test_market_is_recorded_as_a_tag():
    """The queried country is more dependable than free text on the card, and the
    report needs it to show which market the vacancy was found in."""
    records = _parse(SNAPSHOT, location="Israel")
    assert "market:Israel" in records[0]["tags"]


def test_changed_layout_yields_nothing_rather_than_garbage():
    """The source's main safety net: better zero records and an explicit error
    than rubbish that quietly poisons the database and surfaces as a vacancy."""
    assert _parse(CHANGED_LAYOUT) == []


def test_card_without_mandatory_fields_is_skipped():
    """Ads and «similar companies» blocks arrive as the same <li>."""
    promo = '<li><div class="base-card"><h3 class="base-search-card__title">Advert</h3></div></li>' 
    assert _parse(promo) == []


def test_fetch_reports_format_change_as_an_error(monkeypatch):
    """When cards are present but not one can be parsed, that is a format failure,
    and it has to reach state.json rather than look like «the market is empty»."""
    monkeypatch.setattr(fetch_linkedin, "_fetch_page",
                        lambda *a, **k: CHANGED_LAYOUT)
    monkeypatch.setattr(fetch_linkedin.time, "sleep", lambda *_: None)

    records, note = fetch_linkedin.fetch(keywords=["C#"], locations=["Israel"], max_pages=1)
    assert records == []
    assert "the page format changed" in note


def test_fetch_deduplicates_across_keywords(monkeypatch):
    """One vacancy is found by several keywords — it must enter the database once,
    or duplicates multiply by the number of words."""
    monkeypatch.setattr(fetch_linkedin, "_fetch_page", lambda *a, **k: SNAPSHOT)
    monkeypatch.setattr(fetch_linkedin.time, "sleep", lambda *_: None)

    records, _ = fetch_linkedin.fetch(
        keywords=["C#", ".NET"], locations=["Israel"], max_pages=1
    )
    assert len(records) == 2


# ---------------------------------------------------------------------------
# Paging. Until 2026-10-02 the fetcher stepped by an assumed 25 cards and
# stopped when "fewer than 25" came — and the guest search serves ten, so every
# pair ended after its first page and max_pages did nothing.
# ---------------------------------------------------------------------------

def _card(job_id, posted="2026-10-01", title="C# Developer", where="London"):
    return (f'<li><div class="base-card"><a class="base-card__full-link" '
            f'href="https://uk.linkedin.com/jobs/view/dev-{job_id}?trk=guest"></a>'
            f'<h3 class="base-search-card__title">{title}</h3>'
            f'<h4 class="base-search-card__subtitle"><a>Company {job_id}</a></h4>'
            f'<span class="job-search-card__location">{where}</span>'
            f'<time datetime="{posted}">1 day ago</time></div></li>')


def _pages(total, size=10):
    """A fake search: `total` vacancies served `size` at a time from `start`;
    past the end it repeats the last page, as the guest search does."""
    calls = []

    def fake(keyword, location, start, timeout, posted_within_days=None):
        calls.append({"keyword": keyword, "start": start, "within": posted_within_days})
        first = min(start, max(total - size, 0))
        return "".join(_card(1000 + i) for i in range(first, min(first + size, total)))
    return fake, calls


def _quiet(monkeypatch, fake):
    monkeypatch.setattr(fetch_linkedin, "_fetch_page", fake)
    monkeypatch.setattr(fetch_linkedin.time, "sleep", lambda *_: None)


def test_paging_steps_by_the_cards_actually_received(monkeypatch):
    fake, calls = _pages(35)
    _quiet(monkeypatch, fake)
    records, note = fetch_linkedin.fetch(keywords=["C#"], locations=["UK"],
                                         max_pages=10, enrich_limit=0)
    assert [c["start"] for c in calls][:4] == [0, 10, 20, 30]
    assert len(records) == 35, "every page of the list is read, not only the first"


def test_paging_stops_when_a_page_brings_nothing_new(monkeypatch):
    """Past the end the guest search repeats its last cards instead of
    answering empty: a repeated page is the end of the list."""
    fake, calls = _pages(20)
    _quiet(monkeypatch, fake)
    records, _ = fetch_linkedin.fetch(keywords=["C#"], locations=["UK"],
                                      max_pages=10, enrich_limit=0)
    assert len(records) == 20
    assert len(calls) == 3, "two pages of news, one repeat, then stop"


def test_two_empty_pages_in_a_row_end_the_list(monkeypatch):
    calls = []

    def fake(keyword, location, start, timeout, posted_within_days=None):
        calls.append(start)
        return "".join(_card(i) for i in range(start, start + 10)) if start < 10 else ""
    _quiet(monkeypatch, fake)
    records, _ = fetch_linkedin.fetch(keywords=["C#"], locations=["UK"],
                                      max_pages=10, enrich_limit=0)
    assert len(records) == 10 and calls == [0, 10, 20]


def test_one_empty_page_in_the_middle_is_stepped_over(monkeypatch):
    """Measured 2026-10-03: a walk of 100 pages met ten empty ones scattered
    through a list that went on after each. Stopping at the first lost the
    rest of the list."""
    def fake(keyword, location, start, timeout, posted_within_days=None):
        if start == 30 or start >= 60:
            return ""
        return "".join(_card(i) for i in range(start, start + 10))
    _quiet(monkeypatch, fake)
    records, _ = fetch_linkedin.fetch(keywords=["C#"], locations=["UK"],
                                      max_pages=20, enrich_limit=0, split_at_ceiling=False)
    assert len(records) == 50, "the pages after the hole are read too"


# ---------------------------------------------------------------------------
# The ceiling. The anonymous guest search serves 100 results per query and an
# empty page at start=100 however long the list (2026-10-03: 736 postings in
# the UK, 100 served). A query that reaches it is split into narrower ones.
# ---------------------------------------------------------------------------

def _ceiling_search(calls, sizes=None):
    """Every query serves `sizes.get(location, 100)` cards, and nothing from
    start=100 on — the guest search as measured. Card ids are unique per
    (keywords, location), so narrower queries bring vacancies of their own."""
    sizes = sizes or {}

    def fake(keyword, location, start, timeout, posted_within_days=None):
        calls.append((keyword, location, start))
        total = min(sizes.get(location, 100), fetch_linkedin.RESULTS_CEILING)
        if start >= total:
            return ""
        base = abs(hash((keyword, location))) % 10_000_000 * 1000
        return "".join(_card(base + i) for i in range(start, min(start + 10, total)))
    return fake


def test_a_query_at_the_ceiling_is_split_into_narrower_ones(monkeypatch):
    calls = []
    _quiet(monkeypatch, _ceiling_search(calls))
    records, note = fetch_linkedin.fetch(keywords=["C# developer"], locations=["United Kingdom"],
                                         enrich_limit=0)
    queries = {(k, loc) for k, loc, _ in calls}
    assert ("remote C# developer", "United Kingdom") in queries
    for region in fetch_linkedin.SPLIT_REGIONS["United Kingdom"]:
        assert ("C# developer", region) in queries
    expected = 100 * (2 + len(fetch_linkedin.SPLIT_REGIONS["United Kingdom"]))
    assert len(records) == expected
    assert "1 at the ceiling" in note


def test_skipped_countries_are_not_searched(monkeypatch):
    """Task 0050: countries whose searches found nothing for the shortlist in
    five runs are left out of LinkedIn's walk, not out of the markets."""
    calls = []
    _quiet(monkeypatch, _ceiling_search(calls))
    fetch_linkedin.fetch(keywords=["C#"], locations=["Iceland", "France"], enrich_limit=0,
                         split_at_ceiling=False, skip_locations=["France"])
    assert {location for _, location, _ in calls} == {"Iceland"}


def test_the_ceiling_costs_one_request_not_a_walk_to_max_pages(monkeypatch):
    calls = []
    _quiet(monkeypatch, _ceiling_search(calls))
    fetch_linkedin.fetch(keywords=["C#"], locations=["Iceland"], enrich_limit=0,
                         split_at_ceiling=False)
    assert [start for _, _, start in calls] == list(range(0, 110, 10))


def test_a_region_found_vacancy_belongs_to_the_country(monkeypatch):
    """The market is the country searched for, not the region the narrower
    query named: segments and the hiring country read the market tag."""
    calls = []
    _quiet(monkeypatch, _ceiling_search(calls))
    records, _ = fetch_linkedin.fetch(keywords=["C# developer"], locations=["Germany"],
                                      enrich_limit=0)
    assert {t for r in records for t in r["tags"]} == {"market:Germany"}


def test_a_record_names_every_query_that_served_it(monkeypatch):
    """Task 0050: the yield of a query is what it alone finds."""
    def fake(keyword, location, start, timeout, posted_within_days=None):
        if start:
            return ""
        ids = {"C#": [1, 2], ".NET": [2, 3]}[keyword]
        return "".join(_card(i) for i in ids)
    _quiet(monkeypatch, fake)
    records, _ = fetch_linkedin.fetch(keywords=["C#", ".NET"], locations=["Israel"], enrich_limit=0)
    found = {r["url"].rsplit("-", 1)[-1].split("?")[0]: r["found_by"] for r in records}
    assert found == {"1": ["C# @ Israel"], "2": ["C# @ Israel", ".NET @ Israel"], "3": [".NET @ Israel"]}


def test_a_query_below_the_ceiling_is_not_split(monkeypatch):
    calls = []
    _quiet(monkeypatch, _ceiling_search(calls, sizes={"United Kingdom": 42}))
    records, note = fetch_linkedin.fetch(keywords=["C# developer"],
                                         locations=["United Kingdom"], enrich_limit=0)
    assert {loc for _, loc, _ in calls} == {"United Kingdom"}
    assert len(records) == 42 and "0 at the ceiling" in note


def test_a_country_without_regions_is_split_by_remote_only(monkeypatch):
    calls = []
    _quiet(monkeypatch, _ceiling_search(calls))
    fetch_linkedin.fetch(keywords=["C# developer"], locations=["Iceland"], enrich_limit=0)
    assert {(k, loc) for k, loc, _ in calls} == {("C# developer", "Iceland"),
                                                ("remote C# developer", "Iceland")}


def test_a_remote_query_is_not_made_more_remote(monkeypatch):
    calls = []
    _quiet(monkeypatch, _ceiling_search(calls))
    fetch_linkedin.fetch(keywords=["remote .NET"], locations=["Iceland"], enrich_limit=0)
    assert {k for k, _, _ in calls} == {"remote .NET"}


def test_splitting_can_be_switched_off(monkeypatch):
    calls = []
    _quiet(monkeypatch, _ceiling_search(calls))
    fetch_linkedin.fetch(keywords=["C# developer"], locations=["United Kingdom"],
                         enrich_limit=0, split_at_ceiling=False)
    assert {loc for _, loc, _ in calls} == {"United Kingdom"}


def test_every_split_region_names_its_country():
    for country, regions in fetch_linkedin.SPLIT_REGIONS.items():
        for region in regions:
            assert region.endswith(country), (country, region)


def test_max_pages_caps_a_long_list(monkeypatch):
    fake, calls = _pages(500)
    _quiet(monkeypatch, fake)
    records, _ = fetch_linkedin.fetch(keywords=["C#"], locations=["UK"],
                                      max_pages=3, enrich_limit=0)
    assert len(calls) == 3 and len(records) == 30


def test_a_page_another_keyword_already_found_does_not_end_the_pair(monkeypatch):
    """The second keyword's first page may be all vacancies the first keyword
    found. That page still moved on — its second page must be read."""
    fake, calls = _pages(25)
    _quiet(monkeypatch, fake)
    records, _ = fetch_linkedin.fetch(keywords=["C#", ".NET"], locations=["UK"],
                                      max_pages=10, enrich_limit=0)
    assert len(records) == 25, "each vacancy once"
    assert [c["start"] for c in calls if c["keyword"] == ".NET"] == [0, 10, 20, 30]


def test_the_date_window_reaches_the_request(monkeypatch):
    fake, calls = _pages(5)
    _quiet(monkeypatch, fake)
    fetch_linkedin.fetch(keywords=["C#"], locations=["UK"], enrich_limit=0,
                         posted_within_days=3)
    assert calls[0]["within"] == 3


def test_search_url_asks_for_the_posting_window():
    url = fetch_linkedin.search_url(".NET developer", "United Kingdom", 20, 7)
    assert "f_TPR=r604800" in url and "start=20" in url
    assert "keywords=.NET+developer" in url
    assert "f_TPR" not in fetch_linkedin.search_url("C#", "UK", 0, None)
    assert "f_TPR" not in fetch_linkedin.search_url("C#", "UK", 0, 0), "0 means any age"


def test_a_dropped_connection_is_asked_once_more(monkeypatch):
    import requests

    fake, _ = _pages(5)
    attempts = []

    def dropped_once(*args):
        attempts.append(args[2])
        if len(attempts) == 1:
            raise requests.ConnectionError("Remote end closed connection without response")
        return fake(*args)
    _quiet(monkeypatch, dropped_once)
    records, note = fetch_linkedin.fetch(keywords=["C#"], locations=["UK"], enrich_limit=0)
    assert len(records) == 5 and "connection dropped 1 times" in note


def test_a_rate_limited_page_is_asked_once_more(monkeypatch):
    import requests

    fake, _ = _pages(5)
    attempts = []

    def limited_once(*args):
        attempts.append(args[2])
        if len(attempts) == 1:
            response = requests.Response()
            response.status_code = 429
            raise requests.HTTPError(response=response)
        return fake(*args)
    _quiet(monkeypatch, limited_once)
    records, note = fetch_linkedin.fetch(keywords=["C#"], locations=["UK"], enrich_limit=0)
    assert len(records) == 5 and "errors" not in note
    assert attempts[:2] == [0, 0]


def _limited(times, fake):
    """A page source answering 429 to the first `times` requests."""
    import requests

    attempts = []

    def limited(*args):
        attempts.append(args[2])
        if len(attempts) <= times:
            response = requests.Response()
            response.status_code = 429
            raise requests.HTTPError(response=response)
        return fake(*args)
    return limited, attempts


def _sleeps(monkeypatch, fake):
    slept = []
    monkeypatch.setattr(fetch_linkedin, "_fetch_page", fake)
    monkeypatch.setattr(fetch_linkedin.time, "sleep", slept.append)
    return slept


def test_a_429_is_waited_out_briefly_then_longer_in_a_row_before_the_page_is_given_up(monkeypatch):
    fake, _ = _pages(5)
    limited, attempts = _limited(len(fetch_linkedin.RATE_LIMIT_BACKOFF), fake)
    slept = _sleeps(monkeypatch, limited)
    records, note = fetch_linkedin.fetch(keywords=["C#"], locations=["UK"], enrich_limit=0)
    assert len(records) == 5 and "errors" not in note
    assert attempts[:len(fetch_linkedin.RATE_LIMIT_BACKOFF) + 1] == [0] * (len(fetch_linkedin.RATE_LIMIT_BACKOFF) + 1)
    backoff = list(fetch_linkedin.RATE_LIMIT_BACKOFF)
    assert slept[:len(backoff)] == backoff
    assert backoff[0] <= 5, "task 0163: 3 s after a 429 went through in 0.94 of cases"
    assert backoff == sorted(backoff) and backoff[-1] >= 60, "a run of 429s waits longer each time"

    fake, _ = _pages(5)
    limited, _ = _limited(len(fetch_linkedin.RATE_LIMIT_BACKOFF) + 1, fake)
    _sleeps(monkeypatch, limited)
    records, note = fetch_linkedin.fetch(keywords=["C#"], locations=["UK"], enrich_limit=0)
    assert records == [] and "errors: C#/UK: HTTPError" in note


def test_each_wait_is_said_on_the_walks_count_before_it_starts(monkeypatch):
    """Task 0154: on 2026-12-07 a walk waiting out 429s logged nothing for an
    hour and was taken for hung."""
    import progress

    fake, _ = _pages(5)
    limited, _ = _limited(2, fake)
    slept = _sleeps(monkeypatch, limited)
    said = []
    monkeypatch.setattr(progress, "log", lambda line: said.append((line, len(slept))))
    fetch_linkedin.walk_pairs([("C#", "UK", 1)], lambda *_: None, split_at_ceiling=False)
    waits = [(line, before) for line, before in said if "429" in line]
    assert [before for _, before in waits] == [0, 1], "said before each wait, not after"
    assert waits[0][0] == ("   linkedin pages (estimated): 0/16 (0%) - 429 on C# / UK, page 1: waiting 3 s, "
                           "then try 2 of 9; 1 in this walk")
    assert "waiting 3 s, then try 3 of 9; 2 in this walk" in waits[1][0]


def test_the_walk_counts_pages_against_the_estimate_from_its_start(monkeypatch):
    """Task 0155: the app draws the step's bar from the first percentage.
    By pairs, the first came after the first pair, an hour in under 429s,
    and a pair is 0.5% of 189: the count is of pages, against an estimate."""
    import progress

    fake, _ = _pages(40)
    _sleeps(monkeypatch, fake)
    monkeypatch.setattr(progress, "PROGRESS_EVERY", 0)
    said = []
    monkeypatch.setattr(progress, "log", said.append)
    fetch_linkedin.walk_pairs([("C#", "UK", 3), ("C#", "DE", 7)], lambda *_: None,
                              split_at_ceiling=False, expected_pages=[3, 10])
    assert said[0] == "   linkedin pages (estimated): 0/13 (0%)"
    assert said[1] == ("   linkedin pages (estimated): 0/13 (0%) - pair 1/2: reading C# / UK, "
                       "the last 3 days, ~3 pages")
    second = next(i for i, line in enumerate(said) if "pair 2/2: reading" in line)
    first_pair = " ".join(said[:second])
    assert "1/13 (7%)" in first_pair and "2/13 (15%)" in first_pair
    assert "4/13" not in first_pair, "a pair past its estimate does not count on"
    assert said[second].startswith("   linkedin pages (estimated): 3/13 (23%)")
    assert any(line.startswith("   linkedin pages (estimated): 4/13 (30%)") and "pair 2/2: C# / DE, page 1"
               in line for line in said[second:])


def test_the_walk_writes_each_request_page_and_pair_to_its_event_log(monkeypatch, tmp_path):
    """Task 0158: how many 429s, how many pages read, how many came back
    empty or unparsed, per pair, for an agent and tools/linkedin_watch.py."""
    import json

    fake, _ = _pages(15)
    limited, _ = _limited(1, fake)
    _sleeps(monkeypatch, limited)
    events = fetch_linkedin.EventLog(tmp_path / "runs" / "linkedin_events.jsonl")
    fetch_linkedin.walk_pairs([("C#", "UK", 3)], lambda *_: None, split_at_ceiling=False,
                              expected_pages=[2], events=events)
    lines = [json.loads(line) for line in events.path.read_text(encoding="utf-8").splitlines()]
    kinds = [e["kind"] for e in lines]
    assert kinds[0] == "walk_start" and kinds[1] == "pair_start" and kinds[-1] == "walk_end"
    assert kinds[-2] == "pair_end"
    requests = [e for e in lines if e["kind"] == "request"]
    assert [(e["status"], e["attempt"], e.get("wait")) for e in requests[:2]] == [(429, 1, 3), (200, 2, None)]
    assert all(e["query"] == "C#" and e["location"] == "UK" and "ms" in e and e["t"] for e in requests)
    pages = [e for e in lines if e["kind"] == "page"]
    assert [(e["page"], e["cards"], e["parsed"], e["new"]) for e in pages[:2]] == [(1, 10, 10, 10), (2, 10, 10, 5)]
    end = lines[-2]
    assert (end["pages"], end["pages_estimated"], end["vacancies"], end["failed"]) == (3, 2, 15, False)


def test_an_event_log_that_cannot_be_written_does_not_stop_the_walk(monkeypatch, tmp_path):
    (tmp_path / "file").write_text("", encoding="utf-8")
    events = fetch_linkedin.EventLog(tmp_path / "file" / "events.jsonl")   # a folder that is a file
    events("walk_start", pairs=1)
    events("pair_start", number=1)
    assert events.broken


def _stuck_on(location, start, tries, fake):
    """A page source answering 429 to `tries` requests for one page."""
    import requests

    asked = []

    def stuck(keyword, where, at, *rest):
        asked.append((where, at))
        if where == location and at == start and sum(1 for a in asked if a == (location, start)) <= tries:
            response = requests.Response()
            response.status_code = 429
            raise requests.HTTPError(response=response)
        return fake(keyword, where, at, *rest)
    return stuck, asked


def test_a_query_given_up_goes_on_from_its_page_at_the_end_of_the_walk(monkeypatch):
    """Task 0159 (the owner, 2026-12-07): a page that failed every try put
    off, not lost: its pair is read again after the others, from that page."""
    tries = len(fetch_linkedin.RATE_LIMIT_BACKOFF) + 1
    fake, _ = _pages(35)
    stuck, asked = _stuck_on("UK", 20, tries, fake)
    _sleeps(monkeypatch, stuck)
    got = []
    fetch_linkedin.walk_pairs([("C#", "UK", 3), ("C#", "DE", 3)],
                              lambda k, l, records, info: got.append((l, len(records), info)),
                              split_at_ceiling=False)
    assert [(l, n, info["failed"]) for l, n, info in got] == [("UK", 20, True), ("DE", 35, False),
                                                              ("UK", 15, False)]
    assert got[2][2]["started_at"] == got[0][2]["started_at"], "covered from its first read"
    uk = [at for where, at in asked if where == "UK"]
    assert uk[:2] == [0, 10] and uk[2:2 + tries] == [20] * tries
    assert uk[2 + tries:] == [20, 30, 40], "after the others, from the page it stopped at, not page 1"
    assert [where for where, _ in asked].index("DE") < len(asked) - 3


def test_a_pair_put_off_alone_waits_and_is_given_up_after_twenty_failures(monkeypatch, tmp_path):
    """Task 0160 (the owner, 2026-12-07): "20 failures at 120 seconds is the
    limit"; a pair with no other to hide behind waits 120 s between tries."""
    import json

    tries = len(fetch_linkedin.RATE_LIMIT_BACKOFF) + 1
    fake, _ = _pages(35)
    stuck, _ = _stuck_on("UK", 20, tries * fetch_linkedin.MAX_PAIR_FAILURES, fake)
    slept = _sleeps(monkeypatch, stuck)
    events = fetch_linkedin.EventLog(tmp_path / "events.jsonl")
    got = []
    fetch_linkedin.walk_pairs([("C#", "UK", 3)], lambda k, l, records, info: got.append(info["failed"]),
                              split_at_ceiling=False, events=events)
    assert got == [True] * fetch_linkedin.MAX_PAIR_FAILURES
    kinds = [json.loads(line)["kind"] for line in events.path.read_text(encoding="utf-8").splitlines()]
    assert kinds.count("query_resumed") == fetch_linkedin.MAX_PAIR_FAILURES - 1
    assert kinds.count("pair_given_up") == 1
    assert slept.count(fetch_linkedin.LONE_RETRY_SECONDS) >= fetch_linkedin.MAX_PAIR_FAILURES - 1
    assert kinds.count("pair_waits") == fetch_linkedin.MAX_PAIR_FAILURES - 1


def test_a_pair_that_gets_through_before_the_limit_is_read_to_its_end(monkeypatch):
    tries = len(fetch_linkedin.RATE_LIMIT_BACKOFF) + 1
    fake, _ = _pages(35)
    stuck, _ = _stuck_on("UK", 20, tries * 5, fake)
    _sleeps(monkeypatch, stuck)
    got = []
    fetch_linkedin.walk_pairs([("C#", "UK", 3)], lambda k, l, records, info: got.append((len(records), info)),
                              split_at_ceiling=False)
    assert [info["failed"] for _n, info in got] == [True] * 5 + [False]
    assert sum(n for n, _info in got) == 35, "nothing lost, nothing read twice"
    assert got[-1][1]["started_at"] == got[0][1]["started_at"]


def test_pairs_put_off_take_turns_without_waiting(monkeypatch, tmp_path):
    import json

    tries = len(fetch_linkedin.RATE_LIMIT_BACKOFF) + 1
    fake, _ = _pages(35)
    uk, asked = _stuck_on("UK", 20, tries * 3, fake)
    de, _ = _stuck_on("DE", 20, tries * 3, uk)
    _sleeps(monkeypatch, de)
    events = fetch_linkedin.EventLog(tmp_path / "events.jsonl")
    got = []
    fetch_linkedin.walk_pairs([("C#", "UK", 3), ("C#", "DE", 3)],
                              lambda k, l, records, info: got.append((l, info["failed"])),
                              split_at_ceiling=False, events=events)
    assert got == [("UK", True), ("DE", True)] * 3 + [("UK", False), ("DE", False)]
    kinds = [json.loads(line)["kind"] for line in events.path.read_text(encoding="utf-8").splitlines()]
    assert "pair_waits" not in kinds, "the other pair is the wait"


def test_a_pair_hands_over_what_it_read_every_ten_pages(monkeypatch):
    """Task 0159: a run stopped in a pair of 116 pages kept none of them."""
    fake, _ = _pages(250)
    _sleeps(monkeypatch, fake)
    parts = []
    fetch_linkedin.walk_pairs([("C#", "UK", 3)], lambda *_: None, split_at_ceiling=False,
                              on_part=lambda k, l, records: parts.append(len(records)))
    assert parts[:2] == [100, 200]


def test_the_estimate_is_what_each_pair_read_before_in_proportion_to_its_days(tmp_path):
    import json

    (tmp_path / "linkedin_queries_2026-12-01_010000.json").write_text(json.dumps({
        "posted_within_days": 7, "queries": [
            {"keyword": "C#", "market": "UK", "narrower": False, "pages": 10},
            {"keyword": "remote C#", "market": "UK", "narrower": True, "pages": 4},
            {"keyword": "C#", "market": "DE", "narrower": False, "pages": 6},
            {"keyword": "C#", "market": "PL", "narrower": False, "pages": 0}]}), encoding="utf-8")
    (tmp_path / "linkedin_queries_2026-12-05_010000.json").write_text(json.dumps({
        "posted_within_days": 2, "queries": [
            {"keyword": "C#", "market": "DE", "narrower": False, "pages": 2}]}), encoding="utf-8")
    (tmp_path / "linkedin_queries_2026-12-06_010000.json").write_text("not json", encoding="utf-8")
    before = fetch_linkedin.pages_read_before(tmp_path)
    assert before[("C#", "UK")] == (14, 7), "the narrower queries belong to their pair"
    assert before[("C#", "DE")] == (2, 2), "the newest walk that read the pair"
    pages = fetch_linkedin.estimate_pages(
        [("C#", "UK", 7), ("C#", "UK", 3), ("C#", "DE", 1), ("C#", "PL", 7), ("C#", "FR", 7)], before)
    assert pages == [14, 6, 1, 1, 2], "never read: the median of the others"
    assert fetch_linkedin.estimate_pages([("C#", "FR", 7)], {}) == [fetch_linkedin.PAGES_PER_PAIR_GUESS]


def test_the_pages_after_a_429_keep_the_base_pause(monkeypatch):
    """Task 0163: a longer pause after a page that went through brought more
    429s (7-10 s: 0.58 against 0.24 at 1.5 s); it no longer doubles."""
    fake, _ = _pages(30)
    limited, _ = _limited(1, fake)
    slept = _sleeps(monkeypatch, limited)
    fetch_linkedin.fetch(keywords=["C#"], locations=["UK"], enrich_limit=0)
    assert slept[0] == fetch_linkedin.RATE_LIMIT_BACKOFF[0], "the 429 is waited out first"
    assert set(slept[1:]) == {fetch_linkedin.SEARCH_PAUSE_SECONDS}


def test_search_pages_go_through_one_session(monkeypatch):
    """Task 0163: one session (its connection and cookies kept) met fewer
    429s than a new connection a request."""
    import requests

    made, asked = [], []

    class Resp:
        status_code, text = 200, "<li>x</li>"

        def raise_for_status(self):
            pass

    class FakeSession:
        def __init__(self):
            made.append(self)

        def get(self, url, **kw):
            asked.append((self, url))
            return Resp()

    monkeypatch.setattr(requests, "Session", FakeSession)
    monkeypatch.setattr(fetch_linkedin, "_session", None)
    fetch_linkedin._fetch_page("C#", "UK", 0, 5)
    fetch_linkedin._fetch_page("C#", "UK", 10, 5)
    assert len(made) == 1 and [s for s, _ in asked] == [made[0], made[0]]
    assert "start=10" in asked[1][1]


def test_what_each_query_brought_is_written_after_every_pair(monkeypatch, tmp_path):
    fake, _ = _pages(5)
    _quiet(monkeypatch, fake)
    path = tmp_path / "queries.json"
    records, note = fetch_linkedin.fetch(keywords=["C#", "F#"], locations=["UK"], enrich_limit=0,
                                         query_stats_to=path)
    written = json.loads(path.read_text(encoding="utf-8"))
    queries = written["queries"]
    assert [(q["keyword"], q["location"]) for q in queries] == [("C#", "UK"), ("F#", "UK")]
    # the second page repeats the first, which ends the list
    assert queries[0]["pages"] == 2 and queries[0]["cards"] == 10 and queries[0]["new"] == 5
    assert queries[1]["new"] == 0, "the same five vacancies: nothing new"
    assert not queries[0]["narrower"] and not queries[0]["at_ceiling"]
    assert "1 of 2 queries brought nothing new" in note


def test_without_a_file_no_query_stats_are_written(monkeypatch, tmp_path):
    fake, _ = _pages(5)
    _quiet(monkeypatch, fake)
    monkeypatch.chdir(tmp_path)
    fetch_linkedin.fetch(keywords=["C#"], locations=["UK"], enrich_limit=0)
    assert list(tmp_path.iterdir()) == []


# ---------------------------------------------------------------------------
# The contract, against canned answers: it must pass on what LinkedIn serves
# today and fail on each of the quiet changes it exists to catch.
# ---------------------------------------------------------------------------
import datetime as _dt  # noqa: E402

import source_contract  # noqa: E402

_TODAY = _dt.date.today()
_RECENT = (_TODAY - _dt.timedelta(days=2)).isoformat()
_OLD = (_TODAY - _dt.timedelta(days=60)).isoformat()
_VACANCY_PAGE = ('<div class="show-more-less-html__markup description__text">'
                 + "We build .NET services for insurers. " * 10 + '</div></section>'
                 '<script type="application/ld+json">{"@type": "JobPosting", '
                 '"title": "C# Developer"}</script>')


_UK = "London, England, United Kingdom"


def _linkedin(first_page=None, second_page=None, vacancy_page=_VACANCY_PAGE,
              last_page=None, region_page=None):
    """A canned LinkedIn: the probe's pages 1 and 2, its page at start=90, an
    empty start=100 (the ceiling), a region query, and vacancy pages."""
    if first_page is None:
        first_page = "".join(_card(i, _RECENT, where=_UK) for i in range(10))
    if second_page is None:
        second_page = "".join(_card(i, _RECENT, where=_UK) for i in range(10, 20))
    if last_page is None:
        last_page = "".join(_card(i, _RECENT, where=_UK) for i in range(90, 100))
    if region_page is None:
        region_page = "".join(_card(i, _RECENT, where=_UK) for i in range(500, 510))

    def get(url):
        if "/jobs/view/" in url:
            return vacancy_page
        if "location=London" in url:
            return region_page
        if "start=100" in url:
            return ""
        if "start=90" in url:
            return last_page
        return first_page if "start=0" in url else second_page
    return get


def _check(get):
    return source_contract.check_source("linkedin", getter=get, pause=0)


def test_contract_passes_on_todays_linkedin():
    result = _check(_linkedin())
    assert result["status"] == "ok", source_contract.format_result(result)


def test_contract_fails_when_the_search_serves_no_cards():
    assert _check(_linkedin(first_page="<html>redesigned</html>"))["status"] == "broken"


def test_contract_fails_when_cards_stop_parsing():
    changed = "".join(f'<li><div class="jobCard">Dev {i}</div></li>' for i in range(10))
    result = _check(_linkedin(first_page=changed))
    assert result["status"] == "broken" and "cards parse" in result["detail"]


def test_contract_fails_when_the_date_filter_is_ignored():
    stale = "".join(_card(i, _OLD) for i in range(10))
    result = _check(_linkedin(first_page=stale))
    assert result["status"] == "broken" and "posted-within" in result["detail"]


def test_contract_fails_when_the_next_page_repeats_the_first():
    first = "".join(_card(i, _RECENT) for i in range(10))
    result = _check(_linkedin(first_page=first, second_page=first))
    assert result["status"] == "broken" and "next page" in result["detail"]


def test_contract_fails_when_a_vacancy_page_loses_its_description():
    result = _check(_linkedin(vacancy_page="<html>sign in to see more</html>"))
    assert result["status"] == "broken" and "description" in result["detail"]


def test_contract_fails_when_the_ceiling_drops_below_100():
    """The walk reads "empty at start=100" as the ceiling and splits the query.
    A lower ceiling would make cut-off lists look finished."""
    result = _check(_linkedin(last_page=""))
    assert result["status"] == "broken" and "first 100 results" in result["detail"]


def test_contract_fails_when_a_region_query_leaves_its_country():
    elsewhere = "".join(_card(i, _RECENT, where="London, Ontario, Canada") for i in range(10))
    result = _check(_linkedin(region_page=elsewhere))
    assert result["status"] == "broken" and "region" in result["detail"]


# ---------------------------------------------------------------------------
# The walk pair by pair (task 0153): each pair is handed over as soon as it is
# read, so its vacancies reach the base during the walk.
# ---------------------------------------------------------------------------

class _Killed(BaseException):
    """A worker restarted, the machine turned off: nothing the walk catches."""


def _search_of(ids_by_location, calls, kill_at=None):
    def fake(keyword, location, start, timeout, posted_within_days=None):
        if (keyword, location) == kill_at:
            raise _Killed()
        calls.append((keyword, location, start, posted_within_days))
        if start:
            return ""
        return "".join(_card(i) for i in ids_by_location[location])
    return fake


def test_each_pair_is_handed_over_before_the_next_is_read_for_its_own_days(monkeypatch):
    ids = {"Israel": [1, 2], "France": [2, 3], "Spain": [4]}
    calls, handed = [], []
    _quiet(monkeypatch, _search_of(ids, calls, kill_at=("C#", "Spain")))

    def on_pair(keyword, location, records, info):
        handed.append((keyword, location, info["days"], info["failed"],
                       sorted({loc for _, loc, _, _ in calls})))
        assert info["started_at"].endswith("+00:00")
        handed.append({r["url"].rsplit("-", 1)[-1].split("?")[0]: r["found_by"] for r in records})

    with pytest.raises(_Killed):
        fetch_linkedin.walk_pairs([("C#", "Israel", 2), ("C#", "France", 7), ("C#", "Spain", 1)],
                                  on_pair, split_at_ceiling=False)
    assert handed == [("C#", "Israel", 2, False, ["Israel"]), {"1": ["C# @ Israel"], "2": ["C# @ Israel"]},
                      ("C#", "France", 7, False, ["France", "Israel"]), {"2": ["C# @ France"], "3": ["C# @ France"]}],         "a vacancy two pairs found is handed over by each, under its own query"
    assert {(location, days) for _, location, _, days in calls} == {("Israel", 2), ("France", 7)}


def test_a_pair_whose_cards_stop_parsing_is_handed_over_as_failed(monkeypatch):
    _quiet(monkeypatch, lambda *_a, **_k: "<li><div class=\"base-card\">nothing</div></li>" * 10)
    handed = []
    note = fetch_linkedin.walk_pairs([("C#", "Israel", 1)], lambda *a: handed.append(a),
                                     split_at_ceiling=False)
    [(_, _, records, info)] = handed
    assert records == [] and info["failed"] and "page format changed" in info["errors"][0]
    assert "errors" in note


def test_an_older_runs_checkpoint_is_still_read(tmp_path):
    """What a run before task 0153 kept is merged, not read again."""
    kept = tmp_path / "linkedin_walk.json"
    for content in ("{not json", json.dumps({"version": 99, "pairs_done": [["C#", "Israel"]]})):
        kept.write_text(content, encoding="utf-8")
        assert fetch_linkedin.read_checkpoint(kept) is None
    kept.write_text(json.dumps({"version": fetch_linkedin.CHECKPOINT_VERSION, "pairs_done": [["C#", "Israel"]],
                                "walk": {"records": [{"url": "u"}]}}), encoding="utf-8")
    assert fetch_linkedin.read_checkpoint(kept)["pairs_done"] == [["C#", "Israel"]]
