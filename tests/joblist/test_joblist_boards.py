"""Company job boards (joblist.boards): read offline from fixtures shaped like each system's public feed.

No test here reaches the network: every feed is a fixture handed to the reader in place of fetch_json.
"""

import copy
import importlib.util
import sys
from datetime import datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError

import pytest

from common.models import ApplyStatus, Settings
from joblist import boards, store
from sites_bot.external import GONE

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 3, 9, 0, 0)

GREENHOUSE = {"jobs": [
    {"id": 7001, "title": "Software Engineer, Atlas", "company_name": "MongoDB",
     "absolute_url": "https://www.mongodb.com/careers/job/?gh_jid=7001",
     "location": {"name": "Gurugram, India"}, "first_published": "2026-11-20T10:00:00-05:00"},
    {"id": 7002, "title": "Account Executive", "absolute_url": "https://job-boards.greenhouse.io/mongodb/jobs/7002",
     "location": {"name": "Gurugram, India"}},
    {"id": 7003, "title": "Backend Engineer", "absolute_url": "https://job-boards.greenhouse.io/mongodb/jobs/7003",
     "location": {"name": "Dublin, Ireland"}},
    {"id": 7004, "title": "Flutter Developer", "absolute_url": "https://job-boards.greenhouse.io/mongodb/jobs/7004",
     "location": {"name": "Remote - India"}, "updated_at": "2026-11-29T09:00:00Z"},
]}
GREENHOUSE_7001 = {"id": 7001, "content": "&lt;p&gt;Build &lt;strong&gt;Atlas&lt;/strong&gt; services.&lt;/p&gt;"}
LEVER = [
    {"id": "a1b2", "text": "Flutter Developer", "hostedUrl": "https://jobs.lever.co/paytm/a1b2",
     "applyUrl": "https://jobs.lever.co/paytm/a1b2/apply",
     "categories": {"location": "Noida", "allLocations": ["Noida", "Gurugram"]}, "country": "IN",
     "workplaceType": "onsite", "createdAt": 1795845600000, "descriptionPlain": "Build the Paytm app.",
     "lists": [{"text": "What you will do", "content": "<li>Ship features</li>"}], "additionalPlain": ""},
    {"id": "c3d4", "text": "Android Engineer", "hostedUrl": "https://jobs.lever.co/paytm/c3d4",
     "categories": {"location": "Bengaluru"}, "country": "IN", "workplaceType": "hybrid"},
    {"id": "e5f6", "text": "iOS Developer", "applyUrl": "https://www.linkedin.com/jobs/view/42",
     "categories": {"location": "Gurugram"}, "country": "IN"},
]
ASHBY = {"jobs": [
    {"id": "f00d", "title": "Full Stack Engineer", "location": "Bengaluru", "secondaryLocations": [{"location": "Gurugram"}],
     "isRemote": False, "workplaceType": "OnSite", "publishedAt": "2026-11-25T08:00:00.000+00:00", "isListed": True,
     "applyUrl": "https://jobs.ashbyhq.com/sarvam/f00d/application", "jobUrl": "https://jobs.ashbyhq.com/sarvam/f00d",
     "descriptionPlain": "Build Sarvam's apps.", "address": {"postalAddress": {"addressCountry": "India"}}},
    {"id": "beef", "title": "Software Engineer", "location": "Gurugram", "isListed": False,
     "applyUrl": "https://jobs.ashbyhq.com/sarvam/beef/application"},
    {"id": "cafe", "title": "Backend Engineer", "location": "San Francisco", "isRemote": True,
     "applyUrl": "https://jobs.ashbyhq.com/sarvam/cafe/application"},
]}
WORKABLE = {"name": "apna", "jobs": [
    {"shortcode": "AB12CD", "title": "Mobile Application Developer",
     "application_url": "https://apply.workable.com/j/AB12CD/apply", "url": "https://apply.workable.com/j/AB12CD",
     "published_on": "2026-11-30", "telecommuting": False, "city": "Gurugram", "state": "Haryana", "country": "India",
     "locations": [{"city": "Gurugram", "region": "Haryana", "country": "India", "hidden": False},
                   {"city": "Mumbai", "region": "Maharashtra", "country": "India", "hidden": True}],
     "description": "<p>Build the apna app.</p>"},
]}
SMARTRECRUITERS = {"totalFound": 1, "content": [
    {"id": "744000012345", "name": "Software Engineer II", "releasedDate": "2026-11-29T05:00:00.000Z",
     "location": {"city": "Gurugram", "region": "Haryana", "country": "in", "remote": False,
                  "fullLocation": "Gurugram, Haryana, India"},
     "ref": "https://api.smartrecruiters.com/v1/companies/Freshworks/postings/744000012345",
     "company": {"name": "Freshworks"}}]}
