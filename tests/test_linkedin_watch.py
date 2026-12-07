"""tools/linkedin_watch.py: a LinkedIn run summed up from its event log (task 0158)."""
import json
from datetime import datetime, timezone

import linkedin_watch


def _log(tmp_path, events):
    path = tmp_path / "linkedin_events_2026-12-07_200000.jsonl"
    path.write_text("\n".join(json.dumps(e) for e in events) + "\n{\"kind\": \"page\", \"t\"", encoding="utf-8")
    return path


def _at(minute):
    return f"2026-12-07T16:{minute:02}:00+00:00"


EVENTS = [
    {"t": _at(0), "kind": "walk_start", "pairs": 3, "pages_estimated": 40},
    {"t": _at(0), "kind": "pair_start", "number": 1, "of": 3, "keyword": "C#", "location": "UK",
     "days": 7, "pages_estimated": 20},
    {"t": _at(1), "kind": "request", "status": 429, "attempt": 1, "wait": 30, "ms": 300},
    {"t": _at(2), "kind": "request", "status": 200, "attempt": 2, "ms": 800},
    {"t": _at(2), "kind": "page", "page": 1, "cards": 10, "parsed": 10, "fresh": 10, "new": 10},
    {"t": _at(3), "kind": "request", "status": 200, "attempt": 1, "ms": 700},
    {"t": _at(3), "kind": "page", "page": 2, "cards": 10, "parsed": 0, "fresh": 0, "new": 0},
    {"t": _at(4), "kind": "pair_end", "number": 1, "pages": 2, "pages_estimated": 20, "vacancies": 10,
     "failed": False},
    {"t": _at(5), "kind": "merge", "entries": 1, "new": 7, "updated": 3, "covered": 1, "pages_read": 4},
    {"t": _at(5), "kind": "pair_start", "number": 2, "of": 3, "keyword": "C#", "location": "DE",
     "days": 3, "pages_estimated": 12},
    {"t": _at(40), "kind": "request", "status": 429, "attempt": 1, "wait": 30, "ms": 200},
    {"t": _at(41), "kind": "request", "status": 200, "attempt": 2, "ms": 600},
    {"t": _at(41), "kind": "page", "page": 1, "cards": 7, "parsed": 7, "fresh": 7, "new": 6},
    {"t": _at(42), "kind": "request", "status": "dropped", "attempt": 1, "wait": 30, "ms": 20000},
]


def test_the_summary_says_where_the_walk_is_and_how_linkedin_answers(tmp_path):
    path = _log(tmp_path, EVENTS)
    s = linkedin_watch.summary(linkedin_watch.read_events(path), minutes=10,
                               now=datetime(2026, 12, 7, 16, 45, tzinfo=timezone.utc))
    assert s["pairs"] == {"total": 3, "done": 1, "failed": 0}
    assert s["current_pair"]["number"] == 2 and s["current_pair"]["pages"] == 1
    assert s["progress"] == {"counted": 21, "estimated": 40, "percent": 52}, \
        "an ended pair spends its estimate, as the walk counts"
    assert s["requests"]["total"] == 6 and s["requests"]["ok"] == 3 and s["requests"]["rate_limited"] == 2
    assert s["requests"]["by_status"]["dropped"] == 1 and s["requests"]["waited_seconds"] == 90
    assert s["requests"]["share_429"] == 0.333
    assert s["last_10_minutes"]["requests"]["total"] == 3 and s["last_10_minutes"]["pages_read"] == 1
    assert s["pages"] == {"read": 3, "empty": 0, "unparsed": 1, "cards": 27, "parsed": 17}
    assert s["vacancies_found"] == 16
    assert s["merges"]["new"] == 7 and s["merges"]["covered"] == 1
    assert s["quiet_for"] == "0:03:00" and not s["ended"]
    text = linkedin_watch.render(path, s, 10)
    assert "429: 2 (33%)" in text and "page 1 of ~12" in text and "with cards none of which parsed" in text


def test_the_newest_log_is_found(tmp_path):
    assert linkedin_watch.newest_log(tmp_path) is None
    for name in ("linkedin_events_2026-12-06_010000.jsonl", "linkedin_events_2026-12-07_200000.jsonl"):
        (tmp_path / name).write_text("", encoding="utf-8")
    assert linkedin_watch.newest_log(tmp_path).name == "linkedin_events_2026-12-07_200000.jsonl"
