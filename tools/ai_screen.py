"""A cheap model reads each top posting with the person's brief in mind.

The owner, 2026-10-17: keyword gates miss what a person sees at once — an
office job whose location says "Hybrid", "at least 50% of the time in the
local office", a comment on Hacker News that is not a posting, a Go role with
.NET in the company blurb. Most of the wrong picks in the feedback of that
day were of this kind. So every vacancy in the top classes is read by a cheap
model (Haiku) that has the screening brief (tools/ai_brief.py) as its system
prompt, and answers in a fixed schema.

So is every remote role the scripts found off the person's stack or level
(score.STRETCH_UNREAD, the owner, 2026-10-20: "remote outranks the
technology"): its `cv_fit` decides it. "fits" and "stretch" lift the stack
objections in score.py, "no" rejects it.

The answer only ever REMOVES: a "reject" becomes the dealbreaker
"ai: <reason>" in score.py; a "keep" changes nothing. remote_unconfirmed and
the classes below are never sent: the owner, 2026-10-17, "after the remote
check, no further processing for them".

The model also names the languages the posting is written in and the ones it
requires (task 0084); the program, not the model, compares them with the
person's languages from the profile (`owner.languages`), named in the system
prompt: no language of the text among the person's, or a required one
outside them, is a refusal (`language_refusal`). On 2026-10-25 the model had
kept two postings written entirely in Polish: the prompt's reasons to reject
did not include language.

Answers are stored per identity in the `ai_screens` table (schemas/db.sql), with the hash of
the brief and of the text the model read. score.py uses an answer only while
the text is the same; the pipeline asks again when the text or the brief
changes.

    python tools/ai_screen.py --identity sharp --limit 20      # screen the top
    python tools/ai_screen.py --identity sharp --show <id>     # the stored answer
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Optional

import ai_limit
import common
import db

ROOT = Path(__file__).resolve().parent.parent
PROMPT_PATH = ROOT / "config" / "ai_screen_prompt.md"
MODEL = "haiku"
WORKERS = 6
TIMEOUT_SECONDS = 180
TEXT_LIMIT = 12000
# The classes worth a model's reading: what the scripts kept as remote and
# fitting. The rest are either out already or parked for a person.
TOP_CLASSES = ("hot_lead", "worth_a_look", "long_shot", "engagement_unconfirmed")
# Where score.py keeps a vacancy of those classes until the model has read
# its current text (task 0078); the read moves it to its class or out.
UNSCREENED = "ai_unscreened"
SCREENED_CLASSES = TOP_CLASSES + (UNSCREENED,)
# Besides them, the stretches (score.STRETCH_UNREAD, `screen_wanted`): remote
# roles off the stack or level that only the model's read against the CV
# decides. A budget of their own per run, highest score first, so a backlog
# (about 1 500 the first time, 2026-10-20) is read over a few runs and does
# not hold one up; $0.006 a read.
STRETCH_LIMIT = 400
# A posting whose call failed (a timeout, a broken answer) is sent again, up
# to RETRY_ROUNDS more times, after a pause; what still fails waits in
# ai_unscreened for the next read (task 0078).
RETRY_ROUNDS = 2
RETRY_PAUSE_SECONDS = 20

# The kinds of location limit the model may name (task 0109). On these the
# program, not the model, keeps a "no": a preference, a place named with no
# limit in words and a time zone the program found inside the window are
# not limits, whatever the model concluded from them.
LIMIT_KINDS = ("none", "place_named", "preference", "country_or_region", "work_authorization",
               "time_zone", "payroll_benefits", "clearance", "other")
NOT_LIMITS = ("none", "place_named", "preference")

SCHEMA = {
    "type": "object",
    "properties": {
        "is_job_posting": {"type": "boolean"},
        "work_arrangement": {"type": "string", "enum": ["remote", "hybrid", "onsite", "unclear"]},
        "location_ok": {"type": "string", "enum": ["yes", "no", "unclear"]},
        "role_fit": {"type": "string", "enum": ["good", "partial", "poor"]},
        "cv_fit": {"type": "string", "enum": ["fits", "stretch", "no"]},
        "work_kind": {"type": "string", "enum": ["software", "applied_ai", "ml_research", "data_heavy", "other"]},
        "posting_languages": {"type": "array", "items": {"type": "string"}},
        "required_languages": {"type": "array", "items": {"type": "string"}},
        "verdict": {"type": "string", "enum": ["keep", "reject"]},
        "reason": {"type": "string"},
        "quote": {"type": "string"},
        # The words of a location limit and their kind: the program, not the
        # model, decides whether a "no" stands (location_limit_holds, task 0109).
        "location_limit": {"type": "string"},
        "location_limit_kind": {"type": "string", "enum": list(LIMIT_KINDS)},
    },
    "required": ["is_job_posting", "work_arrangement", "location_ok", "role_fit", "cv_fit", "work_kind",
                 "posting_languages", "required_languages", "verdict", "reason",
                 "location_limit", "location_limit_kind"],
    "additionalProperties": False,
}

class ScreenError(RuntimeError):
    pass


def _text(record: dict) -> str:
    return (record.get("description_text") or "").strip()[:TEXT_LIMIT]


def message(record: dict) -> str:
    """What the model reads about one posting."""
    facts = {
        "title": record.get("title"),
        "company": record.get("company"),
        "location": record.get("location_raw"),
        # Only Jobicy sends it (task 0083); absent, the line is left out, so
        # the text hash of every other record stays as it was.
        "remote work allowed from (the board says)": record.get("remote_from"),
        "board": record.get("source"),
        "url": record.get("url"),
        "tags": record.get("tags") or [],
        "salary": record.get("salary_raw"),
        "workplace type the board declares": record.get("workplace_type"),
        "employment types": record.get("employment_types"),
        # The text of the same posting on another board (task 0166); absent,
        # the line is left out and the hash stays as it was.
        "text from the same posting on the board": (record.get("description_from") or {}).get("source"),
    }
    lines = [f"{k}: {v}" for k, v in facts.items() if v not in (None, "", [])]
    text = _text(record)
    return "\n".join(lines) + "\n\ntext:\n" + (text or "(the board gave no text)")


def time_zone_fact(record: dict) -> Optional[str]:
    """The scorer's arithmetic on an explicit time-zone window ("CET +/- 3
    hours"), for the model to take as given. On 2026-10-20 Haiku read "CET ±3
    hours" as excluding UTC+4 in 3 of 4 Proxify postings, also after the
    prompt spelled the window out."""
    breakdown = (record.get("computed") or {}).get("score_breakdown") or {}
    tz = (breakdown.get("remote_location_fit") or {}).get("timezone_requirement") or {}
    if tz.get("verdict") not in ("fits", "outside"):
        return None
    if "range_utc" in tz:
        window = "UTC{:+d}..UTC{:+d}".format(*tz["range_utc"])
    else:
        window = f"{tz['zone']} ±{tz['window_hours']}h (daylight saving included)"
    where = "inside" if tz["verdict"] == "fits" else "outside"
    return f"{window}: the person at UTC{tz['my_utc_offset']:+d} is {where} it"


def model_message(record: dict) -> str:
    """What is sent: the posting plus facts a program worked out from it.
    The hash stays on `message`, the posting alone."""
    fact = time_zone_fact(record)
    if not fact:
        return message(record)
    return f"time-zone window, checked by a program: {fact}\n" + message(record)


# The lines of the message that are the board's facts, not the employer's
# words. Not the title ("Remote NL/UK Based" is the employer's) and not the
# board's "remote work allowed from" (judged on its own).
_HEADER_KEYS = ("company", "location", "board", "url", "tags", "salary",
                "workplace type the board declares", "employment types")


def _plain(text: str) -> str:
    return re.sub(r"\W+", " ", str(text or "").lower()).strip()


_ZONE_NAMES = {"gmt": 0, "utc": 0, "wet": 0, "bst": 1, "cet": 1, "cest": 2, "european": 1,
               "eet": 2, "eest": 3, "et": -5, "est": -5, "edt": -4, "eastern": -5, "ct": -6,
               "cst": -6, "cdt": -5, "central time": -6, "mt": -7, "mst": -7, "pt": -8, "pst": -8,
               "pdt": -7, "pacific": -8, "aest": 10, "aedt": 11, "sgt": 8,
               # a working week named by a country: "our Saudi Arabia schedule"
               "saudi": 3, "ksa": 3, "gst": 4, "gulf": 4, "dubai": 4, "uae": 4, "israel": 2}
_ZONE_RE = re.compile(r"\b(?:utc|gmt)\s*([+\-−–])\s*(\d{1,2})(?::?\d{2})?\b|\b("
                      + "|".join(sorted((re.escape(k) for k in _ZONE_NAMES), key=len, reverse=True))
                      + r")\b")
# "US hours", "US business hours": a zone with no offset to check.
_US_HOURS_RE = re.compile(r"\b(?:us|u\.s\.|american|north american)\s+(?:business\s+|working\s+)?hours\b")


def _zones(text: str) -> Optional[list]:
    """The UTC offsets a quote names; None when it names hours with no
    offset to check ("US hours")."""
    low = str(text or "").lower()
    if _US_HOURS_RE.search(low):
        return None
    out = []
    for sign, hours, name in _ZONE_RE.findall(low):
        if name:
            out.append(_ZONE_NAMES[name])
        else:
            out.append(-int(hours) if sign != "+" else int(hours))
    return out


def time_zone_reachable(quote: str, utc_offset: Optional[int]) -> bool:
    """Whether the hours a quote asks for are hours the person can keep,
    working from 07:00 to 24:00 at `utc_offset`: a full business day in a
    zone from 6 hours behind theirs (its 09:00-18:00 ends by their midnight)
    to 3 ahead (the brief's UTC+1..UTC+7 for UTC+4); an overlap ("overlap",
    "overlapping") as many hours as the quote asks for (2 when it names
    none) of the zone's 09:00-18:00 in their day (UTC+4: three with US
    Pacific, whose morning is their evening). False when the quote names no zone, names
    one outside that, or ties the person to a zone ("within one hour of ET",
    "based")."""
    if utc_offset is None:
        return False
    low = str(quote or "").lower()
    zones = _zones(low)
    if not zones or re.search(r"\bbased\b|\bwithin (?:about )?(?:one|1|an) hours?\b|\blocated\b", low):
        return False
    shift = _shift_hours(low)
    if shift and len(set(zones)) == 1:
        # "the US evening shift of 10PM – 6AM EST" is 07:00-15:00 at UTC+4
        # (task 0109): the hours named decide, not the zone's distance.
        start = (shift[0] + utc_offset - zones[0]) % 24
        return start >= 7 and start + shift[1] <= 24
    if "overlap" in low:
        wanted = _overlap_hours(low)
        return all(_hours_in_reach(z, utc_offset) >= wanted for z in zones)
    return all(utc_offset - 6 <= z <= utc_offset + 3 for z in zones)


_SHIFT_RE = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m?\.?\s*(?:-|–|—|to|until)\s*"
                       r"(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\b")


def _shift_hours(low: str) -> Optional[tuple]:
    """The start (0-23, in the quote's zone) and length in hours of a shift a
    quote names with am/pm ("10PM - 6AM", "9:00 AM to 5:00 PM"); None
    without one."""
    m = _SHIFT_RE.search(low)
    if not m:
        return None

    def hour(h, minutes, half):
        return int(h) % 12 + (12 if half == "p" else 0) + int(minutes or 0) / 60
    start, end = hour(*m.group(1, 2, 3)), hour(*m.group(4, 5, 6))
    return start, (end - start) % 24 or 24


_NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8}


def _overlap_hours(low: str) -> int:
    """The hours of overlap a quote asks for ("at least 6 hours", "4 h");
    2 when it names none ("some overlap")."""
    m = re.search(r"\b(\d{1,2}|" + "|".join(_NUMBER_WORDS) + r")(?:\s*-\s*\d{1,2})?\s*(?:\+\s*)?(?:h|hrs?|hours?)\b", low)
    if not m:
        return 2
    word = m.group(1)
    return int(word) if word.isdigit() else _NUMBER_WORDS[word]


def _hours_in_reach(zone: int, utc_offset: int) -> int:
    """The hours of a zone's 09:00-18:00 that fall in the person's 07:00-24:00."""
    start, end = 9 + utc_offset - zone, 18 + utc_offset - zone
    return max(0, min(end, 24) - max(start, 7))


def location_context(criteria: dict, profile: dict) -> dict:
    """What location_limit_holds needs about the person: their UTC offset
    (profile owner.location.utc_offset) and the words of a board's "remote
    work allowed from" list that include them (`reaches`: the criteria's
    structured_location_gate.worldwide_markers and remote_from_reaches), and
    the regions alone (`regions`: remote_from_reaches without the person's
    country), which also lift a limit quoted from the text. Not the
    worldwide markers there: "work from anywhere within North America" is a
    limit."""
    rl = (criteria or {}).get("remote_location_fit") or {}
    gate = rl.get("structured_location_gate") or {}
    offset = (((profile or {}).get("owner") or {}).get("location") or {}).get("utc_offset")
    if offset is None:
        offset = ((profile or {}).get("location") or {}).get("utc_offset")
    country = str((((profile or {}).get("owner") or {}).get("location") or {}).get("country") or "").lower()
    listed = [str(x).lower() for x in rl.get("remote_from_reaches") or []]
    reaches = [str(x).lower() for x in gate.get("worldwide_markers") or []] + listed
    # Not the person's own country in free text: "Georgia" there is mostly the
    # US state (TechSoup's list of states, 2026-12-06); the model judges it.
    regions = [x for x in listed if x != country]
    return {"utc_offset": offset, "reaches": reaches, "regions": regions, "country": country}


REMOTE_FROM_LINE = "remote work allowed from (the board says): "
# Words that say a quoted "limit" is none: a preference ("primarily within
# the US, with occasional exception", "UK Preferred"), a pay or a benefit that
# does not depend on the place ("location independent", "401k for our US
# employees": there are employees elsewhere). Haiku called these limits, also
# with the prompt naming them (2026-12-06). Matched on _plain text.
_NOT_A_LIMIT_RE = re.compile(
    r"\b(?:prefer\w*|ideally|primarily|considered|a plus|nice to have|exceptions?|exceptional"
    r"|location independent|regardless of (?:your )?location"
    r"|for (?:our |all )?(?:us|u s|american|uk|british|canadian)(?: based)? (?:employees|staff|team members|hires))\b")
# "We are unable to process applications from candidates located in Belarus
# or Russia": an exclusion of other places, a limit only for a person there.
# Not "cannot hire outside the US", "only", "except".
_EXCLUSION_RE = re.compile(r"\b(?:unable|cannot|can t|not able|do not|don t|will not|won t|not)\b"
                           r".{0,60}\b(?:accept|consider|process|hire|employ|engage|work with)\w*\b"
                           r".{0,80}\b(?:located|based|residing|living|residents?|from)\b")
_NOT_EXCLUSION_RE = re.compile(r"\b(?:outside|other than|except|only|beyond|elsewhere)\b")
# The person asked to be in a place: "you must be located in", "this role
# will be based in". Not "we are based in" (the company's address).
_PLACE_REQUIRED_RE = re.compile(
    r"\b(?:must|need to|needs to|required to|should)(?: be)? (?:based|located|resid\w*|liv\w*) in\b"
    r"|\b(?:role|position|job|you|candidates?|applicants?) (?:will be|is|are|must be) (?:based|located) in\b")
_RIGHTS_RE = re.compile(r"\b(?:eu|eea|european union|schengen|citizens?\w*|permits?|visa|right to work"
                        r"|authori[sz]\w*|work rights?|passport)\b", re.I)


def _names_any(text: str, words) -> bool:
    """Whether `text` holds one of `words` as whole words ("europe" is not
    in "European Union")."""
    plain = f" {_plain(text)} "
    return any(f" {_plain(w)} " in plain for w in words or () if _plain(w))


def location_limit_holds(screen: Optional[dict], message_text: str, context: Optional[dict] = None) -> bool:
    """Whether a location "no" stands (task 0109). True when the answer has
    no `location_limit_kind` (an answer from before). Otherwise the program
    decides on the words the model quoted, not on its conclusion:
    - a preference or a place named is not a limit;
    - quoted words that are not in the posting's text or the board's
      "remote work allowed from" line (only the location field or the tags:
      a place named, the owner's "either", 2026-12-06) are not;
    - that board line is a limit when none of its places includes the person
      (`context["reaches"]`): Haiku read "Europe" and "EMEA" as leaving out
      a person in Georgia;
    - a time zone is not a limit when the program's own window line says the
      person is inside it, or when the quote names only hours they can keep
      (time_zone_reachable): Haiku read "CET ±3 hours" and "overlap 4 h with
      Eastern Time" as excluding UTC+4, also with the window line given."""
    context = context or {}
    if not screen or screen.get("location_ok") != "no":
        return False
    kind = screen.get("location_limit_kind")
    if kind is None:
        return True
    raw = str(screen.get("location_limit") or "")
    # A quote joined with "...", ";" or between sentences is several pieces
    # of the text: "... based in the Netherlands. Remote-first flexibility:"
    # skipped the posting's next sentence (2026-12-06).
    pieces = [x for x in (_plain(p) for p in re.split(r"\.\.\.|…|;|(?<=\w)\.\s+(?=[A-Z])", raw)) if x]
    if kind in NOT_LIMITS and _PLACE_REQUIRED_RE.search(_plain(raw)):
        # "This remote role will be based in the East US (EST)" answered as a
        # place named: the words ask the person to be there.
        kind = "country_or_region"
    lines = message_text.split("\n")
    board = next((line[len(REMOTE_FROM_LINE):] for line in lines if line.startswith(REMOTE_FROM_LINE)), None)
    own = _plain("\n".join(line for line in lines
                           if not any(line.startswith(k + ": ") for k in _HEADER_KEYS)
                           and not line.startswith("time-zone window")
                           and not line.startswith(REMOTE_FROM_LINE)))
    if board is not None and pieces and all(x in _plain(REMOTE_FROM_LINE + board) for x in pieces):
        # The board's list against the employer's words: ElevenLabs' list
        # named twelve countries, its text "anywhere in Europe" (2026-12-06).
        return not (_names_any(board, context.get("reaches")) or _text_names_region(own, context))
    if kind in NOT_LIMITS or not pieces:
        return False
    plain_raw = _plain(raw)
    if _NOT_A_LIMIT_RE.search(plain_raw):
        return False
    if (_EXCLUSION_RE.search(plain_raw) and not _NOT_EXCLUSION_RE.search(plain_raw)
            and context.get("country") and not _names_any(raw, [context["country"]])):
        return False
    # "Anywhere in Europe", "EMEA-based": a region that holds the person,
    # unless the same words ask for an EU right or a citizenship.
    if _names_any(raw, context.get("regions")) and not _RIGHTS_RE.search(raw):
        return False
    if kind == "time_zone" and ("is inside it" in lines[0]
                                or time_zone_reachable(raw, context.get("utc_offset"))):
        return False
    # "BR based only; remote work allowed from (the board says): Brazil":
    # one piece from the text, one from the board's line.
    found = own + " " + _plain(REMOTE_FROM_LINE + board) if board is not None else own
    return all(x in found for x in pieces)


def _text_names_region(own_text: str, context: dict) -> bool:
    """Whether the employer's text (as _plain) opens the work to a region
    holding the person: "anywhere in Europe", "remote across EMEA"."""
    regions = [re.escape(_plain(r)) for r in context.get("regions") or () if _plain(r)]
    if not regions:
        return False
    pattern = (r"\b(?:anywhere|remote(?:ly)?|work(?:ing)?|based|hire|hiring)\s+(?:in|across|within|from)\s+"
               r"(?:anywhere\s+in\s+)?(?:the\s+)?(?:" + "|".join(regions) + r")\b")
    return bool(re.search(pattern, own_text))


# Words that open a posting to people abroad (on _plain text). With any of
# them the program does not refuse on its own: stated_limit leaves the
# posting to the model.
_OPEN_RE = re.compile(
    r"\b(?:anywhere in the world|anywhere between|worldwide|world wide|globally|global remote|remote global"
    r"|global team|any country|all countries|international(?:ly)?|employer of record|eor|deel|remote com"
    r"|oyster|outside (?:the )?(?:us|u s|uk|united states|united kingdom)|across (?:time ?zones|the globe)"
    r"|primarily|contractors? (?:from|in) (?:other|any))\b")
# UK and Australian security vetting by level: "SC cleared", "eligible for
# SC", "active DV clearance".
_CLEARANCE_RE = re.compile(
    r"\b(?:sc|dv|ctc|nv1|nv2) (?:cleared|clearance|eligible|eligibility|vetted|vetting)\b"
    r"|\b(?:eligible|able|ability) (?:for|to obtain|to gain|to achieve|to get) (?:sc|dv)\b"
    r"|\b(?:active|current|valid) (?:sc |dv )?security clearance\b|\b(?:active|current|valid) (?:sc|dv) clearance\b")
_NOT_REQUIRED_RE = re.compile(r"\bnot (?:required|needed|necessary|essential)\b|\bno (?:clearance|need)\b")


@lru_cache(maxsize=4)
def _remote_in_country_re(exclude: tuple):
    """'remote across the UK', 'a remote role in Canada', 'remote-first
    within the US': remote work tied to one country in words, for every
    country of config/derivation/countries.yaml but the `exclude`d (the
    person's own: "remote within Georgia" is mostly the US state). Not when
    another place follows ("remote in the US or Europe")."""
    import places

    names = sorted({_plain(n) for n in places._table()["names"]} - {_plain(x) for x in exclude} - {""},
                   key=len, reverse=True)
    return re.compile(
        r"\bremote(?:ly)?(?: first)?(?: working| work| role| position| job)? "
        r"(?:across|within|throughout|anywhere in|from anywhere in|in|from) (?:the )?"
        r"(?:" + "|".join(re.escape(n) for n in names) + r")\b"
        r"(?! (?:or|and|plus|europe|emea|eu|time|hours|business hours|timezones?)\b)")


def stated_limit(message_text: str, context: Optional[dict] = None) -> Optional[dict]:
    """A location limit the program reads in the posting itself, whatever
    the model answered (task 0109): Haiku kept postings saying "Inside
    IR35", "SC Eligible", "remote-first across the UK" and boards' lists
    without the person's place, the prompt naming them. Returns {"rule",
    "words"} or None.
    - the board's "remote work allowed from" list with no place that holds
      the person (`context["reaches"]`);
    - "inside IR35" (pay through UK payroll; the owner, 2026-12-06), unless
      "outside IR35" is offered too;
    - a security vetting level (SC, DV, NV1), unless "not required";
    - remote work within one country in words, unless a preference.
    None when the employer's text (title and text, not the board's fields)
    has any word of hiring abroad (_OPEN_RE) or opens the work to a region
    holding the person."""
    context = context or {}
    lines = str(message_text or "").split("\n")
    board = next((line[len(REMOTE_FROM_LINE):] for line in lines if line.startswith(REMOTE_FROM_LINE)), None)
    own = _plain("\n".join(line for line in lines
                           if not any(line.startswith(k + ": ") for k in _HEADER_KEYS)
                           and not line.startswith("time-zone window")
                           and not line.startswith(REMOTE_FROM_LINE)))
    if not own or _OPEN_RE.search(own) or _text_names_region(own, context):
        return None
    if board is not None and board.strip() and not _names_any(board, context.get("reaches")):
        return {"rule": "board_list", "words": board.strip()[:200]}

    def around(m, width=60):
        return own[max(0, m.start() - width): m.end() + width]
    if "inside ir35" in own and "outside ir35" not in own:
        return {"rule": "inside_ir35", "words": "inside IR35"}
    for m in _CLEARANCE_RE.finditer(own):
        if not (_NOT_REQUIRED_RE.search(around(m)) or _NOT_A_LIMIT_RE.search(around(m))):
            return {"rule": "clearance", "words": m.group(0)}
    exclude = tuple(x for x in (context.get("country"),) if x)
    for m in _remote_in_country_re(exclude).finditer(own):
        if not _NOT_A_LIMIT_RE.search(around(m)):
            return {"rule": "remote_in_country", "words": m.group(0)}
    return None


def location_no_lifted(screen: Optional[dict], message_text: str, context: Optional[dict] = None) -> bool:
    """Whether the program lifts the model's "reject": it rests on a location
    "no" that location_limit_holds does not keep, and none of the prompt's
    other grounds for a reject is in the answer (not a posting, hybrid or
    onsite, cv_fit "no"). The languages are the program's own check
    (language_refusal), made apart from this."""
    if not screen or screen.get("verdict") != "reject" or screen.get("location_ok") != "no":
        return False
    if screen.get("location_limit_kind") is None:
        return False
    if (screen.get("is_job_posting") is False or screen.get("work_arrangement") in ("hybrid", "onsite")
            or screen.get("cv_fit") == "no"):
        return False
    return not location_limit_holds(screen, message_text, context)


def _language(name) -> str:
    """The first word, lower case: "English", "russian (native)", "Norwegian
    Bokmal" -> "english", "russian", "norwegian"."""
    word = re.match(r"[^\W\d_]+", str(name or "").strip())
    return word.group(0).lower() if word else ""


@lru_cache(maxsize=1)
def _technologies() -> frozenset:
    """The technologies of config/tech_vocabulary.yaml, as _language reads
    them ("Python", "Node.js" -> "python", "node"). The model named "python",
    "php" and "scala" as required languages (task 0102); none of them is one
    a person speaks."""
    data = common.load_yaml(ROOT / "config" / "tech_vocabulary.yaml") or {}
    return frozenset(filter(None, map(_language, data.get("technologies") or ())))


def _languages(names) -> list:
    """The human languages among the model's names, as _language reads them."""
    tech = _technologies()
    return [x for x in map(_language, names or ()) if x and x not in tech]


def person_languages(profile: dict) -> list:
    """The languages the person works in, from the profile's owner.languages."""
    out = []
    for entry in (profile.get("owner") or {}).get("languages") or []:
        name = _language(entry.get("name") if isinstance(entry, dict) else entry)
        if name and name not in out:
            out.append(name)
    return out


def languages_section(languages) -> str:
    """The part of the system prompt that names the person's languages."""
    if not languages:
        return ""
    names = ", ".join(name.capitalize() for name in languages)
    return ("\n# The person's languages, from their profile\n\n"
            f"The person reads, writes and speaks only: {names}. Every other language is one "
            "they do not know, however easy it is for you to read.\n")


def language_refusal(screen: Optional[dict], languages) -> Optional[str]:
    """The program's verdict on the model's language fields: why the posting
    is out, or None. Out when none of the languages the text is written in is
    the person's (a bilingual text with an English half is not out for an
    English speaker), or when it requires one they do not know. A
    technology named there (task 0102) is not a language. An answer
    without the fields (given before 2026-10-25) or a profile without
    languages decides nothing."""
    if not screen or not languages:
        return None
    allowed = set(languages)
    written = _languages(screen.get("posting_languages"))
    if written and not allowed.intersection(written):
        return "posting written in " + ", ".join(x.capitalize() for x in dict.fromkeys(written))
    required = _languages(screen.get("required_languages"))
    outside = [x for x in dict.fromkeys(required) if x not in allowed]
    if outside:
        return "requires " + ", ".join(x.capitalize() for x in outside)
    return None


def text_hash(record: dict) -> str:
    """The hash of what the model reads: an answer is valid while it holds."""
    return hashlib.sha256(message(record).encode("utf-8")).hexdigest()[:16]


def system_prompt_text(brief: str, languages=(), prompt: Path = PROMPT_PATH) -> str:
    """The prompt file, the brief and the person's languages. `prompt` is
    another prompt file to try (tools/ai_eval.py)."""
    return prompt.read_text(encoding="utf-8") + "\n" + brief + "\n" + languages_section(languages)


def brief_hash(brief: str, languages=()) -> str:
    """The hash of the system prompt: the prompt file, the brief and the
    person's languages. Without languages it is the hash it was before they
    were added."""
    text = PROMPT_PATH.read_text(encoding="utf-8") + brief + languages_section(languages)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def load(conn, prefix: str) -> dict:
    """{vacancy id: stored answer} of one identity; each answer carries
    text_hash and brief_hash next to the model's fields."""
    out = {}
    for vid, th, bh, result in conn.execute(
            "SELECT vacancy_id, text_hash, brief_hash, result FROM ai_screens WHERE identity_id = ?", (prefix,)):
        try:
            out[vid] = {**json.loads(result), "text_hash": th, "brief_hash": bh}
        except json.JSONDecodeError:
            continue
    return out


def current(record: dict) -> Optional[dict]:
    """The record's stored answer when it was given for this very text."""
    screen = record.get("_ai_screen")
    if not isinstance(screen, dict) or screen.get("text_hash") != text_hash(record):
        return None
    return screen


def location_rejects(vacancies: dict, since: Optional[str] = None) -> list:
    """The vacancies whose stored answer rejects them on their location
    alone, to read again under the current prompt (task 0109): a reject with
    location_ok "no", remote, a job posting, the CV not "no". Not a
    near-duplicate, not one closed (link_check dead); `since` (YYYY-MM-DD):
    first seen on or after that day. Only rejects are read again, so a
    vacancy kept now cannot be lost to the model's drift (task 0100)."""
    out = []
    for vid, record in vacancies.items():
        if record.get("duplicate_of") or (record.get("link_check") or {}).get("status") == "dead":
            continue
        if since and (record.get("first_seen") or "") < since:
            continue
        answer = current(record)
        if (answer and answer.get("verdict") == "reject" and answer.get("location_ok") == "no"
                and answer.get("work_arrangement") == "remote" and answer.get("is_job_posting") is not False
                and answer.get("cv_fit") != "no" and "location_limit_kind" not in answer):
            # An answer with location_limit_kind was given under the prompt
            # that names the limit's words: the program already checks it.
            out.append(vid)
    return out


def call_model(system_prompt: Path, text: str, *, model: str = MODEL, claude: str = "claude",
               run=subprocess.run, workdir: Optional[str] = None, schema: Optional[dict] = None) -> tuple:
    """One `claude -p` call; returns (structured answer, cost in USD).
    `schema` is another answer schema to try (tools/ai_eval.py)."""
    command = [claude, "-p", "--output-format", "json", "--tools", "", "--no-session-persistence",
               "--model", model, "--system-prompt-file", str(system_prompt),
               "--json-schema", json.dumps(schema or SCHEMA)]
    # No extended thinking: measured 2026-10-17 on one posting, $0.018 and
    # 2566 output tokens with it, $0.0059 and 237 without; the verdict is a
    # lookup against the brief, not a chain of reasoning.
    env = {**os.environ, "MAX_THINKING_TOKENS": "0"}
    try:
        completed = run(command, input=text, capture_output=True, text=True, encoding="utf-8",
                        cwd=workdir, timeout=TIMEOUT_SECONDS, env=env)
    except FileNotFoundError:
        raise ScreenError("the `claude` command was not found (Claude Code CLI)")
    except subprocess.TimeoutExpired:
        raise ScreenError(f"claude did not answer in {TIMEOUT_SECONDS} s")
    ai_limit.check(completed)
    try:
        answer = json.loads(completed.stdout or "")
    except json.JSONDecodeError:
        raise ScreenError(f"not JSON: {(completed.stdout or completed.stderr or '')[:200]}")
    if answer.get("is_error"):
        raise ScreenError(f"claude: {answer.get('result') or answer.get('subtype')}")
    content = answer.get("structured_output")
    if not isinstance(content, dict) or content.get("verdict") not in ("keep", "reject"):
        raise ScreenError("no structured answer")
    return content, float(answer.get("total_cost_usd") or 0)


def worklist(vacancies: dict, stored: dict, brief_digest: str, classes=SCREENED_CLASSES,
             limit: Optional[int] = None, stretch_limit: Optional[int] = STRETCH_LIMIT,
             reread: bool = False, since: Optional[str] = None) -> list:
    """Top-class vacancies with no answer for their current text, highest
    score first; then the stretches waiting for a read, up to
    `stretch_limit`. An answer given under another prompt or brief stays
    (the owner, 2026-10-28, task 0103); `reread` asks those again, and with
    `since` (YYYY-MM-DD) only for vacancies first seen on or after that day.
    The stretches read again under `since` come on top of `stretch_limit`:
    the owner named the window, and the limit would cut it."""
    todo, stretches, again = [], [], []
    for vid, record in vacancies.items():
        computed = record.get("computed") or {}
        if record.get("duplicate_of"):
            continue
        top = computed.get("classification") in classes
        if not top and not computed.get("screen_wanted"):
            continue
        fresh = reread and (not since or (record.get("first_seen") or "") >= since)
        answer = stored.get(vid)
        current = answer and answer.get("text_hash") == text_hash(record)
        if current and (not fresh or answer.get("brief_hash") == brief_digest):
            continue
        entry = (computed.get("score") or 0, vid)
        if top:
            todo.append(entry)
        elif since and answer:
            again.append(entry)
        else:
            stretches.append(entry)
    todo.sort(reverse=True)
    stretches.sort(reverse=True)
    again.sort(reverse=True)
    keys = [vid for _, vid in todo]
    keys = keys[:limit] if limit else keys
    extra = [vid for _, vid in stretches]
    return (keys + [vid for _, vid in again]
            + (extra[:stretch_limit] if stretch_limit is not None else extra))


def screen(vacancies: dict, prefix: str, brief: str, *, classes=SCREENED_CLASSES,
           limit: Optional[int] = None, stretch_limit: Optional[int] = STRETCH_LIMIT,
           workers: int = WORKERS, call=None, pause=time.sleep, languages=None,
           reread: bool = False, since: Optional[str] = None, only: Optional[list] = None) -> dict:
    """Screens what needs it and attaches every answer as `_ai_screen`.
    Mutates `vacancies` in place; never raises for one posting: a posting
    whose call failed is sent again (RETRY_ROUNDS), and `errors` counts
    those that failed every time. The usage limit is not one posting's
    failure: the first refusal stops the screen, no further call is sent,
    the answers already given are saved, and ai_limit.UsageLimit is raised
    with the stats on it (task 0057). `call` and `pause` stand in for
    call_model and time.sleep (tests). `languages` defaults to the identity's
    profile. `reread` reads again the answers given under another prompt or
    brief, `since` limits that to the vacancies first seen from that day
    (worklist). `only`: these vacancy ids are read, and no others, whatever
    their answers (location_rejects)."""
    call = call or call_model
    import progress

    stats = {"screened": 0, "rejected": 0, "kept": 0, "errors": 0, "cost_usd": 0.0}
    if not brief.strip():
        stats["skipped"] = "no brief"
        return stats
    if languages is None:
        languages = person_languages(common.load_profile(prefix))
    digest = brief_hash(brief, languages)
    with db.session() as conn:
        stored = load(conn, prefix)
    keys = ([vid for vid in only if vid in vacancies] if only is not None
            else worklist(vacancies, stored, digest, classes, limit, stretch_limit, reread, since))
    stats["considered"] = len(keys)
    lock = threading.Lock()
    limited: list = []   # the UsageLimit that stopped the screen
    tick = progress.Progress(len(keys), "ai screen")
    with tempfile.TemporaryDirectory() as workdir:
        system_prompt = Path(workdir) / "screen_prompt.md"
        system_prompt.write_text(system_prompt_text(brief, languages), encoding="utf-8")

        def one(vid):
            record = vacancies[vid]
            if limited:
                with lock:
                    stats["not_sent"] = stats.get("not_sent", 0) + 1
                return None
            try:
                answer, cost = call(system_prompt, model_message(record), workdir=workdir)
            except ai_limit.UsageLimit as exc:
                with lock:
                    if not limited:
                        limited.append(exc)
                        # Not the queue's mark (ai_limit.MARK): a run that fetches
                        # goes on without the AI, its read waits (task 0148)
                        progress.log(f"!! the AI is not available ({exc.text[:200]}; until "
                                     f"{exc.when()}): the AI check stops, no further call is sent")
                    stats["not_sent"] = stats.get("not_sent", 0) + 1
                return None
            except Exception as exc:  # noqa: BLE001 — one posting must not stop the rest
                with lock:
                    failed.append(vid)
                    stats["last_error"] = str(exc)[:200]
                return None
            row = (vid, answer, text_hash(record))
            with lock:
                # Saved as it comes (task 0149): a run cut off keeps what it
                # paid for, and the next one asks only what is left.
                _store(prefix, digest, [row])
                stats["screened"] += 1
                stats["cost_usd"] += cost
                stats["rejected" if answer["verdict"] == "reject" else "kept"] += 1
                tick()
            return row

        results, todo = [], keys
        for round_no in range(RETRY_ROUNDS + 1):
            failed: list = []
            with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
                results += [r for r in pool.map(one, todo) if r]
            if not failed or limited or round_no == RETRY_ROUNDS:
                break
            stats["retried"] = stats.get("retried", 0) + len(failed)
            progress.log(f"   ai screen: {len(failed)} calls failed ({stats['last_error'][:80]}); "
                         f"sent again in {RETRY_PAUSE_SECONDS} s")
            pause(RETRY_PAUSE_SECONDS)
            todo = failed
        stats["errors"] = len(failed)
        for _ in failed:
            tick()
    for vid, answer, th in results:
        stored[vid] = {**answer, "text_hash": th, "brief_hash": digest}
    attach(vacancies, stored)
    stats["cost_usd"] = round(stats["cost_usd"], 3)
    if limited:
        stats["ai_limit"] = limited[0].when()
        limited[0].stats = stats
        raise limited[0]
    return stats


def _store(prefix: str, digest: str, rows: list) -> None:
    """Answers into the ai_screens table, one transaction."""
    now = datetime.now(timezone.utc).isoformat()
    with db.session() as conn:
        conn.executemany(
            "INSERT INTO ai_screens (identity_id, vacancy_id, text_hash, brief_hash, result, model, screened_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(identity_id, vacancy_id) DO UPDATE SET "
            "text_hash = excluded.text_hash, brief_hash = excluded.brief_hash, result = excluded.result, "
            "model = excluded.model, screened_at = excluded.screened_at",
            [(prefix, vid, th, digest, json.dumps(answer, ensure_ascii=False), MODEL, now)
             for vid, answer, th in rows])


def attach(vacancies: dict, stored: dict) -> None:
    for vid, record in vacancies.items():
        if vid in stored:
            record["_ai_screen"] = stored[vid]
        else:
            record.pop("_ai_screen", None)


def main() -> None:
    import ai_brief
    import identity as identity_mod
    import kb

    parser = argparse.ArgumentParser(description="Screen the top vacancies with a cheap model")
    identity_mod.add_identity_arg(parser)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--show", default=None, help="print the stored answer for one vacancy id")
    args = parser.parse_args()
    identity_mod.activate_or_exit(args.identity)
    prefix = common.ACTIVE_IDENTITY
    if args.show:
        with db.session() as conn:
            print(json.dumps(load(conn, prefix).get(args.show), ensure_ascii=False, indent=2))
        return
    ai_brief.ensure(prefix)
    vacancies = kb.load_vacancies()
    stats = screen(vacancies, prefix, ai_brief.load(prefix), limit=args.limit)
    print(json.dumps(stats))


if __name__ == "__main__":
    sys.exit(main())
