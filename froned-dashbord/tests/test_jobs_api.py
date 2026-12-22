"""The Job list, profile drafts and safe-mode endpoints, on temporary files only."""
import json
import sqlite3

import pytest

from test_server import app, request, dashboard  # noqa: F401 - app is a fixture
from test_connections import USER, manager, service_module  # noqa: F401 - manager is a fixture
from common.ledger import Ledger
from common.models import Settings
from joblist import store

ROWS = [
    {"id": "120125001234", "platform": "naukri", "title": "AI Engineer", "company": "Acme",
     "url": "https://www.naukri.com/job-listings-ai-engineer-acme-120125001234"},
    {"id": "linkedin:3812345678", "platform": "linkedin", "title": "ML Engineer", "company": "Beta",
     "url": "https://www.linkedin.com/jobs/view/3812345678"},
    {"id": "mail:0123456789ab", "platform": "mail", "title": "Data Scientist", "company": "Gamma",
     "url": "https://gamma.example/jobs/1"},
]


@pytest.fixture
def jobs(app, tmp_path, monkeypatch):
    db = tmp_path / "jobs.db"
    settings = Settings(data_dir=str(tmp_path / "inputs"), db_path=str(db))
    monkeypatch.setattr(dashboard.jobs_api, "_settings", lambda: settings)
    monkeypatch.setattr(dashboard.state, "database", lambda: db)
    store.save(settings, lambda data: store.merge(data, [dict(row) for row in ROWS],
                                                  {"from": "alerts@naukri.com", "subject": "Jobs for you"}))
    return app, settings, db


def test_the_list_says_what_gmail_still_needs(jobs):
    app, _, _ = jobs
    status, body = request(app, "GET", "/api/jobs")
    assert status == 200
    assert body["counts"] == {"new": 3, "applied": 0, "skipped": 0}
    assert {job["id"]: job["platform_name"] for job in body["jobs"]} == {
        "120125001234": "Naukri", "linkedin:3812345678": "LinkedIn", "mail:0123456789ab": "Email"}
    assert body["gmail"]["ready"] is False and "COMPANY_SITE_EMAIL" in body["gmail"]["problem"]
    assert "history" not in body["jobs"][0] and body["safe_mode"] is False


def test_not_for_me_and_restore(jobs):
    app, settings, _ = jobs
    status, body = request(app, "POST", "/api/jobs/state", {"id": "linkedin:3812345678", "state": "skipped"})
    assert status == 200 and body["job"]["state"] == "skipped"
    assert request(app, "GET", "/api/jobs")[1]["counts"]["skipped"] == 1
    assert request(app, "POST", "/api/jobs/state", {"id": "linkedin:3812345678", "state": "new"})[1]["job"]["state"] == "new"
    assert request(app, "POST", "/api/jobs/state", {"id": "linkedin:3812345678", "state": "applied"})[0] == 400
    assert request(app, "POST", "/api/jobs/state", {"id": "nope", "state": "skipped"})[0] == 404
    assert request(app, "POST", "/api/jobs/state", {"id": "linkedin:3812345678", "state": "skipped"},
                   headers={"Origin": "https://evil.example"})[0] == 403
    assert store.load(settings)["jobs"]["linkedin:3812345678"]["state"] == "new"


@pytest.mark.parametrize("job_id,recorded", [("120125001234", "applied"), ("linkedin:3812345678", "applied_platform"),
                                             ("mail:0123456789ab", "applied_external")])
def test_i_applied_counts_once_in_the_ledger(jobs, job_id, recorded):
    app, settings, db = jobs
    status, body = request(app, "POST", "/api/jobs/applied", {"id": job_id})
    assert status == 200 and body["recorded"] == recorded and body["job"]["state"] == "applied"
    assert body["job"]["applied_at"]
    with Ledger(str(db)) as ledger:
        assert ledger.has_applied(job_id)
    assert request(app, "POST", "/api/jobs/applied", {"id": job_id})[1]["recorded"] == "already"
    with sqlite3.connect(str(db)) as connection:
        rows = connection.execute("SELECT status, detail, quota_consumed FROM applications WHERE job_id = ?",
                                  (job_id,)).fetchall()
        seen = connection.execute("SELECT title, company FROM jobs_seen WHERE job_id = ?", (job_id,)).fetchall()
    assert [(status, detail) for status, detail, _ in rows] == [(recorded, "Applied by hand (Job list)")]
    assert bool(rows[0][2]) == (recorded == "applied")
    assert seen == [next((row["title"], row["company"]) for row in ROWS if row["id"] == job_id)]


