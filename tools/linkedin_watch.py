"""
How a LinkedIn run is going, from its event log (task 0158).

The LinkedIn run writes one JSON line for each request, page, pair and
merge (fetch_linkedin.EventLog, data/identities/<prefix>/runs/
linkedin_events_<time>.jsonl). This sums one up: where the walk is, the
pages read against the estimate, the requests by answer (200, 429, a
dropped connection), the share of 429s over the whole run and the last
minutes, the time spent waiting, the pages that came back empty or whose
cards did not parse, the vacancies found and merged.

    python tools/linkedin_watch.py --identity sharp [--file F] [--minutes 30] [--json]

Without --file: the newest event log of the identity.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402


def newest_log(runs_dir: Path) -> Optional[Path]:
    found = sorted(Path(runs_dir).glob("linkedin_events_*.jsonl"))
    return found[-1] if found else None


def read_events(path: Path) -> List[dict]:
    """The log's events; a line cut short by a stop is left out."""
    events = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict) and "kind" in event:
            events.append(event)
    return events


def _when(event: dict) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(event["t"])
    except (KeyError, TypeError, ValueError):
        return None


def _requests(events: Iterable[dict]) -> dict:
    tries = [e for e in events if e["kind"] == "request"]
    by = Counter(str(e.get("status")) for e in tries)
    total = len(tries)
    return {"total": total, "by_status": dict(by),
            "ok": by.get("200", 0), "rate_limited": by.get("429", 0),
            "share_429": round(by.get("429", 0) / total, 3) if total else None,
            "waited_seconds": sum(int(e.get("wait") or 0) for e in tries),
            "gave_up": sum(1 for e in tries if e.get("gave_up"))}


def summary(events: List[dict], minutes: int = 30, now: Optional[datetime] = None) -> dict:
    now = now or datetime.now(timezone.utc)
    start = next((e for e in events if e["kind"] == "walk_start"), {})
    ended = next((e for e in reversed(events) if e["kind"] == "walk_end"), None)
    pairs_started = [e for e in events if e["kind"] == "pair_start"]
    pairs_ended = [e for e in events if e["kind"] == "pair_end"]
    pages = [e for e in events if e["kind"] == "page"]
    read = [e for e in pages if e.get("cards")]
    merges = [e for e in events if e["kind"] == "merge"]
    # a pair with a query given up is read again at the end of the walk
    # (task 0159): its last read is what it came to
    last_read = {e.get("number"): e for e in pairs_ended}
    given_up = [e for e in events if e["kind"] == "pair_given_up"]
    current = None
    started_at = max((i for i, e in enumerate(events) if e["kind"] == "pair_start"), default=-1)
    ended_at = max((i for i, e in enumerate(events) if e["kind"] == "pair_end"), default=-1)
    if started_at > ended_at:
        pair = events[started_at]
        own = [e for e in read if _when(e) and _when(pair) and _when(e) >= _when(pair)]
        current = {"number": pair.get("number"), "round": pair.get("round") or 0,
                   "keyword": pair.get("keyword"),
                   "location": pair.get("location"), "days": pair.get("days"),
                   "pages": len(own), "pages_estimated": pair.get("pages_estimated"),
                   "since": pair.get("t")}
    # as the walk counts (walk_pairs): an ended pair spends its estimate
    counted = sum(e.get("pages_estimated") or 0 for e in pairs_ended)
    if current:
        counted += min(current["pages"], current["pages_estimated"] or 0)
    estimated = start.get("pages_estimated") or 0
    since = now - timedelta(minutes=minutes)
    recent = [e for e in events if (_when(e) or now) >= since]
    first, last = (_when(events[0]), _when(events[-1])) if events else (None, None)
    return {
        "started": start.get("t"), "last_event": events[-1]["t"] if events else None,
        "ended": bool(ended), "note": ended.get("note") if ended else None,
        "running_for": str(now - first).split(".")[0] if first and not ended else None,
        "quiet_for": str(now - last).split(".")[0] if last and not ended else None,
        "pairs": {"total": start.get("pairs"), "done": len(last_read),
                  "failed": sum(1 for e in last_read.values() if e.get("failed")),
                  "to_read_again": sum(1 for e in last_read.values() if e.get("deferred")) - len(given_up),
                  "given_up": len(given_up)},
        "current_pair": current,
        "progress": {"counted": counted, "estimated": estimated,
                     "percent": int(100 * counted / estimated) if estimated else None},
        "pages": {"read": len(read), "empty": sum(1 for e in pages if not e.get("cards")),
                  "unparsed": sum(1 for e in read if not e.get("parsed")),
                  "cards": sum(e.get("cards") or 0 for e in read),
                  "parsed": sum(e.get("parsed") or 0 for e in read)},
        "queries_failed": sum(1 for e in events if e["kind"] == "query_failed"),
        "queries_resumed": sum(1 for e in events if e["kind"] == "query_resumed"),
        "vacancies_found": sum(e.get("new") or 0 for e in read),
        "requests": _requests(events),
        f"last_{minutes}_minutes": {"requests": _requests(recent),
                                    "pages_read": sum(1 for e in recent if e["kind"] == "page" and e.get("cards"))},
        "merges": {"count": len(merges), "new": sum(e.get("new") or 0 for e in merges),
                   "updated": sum(e.get("updated") or 0 for e in merges),
                   "covered": sum(e.get("covered") or 0 for e in merges),
                   "busy": sum(1 for e in events if e["kind"] == "merge_busy"),
                   "failed": sum(1 for e in events if e["kind"] == "merge_failed")},
    }