SMARTRECRUITERS_JOB = {
    "postingUrl": "https://jobs.smartrecruiters.com/Freshworks/744000012345-software-engineer-ii",
    "jobAd": {"sections": {"jobDescription": {"text": "<p>Build Freshdesk.</p>"},
                           "qualifications": {"text": "<ul><li>Python</li></ul>"}}}}

FEEDS = {
    "https://boards-api.greenhouse.io/v1/boards/mongodb/jobs": GREENHOUSE,
    "https://boards-api.greenhouse.io/v1/boards/mongodb/jobs/7001": GREENHOUSE_7001,
    "https://api.lever.co/v0/postings/paytm?mode=json": LEVER,
    "https://api.ashbyhq.com/posting-api/job-board/sarvam": ASHBY,
    "https://apply.workable.com/api/v1/widget/accounts/apna?details=true": WORKABLE,
    "https://api.smartrecruiters.com/v1/companies/Freshworks/postings?limit=100&country=in": SMARTRECRUITERS,
    "https://api.smartrecruiters.com/v1/companies/Freshworks/postings/744000012345": SMARTRECRUITERS_JOB,
}
BOARDS_FILE = """\
# test boards
https://job-boards.greenhouse.io/mongodb   MongoDB
https://jobs.lever.co/paytm                Paytm
https://jobs.ashbyhq.com/sarvam            Sarvam AI
https://apply.workable.com/apna/
https://careers.smartrecruiters.com/Freshworks  Freshworks
https://jobs.lever.co/gone-co              Gone Co
# https://jobs.lever.co/meesho             Meesho
"""


class Feeds:
    """fetch_json's stand-in: the fixture for a known address, HTTP 404 for any other."""

    def __init__(self, answers):
        self.answers, self.asked = dict(answers), []

    def __call__(self, url):
        self.asked.append(url)
        if url not in self.answers:
            raise HTTPError(url, 404, "Not Found", {}, None)
        return copy.deepcopy(self.answers[url])


@pytest.fixture(autouse=True)
def _no_pause(monkeypatch):
    monkeypatch.setattr(boards, "PAUSE_S", 0)


def _settings(tmp_path, **extra):
    values = dict(data_dir=str(tmp_path), location="Gurugram", keywords=["Senior Flutter Developer"], min_score=65.0)
    values.update(extra)
    return Settings(**values)


# ---------------------------------------------------------------------------
# The board list
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("link,expected", [
    ("https://job-boards.greenhouse.io/mongodb", ("greenhouse", "mongodb")),
    ("boards.greenhouse.io/agoda/jobs/4401", ("greenhouse", "agoda")),
    ("https://boards.greenhouse.io/embed/job_board?for=twilio", ("greenhouse", "twilio")),
    ("https://job-boards.eu.greenhouse.io/celonis", ("greenhouse", "celonis")),
    ("https://boards-api.greenhouse.io/v1/boards/gitlab/jobs", ("greenhouse", "gitlab")),
    ("https://jobs.lever.co/paytm/a1b2/apply", ("lever", "paytm")),
    ("https://api.lever.co/v0/postings/paytm?mode=json", ("lever", "paytm")),
    ("https://jobs.ashbyhq.com/sarvam", ("ashby", "sarvam")),
    ("https://api.ashbyhq.com/posting-api/job-board/plane", ("ashby", "plane")),
    ("https://apply.workable.com/apna/", ("workable", "apna")),
    ("https://apna.workable.com", ("workable", "apna")),
    ("https://careers.smartrecruiters.com/Freshworks", ("smartrecruiters", "Freshworks")),
    ("https://jobs.smartrecruiters.com/BoschGroup/744000012345", ("smartrecruiters", "BoschGroup")),
    ("https://api.smartrecruiters.com/v1/companies/Experian/postings", ("smartrecruiters", "Experian")),
    ("Lever:cred", ("lever", "cred")),
    ("https://apply.workable.com/j/AB12CD", None),
    ("https://www.linkedin.com/jobs/view/42", None),
    ("https://careers.example.com/jobs", None),
    ("https://jobs.lever.co/", None),
    ("greenhouse:../etc", None),
    ("", None),
])
def test_board_links_are_read_from_whatever_page_they_were_copied(link, expected):
    assert boards.parse_link(link) == expected