def test_drafts_are_served_once_written(jobs, tmp_path, monkeypatch):
    from drafts import profiles

    app, _, _ = jobs
    monkeypatch.setenv("IDRJO_USER_DIR", str(tmp_path / "user"))
    status, body = request(app, "GET", "/api/drafts")
    assert status == 200 and body["exists"] is False and body["limits"]["naukri"]["headline"] == 250
    target = profiles.path()
    target.parent.mkdir(parents=True)
    target.write_text(json.dumps({"made_at": "2026-12-01T10:00:00", "ai": True, "resume": "base.tex",
                                  "naukri": {"headline": "AI Engineer | RAG", "summary": "S", "key_skills": ["RAG"],
                                             "roles": [], "check": []},
                                  "linkedin": {"headline": "AI Engineer", "about": "A", "skills": ["RAG"],
                                               "roles": [], "check": ["Turn off Share with network"]}}),
                      encoding="utf-8")
    body = request(app, "GET", "/api/drafts")[1]
    assert body["exists"] is True and body["naukri"]["headline"] == "AI Engineer | RAG"
    assert body["linkedin"]["check"] == ["Turn off Share with network"]


def test_bot_crew_lists_what_safe_mode_leaves_to_you(app, monkeypatch):
    monkeypatch.setenv("SAFE_MODE", "true")
    body = request(app, "GET", "/api/bots")[1]
    assert body["safe_mode"] is True
    assert {"naukri", "linkedin_profile", "hirist_profile"} <= set(body["safe_mode_blocked"])
    # The LinkedIn writer's card only drafts; startups and company sites are never on the six sites.
    assert not {"linkedin", "startups", "external"} & set(body["safe_mode_blocked"])
    monkeypatch.setenv("SAFE_MODE", "false")
    body = request(app, "GET", "/api/bots")[1]
    assert body["safe_mode"] is False and body["safe_mode_blocked"] == []


def test_with_only_linkedin_closed_bot_crew_and_connections_leave_just_linkedin_to_you(app, manager, monkeypatch):
    monkeypatch.setenv("SAFE_MODE", "true")
    monkeypatch.setenv("SAFE_MODE_SITES", "linkedin")
    body = request(app, "GET", "/api/bots")[1]
    assert body["safe_mode"] is True and body["safe_mode_sites"] == ["LinkedIn"]
    assert body["safe_mode_blocked"] == ["linkedin_profile"]
    service, opened = manager
    data = service.list(USER, True, "main")
    assert data["safe_mode_sites"] == ["LinkedIn"]
    shut = {row["id"] for row in data["connections"] if row.get("safe_mode_blocked")}
    assert shut <= {"linkedin", "google"} and not shut & {"naukri", "hirist", "instahyre", "cutshort", "wellfound"}
    for provider in ("linkedin", "google"):
        with pytest.raises(service_module.ConnectionError) as caught:
            service.action(USER, True, provider, "open", {})
        assert caught.value.status == 403
    assert opened == []


def test_the_dashboards_own_bots_are_refused_and_the_new_actions_exist(monkeypatch):
    dashboard.register_actions()
    monkeypatch.setenv("SAFE_MODE", "true")
    for action, options in [("boards", {"board": "hirist"}), ("linkedin_profile", {}),
                            ("cold_email", {"scan_naukri": True}), ("profile_install", {}), ("linkedin_install", {})]:
        with pytest.raises(ValueError, match="Safe mode is on"):
            dashboard.server.build(action, options)
    assert dashboard.server.build("joblist", {}).argv[1:] == ("-m", "joblist")
    assert dashboard.server.build("drafts", {}).argv[1:] == ("-m", "drafts")


def test_connections_close_the_six_sites_and_google_but_a_window_can_still_close(manager, monkeypatch):
    service, opened = manager
    monkeypatch.setenv("SAFE_MODE", "true")
    data = service.list(USER, True, "main")
    assert data["safe_mode"] is True and data["connections"]
    for row in data["connections"]:
        if row["id"] in ("google", "naukri", "linkedin", "hirist", "instahyre", "cutshort", "wellfound"):
            assert row["safe_mode_blocked"] and not row["can_open"] and not row["can_check"]
    for operation in ("open", "check", "switch", "disconnect"):
        with pytest.raises(service_module.ConnectionError) as caught:
            service.action(USER, True, "naukri", operation, {})
        assert caught.value.status == 403
    assert opened == []
    monkeypatch.setenv("SAFE_MODE", "false")
    assert service.list(USER, True, "main")["safe_mode"] is False
