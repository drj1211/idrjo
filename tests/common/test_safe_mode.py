"""Safe mode: on unless .env says false, the six sites and Google sign-in out of the bots' Chrome."""
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from common import browser, config, safe_mode
from common.models import Settings

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("value,expected", [
    (None, True), ("", True), ("true", True), ("on", True), ("flase", True), ("maybe", True),
    ("false", False), ("False", False), (" no ", False), ("0", False), ("off", False),
])
def test_only_a_clear_no_turns_it_off(value, expected):
    assert safe_mode.parse(value) is expected


def _env_file(tmp_path, text):
    path = tmp_path / "test.env"
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize("text,expected", [
    ("", True),
    ("DRY_RUN=true\n", True),
    ("SAFE_MODE=false\n", False),
    ("SAFE_MODE=False  # turned off\n", False),
    ("export SAFE_MODE='no'\n", False),
    ("SAFE_MODE=false\nSAFE_MODE=true\n", True),
    ("SAFE_MODE=flase\n", True),
])
def test_the_env_file_decides_when_the_environment_is_silent(tmp_path, monkeypatch, text, expected):
    monkeypatch.delenv("SAFE_MODE", raising=False)
    assert safe_mode.env_file_enabled(_env_file(tmp_path, text)) is expected


def test_a_missing_env_file_means_on_and_the_environment_wins(tmp_path, monkeypatch):
    monkeypatch.delenv("SAFE_MODE", raising=False)
    assert safe_mode.env_file_enabled(tmp_path / "missing.env") is True
    monkeypatch.setenv("SAFE_MODE", "false")
    assert safe_mode.env_file_enabled(_env_file(tmp_path, "SAFE_MODE=true\n")) is False


def test_settings_turn_it_on_and_hand_built_settings_fall_back_to_the_repo_env(tmp_path, monkeypatch):
    assert safe_mode.enabled(Settings(safe_mode=True)) is True
    assert safe_mode.enabled(SimpleNamespace(naukri=Settings(safe_mode=True))) is True
    assert safe_mode.enabled(Settings()) is False  # conftest: SAFE_MODE=false
    monkeypatch.delenv("SAFE_MODE")
    monkeypatch.setattr(safe_mode, "REPO_ENV", tmp_path / "missing.env")
    assert safe_mode.enabled(Settings()) is True
    monkeypatch.setattr(safe_mode, "REPO_ENV", _env_file(tmp_path, "SAFE_MODE=false\n"))
    assert safe_mode.enabled(Settings()) is False
    assert safe_mode.enabled() is False


def test_load_settings_reads_the_file_every_time_and_never_keeps_it_in_the_environment(tmp_path, monkeypatch):
    monkeypatch.delenv("SAFE_MODE")
    env = _env_file(tmp_path, "")
    assert config.load_settings(str(env)).safe_mode is True
    env.write_text("SAFE_MODE=false\n", encoding="utf-8")
    assert config.load_settings(str(env)).safe_mode is False
    assert "SAFE_MODE" not in os.environ
    env.write_text("SAFE_MODE=true\n", encoding="utf-8")
    assert config.load_settings(str(env)).safe_mode is True
    assert "SAFE_MODE" not in os.environ
    env.write_text("SAFE_MODE=flase\n", encoding="utf-8")
    assert config.load_settings(str(env)).safe_mode is True


def test_a_safe_mode_given_in_the_environment_wins_over_the_file(tmp_path, monkeypatch):
    monkeypatch.setenv("SAFE_MODE", "false")
    assert config.load_settings(str(_env_file(tmp_path, "SAFE_MODE=true\n"))).safe_mode is False
    assert os.environ["SAFE_MODE"] == "false"


@pytest.mark.parametrize("url,site", [
    ("https://www.naukri.com/job-listings-ai-engineer-acme-1-to-3-years-120125001234", "naukri"),
    ("https://login.naukri.com/nLogin/Login.php", "naukri"),
    ("https://in.linkedin.com/jobs/view/3812345678", "linkedin"),
    ("https://lnkd.in/abc", "linkedin"),
    ("https://www.hirist.tech/j/ai-engineer-123.html", "hirist"),
    ("https://www.instahyre.com/job-123-ai-engineer/", "instahyre"),
    ("https://cutshort.io/job/x", "cutshort"),
    ("https://wellfound.com/jobs/123-ai-engineer", "wellfound"),
    ("https://angel.co/company/acme/jobs/1", "wellfound"),
    ("https://NAUKRI.COM./", "naukri"),
    ("https://notnaukri.com/", ""),
    ("https://naukri.com.example.org/", ""),
    ("https://acme.example/careers/1", ""),
    ("mailto:hr@naukri.com", ""),
    ("", ""),
])
def test_site_of_names_only_the_six_sites(url, site):
    assert safe_mode.site_of(url) == site


