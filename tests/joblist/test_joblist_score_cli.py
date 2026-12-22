"""Scores on the Job list, jobs added from elsewhere, the last check, and python3 -m joblist."""
import json
import logging
from datetime import datetime

from common.models import Profile, Settings
from joblist import cli, mail, score, store

NOW = datetime(2026, 12, 1, 9, 30)
PROFILE = Profile(full_name="T", total_experience_years=3, titles=["AI Engineer"],
                  skills=["Python", "RAG", "LLM evaluation"], preferred_locations=["Gurugram"])


def _settings(tmp_path, **kw):
    return Settings(data_dir=str(tmp_path / "inputs"), **kw)


def _jobs():
    return [{"id": "linkedin:3812345678", "title": "AI Engineer", "company": "Acme", "location": "Gurugram",
             "experience": "2-5 Yrs", "skills": ["Python", "RAG"], "url": "https://www.linkedin.com/jobs/view/3812345678",
             "platform": "linkedin"},
            {"id": "120125001234", "title": "Java Developer", "company": "Beta", "location": "Pune",
             "experience": "8-12 Yrs", "skills": ["Java", "Spring"], "platform": "naukri"}]


class _Client:
    def __init__(self, answer):
        self.answer = answer
        self.settings = Settings()

    def available(self):
        return True

    def complete_json(self, prompt, schema_hint=""):
        return self.answer


def test_without_a_model_every_job_gets_a_keyword_score():
    found = score.score(PROFILE, None, _jobs())
    assert set(found) == {"linkedin:3812345678", "120125001234"}
    assert all(0 <= entry["score"] <= 100 and entry["why"] for entry in found.values())
    assert found["linkedin:3812345678"]["score"] > found["120125001234"]["score"]


def test_the_models_score_is_blended_with_the_keyword_score():
    answer = {"jobs": [{"job_id": "linkedin:3812345678", "score": 90, "verdict": "strong",
                        "reasons": ["RAG work matches"], "gaps": ["Kubernetes"]},
                       {"job_id": "120125001234", "score": 10, "verdict": "weak", "reasons": ["Java stack"],
                        "gaps": ["8+ years of Java"]}]}
    keyword = score.score(PROFILE, None, _jobs())
    found = score.score(PROFILE, _Client(answer), _jobs())
    good = found["linkedin:3812345678"]
    # The keyword score is saved rounded, so the blend can differ from it by one point.
    assert abs(good["score"] - (0.4 * keyword["linkedin:3812345678"]["score"] + 0.6 * 90)) <= 1
    assert good["why"] == "RAG work matches" and good["gaps"] == ["Kubernetes"]
    assert found["120125001234"]["gaps"] == ["8+ years of Java"]


def test_scores_are_saved_onto_the_listed_jobs(tmp_path):
    settings = _settings(tmp_path)
    store.save(settings, lambda data: store.merge(data, _jobs(), {"from": "jobs@linkedin.com"}, NOW))
    saved = mail.score_listed(settings, ["linkedin:3812345678"],
                              lambda jobs: {job["id"]: {"score": 77, "why": "fits", "gaps": ["Go"]} for job in jobs})
    assert saved == 1
    jobs = store.load(settings)["jobs"]
    assert (jobs["linkedin:3812345678"]["score"], jobs["linkedin:3812345678"]["why"]) == (77, "fits")
    assert jobs["120125001234"]["score"] is None


def test_a_failed_score_leaves_the_jobs_listed_unscored(tmp_path):
    settings = _settings(tmp_path)
    store.save(settings, lambda data: store.merge(data, _jobs(), {}, NOW))

    def broken(jobs):
        raise RuntimeError("model down")

    assert mail.score_listed(settings, ["120125001234"], broken) == 0
    assert store.load(settings)["jobs"]["120125001234"]["score"] is None


def test_jobs_found_elsewhere_are_listed_once_with_where_they_came_from(tmp_path):
    settings = _settings(tmp_path)
    rows = [{"title": "Founding Engineer", "company": "Zed", "url": "https://wellfound.com/jobs/2345678-founding-engineer",
             "platform": "wellfound"}]
    added = mail.add_found(settings, [dict(row) for row in rows], "Startup jobs (YC / HN)", "a startup post", NOW)
    assert added == ["wellfound:2345678"]
    assert mail.add_found(settings, [dict(row) for row in rows], "Startup jobs (YC / HN)", "a startup post", NOW) == []
    job = store.load(settings)["jobs"]["wellfound:2345678"]
    assert job["mail"]["from"] == "Startup jobs (YC / HN)" and job["history"][0]["why"] == "a startup post"


def test_each_check_is_remembered_with_its_problem(tmp_path):
    settings = _settings(tmp_path)
    result = mail.collect(settings, connect=lambda address, password: None, now=NOW)
    assert "GMAIL_APP_PASSWORD" in result["error"]
    data = store.load(settings)
    assert data["checked_at"] == "2026-12-01T09:30:00" and "GMAIL_APP_PASSWORD" in data["check_error"]

    ready = _settings(tmp_path, company_site_email="me@example.com", gmail_app_password="abcd efgh ijkl mnop")
    assert "sign-in failed" in mail.collect(ready, connect=lambda address, password: None, now=NOW)["error"]
    raw = json.loads(store.path(ready).read_text(encoding="utf-8"))
    assert raw["check_error"].startswith("Gmail sign-in failed")


def test_the_command_needs_the_gmail_address_and_app_password(tmp_path, monkeypatch, caplog):
    from common import config

    monkeypatch.setattr(config, "load_settings", lambda *args, **kwargs: _settings(tmp_path))
    caplog.set_level(logging.ERROR)
    assert cli.main([]) == 1
    assert "COMPANY_SITE_EMAIL" in caplog.text and "GMAIL_APP_PASSWORD" in caplog.text


def test_the_command_reports_what_it_added_and_a_failed_sign_in(tmp_path, monkeypatch, caplog):
    from common import config, llm, profile

    settings = _settings(tmp_path, company_site_email="me@example.com", gmail_app_password="abcdefghijklmnop")
    monkeypatch.setattr(config, "load_settings", lambda *args, **kwargs: settings)
    monkeypatch.setattr(profile, "load_profile", lambda *args, **kwargs: PROFILE)
    monkeypatch.setattr(llm, "build_client", lambda settings: None)
    calls = []

    def collect(s, days, client, limit, score=None):
        calls.append((days, limit, score([{"id": "x", "title": "AI Engineer"}])))
        return {"mails": 2, "jobs": 5, "added": 3, "error": "", "how": {"model": 2}, "scored": 3}

    monkeypatch.setattr(mail, "collect", collect)
    caplog.set_level(logging.INFO)
    assert cli.main(["--days", "3", "--limit", "10"]) == 0
    assert calls[0][:2] == (3, 10) and set(calls[0][2]) == {"x"}
    assert "3 added to the Job list (3 scored)" in caplog.text

    monkeypatch.setattr(mail, "collect", lambda *args, **kwargs: {"mails": 0, "jobs": 0, "added": 0, "how": {},
                                                                   "error": "Gmail sign-in failed (wrong app password)."})
    assert cli.main([]) == 2
