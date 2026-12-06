"""
Tests for tools/link_check.py. No network is used — requests.Session is
replaced with fake head/get so the tests are fast and deterministic.

"""
from datetime import datetime, timedelta, timezone

import requests

import link_check


class FakeResponse:
    def __init__(self, status_code):
        self.status_code = status_code


def _iso(dt):
    return dt.isoformat()


def test_should_check_skips_duplicates():
    v = {"url": "https://x/1", "duplicate_of": "canonical-id"}
    assert link_check._should_check(v, 12, datetime.now(timezone.utc)) is False


def test_should_check_skips_missing_url():
    v = {}
    assert link_check._should_check(v, 12, datetime.now(timezone.utc)) is False


def test_should_check_true_when_never_checked():
    v = {"url": "https://x/1"}
    assert link_check._should_check(v, 12, datetime.now(timezone.utc)) is True


def test_should_check_false_when_recently_checked():
    now = datetime.now(timezone.utc)
    v = {"url": "https://x/1", "link_check": {"checked_at": _iso(now - timedelta(hours=1))}}
    assert link_check._should_check(v, 12, now) is False


def test_should_check_true_when_checked_long_ago():
    now = datetime.now(timezone.utc)
    v = {"url": "https://x/1", "link_check": {"checked_at": _iso(now - timedelta(hours=13))}}
    assert link_check._should_check(v, 12, now) is True


def test_check_links_classifies_dead_ok_and_unknown(monkeypatch):
    responses = {
        "https://x/dead": 404,
        "https://x/gone": 410,
        "https://x/ok": 200,
        "https://x/blocked": 403,  # anti-bot, but NOT a dead link
    }

    def fake_head(self, url, timeout=None, allow_redirects=None):
        if url not in responses:
            raise ConnectionError("simulated network failure")
        return FakeResponse(responses[url])

    def fake_get(self, url, timeout=None, allow_redirects=None, stream=None):
        if url not in responses:
            raise ConnectionError("simulated network failure")
        return FakeResponse(responses[url])

    monkeypatch.setattr(requests.Session, "head", fake_head)
    monkeypatch.setattr(requests.Session, "get", fake_get)

    vacancies = {
        "1": {"id": "1", "url": "https://x/dead"},
        "2": {"id": "2", "url": "https://x/gone"},
        "3": {"id": "3", "url": "https://x/ok"},
        "4": {"id": "4", "url": "https://x/blocked"},
        "5": {"id": "5", "url": "https://x/times-out"},  # not in map -> exception -> unknown
    }

    done = []
    stats = link_check.check_links(vacancies, max_workers=3, timeout=1, recheck_after_hours=12,
                                   on_done=done.append)
    assert sorted(v["id"] for v in done) == ["1", "2", "3", "4", "5"], "each told as checked (task 0150)"

    assert vacancies["1"]["link_check"]["status"] == "dead"
    assert vacancies["2"]["link_check"]["status"] == "dead"
    assert vacancies["3"]["link_check"]["status"] == "ok"
    assert vacancies["4"]["link_check"]["status"] == "unknown"  # 403 does not count as "dead"
    assert vacancies["5"]["link_check"]["status"] == "unknown"  # an exception does not count as "dead"
    assert stats["dead"] == 2
    assert stats["ok"] == 1
    assert stats["unknown"] == 2
    assert stats["checked"] == 5


def test_check_links_falls_back_to_get_when_head_not_allowed(monkeypatch):
    call_log = []

    def fake_head(self, url, timeout=None, allow_redirects=None):
        call_log.append("head")
        return FakeResponse(405)  # method not allowed

    def fake_get(self, url, timeout=None, allow_redirects=None, stream=None):
        call_log.append("get")
        return FakeResponse(200)

    monkeypatch.setattr(requests.Session, "head", fake_head)
    monkeypatch.setattr(requests.Session, "get", fake_get)

    vacancies = {"1": {"id": "1", "url": "https://x/only-get-allowed"}}
    link_check.check_links(vacancies, max_workers=1, timeout=1)

    assert vacancies["1"]["link_check"]["status"] == "ok"
    assert call_log == ["head", "get"]


