"""Company job boards: openings read straight from employers' own careers pages.

Many employers publish their openings through an applicant tracking system whose public
job board has a JSON feed meant for exactly this: Greenhouse, Lever, Ashby, Workable and
SmartRecruiters. Reading one needs no account, no sign-in and no browser, and none of it
goes near LinkedIn, Naukri or the other job sites.

    user/inputs/company_boards.txt     one board link per line (# starts a comment)
    python3 -m joblist.boards          read every board and add the matches to the Job list
    python3 -m joblist.boards --list   show the boards
    python3 -m joblist.boards --add https://jobs.lever.co/acme [Acme]

A match is an opening in one of your places (your current and preferred locations and
LOCATION in .env, with Gurugram, Gurgaon, Delhi, New Delhi and Noida counted as one area),
or one open to all of India or remote for India, in a role like yours (your titles and
KEYWORDS). Matches go on the Job list as "Company site" jobs, scored like every other job
there. The startup bot (python3 -m startup_bot) applies to the new ones that score MIN_SCORE
or more, on the company's own page, through the same company-site form filler as every
other bot and within that bot's own limits.

A board lists only the openings still open, and companies keep good roles up for months, so
a job's first-published date does not retire it here. MAX_DAYS_OLD counts from the day the
Job list first saw the job instead: the bot stops trying it that many days later.
"""

import argparse
import html
import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, unquote, urlsplit
from urllib.request import Request, urlopen

from common.models import JobPosting, Settings
from common.shared_files import atomic_write_text, locked_file
from joblist import store

logger = logging.getLogger(__name__)

FILE_NAME = "company_boards.txt"
#: Job list ids of company-board jobs: company:<ats>:<board>:<the board's job id>.
ID_PREFIX = "company:"
PLATFORM = "company"
USER_AGENT = "Idrjo job board reader (personal, local)"
TIMEOUT_S = 25
MAX_BYTES = 12 * 1024 * 1024
#: Job pages read per board and run, for the descriptions Greenhouse and SmartRecruiters
#: leave out of their lists; only for matches new to the Job list.
DETAILS_PER_BOARD = 12
#: How long a reading stays fresh for the startup bot, which reads the boards itself when the
#: pipeline's boards:company stage has not run yet today (that stage always reads).
FRESH_HOURS = 6
WORKERS = 4
#: Pause between two job pages on the same board.
PAUSE_S = 0.25
DESCRIPTION_CHARS = 6000
#: SmartRecruiters filters its feed by country: Idrjo looks for work in India.
SMARTRECRUITERS_COUNTRY = "in"
SMARTRECRUITERS_PAGES = 3

#: ats -> (name people use, board page, public feed of its openings).
ATS = {
    "greenhouse": ("Greenhouse", "https://job-boards.greenhouse.io/%s",
                   "https://boards-api.greenhouse.io/v1/boards/%s/jobs"),
    "lever": ("Lever", "https://jobs.lever.co/%s", "https://api.lever.co/v0/postings/%s?mode=json"),
    "ashby": ("Ashby", "https://jobs.ashbyhq.com/%s", "https://api.ashbyhq.com/posting-api/job-board/%s"),
    "workable": ("Workable", "https://apply.workable.com/%s/",
                 "https://apply.workable.com/api/v1/widget/accounts/%s?details=true"),
    "smartrecruiters": ("SmartRecruiters", "https://careers.smartrecruiters.com/%s",
                        "https://api.smartrecruiters.com/v1/companies/%s/postings?limit=100&country="
                        + SMARTRECRUITERS_COUNTRY),
}

