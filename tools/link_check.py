"""
Checks whether vacancy links are still alive.

A deliberately conservative approach (confirmed explicitly by the owner,
2026-07-30, after dead links turned up in a report): only 404 and 410 count as
unambiguously "dead" — they are the only statuses sites use for "this page is
gone" without ambiguity. Everything else (timeouts, 403/429/999 from anti-bot
protection, 5xx) is marked "unknown" and is NOT hidden from the report — better
to show a doubtful link by mistake than to hide a real vacancy by mistake (the
same principle as the exact match of kb.mark_duplicates).

Links are checked no more often than once per `recheck_after_hours` hours per
vacancy, so as not to hammer the same job boards on every pipeline run.
Duplicates (`duplicate_of` already set) are not checked at all — they will not
appear in the report anyway, so an external request would be wasted.

A site whose pages answer 200 whatever the address holds is asked differently.
devitjobs.com is a single-page app: a vacancy taken down answers 200 and shows
"could not find this job" once JavaScript runs, so by status code every one of
its links was alive. Its own list and detail API say it instead
(_devitjobs_results).

LINKEDIN IS NOT ASKED HERE (task 0127). Measured 2026-11-20: 118,533
LinkedIn records of the base carried "unknown 429" from this check, and a
rest run sent one HEAD per record not checked in 12 hours, 12 at a time.
LinkedIn postings are checked by tools/availability.py, one by one through
the guest fragment, and closed ones are found by the description reader.

A CLOSED POSTING DOES NOT ALWAYS ANSWER 404 (task 0127). Measured
2026-12-07 over 25 boards: several answer 200 with a closed label on the
page, or send the posting on to their list or home page. The per-board
signs are in closed_signs.py (and docs/sources/<source>.md); a board whose
sign needs the page is asked with GET. An ATS board (Greenhouse, Lever,
Ashby, Recruitee, Workable) is asked by its own list, one request per
company: a posting not on it is closed (measured: Stripe, Databricks and
Cloudflare send a closed posting on to their careers list with 200;
JetBrains' board listed 3 of the 55 postings the base held open, every one
of the others answering "?error=true"). MyCareersFuture is a single-page app
answering 200 for anything; its job API states "jobStatus": "Closed".

A CLOSED VERDICT STAYS CLOSED (merge): an "unknown" answer after it is not
"open again". Until 2026-11-20 a posting the description reader found
closed ("no longer accepting applications") was listed again 12 hours
later, when this check got a 429 for it.
"""
from __future__ import annotations

import re
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import closed_signs  # noqa: E402
import common  # noqa: E402

DEAD_STATUS_CODES = {404, 410}
DEFAULT_TIMEOUT = 6
DEFAULT_MAX_WORKERS = 12
DEFAULT_RECHECK_AFTER_HOURS = 12

# devitjobs: the list of what is up (one request for the whole board), and the
# detail API of one vacancy, which marks one taken down.
DEVITJOBS_LIST_URL = "https://devitjobs.com/api/jobsLight"
DEVITJOBS_JOB_URL = "https://devitjobs.com/api/job/{}"
DEVITJOBS_LIST_TIMEOUT = 60
_DEVITJOBS_ID = re.compile(r"^https://devitjobs\.com/jobs/([0-9a-f]{24})$")

# MyCareersFuture: the job API of one posting states its status.
MCF_JOB_URL = "https://api.mycareersfuture.gov.sg/v2/jobs/{}"
_MCF_ID = re.compile(r"^https://www\.mycareersfuture\.gov\.sg/job/([0-9a-f]{32})$")
MCF_CLOSED = {"closed", "expired", "deleted"}
MCF_OPEN = {"open", "re-open", "reopen", "reopened"}

# The ATS providers whose list (fetch_ats._endpoint) holds every posting of a
# company; SmartRecruiters' is cut at 100, so its postings are asked one by one.
LISTED_ATS = {"greenhouse", "lever", "ashby", "recruitee", "workable"}
BOARD_LIST_TIMEOUT = 60
# Sent with every request of a check. workatastartup.com answers 406 to a
# request without an Accept naming HTML (measured 2026-12-07); the JSON APIs
# asked here (devitjobs, MyCareersFuture, the ATS lists) answer JSON with it.
ACCEPT = "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8"

