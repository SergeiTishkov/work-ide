"""
Fetches LinkedIn through its guest job-search endpoint.

THE ENDPOINT
------------
Measured 2026-08-04: `linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search`
answers HTTP 200 to a plain GET with no authorisation. It is the same endpoint
LinkedIn's own guest interface uses when a logged-out person opens the page.
For contrast, the same request on the same day: Indeed 403, Glassdoor 403.

WHY THIS IS THE PROJECT'S MAIN SOURCE
-------------------------------------
One fetcher covers every market of interest at once: verified for Israel, the
UAE, Saudi Arabia, Singapore, Switzerland, Germany and the Netherlands — 200
and real vacancies everywhere. The national boards of those same markets
(Bayt, GulfTalent, Drushim, NodeFlair) answer 403/404, so there is no
alternative to it for those markets.

THE PRICE OF THE DECISION
-------------------------
This is the HTML of an undocumented page. The markup can change any day, and
then the parser must return ZERO records and an error rather than a stream of
rubbish that quietly poisons the database. Hence, here:
  * every record passes a required-field check;
  * if the response contains cards but not one could be parsed, that counts as
    a format change and comes back as an error, never as an empty market;
  * contract() below states, and checks live, the quieter facts the fetcher
    depends on — the page length, where the next page starts, the date filter,
    what a vacancy page carries. A change there does not break parsing; it
    only makes the harvest thinner, which nobody notices until it is checked.
    See tools/source_contract.py and docs/sources/linkedin.md.
"""
from __future__ import annotations

import html
import json
import re
import sys
import time
from pathlib import Path
from typing import Callable, List, Optional
from urllib.parse import quote_plus

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

SOURCE_NAME = "linkedin"
API_URL = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"

# f_WT=2 is LinkedIn's "Remote" filter.
REMOTE_WORKPLACE_TYPE = "2"

# The next page starts where this one ended: `start` advances by the number of
# cards actually received, never by an assumed page length. Until 2026-10-02
# this was a constant 25 — and the guest search serves TEN cards a page, so
# every pair stopped after its first page ("fewer than 25 came, the list must
# be over") and max_pages did nothing at all. Measured: start=0/10/20 give
# three disjoint pages of ten. The contract checks the paging every run.
#
# Only vacancies posted within this many days are asked for (LinkedIn's f_TPR
# filter, which the guest search DOES honour — unlike f_WT, sortBy and f_JT).
# A daily run needs the last week, not the same old postings again: without it
# a third of each page was older than a month. None or 0 asks for any age.
POSTED_WITHIN_DAYS = 7
# The anonymous guest search serves at most this many results per query —
# ten pages — and an empty page at start=100 whatever the total. Measured
# 2026-10-03: "C# developer" in the UK has 736 postings this week by
# LinkedIn's own count, and start=100..290 are all empty; the same in
# Germany (540) and Canada; adding geoId, position or pageNum changes nothing.
# A browser is served up to 1000; the page marks this fetcher
# data-is-bot="true". So a query that reaches the ceiling is SPLIT into
# narrower queries, each with a ceiling of its own — see SPLIT_REGIONS.
RESULTS_CEILING = 100

# What a query that reached the ceiling is split into, both measured
# 2026-10-03 on "C# developer" in the UK (100 at the ceiling):
#   * the same words with "remote" in front: 38 vacancies the plain query did
#     not show, 12 of them placed in the whole country rather than a city —
#     the shape a remote posting has, which is what most searches here want;
#   * the country's big regions: London 47 new, Manchester 41, Scotland 44,
#     West Midlands 25, Bristol 27, Leeds 26 — 322 in all against 100. Mostly
#     local work, so worth it for the larger markets only.
# Each region was checked to resolve inside its country (a page of cards,
# located there). "Washington, United States" resolves to D.C., hence Seattle.
SPLIT_REGIONS = {
    "United States": ["California, United States", "Texas, United States",
                      "New York, United States", "Seattle, Washington, United States",
                      "Florida, United States", "Illinois, United States",
                      "Massachusetts, United States", "Virginia, United States"],
    "United Kingdom": ["London, England, United Kingdom",
                       "Greater Manchester, England, United Kingdom",
                       "Scotland, United Kingdom", "West Midlands, England, United Kingdom",
                       "Bristol, England, United Kingdom", "Leeds, England, United Kingdom"],
    "Germany": ["Berlin, Germany", "Bavaria, Germany", "Hesse, Germany", "Hamburg, Germany",
                "North Rhine-Westphalia, Germany", "Baden-Württemberg, Germany"],
    "Canada": ["Ontario, Canada", "British Columbia, Canada", "Quebec, Canada",
               "Alberta, Canada"],
    "Netherlands": ["North Holland, Netherlands", "South Holland, Netherlands",
                    "Utrecht, Netherlands", "North Brabant, Netherlands"],
    "Australia": ["New South Wales, Australia", "Victoria, Australia",
                  "Queensland, Australia"],
}

# How many cards per run to enrich with a full description. A card carries no
# description — only title, company and location. Without one, the stack gate
# rejects three quarters of what was found (measured: 447 of 621), because it
# sees no familiar language. The vacancy page opens to the same plain GET
# and returns the full text, but that is one request per vacancy — hence a cap.
ENRICH_LIMIT = 120
# Pages per query. A bound, not a target: a query ends on its own at the
# ceiling (ten pages) or sooner. Higher than the ceiling on purpose — should
# LinkedIn ever serve an anonymous request deeper, the walk follows.
MAX_PAGES = 100
# The pacing (task 0163, measured 2026-12-08). From 2026-10-20 the pause
# between pages doubled after each 429 up to 12 s, and a 429 was waited out
# 30, 60, then 120 s. The probe (tools/linkedin_probe.py) found the 429 is not
# a budget that quiet refills: a request after two to five minutes of quiet
# met a 429 as often as any; a longer pause after a page that went through
# brought more 429s, not fewer (7-10 s: 0.58, 1.5 s: 0.24); and a request 3 s
# after a 429 went through in 0.94 of cases, as often as one after 30 s. A
# walk with the old waits read about 1.7 pages a minute (2026-12-07, 846
# requests); 1.5 s and 5 s read 16. So a 429 is waited out briefly, longer
# only when 429s come in a row, and the pause does not grow.
# The third probe (same night): one session for the walk, its connection and
# cookies kept as a browser keeps them, against a new connection a request:
# 0.12 of 429s against 0.17-0.21 at a 0.5 s pause, 0.17 against 0.21-0.30 at
# 1.5 s. Session and 0.5 s read 41 pages a minute (two blocks of 10 minutes,
# 50 minutes apart); a new connection and 1.5 s, 17-20.
SEARCH_PAUSE_SECONDS = 0.5   # between search pages, through the walk's session
PAUSE_SECONDS = 1.5     # between vacancy pages (descriptions, availability): not measured faster
RATE_LIMIT_BACKOFF = (3, 3, 5, 10, 20, 30, 60, 120)   # the waits after a 429 or a dropped connection

