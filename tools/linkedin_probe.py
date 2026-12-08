"""
How LinkedIn's guest search answers 429, measured (task 0163).

Runs ways of asking in turn, in blocks of a few minutes, each block one
strategy: the order of the pages (one query page by page, or pages of
random queries), the pause after a page that went through, the wait after a
429, and whether the vacancies' guest fragments are asked between search
pages. Every request is one JSON line in runs/linkedin_probe_<time>.jsonl
(block, strategy, kind, query, page, the status before it, the seconds
since the request before, status, milliseconds); the summary per strategy
goes to the same name with .json.

Holds LinkedIn (runstate.LinkedInFetch) for the whole probe: no walk runs
beside it, and a walk queued waits for its end. Nothing it reads is kept.

    python tools/linkedin_probe.py --identity sharp [--block-minutes 10] [--cycles 2]
"""
from __future__ import annotations

import json
import random
import re
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

KEYWORDS = [".NET developer", "C# developer", "forward deployed engineer", "AI engineer"]
LOCATIONS = ["United States", "United Kingdom", "Germany", "Canada", "Netherlands"]
WINDOW_DAYS = 7
POSTINGS_PER_PAGE = 3

# name: (order, pause after a 200, wait after a 429, guest fragments per search page)
# A pause or wait is a number of seconds or a (low, high) range drawn at random.
STRATEGIES: Dict[str, tuple] = {
    "walk": ("sequential", 1.5, 30, 0),          # the walk today, without the pacer
    "wait10": ("sequential", 1.5, 10, 0),
    "wait5": ("sequential", 1.5, 5, 0),
    "mixed": ("mixed", 1.5, 30, 0),               # random queries and pages
    "chaos": ("mixed", (1, 8), (5, 20), 0),       # random pages, random pauses
    "slow": ("sequential", 8, 15, 0),
    "with_postings": ("sequential", 1.5, 30, POSTINGS_PER_PAGE),
    # the third probe: a short wait after a 429, a quicker pace, and the
    # same two through one session (its connection and cookies kept, as a
    # browser keeps them) against a new connection a request
    "retry3": ("sequential", 1.5, 3, 0),
    "fast": ("sequential", 0.5, 3, 0),
    "session3": ("sequential", 1.5, 3, 0),
    "session_fast": ("sequential", 0.5, 3, 0),
    "with_views": ("sequential", 1.5, 3, POSTINGS_PER_PAGE),
}
SESSION_STRATEGIES = ("session3", "session_fast")
# a search page, then the vacancy pages it lists (/jobs/view/, as the
# description reader asks them), each asked again after a 429 up to
# VIEW_TRIES times: what a page-then-its-vacancies walk (task 0161) meets
VIEW_STRATEGIES = ("with_views",)
VIEW_URL = "https://www.linkedin.com/jobs/view/{job_id}/"
VIEW_TRIES = 3

# Targeted experiments (the second probe): each a block of its own.
EXPERIMENTS = ("cross", "steady5", "steady10", "steady20", "burst", "poke")

_POSTING_ID_RE = re.compile(r"/jobs/view/(?:[^/?#\"]*?-)?(\d{8,})")


def _seconds(value) -> float:
    return random.uniform(*value) if isinstance(value, tuple) else float(value)


