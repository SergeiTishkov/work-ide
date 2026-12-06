"""
How a closed posting looks on each board (task 0127).

A board seldom says "closed" with a status code alone. Measured 2026-12-07
over 25 boards (13 postings each: the 6 first seen, 4 old ones the base held
open, the 3 newest; one GET with redirects), a closed posting looks like one
of these, and one board may use several:

  * 404 or 410                          link_check reads these already
  * a 200 page with a closed label       "This job ad is no longer active"
  * a redirect to a list or a home page  arc.dev/remote-jobs/full-stack
  * the posting missing from the board's own list or API (link_check: the
    ATS boards, devitjobs, MyCareersFuture)

A board that answers 404 or 410 for a closed posting (4dayweek, arbeitnow,
remotive, remoterocketship, reed, lever, ashby...) needs nothing here: its
label sits on the 404 page. This module holds the second and third kind,
per source: the phrases a
closed page carries, and the addresses a closed posting is sent to. Each
source's measurements, with the variants and the traps (a "closed" word that
is on every page), are in docs/sources/<source>.md.

A phrase is matched against the page's visible text, lower-cased with the
white space collapsed; it is chosen to be the board's own label, not a word
that is on open pages too. Measured traps: reed's "Your session has expired"
and freelancermap's report form "Das Projekt ist nicht mehr aktuell" are on
every page; jobicy's "unavailable" and "this job is filled" are in salary
text.

`head` False: HEAD does not tell. arc.dev answers HEAD with 404 for an open
posting (measured 2026-12-07: HEAD 404, GET 200, 94 open postings stored as
dead); weworkremotely answers HEAD with 403 and no redirect, where GET is
sent on to the home page.
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Sign:
    phrases: tuple = ()        # a closed page's own label, lower case
    gone_to: str = ""          # a regex on the address a closed posting ends at
    head: bool = True          # False: HEAD does not tell, ask with GET

    @property
    def needs_page(self) -> bool:
        return bool(self.phrases) or not self.head


# Greenhouse's hosted board sends a closed posting to the board with
# ?error=true; companies with their own careers site send it to their list.
_ATS_GONE_TO = (r"[?&]error=true"
                r"|^https://stripe\.com/careers/search"
                r"|^https://www\.databricks\.com/company/careers/open-positions"
                r"|^https://www\.cloudflare\.com/careers/")

SIGNS = {
    "arcdev": Sign(gone_to=r"^https://arc\.dev/remote-jobs/(?!details/)", head=False),
    "ats": Sign(gone_to=_ATS_GONE_TO),
    "dataart": Sign(phrases=("this vacancy is no longer available",)),
    "djinni": Sign(phrases=("the job ad is no longer active",)),
    "hn_whoishiring": Sign(phrases=("role has been filled", "position has been filled",
                                    "positions have been filled", "roles have been filled")),
    "jobs_ch": Sign(gone_to=r"^https://www\.jobs\.ch/\w+/vacancies/(?!detail/)"),
    "jobserve": Sign(phrases=("the job you have requested is no longer available",)),
    "justjoinit": Sign(phrases=("offer expired",)),
    "landing_jobs": Sign(phrases=("this job position has expired",)),
    "remoteok": Sign(phrases=("this career opportunity is no longer available",)),
    # jobspresso.co (WordPress, WP Job Manager): both labels on a closed page
    "rss_boards": Sign(phrases=("sorry, position has been filled", "this job listing has expired")),
    "weworkremotely": Sign(gone_to=r"^https://weworkremotely\.com/?$", head=False),
    "workatastartup": Sign(gone_to=r"^https://www\.ycombinator\.com/companies/"),
    "workingnomads": Sign(gone_to=r"^https://www\.workingnomads\.com/remote-[\w-]+-jobs"),
}

NO_SIGN = Sign()

_SCRIPT = re.compile(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>")
_TAG = re.compile(r"(?s)<[^>]+>")
_SPACE = re.compile(r"\s+")


def sign(source: Optional[str]) -> Sign:
    return SIGNS.get(source or "", NO_SIGN)


def page_text(markup: str) -> str:
    """The visible text of a page, lower case, white space collapsed."""
    text = _TAG.sub(" ", _SCRIPT.sub(" ", markup or ""))
    return _SPACE.sub(" ", html.unescape(text)).strip().lower()


def gone_to(the_sign: Sign, requested: str, final: str) -> Optional[str]:
    """The reason when the posting's address led to where the board sends a
    closed posting, else None."""
    if not the_sign.gone_to or not final or final == requested:
        return None
    if re.search(the_sign.gone_to, final):
        return f"sent on to {final}"
    return None


def labelled(the_sign: Sign, markup: str) -> Optional[str]:
    """The board's closed label when the page carries it, else None."""
    if not the_sign.phrases or not markup:
        return None
    text = page_text(markup)
    for phrase in the_sign.phrases:
        if phrase in text:
            return f'the page says "{phrase}"'
    return None