def test_google_sign_in_hosts_are_only_gmail_and_accounts():
    assert safe_mode.is_google_sign_in("https://mail.google.com/mail/u/0/#inbox")
    assert safe_mode.is_google_sign_in("https://accounts.google.com/signin")
    assert not safe_mode.is_google_sign_in("https://docs.google.com/forms/d/x")
    assert not safe_mode.is_google_sign_in("https://www.google.com/recaptcha/api.js")


def test_the_chrome_switch_blocks_every_domain_and_subdomain_plus_gmail():
    flag = safe_mode.chrome_flag()
    assert flag.startswith("--host-resolver-rules=")
    for domain in safe_mode.domains():
        assert "MAP %s ~NOTFOUND" % domain in flag and "MAP *.%s ~NOTFOUND" % domain in flag
    assert "MAP mail.google.com ~NOTFOUND" in flag and "MAP accounts.google.com ~NOTFOUND" in flag
    assert "*.google.com" not in flag


def test_the_bots_chrome_gets_the_switch_only_in_safe_mode():
    assert safe_mode.chrome_flag() in browser._chrome_options(Settings(safe_mode=True)).arguments
    assert safe_mode.chrome_flag() not in browser._chrome_options(Settings()).arguments


class _Driver:
    def __init__(self):
        self.opened = []

    def get(self, url):
        self.opened.append(url)


def test_safe_get_refuses_the_six_sites_and_gmail_before_the_browser_is_asked(monkeypatch):
    monkeypatch.setenv("SAFE_MODE", "true")
    driver = _Driver()
    assert browser.safe_get(driver, "https://www.naukri.com/mnjuser/homepage") is False
    assert browser.safe_get(driver, "https://mail.google.com/mail/u/0/") is False
    assert browser.safe_get(driver, "https://acme.example/careers") is True
    assert driver.opened == ["https://acme.example/careers"]
    monkeypatch.setenv("SAFE_MODE", "false")
    assert browser.safe_get(driver, "https://www.naukri.com/") is True


def test_refusals_say_what_was_skipped_and_how_to_allow_it():
    text = safe_mode.message("the Naukri bot")
    assert "the Naukri bot" in text and "SAFE_MODE=false" in text and "LinkedIn, Naukri" in text
    assert safe_mode.refuse(Settings(safe_mode=True), "x") is True
    assert safe_mode.refuse(Settings(), "x") is False
    assert safe_mode.refuse_google(Settings(safe_mode=True), "x") is True
    assert safe_mode.gmail_web_off(Settings(), "x") is False


@pytest.mark.parametrize("text,on", [("", True), ("SAFE_MODE=false\n", False), ("SAFE_MODE=no # off\n", False),
                                     ("SAFE_MODE=true\n", True), ("SAFE_MODE=flase\n", True)])
def test_the_shell_scripts_read_safe_mode_the_same_way(tmp_path, text, on):
    env = _env_file(tmp_path, text)
    script = '. "%s"; if safe_mode_on "%s"; then echo on; else echo off; fi' % (ROOT / "scripts" / "safe_mode.sh", env)
    clean = {key: value for key, value in os.environ.items() if key != "SAFE_MODE"}
    for shell in ("sh", "zsh"):
        out = subprocess.run([shell, "-c", script], env=clean, capture_output=True, text=True, check=True).stdout
        assert out.strip() == ("on" if on else "off"), shell


@pytest.mark.parametrize("value,expected", [
    (None, tuple(safe_mode.SITES)), ("", tuple(safe_mode.SITES)), ("nope", tuple(safe_mode.SITES)),
    ("linkedin", ("linkedin",)), (" LinkedIn ", ("linkedin",)), ("naukri, linkedin # mine", ("linkedin", "naukri")),
    ("'hirist;wellfound'", ("hirist", "wellfound")),
])
def test_safe_mode_sites_names_the_closed_sites_and_names_none_means_all_six(value, expected):
    assert safe_mode.parse_sites(value) == expected