# A page is read up to this size for its closed label (tether.recruitee.com
# pages are about 3 MB).
PAGE_LIMIT = 6_000_000


def is_linkedin_url(url: str) -> bool:
    host = (urlparse(url or "").hostname or "").lower()
    return host == "linkedin.com" or host.endswith(".linkedin.com")


def merge(before: Optional[dict], result: dict, now: datetime, by: Optional[str] = None) -> dict:
    """The record's new `link_check`: the result with its time, except that
    an unknown result keeps a dead verdict (noting when it was asked)."""
    stamp = now.isoformat()
    if result.get("status") == "unknown" and (before or {}).get("status") == "dead":
        return {**before, "unknown_at": stamp}
    return {**result, "checked_at": stamp, **({"by": by} if by else {})}


def _should_check(vacancy: dict, recheck_after_hours: int, now: datetime) -> bool:
    if vacancy.get("duplicate_of"):
        return False
    if not vacancy.get("url") or is_linkedin_url(vacancy["url"]):
        return False
    link_check = vacancy.get("link_check")
    if not link_check or not link_check.get("checked_at"):
        return True
    try:
        checked_at = datetime.fromisoformat(link_check["checked_at"])
    except ValueError:
        return True
    return now - checked_at > timedelta(hours=recheck_after_hours)


def _try_request(session, method: str, url: str, timeout: int):
    try:
        if method == "head":
            resp = session.head(url, timeout=timeout, allow_redirects=True)
        else:
            resp = session.get(url, timeout=timeout, allow_redirects=True, stream=True)
        return resp, None
    except Exception as exc:  # noqa: BLE001 - the network is unpredictable; never fail
        return None, exc


def _page(resp) -> str:
    """The page's markup, up to PAGE_LIMIT characters; empty when unread."""
    try:
        text = resp.text
    except Exception:  # noqa: BLE001 - a broken body is no label
        return ""
    return text[:PAGE_LIMIT] if isinstance(text, str) else ""


def _check_one(session, url: str, timeout: int, source: Optional[str] = None) -> dict:
    """One posting by its page: the status code, and the board's closed sign
    (closed_signs) when it has one."""
    sign = closed_signs.sign(source)
    resp, err = None, None
    if not sign.needs_page:
        resp, err = _try_request(session, "head", url, timeout)
    if resp is None or resp.status_code in (405, 501):
        resp2, err2 = _try_request(session, "get", url, timeout)
        if resp2 is not None:
            resp, err = resp2, None
        elif err is None:
            err = err2

    if resp is None:
        return {
            "status": "unknown",
            "http_code": None,
            "error": f"{type(err).__name__}: {err}" if err else "unknown error",
        }
    sent_on = closed_signs.gone_to(sign, url, getattr(resp, "url", "") or "")
    if sent_on:
        return {"status": "dead", "http_code": resp.status_code, "reason": sent_on}
    if resp.status_code in DEAD_STATUS_CODES:
        return {"status": "dead", "http_code": resp.status_code}
    if 200 <= resp.status_code < 400:
        label = closed_signs.labelled(sign, _page(resp)) if sign.phrases else None
        if label:
            return {"status": "dead", "http_code": resp.status_code, "reason": label}
        return {"status": "ok", "http_code": resp.status_code}
    return {"status": "unknown", "http_code": resp.status_code}


def _mcf_id(vacancy: dict) -> Optional[str]:
    if vacancy.get("source") != "mycareersfuture":
        return None
    match = _MCF_ID.match(vacancy.get("url") or "")
    return match.group(1) if match else None