def test_the_file_starts_from_the_starter_list_and_says_which_lines_it_cannot_read(tmp_path):
    settings = _settings(tmp_path)
    assert boards.configured(settings) and not boards.path(settings).exists()
    found, problems = boards.read_boards(settings)
    text = boards.path(settings).read_text()
    assert len(found) == len(boards.STARTER) and problems == []
    assert found[0] == boards.Board("greenhouse", "mongodb", "MongoDB")
    assert "# https://jobs.lever.co/meesho" in text  # turned off, not read
    assert all(board.ats != "smartrecruiters" for board in found)
    boards.path(settings).write_text("https://jobs.lever.co/Acme  Acme Corp   # good one\nlever:acme\n"
                                     "https://www.linkedin.com/company/acme\n\n# all done\n")
    found, problems = boards.read_boards(settings)
    assert found == [boards.Board("lever", "Acme", "Acme Corp")]
    assert problems == ["line 3: https://www.linkedin.com/company/acme is not a job board link Idrjo can read"]
    assert found[0].key == "lever:acme" and found[0].feed == "https://api.lever.co/v0/postings/Acme?mode=json"
    boards.path(settings).write_text("# https://jobs.lever.co/acme\n")
    assert not boards.configured(settings)


# ---------------------------------------------------------------------------
# Reading each board system
# ---------------------------------------------------------------------------


def test_greenhouse_jobs_point_at_greenhouses_own_page_and_get_their_text_from_the_job(tmp_path):
    board = boards.Board("greenhouse", "mongodb", "MongoDB")
    found = boards.openings(board, Feeds(FEEDS))
    assert [o.job_id for o in found] == ["7001", "7002", "7003", "7004"]
    first, remote = found[0], found[3]
    assert first.url == "https://job-boards.greenhouse.io/mongodb/jobs/7001"  # not the company's own wrapper page
    assert (first.location, first.remote, first.posted, first.company) == ("Gurugram, India", False, "2026-11-20", "MongoDB")
    assert first.description == "" and first.detail == "https://boards-api.greenhouse.io/v1/boards/mongodb/jobs/7001"
    assert (remote.remote, remote.posted) == (True, "2026-11-29")
    boards.describe(board, first, Feeds(FEEDS))
    assert first.description == "Build Atlas services."


def test_lever_ashby_and_workable_send_the_whole_posting_in_the_list():
    lever = boards.openings(boards.Board("lever", "paytm"), Feeds(FEEDS))
    assert [(o.job_id, o.url, o.location) for o in lever] == [
        ("a1b2", "https://jobs.lever.co/paytm/a1b2/apply", "Noida; Gurugram; India"),
        ("c3d4", "https://jobs.lever.co/paytm/c3d4/apply", "Bengaluru; India"),
        ("e5f6", "https://www.linkedin.com/jobs/view/42", "Gurugram; India")]
    assert lever[0].posted == "2026-11-28" and "Build the Paytm app." in lever[0].description
    assert "What you will do" in lever[0].description and "Ship features" in lever[0].description

    ashby = boards.openings(boards.Board("ashby", "sarvam"), Feeds(FEEDS))
    assert [o.job_id for o in ashby] == ["f00d", "cafe"]  # an unlisted posting is not an opening
    assert (ashby[0].location, ashby[0].url, ashby[0].posted) == (
        "Bengaluru; Gurugram; India", "https://jobs.ashbyhq.com/sarvam/f00d/application", "2026-11-25")
    assert ashby[0].description == "Build Sarvam's apps." and ashby[1].remote

    workable = boards.openings(boards.Board("workable", "apna"), Feeds(FEEDS))
    assert [(o.job_id, o.location, o.url, o.company, o.description) for o in workable] == [
        ("AB12CD", "Gurugram, Haryana, India", "https://apply.workable.com/j/AB12CD/apply", "apna", "Build the apna app.")]