_CARD_RE = re.compile(r"<li>(.*?)</li>", re.S)
_TITLE_RE = re.compile(r'base-search-card__title[^>]*>(.*?)</h3>', re.S)
_COMPANY_RE = re.compile(r'base-search-card__subtitle[^>]*>(.*?)</h4>', re.S)
_LOCATION_RE = re.compile(r'job-search-card__location[^>]*>(.*?)</span>', re.S)
_URL_RE = re.compile(r'href="(https://[a-z]{0,3}\.?linkedin\.com/jobs/view/[^"?]+)')
_DATE_RE = re.compile(r'datetime="([\d-]+)"')
_TAG_RE = re.compile(r"<[^>]+>")
_DESCRIPTION_RE = re.compile(r'description__text[^>]*>(.*?)</div>\s*</section>', re.S)
_DESCRIPTION_FALLBACK_RE = re.compile(r'description__text[^>]*>(.*?)</div>', re.S)


def _clean(fragment: Optional[str]) -> str:
    if not fragment:
        return ""
    return html.unescape(_TAG_RE.sub(" ", fragment)).replace(" ", " ").strip()


def _first(pattern, text: str) -> str:
    m = pattern.search(text)
    return _clean(m.group(1)) if m else ""


def _card_to_common_schema(card_html: str, location_query: str,
                           market: Optional[str] = None) -> Optional[dict]:
    """`market` is the country the search was for, when the query itself was
    narrower (a region of it); by default the query is the country."""
    market = market or location_query
    title = _first(_TITLE_RE, card_html)
    company = _first(_COMPANY_RE, card_html)
    url_match = _URL_RE.search(card_html)
    url = url_match.group(1) if url_match else ""

    # Required fields. Their absence means either somebody else's card (an ad,
    # a "similar companies" block) or changed markup — in both cases the record
    # must not be taken.
    if not title or not company or not url:
        return None

    location = _first(_LOCATION_RE, card_html)
    return {
        "source": SOURCE_NAME,
        "external_id": url,
        "title": title,
        "company": company,
        "url": url,
        # The queried country is stored separately: it is more dependable than
        # free text on the card, and the report needs it to show which market
        "location_raw": location or location_query,
        # NOT True. This used to be hardcoded, on the reasoning that the query
        # carries LinkedIn's f_WT=2 ("Remote") filter.
        #
        # Measured 2026-08-11, after the owner opened the top vacancy in the
        # shortlist and found it badged "Hybrid": THE GUEST SEARCH IGNORES
        # f_WT ENTIRELY. The same job id comes back under f_WT=1 (on-site),
        # f_WT=2 (remote) and f_WT=3 (hybrid), and the result sets for
        # "remote" and "on-site" were identical. So the flag was not a weak
        # signal, it was a fabrication — and it was clearing the "not
        # confirmed as remote" gate for every LinkedIn vacancy in the base.
        #
        # None means "nobody said". The vacancy page can still say TELECOMMUTE
        # (see fetch_page_facts), and the description can still say "remote".
        "remote": None,
        # Filled in from the vacancy page when there is one to fill in;
        # "remote" only where the employer declares it. The on-site/hybrid
        # badge a logged-in person sees is NOT served to an anonymous request
        # — checked three ways on 2026-08-11: absent from the search results,
        # from the guest jobPosting fragment, and from the page HTML. It
        # renders only for a logged-in session.
        "workplace_type": None,
        "tags": [f"market:{market}"],
        "description_text": "",  # a card has none; only the vacancy page does
        "posted_at": _first(_DATE_RE, card_html) or None,
        "salary_raw": None,
    }


def search_url(keyword: str, location: str, start: int,
               posted_within_days: Optional[int] = None) -> str:
    url = (
        f"{API_URL}?keywords={quote_plus(keyword)}&location={quote_plus(location)}"
        f"&f_WT={REMOTE_WORKPLACE_TYPE}&start={start}"
    )
    if posted_within_days:
        url += f"&f_TPR=r{int(posted_within_days) * 86400}"
    return url


_session = None


def _search_session():
    """The session search pages are asked through: one connection and its
    cookies for the process, as a browser keeps them (task 0163: fewer
    429s than a new connection a request)."""
    global _session
    if _session is None:
        import requests

        _session = requests.Session()
    return _session


def _fetch_page(keyword: str, location: str, start: int, timeout: int,
                posted_within_days: Optional[int] = None):
    resp = _search_session().get(search_url(keyword, location, start, posted_within_days),
                                 headers={"User-Agent": common.USER_AGENT}, timeout=timeout)
    resp.raise_for_status()
    return resp.text


_DEV_TITLE_RE = re.compile(
    r"develop|engineer|programm|architect|\.net|dotnet|c#|javascript|typescript|"
    r"backend|back-end|frontend|front-end|full[ -]?stack|software",
    re.IGNORECASE,
)


def _looks_like_dev_role(title: str) -> bool:
    return bool(_DEV_TITLE_RE.search(title or ""))


_LD_JSON_RE = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)

# LinkedIn renders this for a posting that has stopped taking applications.
# Verified 2026-08-11 on three vacancies the owner labelled by hand: present
# for the closed one (Jobstronaut), absent for both open ones. Two independent
# spellings, because one of them is a CSS class and classes get renamed.
_CLOSED_RE = re.compile(r"no longer accepting applications|closed-job", re.I)

# The criteria list under a posting: "Seniority level", "Employment type",
# "Job function", "Industries". Served to the anonymous page, verified
# 2026-09-13 on three postings: "Full-time", "Full-time", "Part-time" (a Swiss
# insurer's "C# / .NET / React 80-100%"). The employer picks the value from a
# fixed list, so it is a statement rather than a phrase to interpret.
_EMPLOYMENT_TYPE_RE = re.compile(
    r'description__job-criteria-subheader">\s*Employment type\s*</h3>\s*'
    r'<span[^>]*>\s*([^<]+?)\s*</span>', re.I)