#: The boards company_boards.txt starts with. On 2026-12-03 each listed engineering openings
#: in Delhi NCR, open to all of India or remote for India. The file is the list Idrjo reads;
#: this only seeds it.
STARTER = (
    ("https://job-boards.greenhouse.io/mongodb", "MongoDB"),
    ("https://job-boards.greenhouse.io/agoda", "Agoda"),
    ("https://job-boards.greenhouse.io/airbnb", "Airbnb"),
    ("https://job-boards.greenhouse.io/sumologic", "Sumo Logic"),
    ("https://job-boards.greenhouse.io/zscaler", "Zscaler"),
    ("https://job-boards.greenhouse.io/rubrik", "Rubrik"),
    ("https://job-boards.greenhouse.io/coinbase", "Coinbase"),
    ("https://job-boards.greenhouse.io/twilio", "Twilio"),
    ("https://job-boards.greenhouse.io/gitlab", "GitLab"),
    ("https://job-boards.greenhouse.io/yugabyte", "Yugabyte"),
    ("https://job-boards.greenhouse.io/databricks", "Databricks"),
    ("https://job-boards.greenhouse.io/turing", "Turing"),
    ("https://jobs.lever.co/paytm", "Paytm"),
    ("https://jobs.ashbyhq.com/sarvam", "Sarvam AI"),
    ("https://jobs.ashbyhq.com/plane", "Plane"),
    ("https://jobs.ashbyhq.com/atlan", "Atlan"),
    ("https://jobs.ashbyhq.com/notion", "Notion"),
    ("https://apply.workable.com/apna/", "apna"),
)
#: India boards whose openings were all outside Delhi NCR and on-site then: in the file, turned off.
STARTER_OFF = (
    ("https://job-boards.greenhouse.io/okta", "Okta"),
    ("https://job-boards.greenhouse.io/stripe", "Stripe"),
    ("https://job-boards.greenhouse.io/elastic", "Elastic"),
    ("https://job-boards.greenhouse.io/newrelic", "New Relic"),
    ("https://job-boards.greenhouse.io/celonis", "Celonis"),
    ("https://job-boards.greenhouse.io/samsara", "Samsara"),
    ("https://job-boards.greenhouse.io/commvault", "Commvault"),
    ("https://job-boards.greenhouse.io/hackerrank", "HackerRank"),
    ("https://job-boards.greenhouse.io/druva", "Druva"),
    ("https://job-boards.greenhouse.io/groww", "Groww"),
    ("https://jobs.lever.co/meesho", "Meesho"),
    ("https://jobs.lever.co/cred", "CRED"),
    ("https://jobs.lever.co/zeta", "Zeta"),
    ("https://jobs.lever.co/hevodata", "Hevo Data"),
    ("https://jobs.lever.co/mindtickle", "Mindtickle"),
    ("https://jobs.ashbyhq.com/composio", "Composio"),
    ("https://careers.smartrecruiters.com/Freshworks", "Freshworks"),
    ("https://careers.smartrecruiters.com/ServiceNow", "ServiceNow"),
    ("https://careers.smartrecruiters.com/Experian", "Experian"),
    ("https://careers.smartrecruiters.com/BoschGroup", "Bosch"),
)
HEADER = """\
# Company job boards Idrjo reads: python3 -m joblist.boards, the Job list's
# "Check company boards now" and the morning pipeline. One board link per line,
# then the company name if you like. A line starting with # is not read.
#
# Links it can read:
#   https://job-boards.greenhouse.io/<board>      (or boards.greenhouse.io/<board>)
#   https://jobs.lever.co/<board>
#   https://jobs.ashbyhq.com/<board>
#   https://apply.workable.com/<board>/
#   https://careers.smartrecruiters.com/<board>
# A careers page that opens one of these shows the link in its address bar.
# python3 -m joblist.boards --add <link> checks a board answers before adding it.
"""

_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
_GREENHOUSE_HOSTS = ("boards.greenhouse.io", "job-boards.greenhouse.io",
                     "boards.eu.greenhouse.io", "job-boards.eu.greenhouse.io")
_SHORT = re.compile(r"^(greenhouse|lever|ashby|workable|smartrecruiters):([^/\s]+)$", re.I)

Fetch = Callable[[str], Any]


# ---------------------------------------------------------------------------
# The boards
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Board:
    ats: str
    token: str
    company: str = ""

    @property
    def key(self) -> str:
        return "%s:%s" % (self.ats, self.token.lower())

    @property
    def ats_name(self) -> str:
        return ATS[self.ats][0]

    @property
    def link(self) -> str:
        return ATS[self.ats][1] % self.token

    @property
    def feed(self) -> str:
        return ATS[self.ats][2] % quote(self.token, safe="")

    @property
    def name(self) -> str:
        return self.company or name_from_token(self.token)


def name_from_token(token: str) -> str:
    """'sumologic' -> 'Sumologic', 'hevo-data' -> 'Hevo Data': only when the file names no company."""
    words = [word for word in re.split(r"[-_.\s]+", token or "") if word]
    return " ".join(word if word.isupper() else word[:1].upper() + word[1:] for word in words) or "Company"