def test_smartrecruiters_pages_through_india_and_takes_the_postings_own_page():
    board = boards.Board("smartrecruiters", "Freshworks")
    found = boards.openings(board, Feeds(FEEDS))
    assert [(o.job_id, o.location, o.posted, o.company) for o in found] == [
        ("744000012345", "Gurugram, Haryana, India", "2026-11-29", "Freshworks")]
    boards.describe(board, found[0], Feeds(FEEDS))
    assert found[0].url == SMARTRECRUITERS_JOB["postingUrl"]
    assert "Build Freshdesk." in found[0].description and "Python" in found[0].description

    def page(number, total=3):
        job = copy.deepcopy(SMARTRECRUITERS["content"][0])
        job["id"] = str(number)
        return {"totalFound": total, "content": [job]}

    feeds = Feeds({board.feed: page(1), board.feed + "&offset=100": page(2), board.feed + "&offset=200": page(3)})
    assert [o.job_id for o in boards.openings(board, feeds)] == ["1", "2", "3"]
    assert len(feeds.asked) == boards.SMARTRECRUITERS_PAGES


def test_a_board_that_fails_is_noted_with_the_reason_and_costs_only_itself(tmp_path):
    settings = _settings(tmp_path)
    reading = boards.read(boards.Board("lever", "gone-co", "Gone Co"), settings, ["gurugram"], ["developer"], set(),
                          Feeds({}))
    assert (reading.listed, reading.kept, reading.error) == ([], [], "no board by that name (HTTP 404)")

    def broken(url):
        raise ValueError("Expecting value: line 1 column 1")

    assert boards.read(boards.Board("ashby", "x"), settings, [], [], set(), broken).error.startswith(
        "the board did not send a job list")


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------


def test_your_places_are_your_whole_area_and_your_roles_their_family(tmp_path):
    settings = _settings(tmp_path, keywords=["Senior Flutter Developer", "GenAI Application Developer"])
    places = boards.home_places(None, settings)
    assert {"gurugram", "gurgaon", "noida", "new delhi", "delhi ncr"} <= set(places) and "bengaluru" not in places
    words = boards.role_words(None, settings)
    assert {"developer", "engineer", "sde"} <= set(words) and "manager" not in words
    assert boards.in_role("Software Engineer II", words) and boards.in_role("SDE-2 (Android)", words)
    assert not boards.in_role("Account Executive", words) and not boards.in_role("Sales Engineering Manager", ["designer"])


@pytest.mark.parametrize("location,remote,expected", [
    ("Gurugram, Haryana, India", False, True),
    ("Gurgaon", False, True),
    ("Noida; Gurugram; India", False, True),
    ("India", False, True),                  # anywhere in India: the board names no city
    ("Remote - India", True, True),
    ("Remote (APAC)", True, True),
    ("Remote", True, False),                 # remote, but not said to be open to India
    ("Bengaluru; India", False, False),
    ("Bengaluru, India (Hybrid)", False, False),
    ("Remote - Bengaluru, India", True, True),  # remote within India
    ("San Francisco", True, False),
    ("Dublin, Ireland", False, False),
])
def test_an_opening_matches_in_your_area_all_india_or_remote_for_india(location, remote, expected):
    places = boards.home_places(None, Settings(location="Gurugram"))
    assert boards.open_to(location, remote, places) is expected


# ---------------------------------------------------------------------------
# The Job list
# ---------------------------------------------------------------------------


