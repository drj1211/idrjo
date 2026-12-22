"""Connect Gmail from the Job list: test an app password over IMAP, then keep it in this computer's .env.

The job-alert reader and the recruiter-mail reader sign in to Gmail over IMAP with an app password.
This sets that up without anyone editing .env by hand:

* the address and the 16-letter app password are checked first;
* then Gmail is asked, with the same host, TLS and timeout the readers use (diagnose.gmail._connect);
* only when Gmail lets them in are COMPANY_SITE_EMAIL and GMAIL_APP_PASSWORD written into .env:
  the line replaced where it is (or added at the end), every other line and comment kept, the
  file written atomically with mode 0600;
* and this process's environment gets them too, so the dashboard sees them at once. The runs it
  starts read .env afresh (web.runner.inherited_environment), so they need nothing more.

The password is never sent back, logged, or written anywhere but .env.
"""

from __future__ import annotations

import imaplib
import logging
import os
import re
import ssl
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

logger = logging.getLogger(__name__)

ADDRESS_KEY, PASSWORD_KEY = "COMPANY_SITE_EMAIL", "GMAIL_APP_PASSWORD"
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
APP_PASSWORD = re.compile(r"[A-Za-z]{16}")

REFUSED = "Google refused this app password. Check that 2-Step Verification is on and copy the 16 letters again."
IMAP_OFF = ("Gmail has IMAP turned off for this account. Turn it on in Gmail settings "
            "(Forwarding and POP/IMAP), then connect again.")
OFFLINE = "Could not reach Gmail. Check the internet connection and try again."
WRONG = ("Google says the address or the app password is wrong for %s. Make sure you created the app password "
         "while signed in to this same Google account, then copy the 16 letters again (or make a new one).")
NOT_APP_PASSWORD = ("Google wants an app password here, not your normal Google password. Make one at "
                    "myaccount.google.com/apppasswords and paste its 16 letters.")
BLOCKED = ("Google blocked this sign-in as unusual. Open Google's \"Security alert\" email or "
           "myaccount.google.com/notifications, confirm it was you, then press Connect again.")
BUSY = "Gmail is busy right now. Wait a few minutes, then press Connect again."


class ConnectError(ValueError):
    """Why the connection was not saved, in plain English, with the HTTP status to answer with."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def clean(body: Any) -> Tuple[str, str]:
    """(address, app password) from the form: spaces taken out of the password, both checked."""
    if not isinstance(body, dict):
        raise ConnectError("Enter your Gmail address and app password.")
    address = str(body.get("email") or "").strip().lower()
    password = re.sub(r"\s+", "", str(body.get("app_password") or ""))
    if not address:
        raise ConnectError("Enter your Gmail address.")
    if len(address) > 254 or not EMAIL.fullmatch(address):
        raise ConnectError("That is not an email address. Enter your Gmail address, like name@gmail.com.")
    if not password:
        raise ConnectError("Paste the app password from Google.")
    if not APP_PASSWORD.fullmatch(password):
        raise ConnectError("A Google app password is 16 letters (Google shows them in 4 groups of 4). Copy it again.")
    return address, password


def check_login(address: str, password: str, factory: Optional[Callable[..., Any]] = None) -> None:
    """Sign in to Gmail over IMAP as the job-alert reader does; ConnectError when Gmail does not let it in."""
    from sites_bot.inbox import GMAIL_IMAP, IMAP_TIMEOUT_S

    imap = None
    try:
        imap = (factory or imaplib.IMAP4_SSL)(GMAIL_IMAP, ssl_context=ssl.create_default_context(),
                                              timeout=IMAP_TIMEOUT_S)
        imap.login(address, password)
    except imaplib.IMAP4.abort:
        # The connection dropped mid-way: a network problem, not a wrong password.
        raise ConnectError(OFFLINE, 503) from None
    except imaplib.IMAP4.error as exc:
        raise refusal(google_reply(exc), address) from None
    except OSError:  # no network, DNS, timeout, TLS (ssl.SSLError is an OSError)
        raise ConnectError(OFFLINE, 503) from None
    finally:
        if imap is not None:
            try:
                imap.logout()
            except (OSError, imaplib.IMAP4.error):
                pass


def google_reply(exc: BaseException) -> str:
    """Gmail's own words for a refused sign-in, on one line. They never contain the password."""
    arg = exc.args[0] if exc.args else ""
    text = arg.decode("utf-8", "replace") if isinstance(arg, bytes) else str(arg)
    return " ".join(text.split())[:240]


def refusal(reply: str, address: str) -> ConnectError:
    """What Gmail's refusal means and what to do about it, in plain English (logged without the password)."""
    logger.warning("Gmail did not accept the Job list sign-in: %s", reply or "no reason given")
    text = reply.lower()
    if "imap" in text and ("disabled" in text or "not enabled" in text):
        return ConnectError(IMAP_OFF)
    if "application-specific password" in text:
        return ConnectError(NOT_APP_PASSWORD)
    if "web browser" in text or "web login" in text or "weblogin" in text:
        return ConnectError(BLOCKED)
    if "authenticationfailed" in text or "invalid credentials" in text:
        return ConnectError(WRONG % address)
    if any(word in text for word in ("unavailable", "temporary", "too many", "exceeded", "try again later")):
        return ConnectError(BUSY, 503)
    return ConnectError("%s Google said: %s" % (REFUSED, reply) if reply else REFUSED)


def _key_of(line: str) -> Tuple[str, str]:
    """(KEY, "export " or "") for a KEY=value line of .env; ("", "") for comments, blanks and the rest."""
    text = line.strip()
    if not text or text.startswith("#") or "=" not in text:
        return "", ""
    prefix = ""
    if text.startswith("export "):
        prefix, text = "export ", text[len("export "):].lstrip()
    return text.split("=", 1)[0].strip(), prefix


def save(env_file: Path, values: Dict[str, str]) -> None:
    """Set these keys in .env: each one's line replaced where it is (repeats dropped), new ones added at the end."""
    from common.shared_files import atomic_write_text, locked_file

    with locked_file(env_file) as path:
        lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
        kept, written = [], set()
        for line in lines:
            key, prefix = _key_of(line)
            if key not in values:
                kept.append(line)
            elif key not in written:
                kept.append("%s%s=%s" % (prefix, key, values[key]))
                written.add(key)
        kept += ["%s=%s" % (key, value) for key, value in values.items() if key not in written]
        if path.is_file():
            path.chmod(0o600)  # atomic_write_text keeps the mode of the file it replaces (0600 when new)
        atomic_write_text(path, "\n".join(kept) + "\n")


def connect(body: Any, env_file: Path, factory: Optional[Callable[..., Any]] = None) -> Dict[str, Any]:
    """Check, test with Gmail, then save. Returns {"ok", "ready", "account"}; never the password."""
    address, password = clean(body)
    check_login(address, password, factory)
    values = {ADDRESS_KEY: address, PASSWORD_KEY: password}
    save(Path(env_file), values)
    os.environ.update(values)
    logger.info("Gmail connected from the Job list; COMPANY_SITE_EMAIL and GMAIL_APP_PASSWORD saved in .env.")
    return {"ok": True, "ready": True, "account": address}
