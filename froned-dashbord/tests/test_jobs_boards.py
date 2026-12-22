"""Company job boards on the Job list page: the jobs, the boards' last reading and the check button."""
import sqlite3

import pytest

from test_server import app, request, dashboard  # noqa: F401 - app is a fixture
from common.models import Settings
from joblist import store

BOARD_JOB = {"id": "company:greenhouse:acme:7001", "platform": "company", "ats": "greenhouse", "board": "greenhouse:acme",
             "title": "Flutter Developer", "company": "Acme", "location": "Gurugram, India", "posted": "2026-11-28",
             "url": "https://job-boards.greenhouse.io/acme/jobs/7001", "description": "Build the Acme app."}
READING = {"checked_at": "2026-12-03T09:00:00", "total": 18, "read": 17, "listed": 3400, "matched": 76, "added": 12,
           "closed": 2, "failed": [{"name": "Gone Co", "link": "https://jobs.lever.co/gone-co",
                                    "why": "no board by that name (HTTP 404)"}], "problems": [], "error": ""}


@pytest.fixture
def jobs(app, tmp_path, monkeypatch):
    db = tmp_path / "jobs.db"
    settings = Settings(data_dir=str(tmp_path / "inputs"), db_path=str(db))
    monkeypatch.setattr(dashboard.jobs_api, "_settings", lambda: settings)
    monkeypatch.setattr(dashboard.state, "database", lambda: db)

    def change(data):
        store.merge(data, [dict(BOARD_JOB)], {"from": "Greenhouse job board"})
        data["boards"] = dict(READING)

    store.save(settings, change)
    return app, settings, db


def test_board_jobs_say_where_they_came_from_and_the_last_reading_is_one_line(jobs):
    app, _, _ = jobs
    status, body = request(app, "GET", "/api/jobs")
    assert status == 200
    job = body["jobs"][0]
    assert (job["platform_name"], job["ats"], job["ats_name"]) == ("Company site", "greenhouse", "Greenhouse")
    assert job["description"] == "Build the Acme app." and "board" not in job and "history" not in job
    assert body["boards"] == {"checked_at": "2026-12-03T09:00:00", "total": 18, "read": 17, "matched": 76, "added": 12,
                              "failed": [{"name": "Gone Co", "why": "no board by that name (HTTP 404)"}], "error": ""}


def test_before_the_first_reading_the_boards_line_is_empty_not_an_error(app, tmp_path, monkeypatch):
    settings = Settings(data_dir=str(tmp_path / "inputs"), db_path=str(tmp_path / "jobs.db"))
    monkeypatch.setattr(dashboard.jobs_api, "_settings", lambda: settings)
    status, body = request(app, "GET", "/api/jobs")
    assert status == 200 and body["boards"]["checked_at"] == "" and body["boards"]["failed"] == []


def test_i_applied_on_a_board_job_counts_as_a_company_site_application(jobs):
    app, _, db = jobs
    status, body = request(app, "POST", "/api/jobs/applied", {"id": BOARD_JOB["id"]})
    assert status == 200 and body["recorded"] == "applied_external" and body["job"]["state"] == "applied"
    with sqlite3.connect(str(db)) as connection:
        quota = connection.execute("SELECT quota_consumed FROM applications WHERE job_id = ?",
                                   (BOARD_JOB["id"],)).fetchone()
    assert quota is not None and not quota[0]
    assert dashboard.state._board_of_job(BOARD_JOB["id"]) == "external"
    assert dashboard.state.source_parts("company:smartrecruiters") == ("external", "SmartRecruiters job boards")


def test_check_company_boards_now_runs_the_reader_even_in_safe_mode(monkeypatch):
    dashboard.register_actions()
    monkeypatch.setenv("SAFE_MODE", "true")
    command = dashboard.server.build("company_boards", {})
    assert command.argv[1:] == ("-m", "joblist.boards") and command.label == "Check company boards"