def test_matches_go_on_the_job_list_once_and_keep_what_you_did_with_them(tmp_path):
    settings = _settings(tmp_path, safe_mode=True, safe_mode_sites="linkedin")
    boards.path(settings).write_text(BOARDS_FILE)
    feeds = Feeds(FEEDS)
    result = boards.refresh(settings, fetch=feeds, now=NOW)
    assert {key: result[key] for key in ("total", "read", "listed", "matched", "added", "closed", "error")} == {
        "total": 6, "read": 5, "listed": 11, "matched": 6, "added": 6, "closed": 0, "error": ""}
    assert result["failed"] == [{"name": "Gone Co", "link": "https://jobs.lever.co/gone-co",
                                 "why": "no board by that name (HTTP 404)"}]
    data = store.load(settings)
    assert sorted(data["jobs"]) == ["company:ashby:sarvam:f00d", "company:greenhouse:mongodb:7001",
                                    "company:greenhouse:mongodb:7004", "company:lever:paytm:a1b2",
                                    "company:smartrecruiters:freshworks:744000012345", "company:workable:apna:AB12CD"]
    atlas = data["jobs"]["company:greenhouse:mongodb:7001"]
    assert (atlas["platform"], atlas["ats"], atlas["board"], atlas["company"]) == (
        "company", "greenhouse", "greenhouse:mongodb", "MongoDB")
    assert atlas["description"] == "Build Atlas services." and atlas["state"] == "new"
    assert atlas["mail"]["from"] == "Greenhouse job board" and atlas["history"][0]["why"] == "from MongoDB's job board"
    assert data["jobs"]["company:workable:apna:AB12CD"]["company"] == "apna"
    assert data["jobs"]["company:smartrecruiters:freshworks:744000012345"]["url"] == SMARTRECRUITERS_JOB["postingUrl"]
    assert data["boards"]["read"] == 5 and data["boards"]["checked_at"] == "2026-12-03T09:00:00"
    # The iOS role applies on LinkedIn, which safe mode keeps closed: it is not listed at all.
    assert not any("e5f6" in identity for identity in data["jobs"])

    store.set_state(settings, "company:greenhouse:mongodb:7001", "skipped", "not for me")
    store.set_state(settings, "company:lever:paytm:a1b2", "applied", "applied")
    later = copy.deepcopy(FEEDS)
    later["https://boards-api.greenhouse.io/v1/boards/mongodb/jobs"]["jobs"] = [
        GREENHOUSE["jobs"][0], {"id": 7005, "title": "Senior Software Engineer", "location": {"name": "Noida"},
                                "absolute_url": "https://job-boards.greenhouse.io/mongodb/jobs/7005"}]
    later["https://apply.workable.com/api/v1/widget/accounts/apna?details=true"]["jobs"] = []  # a hiccup on their side
    feeds = Feeds(later)
    result = boards.refresh(settings, fetch=feeds, now=NOW + timedelta(hours=8))
    assert (result["added"], result["closed"]) == (1, 1)
    jobs = store.load(settings)["jobs"]
    assert "company:greenhouse:mongodb:7004" not in jobs  # no longer listed and nobody acted on it
    assert jobs["company:greenhouse:mongodb:7001"]["state"] == "skipped"
    assert jobs["company:lever:paytm:a1b2"]["state"] == "applied"
    assert "company:workable:apna:AB12CD" in jobs  # an empty answer takes nothing off
    assert "company:greenhouse:mongodb:7005" in jobs and len(jobs) == 6
    # A job already on the list is not read again for its text.
    assert "https://boards-api.greenhouse.io/v1/boards/mongodb/jobs/7001" not in feeds.asked


def test_a_fresh_reading_is_not_repeated_but_a_stale_or_failed_one_is(tmp_path):
    settings = _settings(tmp_path)
    boards.path(settings).write_text("https://jobs.lever.co/paytm  Paytm\n")
    listed = boards.refresh(settings, fetch=Feeds(FEEDS), now=NOW)["added"]
    feeds = Feeds(FEEDS)
    assert boards.refresh(settings, force=False, fetch=feeds, now=NOW + timedelta(hours=1)) == {"skipped": True}
    assert feeds.asked == []
    assert boards.refresh(settings, force=False, fetch=feeds, now=NOW + timedelta(hours=7))["read"] == 1
    failing = Feeds({})
    assert boards.refresh(settings, fetch=failing, now=NOW + timedelta(hours=8))["error"] == "No company board could be read."
    assert not boards.refresh(settings, force=False, fetch=Feeds(FEEDS), now=NOW + timedelta(hours=9)).get("skipped")
    assert listed and len(store.load(settings)["jobs"]) == listed  # a board that failed takes nothing off the list


