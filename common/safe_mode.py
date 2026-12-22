"""Safe mode: the app never opens or signs in to the job sites that restrict bots, unless you open them.

LinkedIn, Naukri, Hirist, Instahyre, Cutshort and Wellfound forbid automated use and
restrict or close accounts that use it. SAFE_MODE is on unless .env clearly says false
(a missing or misspelt value is on). SAFE_MODE_SITES names the sites it keeps closed,
for example SAFE_MODE_SITES=linkedin; when it is missing, empty or names none of the six,
all six are closed. For every closed site each way in is shut:

* each bot that would open it stops before it starts a browser (refuse());
* the pipeline leaves its stages out, and the dashboard refuses its runs, its
  schedules and its Connection; the startup-jobs bot skips links to it;
* and underneath all of that, the bots' own Chrome cannot look it up at all
  (chrome_flag()), so a path nobody thought of still cannot reach it. (With a
  system proxy the proxy looks names up instead, so the gates above are what hold.)

Google stays closed whenever safe mode is on, whichever sites are open: it is never
signed in to, and Gmail never opened, inside the bots' Chrome (refuse_google(),
gmail_web_off()), so Gmail is read over IMAP with an app password only.

What stays on: Gmail over IMAP, company career sites, startup jobs, resume work,
research, study, and every site SAFE_MODE_SITES leaves open. Openings from closed
sites reach the Job list through their job-alert emails (python3 -m joblist), and
their profiles get drafts to paste by hand (python3 -m drafts).
"""

import logging
import os
import re
from pathlib import Path
from typing import Any, Iterable, Optional, Tuple
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

#: Site key -> (name people use, domains whose every subdomain is the site).
SITES = {
    "linkedin": ("LinkedIn", ("linkedin.com", "lnkd.in")),
    "naukri": ("Naukri", ("naukri.com", "naukri.in")),
    "hirist": ("Hirist", ("hirist.tech", "hirist.com")),
    "instahyre": ("Instahyre", ("instahyre.com",)),
    "cutshort": ("Cutshort", ("cutshort.io",)),
    "wellfound": ("Wellfound", ("wellfound.com", "angel.co", "angellist.com")),
}
NAMES = "LinkedIn, Naukri, Hirist, Instahyre, Cutshort or Wellfound"
#: The .env key naming the sites safe mode keeps closed (all six when it names none of them).
SITES_KEY = "SAFE_MODE_SITES"
#: Connections providers safe mode can close: the six sites and Google sign-in in the bots' Chrome.
CLOSED_PROVIDERS = tuple(SITES) + ("google",)
#: Gmail and Google sign-in, closed in the bots' own Chrome too: Gmail is read over IMAP with an app password.
GOOGLE_HOSTS = ("mail.google.com", "accounts.google.com")
_TRUE, _FALSE = ("1", "true", "yes", "on"), ("0", "false", "no", "off")


def parse(value: Optional[str]) -> bool:
    """SAFE_MODE as written in .env: on unless it clearly says off (missing or misspelt is on)."""
    return (value or "").strip().lower() not in _FALSE


def parse_sites(value: Optional[str]) -> Tuple[str, ...]:
    """SAFE_MODE_SITES as written: the sites it names, in SITES order; all six when it names none of them."""
    words = set(re.split(r"[\s,;]+", (value or "").split("#", 1)[0].strip().strip("'\"").lower()))
    return tuple(key for key in SITES if key in words) or tuple(SITES)


#: The repo's .env, read afresh on each check (common/paths.py and load_settings never keep SAFE_MODE
#: or SAFE_MODE_SITES in the environment).
REPO_ENV = Path(__file__).resolve().parent.parent / ".env"


def enabled(settings: Any = None) -> bool:
    """On when these settings say so, or when SAFE_MODE (in the environment, else the repo's .env) is not off.

    Either one is enough, so Settings built by hand (whose field defaults to off) still get
    safe mode from .env. linkedin_bot keeps the common settings under .naukri; both shapes are read.
    """
    flag = False
    if settings is not None:
        flag = bool(getattr(_source(settings, "safe_mode"), "safe_mode", False))
    return flag or env_file_enabled(REPO_ENV)


def _source(settings: Any, field: str) -> Any:
    inner = getattr(settings, "naukri", None)
    return inner if inner is not None and hasattr(inner, field) else settings


