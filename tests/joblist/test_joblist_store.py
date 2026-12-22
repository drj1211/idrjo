from datetime import datetime, timedelta

import pytest

from common.models import Settings
from joblist import store

NOW = datetime(2026, 12, 1, 10, 0, 0)
MAIL = {"from": "jobalerts-noreply@linkedin.com", "subject": "Python jobs", "date": "2026-12-01T04:00+00:00",
        "message_id": "<m1@x>"}


def _settings(tmp_path):
    return Settings(data_dir=str(tmp_path / "inputs"), report_dir=str(tmp_path / "reports"))


def _row(identity, title="Python Developer", company="Acme", url="https://www.linkedin.com/jobs/view/1/", **extra):
    return {"id": identity, "platform": "linkedin", "title": title, "company": company, "url": url, **extra}


def test_merge_adds_new_jobs_and_keeps_the_state_of_known_ones():
    data = {"jobs": {}, "mails": {}}
    assert store.merge(data, [_row("linkedin:1")], MAIL, NOW) == ["linkedin:1"]
    data["jobs"]["linkedin:1"]["state"] = "skipped"
    later = NOW + timedelta(days=1)
    assert store.merge(data, [_row("linkedin:1", location="Pune")], MAIL, later) == []
    job = data["jobs"]["linkedin:1"]
    assert job["state"] == "skipped" and job["location"] == "Pune"
    assert job["mail"]["subject"] == "Python jobs"


def test_the_same_title_at_the_same_company_from_another_board_is_one_job_with_two_links():
    data = {"jobs": {}, "mails": {}}
    store.merge(data, [_row("linkedin:1")], MAIL, NOW)
    added = store.merge(data, [_row("271124500123", title="Python  developer", company="ACME",
                                    url="https://www.naukri.com/job-listings-python-developer-acme-271124500123")],
                        MAIL, NOW)
    assert added == [] and list(data["jobs"]) == ["linkedin:1"]
    assert data["jobs"]["linkedin:1"]["links"] == ["https://www.naukri.com/job-listings-python-developer-acme-271124500123"]


def test_a_job_without_a_company_is_matched_by_id_only():
    data = {"jobs": {}, "mails": {}}
    store.merge(data, [_row("a", company="")], MAIL, NOW)
    assert store.merge(data, [_row("b", company="")], MAIL, NOW) == ["b"]


def test_prune_forgets_untouched_jobs_and_old_mail_but_keeps_applied_ones():
    data = {"jobs": {}, "mails": {}}
    old = NOW - timedelta(days=store.KEEP_DAYS + 1)
    store.merge(data, [_row("old"), _row("kept", title="Other", company="Globex")], MAIL, old)
    data["jobs"]["kept"]["state"] = "applied"
    store.remember_mail(data, "<old@x>", "old", 1, "model", NOW - timedelta(days=store.MAIL_DAYS + 1))
    store.remember_mail(data, "<new@x>", "new", 1, "model", NOW)
    assert store.prune(data, NOW) == 1
    assert list(data["jobs"]) == ["kept"] and list(data["mails"]) == ["<new@x>"]


def test_set_state_writes_history_and_the_applied_time(tmp_path):
    settings = _settings(tmp_path)
    store.save(settings, lambda data: store.merge(data, [_row("linkedin:1")], MAIL, NOW))
    job = store.set_state(settings, "linkedin:1", "applied", "applied by hand", NOW)
    assert job["state"] == "applied" and job["applied_at"] == "2026-12-01T10:00:00"
    again = store.set_state(settings, "linkedin:1", "new", "undo", NOW + timedelta(hours=1))
    assert again["applied_at"] == "" and [h["state"] for h in again["history"]] == ["new", "applied", "new"]
    with pytest.raises(KeyError):
        store.set_state(settings, "missing", "skipped")
    with pytest.raises(ValueError):
        store.set_state(settings, "linkedin:1", "deleted")


def test_listing_puts_new_jobs_first_by_score_then_newest():
    data = {"jobs": {}, "mails": {}}
    store.merge(data, [_row("low", title="A", company="X")], MAIL, NOW)
    store.merge(data, [_row("unscored", title="B", company="Y")], MAIL, NOW + timedelta(minutes=5))
    store.merge(data, [_row("high", title="C", company="Z")], MAIL, NOW)
    store.merge(data, [_row("done", title="D", company="W")], MAIL, NOW)
    data["jobs"]["low"]["score"] = 40
    data["jobs"]["high"]["score"] = 90
    data["jobs"]["done"]["state"] = "applied"
    assert [job["id"] for job in store.listing(data)] == ["high", "low", "unscored", "done"]
    assert [job["id"] for job in store.listing(data, ("applied",))] == ["done"]


def test_a_broken_file_is_reported_not_overwritten(tmp_path):
    settings = _settings(tmp_path)
    target = store.path(settings)
    target.parent.mkdir(parents=True)
    target.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError):
        store.load(settings)
    assert target.read_text(encoding="utf-8") == "{not json"