def _listed(settings, now=NOW):
    rows = [
        {"id": "company:greenhouse:acme:1", "title": "Flutter Developer", "url": "https://job-boards.greenhouse.io/acme/jobs/1",
         "description": "Build apps."},
        {"id": "company:greenhouse:acme:2", "title": "Backend Engineer", "url": "https://job-boards.greenhouse.io/acme/jobs/2"},
        {"id": "company:lever:beta:3", "title": "SDE", "url": "https://jobs.lever.co/beta/3/apply", "ats": "lever"},
        {"id": "company:lever:beta:4", "title": "SDE II", "url": "https://jobs.lever.co/beta/4/apply", "ats": "lever"},
        {"id": "company:lever:beta:5", "title": "SDE III", "url": "https://jobs.lever.co/beta/5/apply", "ats": "lever"},
        {"id": "company:ashby:delta:6", "title": "Developer", "url": "http://jobs.ashbyhq.com/delta/6", "ats": "ashby"},
        {"id": "company:ashby:delta:7", "title": "Mobile Developer", "url": "https://www.linkedin.com/jobs/view/7",
         "ats": "ashby"},
    ]
    for row in rows:
        row.update(platform="company", company=row["id"].split(":")[2].capitalize(), location="Gurugram",
                   ats=row.get("ats", "greenhouse"))
    rows.append({"id": "mail:abc", "platform": "mail", "title": "Engineer", "company": "Gamma",
                 "url": "https://gamma.example/jobs/1"})
    store.save(settings, lambda data: store.merge(data, rows, {}, now))
    store.save(settings, lambda data: store.set_scores(data, {"company:greenhouse:acme:1": {"score": 80},
                                                              "company:greenhouse:acme:2": {"score": 40}}))
    store.set_state(settings, "company:lever:beta:4", "skipped", "not for me")
    store.set_state(settings, "company:lever:beta:5", "applied", "applied")


def test_the_bot_gets_new_matches_scoring_min_score_or_not_scored_yet(tmp_path):
    settings = _settings(tmp_path, safe_mode=True, safe_mode_sites="linkedin")
    _listed(settings)
    posts = boards.posts_for_bot(settings, today=NOW + timedelta(days=3))
    assert [post.job.job_id for post in posts] == ["company:greenhouse:acme:1", "company:lever:beta:3"]
    first = posts[0]
    assert first.apply_url == first.job.url == "https://job-boards.greenhouse.io/acme/jobs/1"
    assert first.job.source == "company:greenhouse" and first.job.posted_days_ago == 3.0
    assert "Build apps." in first.text and first.job.description == first.text and not first.hiring_email


def test_the_list_shows_what_the_bot_did_with_a_job(tmp_path):
    settings = _settings(tmp_path, safe_mode=True, safe_mode_sites="linkedin")
    _listed(settings)
    boards.after_apply(settings, "company:greenhouse:acme:1", ApplyStatus.APPLIED_EXTERNAL)
    boards.after_apply(settings, "company:lever:beta:3", GONE)
    boards.after_apply(settings, "company:greenhouse:acme:2", ApplyStatus.EXTERNAL_MANUAL)
    boards.after_apply(settings, "mail:abc", ApplyStatus.APPLIED_EXTERNAL)
    boards.after_apply(settings, "company:greenhouse:acme:404", ApplyStatus.APPLIED_EXTERNAL)  # not listed: no error
    jobs = store.load(settings)["jobs"]
    applied = jobs["company:greenhouse:acme:1"]
    assert applied["state"] == "applied" and applied["applied_at"]
    assert applied["history"][-1]["why"] == "the bot applied on the company's own site"
    assert jobs["company:lever:beta:3"]["state"] == "skipped"
    assert jobs["company:greenhouse:acme:2"]["state"] == "new" and jobs["mail:abc"]["state"] == "new"
    assert boards.posts_for_bot(settings) == []  # applied, gone, below MIN_SCORE, not for me


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------