def _env_value(key: str, env_path: Path) -> Optional[str]:
    """`key` as the environment sets it, else as this .env file's last line for it does (None: neither)."""
    if key in os.environ:
        return os.environ[key]
    try:
        lines = Path(env_path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    value = None
    for line in lines:
        text = line.strip()
        if text.startswith("export "):
            text = text[len("export "):].strip()
        if text.startswith(key + "="):
            value = text.split("=", 1)[1].split("#", 1)[0].strip().strip("'\"")
    return value


def env_file_enabled(env_path: Path) -> bool:
    """Safe mode as SAFE_MODE in the environment sets it, else as this .env file does (no file: on)."""
    return parse(_env_value("SAFE_MODE", env_path))


def env_file_sites(env_path: Path) -> Tuple[str, ...]:
    """The sites safe mode keeps closed as the environment, else this .env file, sets them: () when it is off."""
    return parse_sites(_env_value(SITES_KEY, env_path)) if env_file_enabled(env_path) else ()


def closed_sites(settings: Any = None) -> Tuple[str, ...]:
    """The site keys safe mode keeps closed now, in SITES order: () when it is off.

    Settings loaded from a .env carry that file's SAFE_MODE_SITES; otherwise the environment,
    else the repo's .env, decides.
    """
    if not enabled(settings):
        return ()
    value = getattr(_source(settings, "safe_mode_sites"), "safe_mode_sites", None) if settings is not None else None
    return parse_sites(value if value is not None else _env_value(SITES_KEY, REPO_ENV))


def closes(site: str, settings: Any = None) -> bool:
    """True when safe mode keeps this site ("naukri", ...) closed now."""
    return site in closed_sites(settings)


def names(sites: Optional[Iterable[str]] = None) -> str:
    """'LinkedIn', 'LinkedIn or Naukri', 'LinkedIn, Naukri or Hirist': all six when none are given."""
    found = [site_name(key) for key in (sites or ()) if key in SITES] or [site_name(key) for key in SITES]
    return found[0] if len(found) == 1 else "%s or %s" % (", ".join(found[:-1]), found[-1])


def site_of(url: str) -> str:
    """The site key ("naukri", ...) when the address is on one of the six sites, else ""."""
    try:
        host = (urlsplit((url or "").strip()).hostname or "").lower().rstrip(".")
    except ValueError:
        return ""
    for key, (_, domains) in SITES.items():
        if any(host == domain or host.endswith("." + domain) for domain in domains):
            return key
    return ""


def site_name(key: str) -> str:
    return SITES.get(key, (key.capitalize(), ()))[0]


def is_google_sign_in(url: str) -> bool:
    """Gmail or Google's sign-in pages, which safe mode keeps out of the bots' Chrome."""
    try:
        host = (urlsplit((url or "").strip()).hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    return host in GOOGLE_HOSTS


def gmail_web_off(settings: Any = None, what: str = "Gmail in the bot's browser",
                  log: Optional[logging.Logger] = None) -> bool:
    """True (after saying why) when safe mode keeps Gmail's web pages closed to the bots."""
    if not enabled(settings):
        return False
    (log or logger).warning(
        "Safe mode is on, so %s was skipped: Gmail is read only with the app password "
        "(COMPANY_SITE_EMAIL and GMAIL_APP_PASSWORD in .env), never in the bot's browser." % what)
    return True


def message(what: str, sites: Optional[Iterable[str]] = None) -> str:
    """Why `what` was skipped, naming the closed sites (those of SAFE_MODE_SITES now when none are given)."""
    return ("Safe mode is on, so %s was skipped: Idrjo never opens or signs in to %s. Use the Job list and "
            "the profile drafts instead. To let the bot use it, set SAFE_MODE_SITES in .env to only the sites "
            "to keep closed, or SAFE_MODE=false for none."
            % (what, names(closed_sites() if sites is None else sites)))


def refuse(settings: Any, what: str, log: Optional[logging.Logger] = None, site: str = "") -> bool:
    """True (after saying why) when safe mode stops `what`; the caller then returns without a browser.

    `site` ("naukri", ...) is the site `what` opens: then only that site being closed stops it.
    """
    closed = closed_sites(settings)
    if not closed or (site and site not in closed):
        return False
    (log or logger).warning(message(what, closed))
    return True


def refuse_google(settings: Any, what: str, log: Optional[logging.Logger] = None) -> bool:
    """True when safe mode stops a Google sign-in in the bots' Chrome (Gmail is read over IMAP instead)."""
    if not enabled(settings):
        return False
    (log or logger).warning(
        "Safe mode is on, so %s was skipped: Idrjo never signs in to Google inside its own Chrome. "
        "Gmail is read with an app password (GMAIL_APP_PASSWORD in .env)." % what)
    return True


def blocked(settings: Any, url: str) -> str:
    """The name of the site safe mode keeps this address from, or "" when it may be opened."""
    key = site_of(url)
    return site_name(key) if key and key in closed_sites(settings) else ""


def domains(sites: Optional[Iterable[str]] = None) -> Tuple[str, ...]:
    """These sites' domains: all six sites' when none are given."""
    keys = tuple(sites or ()) or tuple(SITES)
    return tuple(domain for key in keys if key in SITES for domain in SITES[key][1])


def chrome_flag(sites: Optional[Iterable[str]] = None) -> str:
    """A Chrome switch under which these sites (all six when none are given, every subdomain too),
    Gmail and Google sign-in fail to resolve."""
    rules = []
    for domain in domains(sites):
        rules += ["MAP %s ~NOTFOUND" % domain, "MAP *.%s ~NOTFOUND" % domain]
    rules += ["MAP %s ~NOTFOUND" % host for host in GOOGLE_HOSTS]
    return "--host-resolver-rules=%s" % ", ".join(rules)