def test_check_links_skips_duplicates_and_recently_checked(monkeypatch):
    call_count = {"n": 0}

    def fake_head(self, url, timeout=None, allow_redirects=None):
        call_count["n"] += 1
        return FakeResponse(200)

    monkeypatch.setattr(requests.Session, "head", fake_head)

    now_iso = datetime.now(timezone.utc).isoformat()
    vacancies = {
        "1": {"id": "1", "url": "https://x/1", "duplicate_of": "2"},
        "2": {"id": "2", "url": "https://x/2", "link_check": {"status": "ok", "checked_at": now_iso}},
        "3": {"id": "3", "url": "https://x/3"},  # the only one genuinely due for a check
    }
    stats = link_check.check_links(vacancies, max_workers=2, timeout=1, recheck_after_hours=12)

    assert call_count["n"] == 1  # only vac-3 actually reached the network
    assert stats["skipped_recent_or_duplicate"] == 2
    assert stats["checked"] == 1


class FakeJsonResponse(FakeResponse):
    def __init__(self, status_code, payload):
        super().__init__(status_code)
        self._payload = payload

    def json(self):
        return self._payload


def test_devitjobs_is_asked_by_its_list_and_api_not_by_status_code(monkeypatch):
    """2026-10-06: the owner opened ten devitjobs.com vacancies and every page
    said "could not find this job" — with status 200, the app shell. The list
    says what is up; the detail API says what was taken down."""
    up, paused, gone_before, new_slug = "a" * 24, "b" * 24, "c" * 24, "d" * 24
    asked = []

    def fake_get(self, url, timeout=None, allow_redirects=None, stream=None):
        asked.append(url)
        if url == link_check.DEVITJOBS_LIST_URL:
            return FakeJsonResponse(200, [{"_id": up}, {"_id": new_slug}])
        if url == link_check.DEVITJOBS_JOB_URL.format(paused):
            return FakeJsonResponse(200, {"_id": paused, "isPaused": True})
        raise AssertionError(f"unexpected request {url}")

    monkeypatch.setattr(requests.Session, "get", fake_get)
    monkeypatch.setattr(requests.Session, "head", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("a devitjobs page is never asked")))

    def devit(vid, job_id, **extra):
        return {"id": vid, "source": "devitjobs", "url": f"https://devitjobs.com/jobs/{job_id}", **extra}

    vacancies = {
        "up": devit("up", up),
        "paused": devit("paused", paused),
        "gone_before": devit("gone_before", gone_before, link_check={
            "status": "dead", "reason": "taken down on the board",
            "checked_at": "2026-01-01T00:00:00+00:00"}),
        "slug": {"id": "slug", "source": "devitjobs",
                 "url": "https://devitjobs.com/jobs/Acme-Senior-C-Developer",
                 "read_url": f"https://devitjobs.com/jobs/{new_slug}"},
    }
    stats = link_check.check_links(vacancies, max_workers=1)

    assert {k: v["link_check"]["status"] for k, v in vacancies.items()} == {
        "up": "ok", "paused": "dead", "gone_before": "dead", "slug": "ok"}
    assert stats["dead"] == 2 and stats["ok"] == 2
    assert asked.count(link_check.DEVITJOBS_LIST_URL) == 1, "one list for the whole board"
    assert asked[1:] == [link_check.DEVITJOBS_JOB_URL.format(paused)], \
        "only a vacancy newly off the list is asked one by one"


def test_devitjobs_without_its_list_is_not_judged(monkeypatch):
    def fake_get(self, url, timeout=None, allow_redirects=None, stream=None):
        return FakeJsonResponse(302, None)

    monkeypatch.setattr(requests.Session, "get", fake_get)
    vacancies = {"x": {"id": "x", "source": "devitjobs", "url": f"https://devitjobs.com/jobs/{'e' * 24}"}}
    link_check.check_links(vacancies, max_workers=1)
    assert vacancies["x"]["link_check"]["status"] == "unknown"


# --- how a closed posting looks, per board (closed_signs.py, task 0127) ----

class Page:
    """A response after redirects: its final address and its markup."""

    def __init__(self, status_code, url, text="", history=()):
        self.status_code = status_code
        self.url = url
        self.text = text
        self.history = list(history)