def _mcf_one(session, job_id: str, timeout: int) -> dict:
    """A MyCareersFuture posting by its job API: "jobStatus" Closed is
    closed, Open is open, 404 names no posting."""
    resp, err = _try_request(session, "get", MCF_JOB_URL.format(job_id), timeout)
    if resp is None:
        return {"status": "unknown", "http_code": None,
                "error": f"{type(err).__name__}: {err}" if err else "unknown error"}
    if resp.status_code in DEAD_STATUS_CODES:
        return {"status": "dead", "http_code": resp.status_code}
    try:
        state = str(((resp.json() or {}).get("status") or {}).get("jobStatus") or "")
    except (ValueError, AttributeError):
        return {"status": "unknown", "http_code": resp.status_code}
    if state.lower() in MCF_CLOSED:
        return {"status": "dead", "http_code": resp.status_code, "reason": f"the board says {state}"}
    if state.lower() in MCF_OPEN:
        return {"status": "ok", "http_code": resp.status_code}
    return {"status": "unknown", "http_code": resp.status_code, "error": f"jobStatus {state!r}"}


def _ats_board(vacancy: dict) -> Optional[tuple]:
    """(provider, token) of an ATS posting whose board lists every posting."""
    if vacancy.get("source") != "ats":
        return None
    parts = str(vacancy.get("external_id") or "").split(":", 2)
    if len(parts) == 3 and parts[0] in LISTED_ATS and parts[1]:
        return parts[0], parts[1]
    return None


def _ats_listed(session, provider: str, token: str, timeout: int = BOARD_LIST_TIMEOUT) -> Optional[set]:
    """The external ids the company's board lists now, or None when the list
    did not load or is empty (an empty list decides nothing)."""
    import fetch_ats

    url = fetch_ats._endpoint(provider, token)
    parser = fetch_ats._PARSERS.get(provider)
    if not url or not parser:
        return None
    # the descriptions are not needed here: Greenhouse's list is a tenth the size without them
    resp, _err = _try_request(session, "get", url.replace("?content=true", ""), timeout)
    if resp is None or resp.status_code != 200:
        return None
    try:
        ids = {r["external_id"] for r in parser(resp.json(), token, token)}
    except Exception:  # noqa: BLE001 - no list (HTML, a changed format): nothing is decided
        return None
    return ids or None


class Boards:
    """The boards' own lists, each asked once per run and shared by the
    threads: devitjobs' and each ATS company's."""

    def __init__(self, session):
        self._session = session
        self._lock = threading.Lock()
        self._lists: dict = {}

    def _get(self, key, load):
        with self._lock:
            if key not in self._lists:
                self._lists[key] = load()
            return self._lists[key]

    def devitjobs(self) -> Optional[set]:
        return self._get(("devitjobs",), lambda: _devitjobs_listed(self._session))

    def ats(self, provider: str, token: str) -> Optional[set]:
        return self._get(("ats", provider, token), lambda: _ats_listed(self._session, provider, token))


def verdict(vacancy: dict, session, timeout: int, boards: Boards) -> dict:
    """One posting other than LinkedIn: the board's own list or API where it
    has one, else its page."""
    job_id = _devitjobs_id(vacancy)
    if job_id:
        return _devitjobs_results(vacancy, job_id, boards.devitjobs(), session, timeout)
    mcf = _mcf_id(vacancy)
    if mcf:
        return _mcf_one(session, mcf, timeout)
    board = _ats_board(vacancy)
    if board:
        listed = boards.ats(*board)
        if listed is not None:
            if vacancy.get("external_id") in listed:
                return {"status": "ok", "http_code": None, "reason": "on the board's list"}
            return {"status": "dead", "http_code": None, "reason": "not on the board's list"}
    return _check_one(session, vacancy["url"], timeout, vacancy.get("source"))


def _devitjobs_id(vacancy: dict) -> Optional[str]:
    """The board's id of a devitjobs.com vacancy: its `read_url`, or the
    `url` of a record fetched before 2026-10-04, which was the id form too."""
    if vacancy.get("source") != "devitjobs":
        return None
    for url in (vacancy.get("read_url"), vacancy.get("url")):
        match = _DEVITJOBS_ID.match(url or "")
        if match:
            return match.group(1)
    return None


