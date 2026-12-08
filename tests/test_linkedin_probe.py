"""tools/linkedin_probe.py: ways of asking LinkedIn, measured (task 0163)."""
import itertools
import json

import common
import linkedin_probe


def _page(ids, size=10):
    return "".join(f'<li><a href="https://uk.linkedin.com/jobs/view/dev-{i}?trk=x"></a></li>' for i in ids[:size])


def test_a_block_writes_every_request_and_waits_as_its_strategy_says(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "USER_AGENT", "test")
    answers = itertools.chain([(200, _page(range(10000000, 10000010))), (429, ""),
                               (200, _page(range(10000010, 10000020)))], itertools.repeat((200, "")))
    asked, slept, clock = [], [], [0.0]

    def get(url):
        asked.append(url)
        return next(answers)

    def sleep(seconds):
        slept.append(seconds)
        clock[0] += seconds

    out = tmp_path / "probe.jsonl"
    req = linkedin_probe._Requester(out, get)
    linkedin_probe.run_block(req, "with_postings", 5, 1, 1, sleep=sleep, clock=lambda: clock[0])
    lines = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()]
    assert lines[0]["kind"] == "search" and lines[0]["page"] == 1
    assert [x["kind"] for x in lines[1:4]] == ["posting"] * 3, "three fragments after a search page"
    assert lines[2]["after"] == 429 and 30 in slept, "a 429 waited out 30 s"
    assert "jobPosting/10000000" in asked[1]


def test_the_summary_counts_pages_a_minute_and_the_requests_after_a_429():
    def line(sec, status, after=None, since=None, strategy="walk", kind="search"):
        return {"t": f"2026-12-08T01:00:{sec:02}+00:00", "strategy": strategy, "cycle": 1, "block": 1,
                "kind": kind, "status": status, "after": after, "since": since}
    lines = [line(0, 200), line(2, 429, 200, 2), line(12, 200, 429, 10), line(14, 429, 200, 2),
             line(19, 429, 429, 5), line(30, 200, 429, 11), line(30, 200, 200, 0, kind="posting")]
    s = linkedin_probe.summary(lines)
    walk = s["strategies"]["walk"]
    assert walk["search_ok"] == 3 and walk["search_429"] == 3 and walk["posting_ok"] == 1
    assert walk["minutes"] == 0.5 and walk["search_ok_per_minute"] == 6.0
    assert s["after_a_429"]["<6s"] == {"asked": 1, "ok": 0, "share_ok": 0.0}
    assert s["after_a_429"]["<12s"] == {"asked": 2, "ok": 2, "share_ok": 1.0}


def _fake(answers):
    def get(url):
        status = next(answers)
        body = _page(range(10000000, 10000010)) if status == 200 else ""
        return status, body, {"Retry-After": "7", "X-Li-Uuid": "u", "Date": "x"} if status == 429 else {}
    return get


def _clocked():
    clock = [0.0]

    def sleep(seconds):
        clock[0] += seconds
    return sleep, lambda: clock[0]


def test_cross_asks_one_other_target_right_after_a_429_and_keeps_its_headers(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "USER_AGENT", "test")
    out = tmp_path / "probe.jsonl"
    req = linkedin_probe._Requester(out, _fake(itertools.cycle([200, 429, 200])))
    sleep, clock = _clocked()
    linkedin_probe.run_experiment(req, "cross", 3, 1, 1, sleep=sleep, clock=clock)
    lines = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()]
    refused = [x for x in lines if x["status"] == 429]
    assert refused and refused[0]["headers"] == {"Retry-After": "7", "X-Li-Uuid": "u"}
    crossed = [x for x in lines if x.get("cross")]
    assert crossed and all(x["after"] == 429 and x["since"] is not None for x in crossed)
    s = linkedin_probe.summary(lines)
    assert sum(v["asked"] for v in s["cross_after_a_429"].values()) == len(crossed)


def test_a_burst_counts_what_went_through_after_a_quiet_spell(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "USER_AGENT", "test")
    out = tmp_path / "probe.jsonl"
    req = linkedin_probe._Requester(out, _fake(itertools.cycle([200, 200, 200, 429])))
    sleep, clock = _clocked()
    linkedin_probe.run_experiment(req, "burst", 6, 1, 1, sleep=sleep, clock=clock)
    s = linkedin_probe.summary([json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()])
    assert s["burst_passed_by_quiet_seconds"] and all(
        set(v) == {3} for v in s["burst_passed_by_quiet_seconds"].values())


def test_steady_asks_at_its_pace_whatever_the_answer(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "USER_AGENT", "test")
    out = tmp_path / "probe.jsonl"
    req = linkedin_probe._Requester(out, _fake(itertools.cycle([200, 429])))
    sleep, clock = _clocked()
    linkedin_probe.run_experiment(req, "steady10", 1, 1, 1, sleep=sleep, clock=clock)
    assert len(out.read_text(encoding="utf-8").splitlines()) == 6


def test_a_session_block_keeps_one_session_and_every_answer_names_its_fabric(tmp_path, monkeypatch):
    import requests

    monkeypatch.setattr(common, "USER_AGENT", "test")
    sessions = []

    class FakeResp:
        def __init__(self, status):
            self.status_code, self.text = status, ""
            self.headers = {"X-Li-Fabric": "prod-lva1" if status == 200 else "prod-ltx1"}

    class FakeSession:
        def __init__(self):
            sessions.append(self)
            self.statuses = iter([200, 429, 200])

        def get(self, url, **kw):
            return FakeResp(next(self.statuses))

    monkeypatch.setattr(requests, "Session", FakeSession)
    assert linkedin_probe._getter("fast") is linkedin_probe._http_get
    get = linkedin_probe._getter("session3")
    out = tmp_path / "probe.jsonl"
    req = linkedin_probe._Requester(out, get)
    for _ in range(3):
        req.ask("https://x", kind="search", strategy="session3", cycle=1, block=1)
    lines = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()]
    assert len(sessions) == 1, "one session for the block"
    assert [x["fabric"] for x in lines] == ["prod-lva1", "prod-ltx1", "prod-lva1"]
    assert linkedin_probe.summary(lines)["by_fabric"] == {"prod-ltx1": {"asked": 1, "429": 1},
                                                          "prod-lva1": {"asked": 2, "429": 0}}


def test_with_views_asks_the_vacancy_pages_again_after_a_429(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "USER_AGENT", "test")
    answers = itertools.chain([(200, _page(range(10000000, 10000010))), (429, ""), (200, "")],
                              itertools.repeat((200, "")))
    asked, clock = [], [0.0]

    def get(url):
        asked.append(url)
        return next(answers)

    def sleep(seconds):
        clock[0] += seconds

    out = tmp_path / "probe.jsonl"
    linkedin_probe.run_block(linkedin_probe._Requester(out, get), "with_views", 5, 1, 1,
                             sleep=sleep, clock=lambda: clock[0])
    lines = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()]
    assert [(x["kind"], x.get("attempt")) for x in lines[1:5]] == [("view", 1), ("view", 2), ("view", 1),
                                                                     ("view", 1)]
    assert asked[1] == asked[2] == "https://www.linkedin.com/jobs/view/10000000/"
    s = linkedin_probe.summary(lines)["strategies"]["with_views"]
    assert s["view_429"] == 1 and s["view_ok"] >= 3