def _pages(monkeypatch, pages, head_pages=None):
    asked = []

    def fake_get(self, url, timeout=None, allow_redirects=None, stream=None):
        asked.append(("GET", url))
        if url not in pages:
            raise ConnectionError("not in the fake")
        return pages[url]

    def fake_head(self, url, timeout=None, allow_redirects=None):
        asked.append(("HEAD", url))
        source = head_pages if head_pages is not None else pages
        if url not in source:
            raise ConnectionError("not in the fake")
        return source[url]

    monkeypatch.setattr(requests.Session, "get", fake_get)
    monkeypatch.setattr(requests.Session, "head", fake_head)
    return asked


def _status(vacancies):
    return {k: (v["link_check"]["status"], v["link_check"].get("reason")) for k, v in vacancies.items()}


def test_a_closed_label_on_a_200_page_is_closed_and_a_trap_word_is_not(monkeypatch):
    open_url, closed_url = "https://djinni.co/jobs/1-dev/", "https://djinni.co/jobs/2-dev/"
    reed_url = "https://www.reed.co.uk/jobs/dev/1"
    asked = _pages(monkeypatch, {
        open_url: Page(200, open_url, "<h1>Dev</h1><p>Apply now</p>"),
        closed_url: Page(200, closed_url, "<h1>Dev</h1><div>The job ad is\n  <b>no longer active</b></div>"),
        reed_url: Page(200, reed_url, "<p>Your session has expired.</p><h1>Dev</h1>"),
    })
    vacancies = {
        "open": {"id": "open", "source": "djinni", "url": open_url},
        "closed": {"id": "closed", "source": "djinni", "url": closed_url},
        "reed": {"id": "reed", "source": "reed", "url": reed_url},
    }
    link_check.check_links(vacancies, max_workers=1)
    assert _status(vacancies) == {
        "open": ("ok", None),
        "closed": ("dead", 'the page says "the job ad is no longer active"'),
        "reed": ("ok", None),
    }, "markup between the words is not a gap; reed's session text is on every page"
    assert ("HEAD", open_url) not in asked, "a board with a label is read with GET at once"


def test_a_posting_sent_on_to_the_boards_list_is_closed(monkeypatch):
    closed, open_ = "https://arc.dev/remote-jobs/details/dev-1", "https://arc.dev/remote-jobs/details/dev-2"
    wwr = "https://weworkremotely.com/remote-jobs/acme-dev"
    nomad, nomad_open = "https://www.workingnomads.com/jobs/dev-1", "https://www.workingnomads.com/jobs/dev-2"
    pages = {
        closed: Page(200, "https://arc.dev/remote-jobs/full-stack", "<h1>Remote jobs</h1>", [308]),
        open_: Page(200, open_, "<h1>Dev</h1>"),
        wwr: Page(403, "https://weworkremotely.com/", "challenge", [301]),
        nomad: Page(200, "https://www.workingnomads.com/remote-development-jobs", "", [302]),
        nomad_open: Page(200, "https://www.workingnomads.com/job/confirm-location/dev", "", [302]),
    }
    asked = _pages(monkeypatch, pages, head_pages={
        **pages, open_: Page(404, open_)})  # arc.dev's HEAD answers 404 for an open posting
    vacancies = {
        "closed": {"id": "closed", "source": "arcdev", "url": closed},
        "open": {"id": "open", "source": "arcdev", "url": open_},
        "wwr": {"id": "wwr", "source": "weworkremotely", "url": wwr},
        "nomad": {"id": "nomad", "source": "workingnomads", "url": nomad},
        "nomad_open": {"id": "nomad_open", "source": "workingnomads", "url": nomad_open},
    }
    link_check.check_links(vacancies, max_workers=1)
    got = _status(vacancies)
    assert got["closed"] == ("dead", "sent on to https://arc.dev/remote-jobs/full-stack")
    assert got["open"] == ("ok", None), "arc.dev is asked with GET"
    assert got["wwr"] == ("dead", "sent on to https://weworkremotely.com/"), "the home page answers 403"
    assert got["nomad"][0] == "dead" and got["nomad_open"] == ("ok", None)
    assert not any(a == ("HEAD", closed) or a == ("HEAD", open_) for a in asked)