# The guest fragment of one posting. The full /jobs/view/ page on a country
# subdomain — ae., nl., il.linkedin.com — does not carry the criteria list at
# all (checked 2026-09-13 on three postings: 230-270 KB of page, no "Employment
# type"), while this fragment, served to the same anonymous GET, does. It is
# asked for only when the page said nothing: one extra request, where needed.
GUEST_POSTING_URL = "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{job_id}"
_JOB_ID_RE = re.compile(r"(\d{8,})(?:[/?#]|$)")
# The job number in a posting's address, with or without the title slug:
# linkedin.com/jobs/view/4474971398/ and
# de.linkedin.com/jobs/view/senior-architect-net-at-computer-futures-4472723959
JOB_URL_RE = re.compile(r"linkedin\.com/jobs/view/(?:[^/?#]*?-)?(\d{8,})(?:[/?#]|$)")


def job_id(url: str) -> Optional[str]:
    """The job number of a LinkedIn posting's address, or None."""
    match = JOB_URL_RE.search(url or "")
    return match.group(1) if match else None


def _employment_types_from_guest_fragment(url: str, timeout: int) -> list:
    """The employment type from the guest fragment, or [] — never raises."""
    import requests

    match = _JOB_ID_RE.search(url or "")
    if not match:
        return []
    try:
        resp = requests.get(GUEST_POSTING_URL.format(job_id=match.group(1)),
                            headers={"User-Agent": common.USER_AGENT}, timeout=timeout)
        resp.raise_for_status()
    except Exception:  # noqa: BLE001
        return []
    found = _EMPLOYMENT_TYPE_RE.search(resp.text or "")
    if not found:
        return []
    import normalize

    return normalize.employment_types(html.unescape(found.group(1)))


def _salary_from_ld(node: dict) -> Optional[str]:
    """schema.org baseSalary as a line a person can read.

    Free: it arrives in the same response as the description. Worth taking —
    a salary stated in the vacancy itself is the highest of the three levels
    of trust (CLAUDE.md §5), and every LinkedIn vacancy was storing None.
    """
    base = node.get("baseSalary")
    if not isinstance(base, dict):
        return None
    value = base.get("value")
    if not isinstance(value, dict):
        return None
    low = value.get("minValue") or value.get("value")
    if low is None:
        return None
    high = value.get("maxValue")
    amount = f"{low}-{high}" if high and high != low else f"{low}"
    return " ".join(str(part) for part in
                    (base.get("currency"), amount, value.get("unitText")) if part)


def request_failure(error: Exception) -> str:
    """A request that failed, in a few words: "HTTP 429", "no answer"."""
    response = getattr(error, "response", None)
    if response is not None and getattr(response, "status_code", None):
        return f"HTTP {response.status_code}"
    return f"no answer ({type(error).__name__})"


def fetch_page_facts(url: str, timeout: int) -> dict:
    """Everything the vacancy page states, in ONE request.

    The page is served to an anonymous ordinary GET, just like the search page.

    Three of these four facts were being thrown away until 2026-08-11, and all
    three came free with a request the pipeline was already making:

    * `workplace_type` — "remote" only where schema.org says TELECOMMUTE. The
      absence of it means the employer declared nothing, NOT that the job is
      onsite; the on-site/hybrid badge is not served to anonymous requests at
      all. Do not infer from silence here — the scoring has its own class for
      "nobody said".
    * `salary_raw` — see _salary_from_ld.
    * `closed` — a posting that no longer accepts applications. The owner found
      one leading the shortlist at 65.

    Never raises. Everything empty means "it did not work": not a failure of
    the run, the vacancy simply keeps what it already had.
    """
    import requests

    try:
        resp = requests.get(url, headers={"User-Agent": common.USER_AGENT}, timeout=timeout)
        resp.raise_for_status()
    except Exception as error:  # noqa: BLE001
        # `failed`: the page did not answer (a 429 at night, task 0144), as
        # against a page that answered with no description
        return {**page_facts(""), "failed": request_failure(error)}

    facts = page_facts(resp.text)
    if not facts["employment_types"]:
        facts["employment_types"] = _employment_types_from_guest_fragment(url, timeout)
    return facts


def page_facts(body: str) -> dict:
    """What one vacancy page's HTML states — no requests. Shared by the
    fetcher and its contract, so the contract checks the parsing that is
    actually used."""
    facts = {"description": "", "workplace_type": None, "salary_raw": None,
             "closed": False, "employment_types": [], "job_posting": False}
    if not body:
        return facts
    facts["closed"] = bool(_CLOSED_RE.search(body))
    employment = _EMPLOYMENT_TYPE_RE.search(body)
    if employment:
        import normalize

        facts["employment_types"] = normalize.employment_types(
            html.unescape(employment.group(1)))

    match = _DESCRIPTION_RE.search(body) or _DESCRIPTION_FALLBACK_RE.search(body)
    if match:
        facts["description"] = " ".join(_clean(match.group(1)).split())

    for block in _LD_JSON_RE.findall(body):
        try:
            node = json.loads(block)
        except Exception:  # noqa: BLE001 — one malformed block must not matter
            continue
        if not isinstance(node, dict) or node.get("@type") != "JobPosting":
            continue
        facts["job_posting"] = True
        if node.get("jobLocationType") == "TELECOMMUTE":
            facts["workplace_type"] = "remote"
        facts["salary_raw"] = facts["salary_raw"] or _salary_from_ld(node)
    return facts


