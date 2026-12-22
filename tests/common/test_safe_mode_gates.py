"""Every way in to the six sites (and Gmail in the bots' browser) is shut while safe mode is on."""
import argparse
import importlib.util
import logging
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from common import browser, safe_mode
from common.models import ApplyStatus, JobPosting, Profile, Settings

ROOT = Path(__file__).resolve().parents[2]
SAFE = Settings(safe_mode=True)


@pytest.fixture
def no_browser(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a browser was started in safe mode")

    monkeypatch.setattr(browser, "create_driver", refuse)


@pytest.fixture
def settings_are(monkeypatch):
    """Make load_settings (and load_profile) hand back these settings."""
    from common import config, profile

    def use(settings):
        monkeypatch.setattr(config, "load_settings", lambda *args, **kwargs: settings)
        monkeypatch.setattr(profile, "load_profile", lambda *args, **kwargs: Profile(full_name="T"))
    return use


def _skipped(caplog):
    return any("Safe mode is on" in record.getMessage() for record in caplog.records)


@pytest.mark.parametrize("module,argv", [
    ("naukri_bot.cli", []),
    ("naukri_bot.update_profile", []),
    ("sites_bot.platforms", []),
    ("leads.boards", ["--board", "hirist"]),
    ("sites_bot.external", ["--google-login"]),
    ("sites_bot.external", ["--url", "https://www.linkedin.com/jobs/view/3812345678", "--ignore-window"]),
])
def test_each_bot_for_the_six_sites_stops_before_a_browser(module, argv, settings_are, no_browser, caplog):
    settings_are(SAFE)
    caplog.set_level(logging.WARNING)
    assert importlib.import_module(module).main(argv) == 0
    assert _skipped(caplog)


def test_linkedin_posting_stops_but_drafting_is_not_touched(monkeypatch, no_browser, caplog):
    from linkedin_bot import cli
    from linkedin_bot.config import LinkedInSettings

    monkeypatch.setattr(cli, "_load", lambda args: LinkedInSettings(naukri=SAFE))
    caplog.set_level(logging.WARNING)
    assert cli.main(["--post"]) == 0
    assert _skipped(caplog)


def test_the_linkedin_profile_update_stops(monkeypatch, settings_are, no_browser, caplog):
    from linkedin_bot import config as linkedin_config, update_profile
    from linkedin_bot.config import LinkedInSettings

    settings_are(SAFE)
    monkeypatch.setattr(linkedin_config, "load_settings", lambda *args, **kwargs: LinkedInSettings(naukri=SAFE))
    caplog.set_level(logging.WARNING)
    assert update_profile.main([]) == 0
    assert _skipped(caplog)


def test_leads_read_only_gmail_in_safe_mode(monkeypatch, settings_are):
    from leads import boards, cli, mail

    settings_are(Settings(safe_mode=True, platforms="hirist,instahyre"))
    ran = []
    monkeypatch.setattr(mail, "main", lambda flags: ran.append("mail") or 0)
    monkeypatch.setattr(boards, "main", lambda flags: ran.append("board") or 0)
    assert cli.main([]) == 0
    assert ran == ["mail"]


def test_account_pages_cold_email_scan_and_google_sign_in_are_skipped():
    from diagnose import platforms
    from sites_bot import accounts

    assert platforms.read_sites(SAFE) == {}
    ok, why = accounts.google_login(object(), SAFE, 1.0)
    assert not ok and "safe mode" in why


def test_gmail_is_never_used_in_the_bots_browser(monkeypatch, tmp_path, no_browser):
    from diagnose import gmail_browser
    from sites_bot import gmail_web, inbox, replies

    monkeypatch.setenv("SAFE_MODE", "true")
    untouchable = object()  # any use of it would raise
    assert gmail_web.read_recent(untouchable) == []
    assert "safe mode" in gmail_web.save_draft(untouchable, "hr@acme.example", "Hi", "Hello")
    (tmp_path / "naukri" / "chrome").mkdir(parents=True)
    profiles = Settings(safe_mode=True, browser_profile_dir=str(tmp_path / "naukri"))
    assert gmail_browser.candidate_profiles(profiles) == []
    found = inbox.verification(Settings(safe_mode=True, company_site_email="me@example.com"), untouchable, wait_s=0)
    assert found.why.startswith("no GMAIL_APP_PASSWORD")
    assert replies._check_inbox(SAFE, None, None, [], [], 2, True) == {}


def test_the_browser_agent_gets_the_safe_mode_rules_instead_of_the_gmail_rule():
    from sites_bot import browser_agent

    prompt = browser_agent.with_safe_mode("Do the task.\n" + browser_agent._RULES)
    assert "https://mail.google.com (that account" not in prompt
    assert "SAFE MODE" in prompt and prompt.rstrip().endswith("Never send an email.")


def _post(number, url):
    from sites_bot.startup_jobs import StartupPost

    job = JobPosting(job_id="yc:%d" % number, url="https://news.ycombinator.com/item?id=%d" % number,
                     title="AI Engineer %d" % number, company="Acme %d" % number)
    return StartupPost(job, apply_url=url)


def test_startup_posts_that_apply_on_wellfound_go_to_the_job_list(tmp_path, monkeypatch):
    from joblist import store
    from startup_bot import cli as startup

    settings = Settings(safe_mode=True, data_dir=str(tmp_path / "inputs"), max_per_company=0)
    chosen = [(_post(1, "https://wellfound.com/jobs/1234567-ai-engineer"), 80.0),
              (_post(2, "https://acme2.example/careers/ai"), 70.0)]
    monkeypatch.setattr(startup, "choose", lambda *args, **kwargs: chosen)
    monkeypatch.setattr(startup, "draft_emails", lambda *args, **kwargs: {})
    applied = []
    monkeypatch.setattr(startup, "apply_on_site",
                        lambda driver, s, profile, engine, client, ledger, post, dry_run, no_tailor:
                        applied.append(post.apply_url) or ApplyStatus.APPLIED_EXTERNAL)
    driver = SimpleNamespace(quit=lambda: None)
    ledger = SimpleNamespace(open_per_company=lambda: {})
    counts = startup._run(settings, None, ledger, None, None, 5, True, True, lambda s: driver, None)
    assert applied == ["https://acme2.example/careers/ai"]
    assert counts["on the Job list (apply by hand)"] == 1 and counts["no way to apply"] == 0
    listed = list(store.load(settings)["jobs"].values())
    assert [(job["platform"], job["url"], job["state"]) for job in listed] == [
        ("wellfound", "https://wellfound.com/jobs/1234567-ai-engineer", "new")]


def test_startup_replies_in_safe_mode_open_no_browser(tmp_path, monkeypatch):
    from startup_bot import cli as startup

    monkeypatch.setattr(startup, "choose", lambda *args, **kwargs: [])
    seen = []
    monkeypatch.setattr(startup, "_replies", lambda s, profile, client, ledger, dry_run, driver: seen.append(driver) or 0)

    def opener(settings):
        raise AssertionError("no browser is needed to read mail over IMAP")

    startup._run(Settings(safe_mode=True), None, SimpleNamespace(open_per_company=dict), None, None, 5, True, True,
                 opener, None, check_replies=True)
    assert seen == [None]


def _args(**kw):
    base = dict(fresh=False, dry_run=False, env=None, verbose=False, cli=None, only=[], skip=[], redo=False,
                agents=2, bots=1, containers=False, no_watch=True, today=date(2026, 12, 1))
    base.update(kw)
    return argparse.Namespace(**base)


def test_the_safe_mode_pipeline_keeps_only_stages_that_never_open_the_six_sites(monkeypatch):
    from pipeline import run

    monkeypatch.setattr(run, "_closed_sites", lambda env: tuple(safe_mode.SITES))
    monkeypatch.setattr(run, "_replies_on", lambda env: "imap")
    monkeypatch.setattr(run, "_startup_jobs_on", lambda env: True)
    names = [stage.name for stage in run.build_stages(_args(), ["hirist", "instahyre"])]
    assert names[:2] == ["learn", "alerts:mail"]
    assert [name for name in names if name.split(":")[0] in ("inbox", "profile", "apply")] == ["apply:startups"]
    assert {"leads:mail", "read:replies", "diagnose", "research:companies"} <= set(names)

    monkeypatch.setattr(run, "_closed_sites", lambda env: ())
    names = [stage.name for stage in run.build_stages(_args(), ["hirist"])]
    assert {"alerts:mail", "inbox:naukri", "profile:linkedin", "apply:naukri", "apply:hirist"} <= set(names)


def test_with_only_linkedin_closed_the_pipeline_keeps_naukri_and_the_boards(monkeypatch):
    from pipeline import run

    monkeypatch.setattr(run, "_closed_sites", lambda env: ("linkedin",))
    monkeypatch.setattr(run, "_replies_on", lambda env: "imap")
    monkeypatch.setattr(run, "_startup_jobs_on", lambda env: True)
    names = [stage.name for stage in run.build_stages(_args(), ["hirist", "instahyre"])]
    assert {"inbox:naukri", "inbox:hirist", "profile:naukri", "profile:instahyre", "apply:naukri",
            "apply:hirist", "apply:instahyre", "apply:startups"} <= set(names)
    assert not [name for name in names if name.endswith(":linkedin")]
    monkeypatch.setattr(run, "_closed_sites", lambda env: ("linkedin", "hirist"))
    names = [stage.name for stage in run.build_stages(_args(), ["hirist", "instahyre"])]
    assert "apply:instahyre" in names and not [name for name in names if name.endswith(":hirist")]


def test_the_dashboard_refuses_runs_that_open_the_six_sites(monkeypatch):
    from web import server

    monkeypatch.setenv("SAFE_MODE", "true")
    for action, options in [("naukri", {}), ("profile", {}), ("google", {}), ("profile_install", {}),
                            ("linkedin_install", {}), ("linkedin", {"mode": "post"}), ("linkedin", {"mode": "if-due"}),
                            ("external", {"url": "https://www.naukri.com/job-listings-x-120125001234"})]:
        with pytest.raises(ValueError, match="Safe mode is on"):
            server.build(action, options)
    assert server.safe_mode_refusal("boards", {"board": "hirist"})
    assert server.safe_mode_refusal("linkedin_profile", {})
    assert server.safe_mode_refusal("cold_email", {"scan_naukri": True})
    assert not server.safe_mode_refusal("cold_email", {})
    for action, options in [("linkedin", {"mode": "dry-run"}), ("linkedin", {"mode": "propose"}),
                            ("external", {"url": "https://acme.example/careers/1"}), ("report", {})]:
        server.build(action, options)
    monkeypatch.setenv("SAFE_MODE", "false")
    server.build("naukri", {})


def test_with_only_linkedin_closed_the_dashboard_runs_naukri_and_the_boards(monkeypatch):
    from web import server

    monkeypatch.setenv("SAFE_MODE", "true")
    monkeypatch.setenv("SAFE_MODE_SITES", "linkedin")
    for action, options in [("naukri", {}), ("profile", {}), ("cold_email", {"scan_naukri": True}),
                            ("external", {"url": "https://www.naukri.com/job-listings-x-120125001234"})]:
        assert not server.safe_mode_refusal(action, options), action
    assert not server.safe_mode_refusal("boards", {"board": "hirist"})
    assert not server.safe_mode_refusal("boards", {})
    for action, options in [("linkedin_profile", {}), ("linkedin_install", {}), ("linkedin", {"mode": "post"}),
                            ("external", {"url": "https://www.linkedin.com/jobs/view/1"}), ("google", {})]:
        assert "Safe mode is on" in server.safe_mode_refusal(action, options), action
    assert "never opens or signs in to LinkedIn." in server.safe_mode_refusal("linkedin_profile", {})
    monkeypatch.setenv("SAFE_MODE_SITES", "linkedin,hirist,instahyre,cutshort,wellfound")
    assert server.safe_mode_refusal("boards", {}) and server.safe_mode_refusal("boards", {"board": "cutshort"})
    assert not server.safe_mode_refusal("naukri", {})


def test_the_live_preview_will_not_open_naukri_sign_in(monkeypatch):
    from web import browser_preview

    monkeypatch.setenv("SAFE_MODE", "true")
    data = {"id": "r1", "browser": "b1", "tab": "t1", "frame_id": "f1", "viewport": {"width": 800, "height": 600},
            "action": "sign-in"}
    with pytest.raises(browser_preview.BrowserInputError) as caught:
        browser_preview.validate_input(data)
    assert caught.value.status == 403


@pytest.mark.skipif(sys.platform != "darwin", reason="the schedules are macOS launchd jobs")
def test_the_profile_and_linkedin_schedules_cannot_be_turned_on(monkeypatch):
    spec = importlib.util.spec_from_file_location("idrjo_dashboard_schedule", ROOT / "froned-dashbord" / "schedule.py")
    schedule = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(schedule)
    monkeypatch.setenv("SAFE_MODE", "true")
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(returncode=0)

    for name in ("profile", "linkedin"):
        with pytest.raises(ValueError, match="Safe mode is on"):
            schedule.change_schedule(name, "enable", run=run, uid=501)
    assert calls == []
    schedule.change_schedule("linkedin", "disable", run=run, uid=501)  # turning one off always works
    assert calls[0][:2] == ["/bin/launchctl", "disable"]
