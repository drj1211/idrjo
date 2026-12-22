"""Connect Gmail on the Job list: tested with Gmail first, saved only in .env, on temporary files only (no network)."""
import imaplib
import json
import logging
import os
import socket
import stat

import pytest

from test_server import app, request, dashboard  # noqa: F401 - app is a fixture
from common.config import load_settings
from common.models import Settings
from sites_bot.inbox import GMAIL_IMAP, IMAP_TIMEOUT_S
from web import runner

gmail_connect = dashboard.gmail_connect
PASSWORD = "abcdefghijklmnop"
KEYS = ("COMPANY_SITE_EMAIL", "GMAIL_APP_PASSWORD", "DRY_RUN", "KEYWORDS", "LEADS_AUTO_REPLY")
BEFORE = ("# Idrjo settings\n"
          "DRY_RUN=true\n"
          "\n"
          "export KEYWORDS=python, ai\n"
          "COMPANY_SITE_EMAIL=old@gmail.com\n"
          "# GMAIL_APP_PASSWORD=paste-it-here\n"
          "LEADS_AUTO_REPLY=false\n")


def fake_imap(monkeypatch, login_error=None, open_error=None):
    """Stand in for imaplib.IMAP4_SSL; returns the list of what was asked of Gmail."""
    calls = []

    class FakeIMAP:
        def __init__(self, host, ssl_context=None, timeout=None):
            calls.append(("open", host, timeout, ssl_context is not None))
            if open_error is not None:
                raise open_error

        def login(self, user, password):
            calls.append(("login", user, password))
            if login_error is not None:
                raise login_error
            return "OK", [b"Logged in"]

        def logout(self):
            calls.append(("logout",))

    monkeypatch.setattr(gmail_connect.imaplib, "IMAP4_SSL", FakeIMAP)
    return calls


@pytest.fixture
def clean_environment():
    """These keys start absent and end as they were: a connect, or a .env loaded here, must not leak into other tests."""
    saved = {key: os.environ.pop(key, None) for key in KEYS}
    yield
    for key, value in saved.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


@pytest.fixture
def env(app, tmp_path, monkeypatch, clean_environment):
    """The dashboard's .env is a temporary file (the app fixture points state.APPLY at tmp_path)."""
    path = tmp_path / ".env"
    path.write_text(BEFORE, encoding="utf-8")
    path.chmod(0o644)
    assert dashboard.state.APPLY / ".env" == path
    monkeypatch.setattr(dashboard.jobs_api, "_settings", lambda: load_settings(
        env_path=str(path), overrides={"data_dir": str(tmp_path / "inputs"), "db_path": str(tmp_path / "jobs.db")}))
    return app, path


def connect(app, body, headers=None):
    return request(app, "POST", "/api/jobs/gmail", body, headers=headers)


def test_gmail_is_asked_first_then_env_keeps_every_other_line(env, monkeypatch):
    app, path = env
    calls = fake_imap(monkeypatch)
    status, body = connect(app, {"email": "  Me@Gmail.com ", "app_password": "abcd efgh ijkl mnop"})
    assert status == 200
    assert body == {"ok": True, "ready": True, "account": "me@gmail.com"}
    # The same host and timeout as the job-alert reader, over TLS; spaces out of the password; signed out again.
    assert calls == [("open", GMAIL_IMAP, IMAP_TIMEOUT_S, True), ("login", "me@gmail.com", PASSWORD), ("logout",)]
    assert path.read_text(encoding="utf-8") == BEFORE.replace(
        "COMPANY_SITE_EMAIL=old@gmail.com", "COMPANY_SITE_EMAIL=me@gmail.com") + "GMAIL_APP_PASSWORD=%s\n" % PASSWORD
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_the_new_values_are_seen_at_once_by_the_list_and_by_the_runs(env, monkeypatch):
    app, _ = env
    fake_imap(monkeypatch)
    before = request(app, "GET", "/api/jobs")[1]["gmail"]
    assert before["ready"] is False and before["account"] == "old@gmail.com"  # the box is filled in with it
    assert "Connect Gmail" in before["problem"]
    assert connect(app, {"email": "me@gmail.com", "app_password": PASSWORD})[0] == 200
    after = request(app, "GET", "/api/jobs")[1]["gmail"]
    assert after == {"ready": True, "account": "me@gmail.com", "problem": "", "login_failed": False}
    assert os.environ["COMPANY_SITE_EMAIL"] == "me@gmail.com"
    # A run the dashboard starts drops the keys .env defines, so it reads the saved values from .env itself.
    inherited = runner.inherited_environment()
    assert "COMPANY_SITE_EMAIL" not in inherited and "GMAIL_APP_PASSWORD" not in inherited