def test_a_board_is_added_only_once_and_only_when_it_answers(tmp_path):
    settings = _settings(tmp_path)
    feeds = Feeds({"https://api.lever.co/v0/postings/acme?mode=json": LEVER})
    ok, said = boards.add(settings, "https://jobs.lever.co/acme/123", "Acme  Corp", fetch=feeds)
    assert ok and said == "Added Acme Corp (Lever): 3 openings listed now."
    assert boards.path(settings).read_text().endswith("\nhttps://jobs.lever.co/acme  Acme Corp\n")
    assert boards.Board("lever", "acme", "Acme Corp") in boards.read_boards(settings)[0]
    assert boards.add(settings, "lever:ACME", fetch=feeds) == (False, "https://jobs.lever.co/ACME is already on the list.")
    before = boards.path(settings).read_text()
    ok, said = boards.add(settings, "https://jobs.ashbyhq.com/nobody", fetch=feeds)
    assert not ok and said.endswith("was not added: no board by that name (HTTP 404).")
    ok, said = boards.add(settings, "https://www.linkedin.com/company/acme", fetch=feeds)
    assert not ok and "is not a job board link" in said
    assert boards.path(settings).read_text() == before


def test_the_command_lists_adds_and_reports_a_failed_reading(tmp_path, monkeypatch, capsys):
    from common import config, llm, profile, run

    settings = _settings(tmp_path)
    monkeypatch.setattr(config, "load_settings", lambda env=None: settings)
    assert boards.main(["--list"]) == run.EXIT_OK
    assert "MongoDB" in capsys.readouterr().out
    monkeypatch.setattr(boards, "openings", lambda board, fetch=None: [])
    assert boards.main(["--add", "https://jobs.ashbyhq.com/acme", "Acme"]) == run.EXIT_OK
    assert boards.main(["--add", "https://example.com/careers"]) == run.EXIT_CONFIG

    seen = []
    monkeypatch.setattr(run, "keep_log", lambda *a, **k: None)
    monkeypatch.setattr(llm, "build_client", lambda s: None)
    monkeypatch.setattr(profile, "load_profile", lambda s: (_ for _ in ()).throw(FileNotFoundError("no profile")))
    status = {"read": 1, "total": 2, "listed": 3, "matched": 1, "added": 1, "closed": 0,
              "failed": [{"name": "Gone Co", "why": "no board by that name (HTTP 404)"}], "error": ""}
    monkeypatch.setattr(boards, "refresh", lambda s, p, c: seen.append(p) or dict(status))
    assert boards.main([]) == run.EXIT_OK and seen == [None]
    status["error"] = "No company board could be read."
    assert boards.main([]) == run.EXIT_FAILED


# ---------------------------------------------------------------------------
# One stage, one name everywhere
# ---------------------------------------------------------------------------


def test_the_stage_has_the_same_name_in_every_list_and_one_reader_at_a_time():
    from web.runner import STAGES, conflicts, resources_for
    from web.state import Command

    spec = importlib.util.spec_from_file_location("dashboard_commands_for_boards", ROOT / "froned-dashbord" / "commands.py")
    commands = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(commands)
    assert "boards:company" in STAGES and set(commands.STAGES) == set(STAGES) and "boards" in commands.GROUPS
    views = ROOT / "froned-dashbord" / "app" / "js" / "views"
    assert "['boards:company','Company boards']" in (views / "automations.js").read_text()
    assert "['boards', 'Company boards']" in (views / "flows.js").read_text()

    def resources(action, *args):
        return resources_for(Command(action, (sys.executable, *args)), action)

    stage = resources("pipeline", "-m", "pipeline", "continue", "--only", "boards")
    button = resources("company_boards", "-m", "joblist.boards")
    assert "stage:boards:company" in stage and not any(item.startswith("browser:") for item in stage)
    assert conflicts(stage, button) and not conflicts(button, resources("joblist", "-m", "joblist"))