def _fetch_search_page(keyword: str, location: str, start: int, timeout: int,
                         posted_within_days: Optional[int], counts: Optional[dict] = None,
                         say: Optional[Callable[[str], None]] = None,
                         event: Optional[Callable[..., None]] = None) -> str:
    """One search page; on a 429 or a dropped connection it waits
    (RATE_LIMIT_BACKOFF, one wait longer than the last) and asks again. A long
    walk meets both (2026-10-03: one "connection aborted" in 1 389 requests;
    2026-10-20: a 429 on one page in five), and a wait is cheaper than losing
    the rest of the query. Raises when the last try fails too. `say` is told
    of each wait before it starts (task 0154: a walk waiting out 429s logged
    nothing for an hour and was taken for hung, 2026-12-07). `event` is told
    of each try: its status (an HTTP code, "dropped" or "timeout"), its
    milliseconds, the try, and the wait after it (EventLog, task 0158)."""
    import requests

    event = event or (lambda **_fields: None)
    for attempt, wait in enumerate((*RATE_LIMIT_BACKOFF, None), 1):
        started = time.monotonic()
        took = lambda: int((time.monotonic() - started) * 1000)  # noqa: E731
        try:
            page = _fetch_page(keyword, location, start, timeout, posted_within_days)
            event(status=200, ms=took(), attempt=attempt)
            return page
        except requests.HTTPError as exc:
            code = getattr(exc.response, "status_code", None)
            if code != 429 or wait is None:
                event(status=code, ms=took(), attempt=attempt, gave_up=True)
                raise
            event(status=429, ms=took(), attempt=attempt, wait=wait)
            reason = "rate_limited"
        except (requests.ConnectionError, requests.Timeout) as exc:
            status = "timeout" if isinstance(exc, requests.Timeout) else "dropped"
            if wait is None:
                event(status=status, ms=took(), attempt=attempt, gave_up=True)
                raise
            event(status=status, ms=took(), attempt=attempt, wait=wait)
            reason = "dropped"
        if counts is not None:
            counts[reason] = counts.get(reason, 0) + 1
        if say is not None:
            what = "429" if reason == "rate_limited" else "connection dropped"
            total = f"; {counts[reason]} in this walk" if counts is not None else ""
            say(f"{what} on {keyword} / {location}, page {start // 10 + 1}: waiting {wait} s, "
                f"then try {attempt + 1} of {len(RATE_LIMIT_BACKOFF) + 1}{total}")
        time.sleep(wait)
    raise AssertionError("unreachable")