def _devitjobs_listed(session, timeout: int = DEVITJOBS_LIST_TIMEOUT) -> Optional[set]:
    """The ids the board lists now, or None when the list did not load."""
    resp, _err = _try_request(session, "get", DEVITJOBS_LIST_URL, timeout)
    try:
        return {str(item.get("_id")) for item in resp.json() if isinstance(item, dict)}
    except Exception:  # noqa: BLE001 - no list (None, HTML, a redirect): nothing is decided
        return None


def _devitjobs_one(session, job_id: str, timeout: int) -> dict:
    """One vacancy the list does not hold, by the detail API: taken down is
    `isPaused` or `isDisabledOrOutdated`. Anything else is not a verdict."""
    resp, err = _try_request(session, "get", DEVITJOBS_JOB_URL.format(job_id), timeout)
    if resp is None:
        return {"status": "unknown", "http_code": None,
                "error": f"{type(err).__name__}: {err}" if err else "unknown error"}
    if resp.status_code in DEAD_STATUS_CODES:
        return {"status": "dead", "http_code": resp.status_code}
    try:
        data = resp.json()
    except ValueError:
        return {"status": "unknown", "http_code": resp.status_code}
    if not isinstance(data, dict):
        return {"status": "unknown", "http_code": resp.status_code}
    if data.get("isPaused") or data.get("isDisabledOrOutdated"):
        return {"status": "dead", "http_code": resp.status_code,
                "reason": "taken down on the board"}
    return {"status": "ok", "http_code": resp.status_code}


def _devitjobs_results(vacancy: dict, job_id: str, listed: Optional[set], session,
                       timeout: int) -> dict:
    """Listed is up, with no request. Not listed and found taken down before
    stays down, with no request: a vacancy put back is listed again. Not
    listed for the first time: the detail API decides."""
    if listed is None:
        return {"status": "unknown", "http_code": None, "error": "the board's list did not load"}
    if job_id in listed:
        return {"status": "ok", "http_code": None, "reason": "on the board's list"}
    before = vacancy.get("link_check") or {}
    if before.get("status") == "dead" and before.get("reason") == "taken down on the board":
        return {"status": "dead", "http_code": before.get("http_code"),
                "reason": "taken down on the board"}
    return _devitjobs_one(session, job_id, timeout)


def check_links(
    vacancies: dict,
    max_workers: int = DEFAULT_MAX_WORKERS,
    timeout: int = DEFAULT_TIMEOUT,
    recheck_after_hours: int = DEFAULT_RECHECK_AFTER_HOURS,
    on_done: Optional[Callable[[dict], None]] = None,
) -> dict:
    """Mutates vacancies in place (adding or updating `link_check` on every
    record checked). Returns statistics for the run. `on_done` is told of
    each record checked (the pipeline saves them as it goes, task 0150)."""
    import requests

    now = datetime.now(timezone.utc)
    to_check = [v for v in vacancies.values() if _should_check(v, recheck_after_hours, now)]

    stats = {
        "checked": 0,
        "dead": 0,
        "ok": 0,
        "unknown": 0,
        "skipped_recent_or_duplicate": len(vacancies) - len(to_check),
    }
    if not to_check:
        return stats

    session = requests.Session()
    session.headers.update({"User-Agent": common.USER_AGENT, "Accept": ACCEPT})
    boards = Boards(session)

    def _work(v):
        return v["id"], verdict(v, session, timeout, boards)

    import progress

    tick = progress.Progress(len(to_check), "link check")
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [executor.submit(_work, v) for v in to_check]
        for future in as_completed(futures):
            tick()
            vid, result = future.result()
            vacancies[vid]["link_check"] = merge(vacancies[vid].get("link_check"), result,
                                                 datetime.now(timezone.utc))
            stats["checked"] += 1
            stats[result["status"]] += 1
            if on_done is not None:
                on_done(vacancies[vid])

    return stats


if __name__ == "__main__":
    import argparse

    import identity
    import kb

    parser = argparse.ArgumentParser(description="Check the links of the shortlist")
    identity.add_identity_arg(parser)
    identity.activate_or_exit(parser.parse_args().identity)
    vacancies = kb.load_vacancies()
    stats = check_links(vacancies)
    kb.save_vacancies(vacancies)
    print(f"Link check: {stats}")