def test_only_the_listed_sites_are_closed(tmp_path, monkeypatch):
    monkeypatch.delenv("SAFE_MODE", raising=False)
    monkeypatch.delenv("SAFE_MODE_SITES", raising=False)
    env = _env_file(tmp_path, "SAFE_MODE=true\nSAFE_MODE_SITES=linkedin\n")
    assert safe_mode.env_file_sites(env) == ("linkedin",)
    assert safe_mode.env_file_sites(_env_file(tmp_path, "SAFE_MODE=true\n")) == tuple(safe_mode.SITES)
    assert safe_mode.env_file_sites(_env_file(tmp_path, "SAFE_MODE=false\nSAFE_MODE_SITES=linkedin\n")) == ()
    env = _env_file(tmp_path, "SAFE_MODE=true\nSAFE_MODE_SITES=linkedin\n")
    monkeypatch.setattr(safe_mode, "REPO_ENV", env)
    assert safe_mode.closed_sites() == ("linkedin",) and safe_mode.closes("linkedin") and not safe_mode.closes("naukri")
    assert safe_mode.refuse(Settings(), "the Naukri bot", site="naukri") is False
    assert safe_mode.refuse(Settings(), "the LinkedIn profile update", site="linkedin") is True
    assert safe_mode.blocked(Settings(), "https://www.naukri.com/job-listings-x") == ""
    assert safe_mode.blocked(Settings(), "https://in.linkedin.com/jobs/view/1") == "LinkedIn"
    flag = browser._chrome_options(Settings()).arguments
    assert safe_mode.chrome_flag(("linkedin",)) in flag
    assert not [arg for arg in flag if "naukri.com" in arg]
    monkeypatch.setenv("SAFE_MODE_SITES", "naukri")  # the environment wins over the file
    assert safe_mode.closed_sites() == ("naukri",)


def test_settings_loaded_from_an_env_file_carry_its_sites(tmp_path, monkeypatch):
    monkeypatch.delenv("SAFE_MODE", raising=False)
    monkeypatch.delenv("SAFE_MODE_SITES", raising=False)
    settings = config.load_settings(str(_env_file(tmp_path, "SAFE_MODE=true\nSAFE_MODE_SITES=linkedin,naukri\n")))
    assert settings.safe_mode is True and settings.safe_mode_sites == "linkedin,naukri"
    assert safe_mode.closed_sites(settings) == ("linkedin", "naukri")
    assert "SAFE_MODE_SITES" not in os.environ  # read afresh each time, never kept


def test_the_message_names_only_the_closed_sites():
    text = safe_mode.message("the LinkedIn profile update", ("linkedin",))
    assert "never opens or signs in to LinkedIn." in text and "Naukri" not in text and "SAFE_MODE_SITES" in text
    assert safe_mode.names(("linkedin", "naukri")) == "LinkedIn or Naukri"


@pytest.mark.parametrize("text,site,closed", [
    ("SAFE_MODE=true\nSAFE_MODE_SITES=linkedin\n", "naukri", False),
    ("SAFE_MODE=true\nSAFE_MODE_SITES=linkedin\n", "linkedin", True),
    ("SAFE_MODE=true\n", "naukri", True),
    ("SAFE_MODE=true\nSAFE_MODE_SITES=LinkedIn, Naukri # mine\n", "naukri", True),
    ("SAFE_MODE=true\nSAFE_MODE_SITES=nope\n", "hirist", True),
    ("SAFE_MODE=false\nSAFE_MODE_SITES=linkedin\n", "linkedin", False),
])
def test_the_shell_scripts_close_the_same_sites(tmp_path, text, site, closed):
    env = _env_file(tmp_path, text)
    assert (site in safe_mode.env_file_sites(env)) is closed or "SAFE_MODE" in os.environ
    script = '. "%s"; set -u; if safe_mode_closes %s "%s"; then echo closed; else echo open; fi' % (
        ROOT / "scripts" / "safe_mode.sh", site, env)
    clean = {key: value for key, value in os.environ.items() if key not in ("SAFE_MODE", "SAFE_MODE_SITES")}
    for shell in ("sh", "zsh"):
        out = subprocess.run([shell, "-c", script], env=clean, capture_output=True, text=True, check=True).stdout
        assert out.strip() == ("closed" if closed else "open"), shell