def test_a_refused_app_password_saves_nothing(env, monkeypatch):
    app, path = env
    calls = fake_imap(monkeypatch, login_error=imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials (Failure)"))
    status, body = connect(app, {"email": "me@gmail.com", "app_password": PASSWORD})
    assert status == 400 and body["error"] == gmail_connect.WRONG % "me@gmail.com"
    assert calls[-1] == ("logout",)
    assert path.read_text(encoding="utf-8") == BEFORE
    assert "GMAIL_APP_PASSWORD" not in os.environ and "COMPANY_SITE_EMAIL" not in os.environ


@pytest.mark.parametrize("login_error,open_error,status,message", [
    (imaplib.IMAP4.error("[ALERT] Your account is not enabled for IMAP use."), None, 400, gmail_connect.IMAP_OFF),
    (imaplib.IMAP4.error(b"[ALERT] Application-specific password required: https://support.google.com/accounts/answer/185833 (Failure)"),
     None, 400, gmail_connect.NOT_APP_PASSWORD),
    (imaplib.IMAP4.error(b"[ALERT] Please log in via your web browser: https://support.google.com/mail/accounts/answer/78754 (Failure)"),
     None, 400, gmail_connect.BLOCKED),
    (imaplib.IMAP4.error(b"[UNAVAILABLE] Temporary System Problem. Try again later (Failure)"), None, 503, gmail_connect.BUSY),
    (imaplib.IMAP4.error(b"[ALERT] Something new (Failure)"), None, 400,
     gmail_connect.REFUSED + " Google said: [ALERT] Something new (Failure)"),
    (imaplib.IMAP4.abort("socket error: EOF"), None, 503, gmail_connect.OFFLINE),
    (None, socket.gaierror(8, "nodename nor servname provided"), 503, gmail_connect.OFFLINE),
    (None, TimeoutError("timed out"), 503, gmail_connect.OFFLINE),
])
def test_imap_turned_off_and_no_network_are_told_apart(env, monkeypatch, login_error, open_error, status, message):
    app, path = env
    fake_imap(monkeypatch, login_error=login_error, open_error=open_error)
    assert connect(app, {"email": "me@gmail.com", "app_password": PASSWORD}) == (status, {"error": message})
    assert path.read_text(encoding="utf-8") == BEFORE


@pytest.mark.parametrize("body", [
    {},
    {"email": "me@gmail.com"},
    {"email": "not an email", "app_password": PASSWORD},
    {"email": "me@gmail", "app_password": PASSWORD},
    {"email": "me@gmail.com", "app_password": "short"},
    {"email": "me@gmail.com", "app_password": "abcd efgh ijkl mno1"},
    {"email": "me@gmail.com", "app_password": PASSWORD + "q"},
    {"email": ["me@gmail.com"], "app_password": PASSWORD},
])
def test_bad_input_is_refused_before_gmail_is_asked(env, monkeypatch, body):
    app, path = env
    calls = fake_imap(monkeypatch)
    status, reply = connect(app, body)
    assert status == 400 and reply["error"]
    assert calls == [] and path.read_text(encoding="utf-8") == BEFORE


@pytest.mark.parametrize("headers", [{"Origin": "https://evil.example"}, {"Sec-Fetch-Site": "cross-site"},
                                     {"Content-Type": "text/plain"}])
def test_only_this_dashboard_can_connect_gmail(env, monkeypatch, headers):
    app, path = env
    calls = fake_imap(monkeypatch)
    assert connect(app, {"email": "me@gmail.com", "app_password": PASSWORD}, headers=headers)[0] == 403
    assert calls == [] and path.read_text(encoding="utf-8") == BEFORE


def test_the_password_is_never_sent_back_or_logged(env, monkeypatch, caplog):
    app, _ = env
    caplog.set_level(logging.DEBUG)
    fake_imap(monkeypatch)
    replies = [connect(app, {"email": "me@gmail.com", "app_password": PASSWORD})]
    fake_imap(monkeypatch, login_error=imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials (Failure)"))
    replies.append(connect(app, {"email": "me@gmail.com", "app_password": "zyxwvutsrqponmlk"}))
    replies.append(request(app, "GET", "/api/jobs"))
    for _, body in replies:
        text = json.dumps(body)
        assert PASSWORD not in text and "zyxwvutsrqponmlk" not in text
    assert PASSWORD not in caplog.text and "zyxwvutsrqponmlk" not in caplog.text


def test_a_missing_env_is_created_private_and_repeats_and_export_are_kept_tidy(tmp_path):
    fresh = tmp_path / "new" / ".env"
    fresh.parent.mkdir()
    gmail_connect.save(fresh, {"COMPANY_SITE_EMAIL": "me@gmail.com", "GMAIL_APP_PASSWORD": PASSWORD})
    assert fresh.read_text(encoding="utf-8") == "COMPANY_SITE_EMAIL=me@gmail.com\nGMAIL_APP_PASSWORD=%s\n" % PASSWORD
    assert stat.S_IMODE(fresh.stat().st_mode) == 0o600
    messy = tmp_path / ".env"
    messy.write_text("export GMAIL_APP_PASSWORD=old\nA=1\nGMAIL_APP_PASSWORD = older\n#COMPANY_SITE_EMAIL=x\n",
                     encoding="utf-8")
    gmail_connect.save(messy, {"COMPANY_SITE_EMAIL": "me@gmail.com", "GMAIL_APP_PASSWORD": PASSWORD})
    assert messy.read_text(encoding="utf-8") == (
        "export GMAIL_APP_PASSWORD=%s\nA=1\n#COMPANY_SITE_EMAIL=x\nCOMPANY_SITE_EMAIL=me@gmail.com\n" % PASSWORD)


def test_the_list_offers_the_box_again_only_when_gmail_refused_the_saved_password():
    status = dashboard.jobs_api.gmail_status
    ready = Settings(company_site_email="me@gmail.com", gmail_app_password=PASSWORD)
    refused = {"check_error": "Gmail sign-in failed (wrong app password, IMAP turned off, or no network)."}
    assert status(ready, refused)["login_failed"] is True
    assert status(ready, {"check_error": "Could not open [Gmail]/All Mail in Gmail."})["login_failed"] is False
    assert status(ready, {}) == {"ready": True, "account": "me@gmail.com", "problem": "", "login_failed": False}
    missing = status(Settings(company_site_email="me@gmail.com"), refused)
    assert missing["ready"] is False and missing["login_failed"] is False and "Connect Gmail" in missing["problem"]