def _share(value) -> str:
    return "-" if value is None else f"{100 * value:.0f}%"


def render(path: Path, s: dict, minutes: int) -> str:
    r, rr = s["requests"], s[f"last_{minutes}_minutes"]["requests"]
    p, pg, m = s["progress"], s["pages"], s["merges"]
    lines = [f"LinkedIn run: {path}",
             f"  started {s['started']}, last event {s['last_event']}"
             + (" - ended" if s["ended"] else f" (quiet {s['quiet_for']}, running {s['running_for']})"),
             f"  progress: {p['counted']}/{p['estimated']} estimated pages ({p['percent']}%)",
             f"  pairs: {s['pairs']['done']} of {s['pairs']['total']} done, {s['pairs']['failed']} failed "
             f"({s['pairs']['to_read_again']} to be read again at the end, {s['pairs']['given_up']} given up)"]
    c = s["current_pair"]
    if c:
        lines.append(f"  now: pair {c['number']}{' again' if c['round'] else ''}: {c['keyword']} / {c['location']}, the last {c['days']} days, "
                     f"page {c['pages']} of ~{c['pages_estimated']}, since {c['since']}")
    lines += [
        f"  requests: {r['total']} - 200: {r['ok']}, 429: {r['rate_limited']} ({_share(r['share_429'])}), "
        f"other: {r['total'] - r['ok'] - r['rate_limited']} {dict((k, v) for k, v in r['by_status'].items() if k not in ('200', '429')) or ''}"
        f", given up: {r['gave_up']}, waited {r['waited_seconds']} s",
        f"  last {minutes} min: {rr['total']} requests, 200: {rr['ok']}, 429: {rr['rate_limited']} "
        f"({_share(rr['share_429'])}), {s[f'last_{minutes}_minutes']['pages_read']} pages read",
        f"  pages: {pg['read']} read, {pg['empty']} empty, {pg['unparsed']} with cards none of which parsed; "
        f"cards {pg['cards']}, parsed {pg['parsed']}; queries given up: {s['queries_failed']}, "
        f"gone on from their page: {s['queries_resumed']}",
        f"  vacancies found: {s['vacancies_found']}; merges: {m['count']} ({m['new']} new, {m['updated']} updated, "
        f"{m['covered']} pairs covered), base busy {m['busy']}, failed {m['failed']}",
    ]
    if s["note"]:
        lines.append(f"  walk: {s['note']}")
    return "\n".join(lines)


def main() -> None:
    import argparse
    import identity as identity_mod

    parser = argparse.ArgumentParser(description="How a LinkedIn run is going, from its event log")
    identity_mod.add_identity_arg(parser)
    parser.add_argument("--file", type=Path, help="an event log (default: the identity's newest)")
    parser.add_argument("--minutes", type=int, default=30, help="the window of the recent numbers")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    path = args.file
    if path is None:
        identity_mod.activate_or_exit(args.identity)
        path = newest_log(common.DATA_DIR / "runs")
        if path is None:
            print("no LinkedIn event log yet (runs from task 0158 on write one)")
            return
    result = summary(read_events(path), minutes=args.minutes)
    if args.json:
        print(json.dumps({"file": str(path), **result}, ensure_ascii=False, indent=1))
    else:
        print(render(path, result, args.minutes))


if __name__ == "__main__":
    main()