def parse_link(text: str) -> Optional[Tuple[str, str]]:
    """(ats, board) for a job board link, or for 'lever:acme'; None for anything else.

    A job's own link (jobs.lever.co/acme/<id>) names its board too, so it is read as the board.
    """
    value = (text or "").strip()
    short = _SHORT.match(value)
    if short:
        token = short.group(2)
        return (short.group(1).lower(), token) if _TOKEN.match(token) else None
    if "://" not in value:
        value = "https://" + value
    try:
        parts = urlsplit(value)
        host = (parts.hostname or "").lower().rstrip(".")
    except ValueError:
        return None
    segments = [unquote(segment) for segment in parts.path.split("/") if segment]
    first = segments[0] if segments else ""
    ats, token = "", ""
    if host in _GREENHOUSE_HOSTS:
        # The embed address names its board in the query: boards.greenhouse.io/embed/job_board?for=acme
        ats, token = "greenhouse", (parse_qs(parts.query).get("for", [""])[0] if first == "embed" else first)
    elif host == "boards-api.greenhouse.io" and segments[:2] == ["v1", "boards"] and len(segments) > 2:
        ats, token = "greenhouse", segments[2]
    elif host == "jobs.lever.co":
        ats, token = "lever", first
    elif host == "api.lever.co" and segments[:2] == ["v0", "postings"] and len(segments) > 2:
        ats, token = "lever", segments[2]
    elif host == "jobs.ashbyhq.com":
        ats, token = "ashby", first
    elif host == "api.ashbyhq.com" and segments[:2] == ["posting-api", "job-board"] and len(segments) > 2:
        ats, token = "ashby", segments[2]
    elif host == "apply.workable.com":
        # apply.workable.com/j/<code> is one job with no board name in it.
        ats, token = "workable", "" if first in ("j", "api") else first
    elif host.endswith(".workable.com") and host.count(".") == 2 and host.split(".")[0] not in ("www", "apply", "jobs"):
        ats, token = "workable", host.split(".")[0]
    elif host in ("careers.smartrecruiters.com", "jobs.smartrecruiters.com"):
        ats, token = "smartrecruiters", first
    elif host == "api.smartrecruiters.com" and segments[:2] == ["v1", "companies"] and len(segments) > 2:
        ats, token = "smartrecruiters", segments[2]
    return (ats, token) if ats and _TOKEN.match(token or "") else None


def path(settings: Settings) -> Path:
    return Path(settings.data_dir) / FILE_NAME


def starter_text() -> str:
    width = max(len(link) for link, _ in STARTER + STARTER_OFF) + 2
    lines = [HEADER]
    lines += ["%s%s" % (link.ljust(width), name) for link, name in STARTER]
    lines += ["", "# India boards whose openings were all outside Delhi NCR and on-site when this list",
              "# was made. Remove the # in front of one to read it too."]
    lines += ["# %s%s" % (link.ljust(width), name) for link, name in STARTER_OFF]
    return "\n".join(lines) + "\n"