class EventLog:
    """What the LinkedIn walk does, one JSON line per event (task 0158), for
    tools/linkedin_watch.py and for an agent reading the run: the walk
    (walk_start, walk_end), each pair (pair_start, pair_end), each try of a
    page (request: status, ms, attempt, wait), each page read (page: cards,
    parsed, fresh, new), each query given up (query_failed), each merge of
    the pipeline (merge, merge_busy, merge_failed). Every line carries `t`
    (UTC) and `kind`. Appended line by line, so a run cut short leaves what
    it did; never raises: the run goes on without it."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path) if path else None
        self.broken = False

    def __call__(self, kind: str, **fields) -> None:
        if self.path is None or self.broken:
            return
        from datetime import datetime, timezone
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            line = json.dumps({"t": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                               "kind": kind, **fields}, ensure_ascii=False)
            with self.path.open("a", encoding="utf-8") as out:
                out.write(line + "\n")
        except Exception as exc:  # noqa: BLE001
            self.broken = True
            common.eprint(f"[linkedin] events not written to {self.path}: {exc}")


def events_path() -> Path:
    """Where a LinkedIn run writes its EventLog: the identity's runs folder,
    one file a run."""
    from datetime import datetime

    common.require_identity()
    return common.DATA_DIR / "runs" / f"linkedin_events_{datetime.now():%Y-%m-%d_%H%M%S}.jsonl"


class _Walk:
    """The state of one fetch() across all its queries."""

    def __init__(self, max_pages, posted_within_days, timeout):
        self.max_pages = max_pages
        self.posted_within_days = posted_within_days
        self.timeout = timeout
        self.records: List[dict] = []
        # url -> its record, so a later query that finds it again is noted
        self.by_url: dict = {}
        self.cards_seen = 0
        self.pages_read = 0
        self.queries = 0
        self.split_queries = 0
        self.capped = 0
        # Vacancies found over the whole walk; `records` holds one pair's
        # alone when the walk goes pair by pair (walk_pairs).
        self.found = 0
        self.errors: List[str] = []
        self.counts = {"rate_limited": 0, "dropped": 0}
        # The walk's count (progress.Progress), set by the caller: the waits
        # are said on it (task 0154). walk_pairs counts pages against an
        # estimate (task 0155): `pair_budget` is the current pair's estimated
        # pages, `pair_pages` the pages it has read; `pair_said` names it.
        self.tick = None
        self.event = EventLog()
        self.pair_budget: Optional[int] = None
        self.pair_pages = 0
        self.pair_said = ""
        # A query given up (its page failed every try) is kept to go on
        # from the page it stopped at, when walk_pairs comes back to its
        # pair at the end of the walk; `finished` holds what the pair's
        # queries that did end returned, so they are not read again
        # (task 0159). Both are of the pair being read.
        self.resume: dict = {}
        self.finished: dict = {}
        # Told of every CHECKPOINT_PAGES pages of a pair (walk_pairs).
        self.on_pages: Optional[Callable[[], None]] = None
        # What each query brought (query_stats), for choosing the pairs worth
        # asking: one entry per query, the narrower ones included.
        self.stats: List[dict] = []

    def query(self, keyword: str, location: str, market: str, narrower: bool = False) -> bool:
        """Reads one query page by page. True when it reached the ceiling —
        the list went on, but the guest search would not. `narrower`: one
        of split()'s queries."""
        if (keyword, location) in self.finished:   # a pair read again (task 0159)
            return self.finished[(keyword, location)]
        started = time.monotonic()
        before = {"pages": self.pages_read, "cards": self.cards_seen, "new": len(self.records),
                  "rate_limited": self.counts["rate_limited"], "errors": len(self.errors)}
        capped = self._query(keyword, location, market)
        self.stats.append({
            "keyword": keyword, "location": location, "market": market,
            "narrower": narrower,
            "pages": self.pages_read - before["pages"], "cards": self.cards_seen - before["cards"],
            "new": len(self.records) - before["new"],
            "rate_limited": self.counts["rate_limited"] - before["rate_limited"],
            "failed": len(self.errors) > before["errors"], "at_ceiling": capped,
            "seconds": round(time.monotonic() - started, 1),
        })
        return capped

    def _query(self, keyword: str, location: str, market: str) -> bool:
        key = (keyword, location)
        if key in self.finished:
            return self.finished[key]
        kept = self.resume.pop(key, None)
        if kept is None:
            self.queries += 1
            start, seen_here, holes, asked_pages = 0, set(), 0, 0
        else:
            start, seen_here, holes, asked_pages = kept["start"], kept["seen"], kept["holes"], kept["asked"]
            self.event("query_resumed", query=keyword, location=location, page=start // 10 + 1)
        capped = self._pages(keyword, location, market, start, seen_here, holes, asked_pages)
        if key not in self.resume:
            self.finished[key] = capped
        return capped

    def _pages(self, keyword: str, location: str, market: str, start: int, seen_here: set,
               holes: int, asked_pages: int) -> bool:
        for asked_pages in range(asked_pages, self.max_pages):
            where = {"query": keyword, "location": location, "page": start // 10 + 1}
            try:
                page_html = _fetch_search_page(
                    keyword, location, start, self.timeout, self.posted_within_days, self.counts,
                    self.say, event=lambda **fields: self.event("request", **where, **fields))
            except Exception as exc:  # noqa: BLE001
                self.errors.append(f"{keyword}/{location}: {type(exc).__name__}")
                self.event("query_failed", **where, error=f"{type(exc).__name__}: {exc}"[:300])
                self.resume[(keyword, location)] = {"start": start, "seen": seen_here, "holes": holes,
                                                    "asked": asked_pages}
                return False
            time.sleep(SEARCH_PAUSE_SECONDS)

            cards = _CARD_RE.findall(page_html)
            if not cards:
                self.event("page", **where, cards=0, bytes=len(page_html), ceiling=start >= RESULTS_CEILING)
                if start >= RESULTS_CEILING:
                    return True                 # the ceiling, not the end of the list
                # A page now and then comes back empty in the middle of a list
                # that goes on after it (measured 2026-10-03: 10 such holes in
                # a walk of 100 pages). One is stepped over; two in a row is
                # the end.
                holes += 1
                if holes > 1:
                    return False
                start += 10
                continue
            holes = 0
            self.cards_seen += len(cards)
            self.pages_read += 1
            start += len(cards)
            self.pair_pages += 1
            # A pair can take an hour under 429s: the count moves by its
            # pages (task 0155). A pair past its estimate says where it is
            # without counting on.
            if self.tick is not None:
                text = (f"{self.pair_said}{keyword} / {location}, page {start // 10}; {self.note()}")
                if self.pair_budget is not None and self.pair_pages <= self.pair_budget:
                    self.tick.note = text
                    self.tick()
                else:
                    self.tick.pulse(text)

            fresh_here = parsed = 0
            found_before = self.found
            asked = f"{keyword} @ {location}"
            for card in cards:
                rec = _card_to_common_schema(card, location, market)
                parsed += rec is not None
                if rec is None or rec["url"] in seen_here:
                    continue
                seen_here.add(rec["url"])
                fresh_here += 1
                earlier = self.by_url.get(rec["url"])
                if earlier is not None:  # found by an earlier query
                    earlier["found_by"].append(asked)
                    continue
                # Every query that served the card (task 0050): a query is
                # worth its time when it alone finds what reaches the shortlist.
                rec["found_by"] = [asked]
                self.by_url[rec["url"]] = rec
                self.records.append(rec)
                self.found += 1
            self.event("page", **where, cards=len(cards), parsed=parsed, fresh=fresh_here,
                       new=self.found - found_before)
            if self.on_pages is not None and self.pair_pages % CHECKPOINT_PAGES == 0:
                self.on_pages()
            # Past the end of a list the guest search may repeat cards it has
            # already served. Only this query's own cards count: a page of
            # vacancies another query already found is still a page that
            # moved on.
            if not fresh_here:
                return False
        return start >= RESULTS_CEILING

    def pair(self, keyword: str, country: str, split_at_ceiling: bool) -> None:
        """One (keyword, country): its query, and the narrower ones when it
        reached the ceiling."""
        if self.query(keyword, country, country):
            self.capped += 1
            if split_at_ceiling:
                self.split(keyword, country)

    def split(self, keyword: str, country: str) -> None:
        """The narrower queries for a (keyword, country) at the ceiling."""
        narrower = []
        if "remote" not in keyword.lower():
            narrower.append((f"remote {keyword}", country))
        narrower += [(keyword, region) for region in SPLIT_REGIONS.get(country, [])]
        for words, place in narrower:
            self.split_queries += 1
            self.query(words, place, country, narrower=True)

    def say(self, text: str) -> None:
        if self.tick is not None:
            self.tick.say(text)
        else:
            import progress
            progress.log(f"   {text}")

    def note(self) -> str:
        return (f"{self.pages_read} pages, {self.found} vacancies, "
                f"{self.capped} at the ceiling, {self.split_queries} narrower queries"
                + (f", {self.counts['rate_limited']} x 429" if self.counts["rate_limited"] else "")
                + (f", {len(self.errors)} errors" if self.errors else ""))


def query_stats_path() -> Path:
    """Where a fetch of the pipeline or of main() writes what each query
    brought: the identity's runs folder, one file a fetch."""
    from datetime import datetime

    common.require_identity()
    return common.DATA_DIR / "runs" / f"linkedin_queries_{datetime.now():%Y-%m-%d_%H%M%S}.json"


def _write_stats(path: Optional[Path], walk: "_Walk", posted_within_days) -> None:
    """Rewritten after every pair, so a fetch cut short leaves what it read.
    Never raises: the numbers are for tuning, not for the run."""
    if path is None:
        return
    try:
        common.save_json_atomic(path, {"posted_within_days": posted_within_days,
                                       "rate_limited": walk.counts["rate_limited"],
                                       "dropped": walk.counts["dropped"],
                                       "queries": walk.stats})
    except Exception as exc:  # noqa: BLE001
        common.eprint(f"[linkedin] query stats not written: {exc}")


# The walk's checkpoint of task 0149, kept by the fetch until 2026-12-07.
# Since task 0153 the LinkedIn run moves each pair's coverage as the pair is
# read, and that is what a run cut short goes on from; a checkpoint an older
# run left is read once more so its vacancies are merged (pipeline.py).
CHECKPOINT_VERSION = 1


def read_checkpoint(path: Optional[Path]) -> Optional[dict]:
    """A walk an older run kept and never ended, or None."""
    if path is None or not Path(path).exists():
        return None
    try:
        kept = common.load_json(Path(path), default=None)
    except Exception as exc:  # noqa: BLE001 - an unreadable checkpoint holds nothing to merge
        common.eprint(f"[linkedin] the kept walk {path} is not readable ({exc})")
        return None
    if not isinstance(kept, dict) or kept.get("version") != CHECKPOINT_VERSION:
        return None
    return kept


def plan_pairs(keywords: Optional[List[str]] = None, locations: Optional[List[str]] = None,
               skip_locations: Optional[List[str]] = None):
    """(keywords, locations) a walk asks: the given ones, or the identity's
    stack and market tiers; less the countries LinkedIn does not search
    (task 0050), which stay markets for the scoring."""
    import markets

    profile = common.load_profile()
    keywords = list(keywords or (profile.get("tech_stack", {}).get("core") or [])[:3])
    locations = locations or markets.target_locations(profile)
    skipped = set(skip_locations or ())
    return keywords, [location for location in locations if location not in skipped]


def fetch(keywords: Optional[List[str]] = None,
          locations: Optional[List[str]] = None,
          max_pages: int = MAX_PAGES,
          enrich_limit: int = ENRICH_LIMIT,
          posted_within_days: Optional[int] = POSTED_WITHIN_DAYS,
          split_at_ceiling: bool = True,
          timeout: int = common.DEFAULT_TIMEOUT,
          query_stats_to: Optional[Path] = None,
          skip_locations: Optional[List[str]] = None):
    """Walks (keyword × country) pairs and returns (records, note).

    keywords/locations come from <prefix>_sources.yaml -> params (plan_pairs).
    Each pair is read page after page until its list ends; a pair that
    reaches the guest search's ceiling is split into narrower queries
    (split_at_ceiling, see SPLIT_REGIONS). query_stats_to: a file for what
    each query brought (query_stats_path), rewritten after every pair.
    For the full pipeline run and main(); the LinkedIn run walks pair by pair
    (walk_pairs).
    """
    import progress

    keywords, locations = plan_pairs(keywords, locations, skip_locations)
    if not keywords or not locations:
        return [], "nothing to query: the keyword or country list is empty"

    walk = _Walk(max_pages, posted_within_days, timeout)
    # A full walk reads every page of every pair and can take hours; it says
    # how far along it is rather than going quiet until the end.
    tick = walk.tick = progress.Progress(len(keywords) * len(locations), "linkedin pairs")
    stats_path = Path(query_stats_to) if query_stats_to else None
    for keyword in keywords:
        for location in locations:
            walk.pair(keyword, location, split_at_ceiling)
            _write_stats(stats_path, walk, posted_within_days)
            tick.note = f"{walk.note()} - last: {keyword} / {location}"
            tick()

    records, cards_seen, errors, counts = walk.records, walk.cards_seen, walk.errors, walk.counts

    # The key defence against changed markup: cards arrived, but not one parsed.
    # Returning empty silently will not do — it would look like "the market has
    # nothing", when in fact the parser broke.
    if cards_seen and not records:
        return [], (
            f"the page format changed: {cards_seen} cards received, "
            "none could be parsed"
        )

    # Description enrichment. The order matters: those whose title looks like
    # development at all come first — if the budget runs out, it runs out on the
    # less interesting records rather than on whatever came first.
    enriched = 0
    if enrich_limit:
        records.sort(key=lambda r: 0 if _looks_like_dev_role(r["title"]) else 1)
        to_read = records[:enrich_limit]
        read_tick = progress.Progress(len(to_read), "linkedin descriptions")
        for rec in to_read:
            # The whole page's facts rather than only its text: the request is
            # the same, and until 2026-09-13 this loop threw away the employer's
            # stated engagement, salary and TELECOMMUTE declaration that
            # enrich_descriptions.py already knew how to keep.
            facts = fetch_page_facts(rec["url"], timeout)
            if facts.get("description"):
                rec["description_text"] = facts["description"]
                enriched += 1
            if facts.get("employment_types"):
                rec["employment_types"] = facts["employment_types"]
            if facts.get("workplace_type"):
                rec["workplace_type"] = facts["workplace_type"]
            if facts.get("salary_raw"):
                rec["salary_raw"] = facts["salary_raw"]
            time.sleep(PAUSE_SECONDS)
            read_tick.note = f"{enriched} with a description"
            read_tick()

    note_parts = [f"queries {walk.queries} ({walk.capped} at the ceiling, "
                  f"{walk.split_queries} narrower), pages {walk.pages_read}, "
                  f"cards {cards_seen}, records {len(records)}, with description {enriched}"]
    if counts["rate_limited"]:
        note_parts.append(f"rate limited {counts['rate_limited']} times")
    if counts["dropped"]:
        note_parts.append(f"connection dropped {counts['dropped']} times")
    idle = [s for s in walk.stats if not s["new"] and not s["failed"]]
    if idle:
        note_parts.append(f"{len(idle)} of {len(walk.stats)} queries brought nothing new")
    if errors:
        note_parts.append("errors: " + "; ".join(errors[:3]))
    return records, "; ".join(note_parts)


# A pair's vacancies are handed over (walk_pairs' on_part) every this many
# of its pages: a run stopped in the middle of a pair of 116 pages kept none
# of them before (task 0159).
CHECKPOINT_PAGES = 10
# A pair with a query given up goes to the end of the walk and is read
# again from where it stopped, until it has given up this many queries in
# all; then it is left to the next run (the owner, 2026-12-07, task 0160:
# "20 failures at 120 seconds is the limit").
MAX_PAIR_FAILURES = 20
# A pair put off with no other pair to read in between waits this long
# before its next try (task 0160).
LONE_RETRY_SECONDS = 120

# The pages a pair is taken to read when no walk before read it (task 0155):
# the median of the walk of 2026-12-07 (126 pairs, 7 days, 3 021 pages).
PAGES_PER_PAIR_GUESS = 16


def pages_read_before(runs_dir: Path, files: int = 5) -> dict:
    """(keyword, country) -> (pages, days) from the newest query stats
    (query_stats_path) that read the pair: its own query and its narrower
    ones, which follow it in the file. For the walk's estimate."""
    seen: dict = {}
    for path in sorted(Path(runs_dir).glob("linkedin_queries_*.json"), reverse=True)[:files]:
        try:
            stats = common.load_json(path, default={}) or {}
        except Exception:  # noqa: BLE001 - an unreadable file gives no estimate
            continue
        days = stats.get("posted_within_days")
        found, pair = {}, None
        for q in stats.get("queries") or []:
            if not q.get("narrower"):
                pair = (q.get("keyword"), q.get("market"))
                found.setdefault(pair, 0)   # read again at the walk's end: the same pair
            if pair is not None:
                found[pair] += int(q.get("pages") or 0)
        for pair, pages in found.items():
            seen.setdefault(pair, (pages, days))
    return seen


def estimate_pages(pairs: List[tuple], before: dict) -> List[int]:
    """The pages each (keyword, country, days) is taken to read: what it
    read before, in proportion to its days; the median of the others, or
    PAGES_PER_PAIR_GUESS, for one never read. At least 1. A rough count for
    the bar (task 0155), nothing depends on it."""
    known = sorted(pages for pages, _ in before.values())
    fallback = known[len(known) // 2] if known else PAGES_PER_PAIR_GUESS
    out = []
    for keyword, location, days in pairs:
        pages, window = before.get((keyword, location), (fallback, None))
        if window and days and days < window:
            pages = pages * days / window
        out.append(max(1, round(pages)))
    return out


def walk_pairs(pairs: List[tuple], on_pair: Callable[[str, str, List[dict], dict], None],
               max_pages: int = MAX_PAGES, split_at_ceiling: bool = True,
               timeout: int = common.DEFAULT_TIMEOUT,
               query_stats_to: Optional[Path] = None,
               expected_pages: Optional[List[int]] = None,
               events: Optional[EventLog] = None,
               on_part: Optional[Callable[[str, str, List[dict]], None]] = None) -> str:
    """The LinkedIn run's walk, pair by pair (task 0153): for each
    (keyword, country, days) in the order given, its queries are read (split
    at the ceiling, as fetch() does) for the postings of its own last `days`,
    then on_pair(keyword, country, records, info) is called before the next
    pair starts. `records` are the pair's own, a vacancy another pair found
    too included (its found_by names this pair's queries); `info`:
    started_at (UTC, before the pair's first request), days, failed (a query
    of the pair gave up, or its cards stopped parsing) and errors. Reads no
    descriptions: the caller does, for what it keeps. Returns the walk's note.

    The count is of pages, against `expected_pages` (one per pair,
    estimate_pages; PAGES_PER_PAIR_GUESS each without it): a pair is 0.5%
    of 189, and a bar by pairs stood at 0% for hours (the owner,
    2026-12-07, task 0155: "the approximate action points over 100").

    A pair with a query given up (a page that failed every try, mostly
    429s) is handed to on_pair as failed, with what it read, and goes to
    the end of the walk (task 0159): its given-up queries go on from the
    page they stopped at, its ended ones are not read again; its started_at
    stays the first read's. Pairs put off take turns at the end of the
    queue; one with no other to read in between waits LONE_RETRY_SECONDS
    first. A pair that has given up MAX_PAIR_FAILURES queries in all is
    left to the next run (task 0160). `on_part(keyword,
    country, records)`: the pair's vacancies so far, every CHECKPOINT_PAGES
    pages, for a run stopped mid-pair to keep; on_pair gets them all again.
    """
    import progress
    from datetime import datetime, timezone

    expected = list(expected_pages or [PAGES_PER_PAIR_GUESS] * len(pairs))
    walk = _Walk(max_pages, None, timeout)
    if events is not None:
        walk.event = events
    walk.event("walk_start", pairs=len(pairs), pages_estimated=sum(expected))
    tick = walk.tick = progress.Progress(sum(expected), "linkedin pages (estimated)")
    stats_path = Path(query_stats_to) if query_stats_to else None
    def read(number, keyword, location, days, budget, first_started=None, round_=0):
        """One read of a pair; its given-up queries, or None."""
        walk.posted_within_days = days
        walk.records, walk.by_url = [], {}
        walk.pair_budget, walk.pair_pages = budget, 0
        walk.pair_said = f"pair {number}/{len(pairs)}: " + (f"again ({round_}), " if round_ else "")
        if not round_:
            walk.resume, walk.finished = {}, {}
        errors_before, cards_before = len(walk.errors), walk.cards_seen
        started_at = datetime.now(timezone.utc)
        walk.event("pair_start", number=number, of=len(pairs), keyword=keyword, location=location,
                   days=days, pages_estimated=budget, counted=tick.done, round=round_)
        tick.say(f"{walk.pair_said}reading {keyword} / {location}, the last {days} days, "
                 + (f"~{budget} pages" if budget else f"from the page each given-up query stopped at"))
        walk.on_pages = ((lambda: on_part(keyword, location, list(walk.records)))
                         if on_part is not None else None)
        walk.pair(keyword, location, split_at_ceiling)
        walk.on_pages = None
        errors = walk.errors[errors_before:]
        # The key defence against changed markup, per pair: cards arrived and
        # not one parsed is a broken parser, not an empty market.
        if walk.cards_seen > cards_before and not walk.records and not round_:
            walk.errors.append(f"{keyword}/{location}: the page format changed: "
                               f"{walk.cards_seen - cards_before} cards received, none could be parsed")
            errors = walk.errors[errors_before:]
        _write_stats(stats_path, walk, days)
        left = dict(walk.resume)
        walk.event("pair_end", number=number, of=len(pairs), keyword=keyword, location=location,
                   pages=walk.pair_pages, pages_estimated=budget, vacancies=len(walk.records),
                   failed=bool(errors), errors=errors[:5], deferred=len(left), round=round_,
                   seconds=round((datetime.now(timezone.utc) - started_at).total_seconds()))
        on_pair(keyword, location, walk.records,
                {"started_at": (first_started or started_at).isoformat(), "days": days,
                 "failed": bool(errors), "errors": errors})
        tick.note = f"{number}/{len(pairs)} pairs, {walk.note()} - last: {keyword} / {location}"
        tick(max(0, budget - walk.pair_pages))   # the pair's estimate is spent whatever it read
        return ({"state": (left, dict(walk.finished)), "started": first_started or started_at,
                 "failures": len(left), "round": round_}
                if left else None)

    from collections import deque

    deferred = deque()

    def put_off(number, keyword, location, days, kept, failures):
        failures += kept["failures"]
        if failures >= MAX_PAIR_FAILURES:
            walk.event("pair_given_up", number=number, keyword=keyword, location=location,
                       failures=failures, rounds=kept["round"])
            tick.say(f"pair {number}/{len(pairs)}: {keyword} / {location} given up after "
                     f"{failures} failed pages; left to the next run")
            return
        deferred.append((number, keyword, location, days, kept, failures))

    for number, ((keyword, location, days), budget) in enumerate(zip(pairs, expected), 1):
        kept = read(number, keyword, location, days, budget)
        if kept:
            put_off(number, keyword, location, days, kept, 0)
    last = len(pairs)   # the pair read last
    while deferred:
        number, keyword, location, days, kept, failures = deferred.popleft()
        if last == number:   # no other pair read since its failure
            walk.event("pair_waits", number=number, seconds=LONE_RETRY_SECONDS, failures=failures)
            tick.say(f"pair {number}/{len(pairs)}: {keyword} / {location} put off alone, "
                     f"{failures} of {MAX_PAIR_FAILURES} failures: waiting {LONE_RETRY_SECONDS} s")
            time.sleep(LONE_RETRY_SECONDS)
        last = number
        walk.resume, walk.finished = kept["state"]
        again = read(number, keyword, location, days, 0, kept["started"], kept["round"] + 1)
        if again:
            put_off(number, keyword, location, days, again, failures)
    note = (f"queries {walk.queries} ({walk.capped} at the ceiling, {walk.split_queries} narrower), "
            f"pages {walk.pages_read}, cards {walk.cards_seen}, vacancies {walk.found}")
    if walk.counts["rate_limited"]:
        note += f"; rate limited {walk.counts['rate_limited']} times"
    if walk.counts["dropped"]:
        note += f"; connection dropped {walk.counts['dropped']} times"
    if walk.errors:
        note += "; errors: " + "; ".join(walk.errors[:3])
    walk.event("walk_end", note=note)
    return note


# ---------------------------------------------------------------------------
# The contract: the facts about LinkedIn this fetcher stands on, checked live.
# A fixed probe that belongs to the source, not to anybody's search — a common
# query in a large market, so an empty answer means something.
# ---------------------------------------------------------------------------
CONTRACT_PROBE = (".NET developer", "United Kingdom")
CONTRACT_PAGES_TO_OPEN = 3


def contract(c) -> None:
    """See tools/source_contract.py for what `c` is. Each expect() is a fact a
    part of this module relies on; the comment next to it says which part."""
    from datetime import date

    keyword, location = CONTRACT_PROBE
    window = POSTED_WITHIN_DAYS or 7

    # fetch(): the search answers an anonymous GET with <li> cards.
    first = _CARD_RE.findall(c.get(search_url(keyword, location, 0, window)))
    if not c.expect("the search answers with cards", first,
                    f"{len(first)} cards for '{keyword}' in {location}"):
        return
    c.note("cards per page", str(len(first)))

    # _card_to_common_schema(): a card yields title, company and link.
    parsed = [r for r in (_card_to_common_schema(card, location) for card in first) if r]
    c.expect("cards parse into title, company and link", len(parsed) >= 0.8 * len(first),
             f"{len(parsed)} of {len(first)}")

    # POSTED_WITHIN_DAYS: f_TPR is honoured. Without it the walk re-reads old
    # postings and stops before it reaches this week's.
    today = date.today()
    ages = []
    for rec in parsed:
        try:
            ages.append((today - date.fromisoformat(rec["posted_at"])).days)
        except (TypeError, ValueError):
            pass
    c.expect("cards carry a posting date", len(ages) >= 0.8 * max(len(parsed), 1),
             f"{len(ages)} of {len(parsed)}")
    stale = [a for a in ages if a > window + 2]
    c.expect(f"the posted-within filter keeps to {window} days", len(stale) <= 1,
             f"{len(stale)} of {len(ages)} cards are older; the oldest is "
             f"{max(ages) if ages else '?'} days")

    # fetch(): the next page starts after the cards received, and brings new ones.
    urls = {r["url"] for r in parsed}
    second = [r for r in (_card_to_common_schema(card, location) for card in
                          _CARD_RE.findall(c.get(search_url(keyword, location, len(first), window))))
              if r]
    new_on_second = [r for r in second if r["url"] not in urls]
    c.expect("the next page starts where this one ended",
             second and len(new_on_second) >= 0.5 * len(second),
             f"start={len(first)}: {len(second)} cards, {len(new_on_second)} not on the first page")

    # RESULTS_CEILING: a query is served a full 100 before the guest search
    # stops. The walk takes "empty at start >= 100" for the ceiling and splits
    # the query; were the ceiling lowered, a cut-off list would pass for a
    # finished one and nothing would be split.
    last = _CARD_RE.findall(c.get(search_url(keyword, location, RESULTS_CEILING - 10, window)))
    c.expect(f"a query is served its first {RESULTS_CEILING} results", last,
             f"start={RESULTS_CEILING - 10}: {len(last)} cards for '{keyword}' in {location}")
    beyond = _CARD_RE.findall(c.get(search_url(keyword, location, RESULTS_CEILING, window)))
    c.note("the ceiling", f"start={RESULTS_CEILING}: {len(beyond)} cards"
           + (" — deeper than before; the walk follows on its own" if beyond else ""))

    # SPLIT_REGIONS: a region query stays inside its country.
    region = SPLIT_REGIONS[location][0]
    regional = [r for r in (_card_to_common_schema(card, region, location) for card in
                            _CARD_RE.findall(c.get(search_url(keyword, region, 0, window)))) if r]
    inside = [r for r in regional if location in r["location_raw"]]
    c.expect("a region query stays inside its country",
             regional and len(inside) >= 0.7 * len(regional),
             f"'{region}': {len(inside)} of {len(regional)} cards in {location}")

    # fetch_page_facts(): a vacancy page is served and carries its description
    # and its schema.org JobPosting (TELECOMMUTE and the salary come from there).
    opened = described = structured = typed = 0
    for rec in parsed[:CONTRACT_PAGES_TO_OPEN]:
        facts = page_facts(c.get(rec["url"]))
        opened += 1
        described += len(facts["description"]) >= 200
        structured += facts["job_posting"]
        typed += bool(facts["employment_types"])
    need = max(opened - 1, 1)
    c.expect("a vacancy page carries its description", described >= need,
             f"{described} of {opened} pages")
    c.expect("a vacancy page carries a schema.org JobPosting", structured >= need,
             f"{structured} of {opened} pages")
    c.note("employment type on the page itself", f"{typed} of {opened} pages "
           "(the guest fragment is asked when it is missing)")


def main() -> None:
    import argparse
    import identity as identity_mod

    parser = argparse.ArgumentParser(description="Collect vacancies from LinkedIn (guest search)")
    identity_mod.add_identity_arg(parser)
    parser.add_argument("--keyword", action="append", help="Keyword (repeatable)")
    parser.add_argument("--location", action="append", help="Country (repeatable)")
    parser.add_argument("--max-pages", type=int, default=MAX_PAGES)
    parser.add_argument("--posted-within-days", type=int, default=POSTED_WITHIN_DAYS,
                        help="only vacancies posted within N days; 0 for any age")
    args = parser.parse_args()
    identity_mod.activate_or_exit(args.identity)

    records, note = fetch(args.keyword, args.location, args.max_pages,
                          posted_within_days=args.posted_within_days,
                          query_stats_to=query_stats_path())
    print(f"{SOURCE_NAME}: {len(records)} records ({note})")
    for r in records[:10]:
        # Company names sometimes carry characters the Windows console encoding
        # has no room for. Dying on a print because of that is silly: the data
        # is collected, only the output breaks.
        line = f"  - {r['title']} @ {r['company']} [{r['location_raw']}]"
        print(line.encode(sys.stdout.encoding or "utf-8", "replace")
                  .decode(sys.stdout.encoding or "utf-8", "replace"))


if __name__ == "__main__":
    main()