def test_a_redirect_on_a_board_without_a_sign_is_not_closed(monkeypatch):
    url = "https://example.org/job/1"
    _pages(monkeypatch, {url: Page(200, "https://example.org/jobs", "<p>This job is no longer active</p>", [302])})
    vacancies = {"x": {"id": "x", "source": "somewhere", "url": url}}
    link_check.check_links(vacancies, max_workers=1)
    assert _status(vacancies) == {"x": ("ok", None)}, "a sign is a board's own, not guessed"


def test_an_ats_posting_is_asked_by_its_company_s_list(monkeypatch):
    listed_url = "https://boards-api.greenhouse.io/v1/boards/acme/jobs"
    asked = []

    def fake_get(self, url, timeout=None, allow_redirects=None, stream=None):
        asked.append(url)
        if url == listed_url:
            return FakeJsonResponse(200, {"jobs": [
                {"id": 1, "title": "Dev", "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/1"}]})
        if url == "https://boards-api.greenhouse.io/v1/boards/gone/jobs":
            return FakeJsonResponse(404, None)
        if url == "https://job-boards.greenhouse.io/gone/jobs/9":
            return Page(200, "https://job-boards.greenhouse.io/gone?error=true", "", [302])
        raise AssertionError(f"unexpected request {url}")

    monkeypatch.setattr(requests.Session, "get", fake_get)
    monkeypatch.setattr(requests.Session, "head", fake_get)

    def gh(vid, token, job):
        return {"id": vid, "source": "ats", "external_id": f"greenhouse:{token}:{job}",
                "url": f"https://job-boards.greenhouse.io/{token}/jobs/{job}"}

    vacancies = {"on": gh("on", "acme", 1), "off": gh("off", "acme", 2), "board_gone": gh("board_gone", "gone", 9)}
    link_check.check_links(vacancies, max_workers=3)
    assert _status(vacancies) == {
        "on": ("ok", "on the board's list"),
        "off": ("dead", "not on the board's list"),
        "board_gone": ("dead", "sent on to https://job-boards.greenhouse.io/gone?error=true"),
    }, "no list: the page decides"
    assert asked.count(listed_url) == 1, "one list per company and run"


def test_an_empty_ats_list_decides_nothing(monkeypatch):
    def fake_get(self, url, timeout=None, allow_redirects=None, stream=None):
        if "boards-api" in url:
            return FakeJsonResponse(200, {"jobs": []})
        return Page(200, url, "<h1>Dev</h1>")

    monkeypatch.setattr(requests.Session, "get", fake_get)
    monkeypatch.setattr(requests.Session, "head", fake_get)
    vacancies = {"x": {"id": "x", "source": "ats", "external_id": "greenhouse:acme:1",
                       "url": "https://job-boards.greenhouse.io/acme/jobs/1"}}
    link_check.check_links(vacancies, max_workers=1)
    assert _status(vacancies) == {"x": ("ok", None)}


def test_mycareersfuture_is_asked_by_its_job_api(monkeypatch):
    ids = {"open": "a" * 32, "closed": "b" * 32, "odd": "c" * 32, "gone": "d" * 32}
    answers = {
        ids["open"]: FakeJsonResponse(200, {"status": {"id": 102, "jobStatus": "Open"}}),
        ids["closed"]: FakeJsonResponse(200, {"status": {"id": 9, "jobStatus": "Closed"}}),
        ids["odd"]: FakeJsonResponse(200, {"status": {"jobStatus": "Draft"}}),
        ids["gone"]: FakeJsonResponse(404, {"message": "UUID is not found in the database."}),
    }

    def fake_get(self, url, timeout=None, allow_redirects=None, stream=None):
        job = url.rsplit("/", 1)[-1]
        assert url == link_check.MCF_JOB_URL.format(job), "the page (a single-page app) is not asked"
        return answers[job]

    monkeypatch.setattr(requests.Session, "get", fake_get)
    vacancies = {k: {"id": k, "source": "mycareersfuture", "url": f"https://www.mycareersfuture.gov.sg/job/{v}"}
                 for k, v in ids.items()}
    link_check.check_links(vacancies, max_workers=1)
    assert {k: v["link_check"]["status"] for k, v in vacancies.items()} == {
        "open": "ok", "closed": "dead", "odd": "unknown", "gone": "dead"}
    assert vacancies["closed"]["link_check"]["reason"] == "the board says Closed"