def read_boards(settings: Settings, create: bool = True) -> Tuple[List[Board], List[str]]:
    """The boards in company_boards.txt (written from the starter list when missing), and the lines it could not read."""
    target = path(settings)
    if not target.exists():
        if not create:
            return [], []
        atomic_write_text(target, starter_text())
        logger.info("Wrote %s with %d company boards to start from", target, len(STARTER))
    boards: List[Board] = []
    problems: List[str] = []
    seen = set()
    for number, raw in enumerate(target.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        link, _, rest = re.sub(r"\s+#.*$", "", line).partition(" ")
        found = parse_link(link)
        if not found:
            problems.append("line %d: %s is not a job board link Idrjo can read" % (number, link[:80]))
            continue
        board = Board(found[0], found[1], " ".join(rest.split())[:80])
        if board.key not in seen:
            seen.add(board.key)
            boards.append(board)
    return boards, problems


def configured(settings: Settings) -> bool:
    """Whether there are boards to read: a missing file counts, as the starter list fills it on the first read."""
    if not path(settings).exists():
        return True
    try:
        return bool(read_boards(settings, create=False)[0])
    except OSError:
        return False


# ---------------------------------------------------------------------------
# Reading a board
# ---------------------------------------------------------------------------


@dataclass
class Opening:
    job_id: str
    title: str
    url: str
    location: str = ""
    remote: bool = False
    posted: str = ""        # YYYY-MM-DD when the board says
    description: str = ""
    detail: str = ""        # the feed address of the full posting, when the list leaves the description out
    company: str = ""       # the company's name as the board gives it


def fetch_json(url: str) -> Any:
    """GET a public JSON feed: one request, a size cap, a plain user agent and no personal details."""
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urlopen(request, timeout=TIMEOUT_S) as response:  # noqa: S310 - the five boards' fixed https feeds
        body = response.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError("it sent more than %d MB" % (MAX_BYTES // (1024 * 1024)))
    return json.loads(body.decode("utf-8", errors="replace"))


def why(exc: BaseException) -> str:
    """A failed read, in words for the Job list."""
    if isinstance(exc, HTTPError):
        return ("no board by that name (HTTP 404)" if exc.code == 404
                else "the board answered HTTP %d" % exc.code)
    if isinstance(exc, (TimeoutError, OSError)) and "timed out" in str(exc):
        return "the board did not answer in time"
    if isinstance(exc, URLError):
        return "the board could not be reached (%s)" % str(exc.reason)[:80]
    if isinstance(exc, ValueError):
        return "the board did not send a job list (%s)" % str(exc)[:80]
    return " ".join(str(exc).split())[:120] or exc.__class__.__name__


def text_of(raw: str) -> str:
    """A posting's HTML as plain lines (Greenhouse escapes its HTML once more, so it is unescaped first)."""
    from sites_bot.startup_jobs import html_to_text

    value = raw or ""
    if "&lt;" in value and "<" not in value:
        value = html.unescape(value)
    return html_to_text(value)


def _day(value: Any) -> str:
    """'2026-11-28T10:00:00-05:00', '2026-11-28' or epoch milliseconds -> '2026-11-28'."""
    if isinstance(value, (int, float)) and value > 0:
        seconds = value / 1000.0 if value > 10 ** 11 else float(value)
        try:
            return datetime.fromtimestamp(seconds, tz=timezone.utc).date().isoformat()
        except (OverflowError, OSError, ValueError):
            return ""
    match = re.match(r"^(\d{4}-\d{2}-\d{2})", str(value or "").strip())
    return match.group(1) if match else ""


def _places(*values: Any) -> str:
    seen: Dict[str, str] = {}
    for value in values:
        text = re.sub(r"\s*,\s*(?:,\s*)+", ", ", " ".join(str(value or "").split())).strip(" ,;|")
        if text and text.casefold() not in seen:
            seen[text.casefold()] = text
    return "; ".join(seen.values())


def _items(data: Any, key: str) -> List[Any]:
    """data[key] when the feed sent an object holding a list there, else nothing."""
    value = data.get(key) if isinstance(data, dict) else None
    return value if isinstance(value, list) else []


def _greenhouse(board: Board, data: Any) -> List[Opening]:
    found = []
    for job in _items(data, "jobs"):
        if not isinstance(job, dict) or not job.get("id") or not job.get("title"):
            continue
        number = str(job["id"])
        where = _places((job.get("location") or {}).get("name"))
        url = str(job.get("absolute_url") or "")
        if not (urlsplit(url).hostname or "").endswith("greenhouse.io"):
            # Many companies show their Greenhouse board inside their own site; Greenhouse's
            # own page for the job is the same form, without the company's page around it.
            url = "https://job-boards.greenhouse.io/%s/jobs/%s" % (board.token, number)
        found.append(Opening(number, str(job["title"]).strip(), url, where, _remote(where),
                             _day(job.get("first_published") or job.get("updated_at")), "",
                             "https://boards-api.greenhouse.io/v1/boards/%s/jobs/%s" % (quote(board.token, safe=""), number),
                             str(job.get("company_name") or "")))
    return found


def _lever(board: Board, data: Any) -> List[Opening]:
    found = []
    for job in data if isinstance(data, list) else []:
        if not isinstance(job, dict) or not job.get("id") or not job.get("text"):
            continue
        sort = job.get("categories") or {}
        country = "India" if str(job.get("country") or "").upper() == "IN" else ""
        where = _places(sort.get("location"), *[place for place in sort.get("allLocations") or []
                                                if isinstance(place, str)])
        if country and "india" not in where.casefold():
            where = _places(where, country)
        lists = ["%s\n%s" % (item.get("text") or "", text_of(item.get("content") or ""))
                 for item in job.get("lists") or [] if isinstance(item, dict)]
        description = "\n".join(part for part in [job.get("descriptionPlain") or "", *lists,
                                                  job.get("additionalPlain") or ""] if part and part.strip())
        hosted = str(job.get("hostedUrl") or "")
        url = str(job.get("applyUrl") or (hosted.rstrip("/") + "/apply" if hosted else ""))
        remote = str(job.get("workplaceType") or "").lower() == "remote" or _remote(where)
        found.append(Opening(str(job["id"]), str(job["text"]).strip(), url, where, remote,
                             _day(job.get("createdAt")), description))
    return found


def _ashby(board: Board, data: Any) -> List[Opening]:
    found = []
    for job in _items(data, "jobs"):
        if not isinstance(job, dict) or not job.get("id") or not job.get("title") or job.get("isListed") is False:
            continue
        address = ((job.get("address") or {}).get("postalAddress") or {}) if isinstance(job.get("address"), dict) else {}
        where = _places(job.get("location"), *[item.get("location") for item in job.get("secondaryLocations") or []
                                               if isinstance(item, dict)])
        country = str(address.get("addressCountry") or "")
        if country and country.casefold() not in where.casefold():
            where = _places(where, country)
        remote = bool(job.get("isRemote")) or str(job.get("workplaceType") or "").lower() == "remote" or _remote(where)
        description = str(job.get("descriptionPlain") or "") or text_of(job.get("descriptionHtml") or "")
        found.append(Opening(str(job["id"]), str(job["title"]).strip(), str(job.get("applyUrl") or job.get("jobUrl") or ""),
                             where, remote, _day(job.get("publishedAt")), description))
    return found


def _workable(board: Board, data: Any) -> List[Opening]:
    found = []
    company = str(data.get("name") or "") if isinstance(data, dict) else ""
    for job in _items(data, "jobs"):
        code = str(job.get("shortcode") or job.get("code") or "") if isinstance(job, dict) else ""
        if not code or not job.get("title"):
            continue
        where = _places(", ".join(str(part) for part in (job.get("city"), job.get("state"), job.get("country")) if part),
                        *[", ".join(str(part) for part in (place.get("city"), place.get("region"), place.get("country")) if part)
                          for place in job.get("locations") or [] if isinstance(place, dict) and not place.get("hidden")])
        remote = bool(job.get("telecommuting")) or _remote(where)
        url = str(job.get("application_url") or job.get("url") or job.get("shortlink") or "")
        found.append(Opening(code, str(job["title"]).strip(), url, where, remote,
                             _day(job.get("published_on") or job.get("created_at")), text_of(job.get("description") or ""),
                             company=company))
    return found


def _smartrecruiters(board: Board, data: Any) -> List[Opening]:
    found = []
    for job in _items(data, "content"):
        if not isinstance(job, dict) or not job.get("id") or not job.get("name"):
            continue
        place = job.get("location") or {}
        where = _places(place.get("fullLocation") or ", ".join(
            str(part) for part in (place.get("city"), place.get("region"), place.get("country")) if part))
        number = str(job["id"])
        found.append(Opening(number, str(job["name"]).strip(),
                             "https://jobs.smartrecruiters.com/%s/%s" % (board.token, number), where,
                             bool(place.get("remote")) or _remote(where), _day(job.get("releasedDate")), "",
                             str(job.get("ref") or "https://api.smartrecruiters.com/v1/companies/%s/postings/%s"
                                 % (quote(board.token, safe=""), number)),
                             str((job.get("company") or {}).get("name") or "")))
    return found


_READERS = {"greenhouse": _greenhouse, "lever": _lever, "ashby": _ashby, "workable": _workable,
            "smartrecruiters": _smartrecruiters}


def openings(board: Board, fetch: Fetch = fetch_json) -> List[Opening]:
    """Every opening the board lists now (one request; SmartRecruiters pages through up to 300)."""
    data = fetch(board.feed)
    found = _READERS[board.ats](board, data)
    if board.ats == "smartrecruiters" and isinstance(data, dict):
        total = data.get("totalFound") if isinstance(data.get("totalFound"), int) else 0
        for page in range(1, SMARTRECRUITERS_PAGES):
            if len(found) >= total:
                break
            more = _smartrecruiters(board, fetch("%s&offset=%d" % (board.feed, page * 100)))
            if not more:
                break
            found += more
    return found


def describe(board: Board, opening: Opening, fetch: Fetch = fetch_json) -> None:
    """Fill in the description (and SmartRecruiters' own page address) from the full posting."""
    data = fetch(opening.detail)
    if not isinstance(data, dict):
        return
    if board.ats == "greenhouse":
        opening.description = text_of(data.get("content") or "")
    elif board.ats == "smartrecruiters":
        sections = (data.get("jobAd") or {}).get("sections") or {}
        opening.description = "\n".join(
            text_of((sections.get(key) or {}).get("text") or "")
            for key in ("jobDescription", "qualifications", "additionalInformation") if isinstance(sections.get(key), dict))
        if str(data.get("postingUrl") or "").startswith("https://"):
            opening.url = str(data["postingUrl"])


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------

#: Places that are one area: someone in any of them can work in the others.
AREAS = (
    ("gurugram", "gurgaon", "delhi", "new delhi", "noida", "greater noida", "ncr", "delhi ncr", "faridabad", "ghaziabad"),
    ("bengaluru", "bangalore"),
    ("mumbai", "navi mumbai", "thane"),
    ("hyderabad", "secunderabad"),
)
#: Role words that mean the same work: a "Senior Flutter Developer" also looks for "Engineer" titles.
ROLE_FAMILIES = (
    ("developer", "engineer", "programmer", "sde", "swe", "technical staff", "mts"),
    ("scientist", "researcher"),
    ("designer",),
    ("analyst",),
    ("architect",),
    ("manager",),
)
_INDIA_ONLY = re.compile(r"\b(?:india|ind|remote|hybrid|anywhere|in\s+office|on-?site)\b|[^a-z]", re.I)


def _remote(text: str) -> bool:
    from sites_bot.startup_jobs import REMOTE

    return bool(REMOTE.search(text or ""))


def home_places(profile: Any, settings: Settings) -> List[str]:
    """The person's places as lowercase names, each widened to its whole area (Gurugram -> Delhi NCR)."""
    raw: List[str] = [str(settings.location or "")]
    if profile is not None:
        raw += [str(getattr(profile, "current_location", "") or "")]
        raw += [str(place) for place in getattr(profile, "preferred_locations", None) or []]
    places = {place.split(",")[0].strip().lower() for place in raw if place and place.strip()}
    places -= {"", "remote", "anywhere", "india"}
    for area in AREAS:
        if places & set(area):
            places |= set(area)
    return sorted(places)


def open_to(location: str, remote: bool, places: Sequence[str]) -> bool:
    """In one of their places; anywhere in India (the board names no city); or remote and open to India."""
    from sites_bot.startup_jobs import ANYWHERE, OPEN_TO_INDIA, _names

    text = location or ""
    if any(_names(text, place) for place in places):
        return True
    if re.search(r"\bindia\b", text, re.I) and not _INDIA_ONLY.sub("", text.casefold()):
        return True
    return remote and bool(OPEN_TO_INDIA.search(text) or ANYWHERE.search(text))


def role_words(profile: Any, settings: Settings) -> List[str]:
    """The last word of each wanted title (TITLES in the profile, KEYWORDS), with the words that mean the same."""
    phrases = [str(phrase) for phrase in list(getattr(profile, "titles", None) or []) + list(settings.keywords or [])]
    heads = {phrase.split()[-1].lower() for phrase in phrases if phrase.split()}
    words = set()
    for head in heads:
        words.update(next((family for family in ROLE_FAMILIES if head in family), (head,)))
    return sorted(words)


def in_role(title: str, words: Sequence[str]) -> bool:
    from sites_bot.startup_jobs import _names

    return not words or any(_names(title or "", word) for word in words)


def days_since(stamp: str, today: Optional[datetime] = None) -> Optional[float]:
    """Whole days from an ISO date or time to today; None when it cannot be read."""
    try:
        day = datetime.fromisoformat(str(stamp or "")[:19])
    except ValueError:
        return None
    return max(0.0, float(((today or datetime.now()) - day).days))


def job_id(board: Board, opening: Opening) -> str:
    return "%s%s:%s:%s" % (ID_PREFIX, board.ats, board.token.lower(), opening.job_id)


@dataclass
class Reading:
    """What one board gave this run."""
    board: Board
    listed: List[Opening]
    kept: List[Opening]
    error: str = ""


def read(board: Board, settings: Settings, places: Sequence[str], words: Sequence[str], known: Iterable[str],
         fetch: Fetch = fetch_json) -> Reading:
    """One board's openings and the matches among them; a failure is kept as the reason, never raised."""
    from common import safe_mode

    try:
        listed = openings(board, fetch)
    except Exception as exc:  # noqa: BROAD_EXCEPT_OK - one board's failure costs that board only
        return Reading(board, [], [], why(exc))
    kept = [opening for opening in listed
            if opening.url and not safe_mode.blocked(settings, opening.url)
            and open_to(opening.location, opening.remote, places)
            and in_role(opening.title, words)]
    seen = set(known)
    budget = DETAILS_PER_BOARD
    for opening in kept:
        if opening.description or not opening.detail or job_id(board, opening) in seen:
            continue
        if budget <= 0:
            break
        budget -= 1
        try:
            describe(board, opening, fetch)
        except Exception as exc:  # noqa: BROAD_EXCEPT_OK - the job is still listed, scored on its title
            logger.debug("No description for %s at %s: %s", opening.title, board.name, why(exc))
        time.sleep(PAUSE_S)
    return Reading(board, listed, kept)


def rows(reading: Reading) -> List[Dict[str, Any]]:
    """The matches as Job list rows."""
    board = reading.board
    return [{"id": job_id(board, opening), "platform": PLATFORM, "ats": board.ats, "board": board.key,
             "title": opening.title, "company": board.company or opening.company or board.name,
             "location": opening.location, "posted": opening.posted, "url": opening.url,
             "description": opening.description[:DESCRIPTION_CHARS], "skills": []} for opening in reading.kept]


# ---------------------------------------------------------------------------
# The Job list
# ---------------------------------------------------------------------------


def _fresh(data: Dict[str, Any], now: datetime) -> bool:
    try:
        last = datetime.fromisoformat(str((data.get("boards") or {}).get("checked_at") or ""))
    except ValueError:
        return False
    return now - last < timedelta(hours=FRESH_HOURS) and not (data.get("boards") or {}).get("error")


def _closed(current: Dict[str, Any], reading: Reading) -> List[str]:
    """Jobs from a board read just now that it no longer lists: nobody acted on them, so they leave the list."""
    still = {job_id(reading.board, opening) for opening in reading.listed}
    return [identity for identity, job in current.get("jobs", {}).items()
            if job.get("platform") == PLATFORM and job.get("board") == reading.board.key and identity not in still
            and (job.get("state") or "new") == "new"]


def refresh(settings: Settings, profile: Any = None, client: Any = None, force: bool = True,
            fetch: Fetch = fetch_json, now: Optional[datetime] = None) -> Dict[str, Any]:
    """Read every board and put the matches on the Job list; the counts, also kept for the dashboard.

    force=False leaves a reading younger than FRESH_HOURS alone. One reading at a time: a second
    one waits, then finds the first one's result fresh.
    """
    from joblist import mail, score as score_module

    moment = now or datetime.now()
    with locked_file(path(settings)):
        if not force and _fresh(store.load(settings), moment):
            logger.info("Company boards were read less than %d hours ago; not read again", FRESH_HOURS)
            return {"skipped": True}
        boards, problems = read_boards(settings)
        for problem in problems:
            logger.warning("company_boards.txt %s", problem)
        places, words = home_places(profile, settings), role_words(profile, settings)
        known = set(store.load(settings).get("jobs", {}))
        logger.info("Reading %d company job board%s for %s (%s)", len(boards), "" if len(boards) == 1 else "s",
                    ", ".join(words) or "any role", ", ".join(places) or "remote and all-India openings")
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            readings = list(pool.map(lambda board: read(board, settings, places, words, known, fetch), boards))
        for reading in readings:
            logger.info("  %s (%s): %s", reading.board.name, reading.board.ats_name,
                        "not read: %s" % reading.error if reading.error
                        else "%d open, %d match%s" % (len(reading.listed), len(reading.kept),
                                                     "" if len(reading.kept) == 1 else "es"))
        failed = [{"name": r.board.name, "link": r.board.link, "why": r.error} for r in readings if r.error]
        status = {"checked_at": store._now(moment), "total": len(boards), "read": len(boards) - len(failed),
                  "failed": failed[:20], "listed": sum(len(r.listed) for r in readings),
                  "matched": sum(len(r.kept) for r in readings), "added": 0, "closed": 0,
                  "problems": problems[:5],
                  "error": "" if boards and len(failed) < len(boards) else
                           ("No company boards in %s." % FILE_NAME if not boards else "No company board could be read.")}

        def change(current: Dict[str, Any]) -> List[str]:
            gone: List[str] = []
            for reading in readings:
                # An empty answer may be a hiccup on their side: nothing is taken off for it.
                if not reading.error and reading.listed:
                    gone += _closed(current, reading)
            for identity in gone:
                del current["jobs"][identity]
            added: List[str] = []
            for reading in readings:
                added += store.merge(current, rows(reading), {"from": "%s job board" % reading.board.ats_name},
                                     moment, why="from %s's job board" % reading.board.name)
            status.update(added=len(added), closed=len(gone))
            current["boards"] = status
            return added

        added = store.save(settings, change)
    result = dict(status)
    if added and profile is not None:
        result["scored"] = mail.score_listed(settings, added, lambda jobs: score_module.score(profile, client, jobs))
    return result


def posts_for_bot(settings: Settings, today: Optional[datetime] = None) -> List[Any]:
    """The Job list's company-board jobs for the startup bot: new (not applied to, not "Not for me"),
    scoring MIN_SCORE or more (or not scored yet: the bot scores every job itself), and not on a
    site safe mode keeps closed. Their age is the days since the Job list first saw them."""
    from common import safe_mode
    from sites_bot.startup_jobs import StartupPost

    found = []
    for job in store.load(settings).get("jobs", {}).values():
        if job.get("platform") != PLATFORM or (job.get("state") or "new") != "new":
            continue
        url = str(job.get("url") or "")
        score = job.get("score")
        if not url.startswith("https://") or safe_mode.blocked(settings, url):
            continue
        if isinstance(score, (int, float)) and score < settings.min_score:
            continue
        text = "\n".join(part for part in (str(job.get("title") or ""), str(job.get("company") or ""),
                                           str(job.get("location") or ""), str(job.get("description") or "")) if part)
        posting = JobPosting(job_id=str(job.get("id")), url=url, title=str(job.get("title") or ""),
                             company=str(job.get("company") or ""), location=str(job.get("location") or ""),
                             description=text, tags=[str(skill) for skill in job.get("skills") or []],
                             posted_label=str(job.get("posted") or ""),
                             posted_days_ago=days_since(str(job.get("first_seen") or ""), today),
                             source="company:%s" % (job.get("ats") or "board"))
        found.append(StartupPost(job=posting, apply_url=url, text=text))
    return found


def after_apply(settings: Settings, identity: str, status: str) -> None:
    """Move a company-board job on the Job list once the startup bot is done with it: applied, or gone."""
    from common.models import ApplyStatus
    from sites_bot.external import GONE

    if not str(identity).startswith(ID_PREFIX):
        return
    if status in (ApplyStatus.APPLIED_EXTERNAL, ApplyStatus.ALREADY_APPLIED):
        state, reason = "applied", "the bot applied on the company's own site"
    elif status == GONE:
        state, reason = "skipped", "the company no longer lists it"
    else:
        return
    try:
        store.set_state(settings, identity, state, reason)
    except (KeyError, OSError, ValueError) as exc:
        logger.debug("Job list not updated for %s: %s", identity, exc)


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------


def add(settings: Settings, link: str, company: str = "", fetch: Fetch = fetch_json) -> Tuple[bool, str]:
    """Add a board after checking that it answers: (added, what happened)."""
    found = parse_link(link)
    if not found:
        return False, ("%s is not a job board link Idrjo can read. It reads Greenhouse, Lever, Ashby, Workable "
                       "and SmartRecruiters boards." % (link or "That"))
    board = Board(found[0], found[1], " ".join((company or "").split())[:80])
    with locked_file(path(settings)):
        if any(existing.key == board.key for existing in read_boards(settings)[0]):
            return False, "%s is already on the list." % board.link
    try:
        listed = openings(board, fetch)
    except Exception as exc:  # noqa: BROAD_EXCEPT_OK - said to the person, nothing is written
        return False, "%s (%s) was not added: %s." % (board.link, board.ats_name, why(exc))
    with locked_file(path(settings)):
        boards, _ = read_boards(settings)
        if any(existing.key == board.key for existing in boards):
            return False, "%s is already on the list." % board.link
        target = path(settings)
        text = target.read_text(encoding="utf-8")
        line = board.link + ("  " + board.company if board.company else "")
        atomic_write_text(target, text.rstrip("\n") + "\n" + line + "\n")
    return True, "Added %s (%s): %d opening%s listed now." % (board.name, board.ats_name, len(listed),
                                                            "" if len(listed) == 1 else "s")


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python3 -m joblist.boards", description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true", help="show the boards in company_boards.txt")
    parser.add_argument("--add", metavar="LINK", help="add a job board link after checking it answers")
    parser.add_argument("name", nargs="*", help="with --add: the company's name, if the link does not say it well")
    parser.add_argument("--env", metavar="PATH", help="path to a .env file")
    parser.add_argument("-v", "--verbose", action="store_true")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    from common import config, llm, profile as profile_module
    from common.run import EXIT_CONFIG, EXIT_FAILED, EXIT_OK, configure_logging, keep_log

    args = parse_args(argv)
    configure_logging(args.verbose)
    try:
        settings = config.load_settings(args.env)
    except Exception as exc:
        logger.error("Could not load settings: %s", exc)
        return EXIT_CONFIG
    if args.list:
        boards, problems = read_boards(settings)
        for board in boards:
            print("%-22s %-16s %s" % (board.name[:22], board.ats_name, board.link))
        for problem in problems:
            print("Not read: %s" % problem)
        print("%d board%s in %s" % (len(boards), "" if len(boards) == 1 else "s", path(settings)))
        return EXIT_OK
    if args.add:
        ok, said = add(settings, args.add, " ".join(args.name))
        (logger.info if ok else logger.error)(said)
        return EXIT_OK if ok else EXIT_CONFIG
    keep_log(settings, "company_boards")
    client = llm.build_client(settings)
    try:
        profile = profile_module.load_profile(settings)
    except Exception as exc:  # noqa: BROAD_EXCEPT_OK - the list still fills, matched on LOCATION and KEYWORDS
        logger.warning("No profile to match and score the jobs against (%s); using LOCATION and KEYWORDS only.", exc)
        profile = None
    result = refresh(settings, profile, client)
    logger.info("Company boards: %d of %d read, %d openings, %d match you, %d new on the Job list%s%s.",
                result["read"], result["total"], result["listed"], result["matched"], result["added"],
                " (%d scored)" % result["scored"] if result.get("scored") else "",
                ", %d closed and taken off" % result["closed"] if result.get("closed") else "")
    for failure in result["failed"]:
        logger.warning("  %s was not read: %s", failure["name"], failure["why"])
    if result["error"]:
        logger.error(result["error"])
        return EXIT_FAILED
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