class _Requester:
    """One request at a time, its line written; `get` returns (status, body)."""

    def __init__(self, out: Path, get: Callable[[str], tuple]) -> None:
        self.out, self.get = out, get
        self.last_status: Optional[object] = None
        self.last_at: Optional[float] = None

    def ask(self, url: str, **fields) -> tuple:
        now = time.monotonic()
        since = round(now - self.last_at, 1) if self.last_at is not None else None
        started = time.monotonic()
        got = self.get(url)
        status, body = got[0], got[1]
        headers = got[2] if len(got) > 2 else None
        line = {"t": datetime.now(timezone.utc).isoformat(timespec="seconds"), **fields,
                "after": self.last_status, "since": since, "status": status,
                "ms": int((time.monotonic() - started) * 1000), "bytes": len(body or "")}
        if headers:
            # which of LinkedIn's data centres answered, on every answer
            line["fabric"] = headers.get("X-Li-Fabric")
        if headers and status != 200:
            # what a 429 says of itself: Retry-After, LinkedIn's and the CDN's own fields
            line["headers"] = {k: v[:200] for k, v in headers.items()
                               if k.lower() in ("retry-after", "set-cookie", "server", "content-type")
                               or k.lower().startswith(("x-li", "x-rate", "ratelimit", "cf-", "x-ratelimit"))}
        with self.out.open("a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
        self.last_status, self.last_at = status, time.monotonic()
        return status, body


def _http_get(url: str, session=None) -> tuple:
    import requests

    try:
        resp = (session or requests).get(url, headers={"User-Agent": common.USER_AGENT}, timeout=30)
        return resp.status_code, resp.text, dict(resp.headers)
    except requests.Timeout:
        return "timeout", "", None
    except requests.ConnectionError:
        return "dropped", "", None


def _getter(strategy: str) -> Callable[[str], tuple]:
    """A new connection a request, or one session for the block."""
    if strategy not in SESSION_STRATEGIES:
        return _http_get
    import requests

    session = requests.Session()
    return lambda url: _http_get(url, session)


def run_block(req: _Requester, strategy: str, minutes: float, block: int, cycle: int,
              sleep: Callable[[float], None] = time.sleep,
              clock: Callable[[], float] = time.monotonic) -> None:
    import fetch_linkedin

    order, pause, wait, postings = STRATEGIES[strategy]
    queries = [(k, l) for k in KEYWORDS for l in LOCATIONS]
    random.shuffle(queries)
    end = clock() + minutes * 60
    q, start = 0, 0
    tag = {"block": block, "cycle": cycle, "strategy": strategy}
    while clock() < end:
        if order == "mixed":
            keyword, location = random.choice(queries)
            page_start = random.randrange(0, 100, 10)
        else:
            keyword, location = queries[q % len(queries)]
            page_start = start
        url = fetch_linkedin.search_url(keyword, location, page_start, WINDOW_DAYS)
        status, body = req.ask(url, kind="search", query=keyword, location=location,
                               page=page_start // 10 + 1, **tag)
        if status != 200:
            sleep(_seconds(wait))
            continue      # sequential: the same page again; mixed: another
        cards = fetch_linkedin._CARD_RE.findall(body or "")
        if order == "sequential":
            if len(cards) < 10 or page_start >= 90:
                q, start = q + 1, 0
            else:
                start += len(cards)
        for posting in list(dict.fromkeys(_POSTING_ID_RE.findall(body or "")))[:postings]:
            if clock() >= end:
                break
            sleep(_seconds(pause))
            if strategy in VIEW_STRATEGIES:
                for attempt in range(1, VIEW_TRIES + 1):
                    got, _ = req.ask(VIEW_URL.format(job_id=posting), kind="view", attempt=attempt, **tag)
                    if got == 200 or attempt == VIEW_TRIES:
                        break
                    sleep(_seconds(wait))
                continue
            got, _ = req.ask(fetch_linkedin.GUEST_POSTING_URL.format(job_id=posting),
                             kind="posting", **tag)
            if got != 200:
                sleep(_seconds(wait))
        sleep(_seconds(pause))


class _Pages:
    """Search pages to ask: one query page by page, the next query at the
    end of a list; and posting ids seen on the way."""

    def __init__(self) -> None:
        self.queries = [(k, l) for k in KEYWORDS for l in LOCATIONS]
        random.shuffle(self.queries)
        self.q, self.start, self.postings = 0, 0, []

    def current(self) -> tuple:
        keyword, location = self.queries[self.q % len(self.queries)]
        return keyword, location, self.start

    def other_query(self) -> tuple:
        keyword, location = self.queries[(self.q + 1 + random.randrange(len(self.queries) - 1))
                                         % len(self.queries)]
        return keyword, location, random.randrange(0, 50, 10)

    def other_page(self) -> tuple:
        keyword, location, start = self.current()
        return keyword, location, random.choice([s for s in range(0, 100, 10) if s != start])

    def passed(self, body: str) -> None:
        import fetch_linkedin

        cards = fetch_linkedin._CARD_RE.findall(body or "")
        self.postings = (list(dict.fromkeys(_POSTING_ID_RE.findall(body or ""))) + self.postings)[:50]
        if len(cards) < 10 or self.start >= 90:
            self.q, self.start = self.q + 1, 0
        else:
            self.start += len(cards)


def _search(req: "_Requester", pages: _Pages, where: tuple, **tag) -> object:
    import fetch_linkedin

    keyword, location, start = where
    status, body = req.ask(fetch_linkedin.search_url(keyword, location, start, WINDOW_DAYS),
                           kind="search", query=keyword, location=location, page=start // 10 + 1, **tag)
    if status == 200 and where == pages.current():
        pages.passed(body)
    return status


def run_experiment(req: "_Requester", name: str, minutes: float, block: int, cycle: int,
                   sleep: Callable[[float], None] = time.sleep,
                   clock: Callable[[], float] = time.monotonic) -> None:
    """cross: after a 429, at once one of the same page, another page of the
    query, another query, a posting; which of them the limit holds back.
    steadyN: a request every N s, 429 or not: the pace that goes through.
    burst: quiet 60-300 s, then a request a second to the first 429: how many
    a quiet spell buys. poke: after a 429 a request every 3 s to the first
    200, against the quiet waits of the first probe."""
    import fetch_linkedin

    pages, end = _Pages(), clock() + minutes * 60
    tag = {"block": block, "cycle": cycle, "strategy": name}
    if name.startswith("steady"):
        gap = float(name[len("steady"):])
        while clock() < end:
            _search(req, pages, pages.current(), **tag)
            sleep(gap)
        return
    while clock() < end:
        if name == "burst":
            quiet = random.choice([60, 120, 180, 300])
            sleep(quiet)
            passed = 0
            while clock() < end:
                status = _search(req, pages, pages.current(), quiet=quiet, burst_index=passed, **tag)
                if status != 200:
                    break
                passed += 1
                sleep(1)
            continue
        status = _search(req, pages, pages.current(), **tag)
        if status == 200:
            sleep(1)
            continue
        if name == "cross":
            sleep(0.5)
            target = random.choice(["same", "other_page", "other_query", "posting"])
            if target == "posting" and pages.postings:
                req.ask(fetch_linkedin.GUEST_POSTING_URL.format(job_id=random.choice(pages.postings)),
                        kind="posting", cross=target, **tag)
            else:
                where = {"same": pages.current(), "other_page": pages.other_page(),
                         "other_query": pages.other_query()}.get(target, pages.other_query())
                _search(req, pages, where, cross=target if target != "posting" else "other_query", **tag)
            sleep(30)
        elif name == "poke":
            waited = 0
            while clock() < end:
                sleep(3)
                waited += 3
                if _search(req, pages, pages.current(), poke_waited=waited, **tag) == 200:
                    break


def summary(lines: List[dict]) -> dict:
    """Per strategy: its minutes, requests by kind and status, search pages
    through a minute, and how often the request after a 429 went through,
    by the seconds since it."""
    out: Dict[str, dict] = defaultdict(lambda: {"requests": 0, "search_ok": 0, "search_429": 0,
                                                "posting_ok": 0, "posting_429": 0, "view_ok": 0,
                                                "view_429": 0, "other": 0})
    spans: Dict[str, Dict[tuple, List[float]]] = defaultdict(lambda: defaultdict(list))
    recovery: Dict[str, List[int]] = defaultdict(lambda: [0, 0])
    for line in lines:
        s = out[line["strategy"]]
        s["requests"] += 1
        # blocks of one strategy are apart: its minutes are its blocks' own
        spans[line["strategy"]][(line["cycle"], line["block"])].append(
            datetime.fromisoformat(line["t"]).timestamp())
        kind, status = line.get("kind"), line.get("status")
        if status == 200:
            s[f"{kind}_ok"] += 1
        elif status == 429:
            s[f"{kind}_429"] += 1
        else:
            s["other"] += 1
        if line.get("after") == 429 and line.get("since") is not None:
            since = line["since"]
            bucket = next(b for b in (3, 6, 9, 12, 16, 20, 25, 35, 50, 1e9) if since < b)
            key = f"<{bucket:g}s" if bucket < 1e9 else "50s+"
            recovery[key][0] += 1
            recovery[key][1] += status == 200
    for name, s in out.items():
        minutes = sum(max(v) - min(v) for v in spans[name].values()) / 60
        s["minutes"] = round(minutes, 1)
        s["search_ok_per_minute"] = round(s["search_ok"] / minutes, 2) if minutes else None
        asked = s["search_ok"] + s["search_429"]
        s["search_429_share"] = round(s["search_429"] / asked, 3) if asked else None
        asked = s["posting_ok"] + s["posting_429"]
        s["posting_429_share"] = round(s["posting_429"] / asked, 3) if asked else None
        asked = s["view_ok"] + s["view_429"]
        s["view_429_share"] = round(s["view_429"] / asked, 3) if asked else None
    cross: Dict[str, List[int]] = defaultdict(lambda: [0, 0])
    for line in lines:
        if line.get("cross"):
            cross[line["cross"]][0] += 1
            cross[line["cross"]][1] += line.get("status") == 200
    bursts: Dict[int, List[int]] = defaultdict(list)
    for line in lines:   # a burst's first refused request: how many went through before it
        if line.get("quiet") is not None and line.get("status") != 200:
            bursts[line["quiet"]].append(line.get("burst_index", 0))
    fabrics: Dict[str, List[int]] = defaultdict(lambda: [0, 0])
    for line in lines:
        if line.get("fabric"):
            fabrics[line["fabric"]][0] += 1
            fabrics[line["fabric"]][1] += line.get("status") == 429
    poke = [line["poke_waited"] for line in lines if line.get("poke_waited") and line.get("status") == 200]
    return {"cross_after_a_429": {k: {"asked": v[0], "ok": v[1]} for k, v in cross.items()},
            "burst_passed_by_quiet_seconds": {q: sorted(v) for q, v in sorted(bursts.items())},
            "poke_seconds_to_a_200": sorted(poke),
            "by_fabric": {k: {"asked": v[0], "429": v[1]} for k, v in sorted(fabrics.items())},
            "strategies": dict(out),
            "after_a_429": {k: {"asked": v[0], "ok": v[1], "share_ok": round(v[1] / v[0], 2)}
                            for k, v in sorted(recovery.items(), key=lambda kv: float(kv[0].strip("<s+")))}}


def main() -> None:
    import argparse

    import identity as identity_mod
    import runstate

    parser = argparse.ArgumentParser(description="How LinkedIn answers 429, measured (task 0163)")
    identity_mod.add_identity_arg(parser)
    parser.add_argument("--block-minutes", type=float, default=10)
    parser.add_argument("--cycles", type=int, default=2)
    parser.add_argument("--strategies", nargs="*", default=list(STRATEGIES),
                        help=f"blocks to run: {', '.join(STRATEGIES)}, {', '.join(EXPERIMENTS)}")
    args = parser.parse_args()
    identity_mod.activate_or_exit(args.identity)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    out = common.DATA_DIR / "runs" / f"linkedin_probe_{stamp}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    print(f"probe: {out}", flush=True)
    with runstate.LinkedInFetch():
        print(f"[{datetime.now():%H:%M:%S}] holding LinkedIn", flush=True)
        req = _Requester(out, _http_get)
        block = 0
        for cycle in range(1, args.cycles + 1):
            order = list(args.strategies)
            random.shuffle(order)
            for strategy in order:
                block += 1
                print(f"[{datetime.now():%H:%M:%S}] cycle {cycle}, block {block}: {strategy}", flush=True)
                req.get = _getter(strategy)
                if strategy in EXPERIMENTS:
                    run_experiment(req, strategy, args.block_minutes, block, cycle)
                else:
                    run_block(req, strategy, args.block_minutes, block, cycle)
                lines = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines() if x.strip()]
                result = summary(lines)
                out.with_suffix(".json").write_text(json.dumps(result, indent=1), encoding="utf-8")
                s = result["strategies"].get(strategy, {})
                print(f"   {strategy}: {s.get('search_ok_per_minute')} pages/min, "
                      f"429 share {s.get('search_429_share')}", flush=True)
    print(json.dumps(result, indent=1), flush=True)


if __name__ == "__main__":
    main()
