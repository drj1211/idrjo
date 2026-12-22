"""Read job-alert emails from Gmail over IMAP and add their jobs to the job list.

Only IMAP with an app password is used: the app never opens Gmail or a job board
in a browser for this. Every message is read with BODY.PEEK, so nothing is marked
read, and each email is read once (its Message-ID is remembered in the list).
"""

import imaplib
import logging
import re
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from common.models import Settings
from diagnose import gmail, mail_rules
from joblist import extract, store

logger = logging.getLogger(__name__)

SEARCH_FOLDER = "[Gmail]/All Mail"
#: Newest alert emails read per run; the rest wait for the next run (each is read once).
MAX_MAILS = 25

#: Boards whose alert emails list openings, as diagnose.mail_rules names them.
ALERT_PLATFORMS = ("naukri", "linkedin", "instahyre", "hirist", "cutshort", "wellfound", "indeed", "foundit",
                   "shine", "iimjobs")
ALERT_DOMAINS = ("naukri.com", "naukri.in", "linkedin.com", "instahyre.com", "hirist.tech", "hirist.com",
                 "cutshort.io", "wellfound.com", "angel.co", "indeed.com", "foundit.in", "monsterindia.com",
                 "shine.com", "iimjobs.com")
#: Subjects that are account mail, messages or social notices, never a list of openings.
_NOT_ALERT = re.compile(
    r"\b(otp|one[- ]time|verification|verify|password|security|sign[- ]?in|log[- ]?in|invoice|receipt|payment|"
    r"sent you a message|new message|message from|invitation|invited you|connect(ion)?s?|endorse|congratulat|"
    r"birthday|anniversary|commented|reacted|mentioned|your post|viewed your|profile views?|appeared in)\b", re.I)


def query(days: int) -> str:
    return "newer_than:%dd from:(%s)" % (max(1, int(days)), " OR ".join(ALERT_DOMAINS))


def _local_part(sender: str) -> str:
    match = re.search(r"([\w.+-]+)@", sender or "")
    return match.group(1).lower() if match else ""


def is_alert(sender: str, subject: str) -> Tuple[bool, str]:
    """(whether this email may list openings, its platform), from the sender and subject alone.

    The model still decides what is in it; this only keeps account mail, messages and
    the boards' social notices from costing a model call.
    """
    verdict = mail_rules.classify(sender, subject)
    if verdict.platform not in ALERT_PLATFORMS or _NOT_ALERT.search(subject or ""):
        return False, verdict.platform
    if verdict.platform == "linkedin" and "job" not in _local_part(sender):
        # LinkedIn mails openings only from its jobs senders (jobalerts-noreply@, jobs-listings@, ...);
        # every other LinkedIn sender is messages, invitations or the feed.
        return False, verdict.platform
    if verdict.kind == "JOB_ALERT":
        return True, verdict.platform
    if verdict.kind == "PROMO":
        return verdict.rule == "automated-platform-sender", verdict.platform
    if verdict.kind == "RECRUITER_OUTREACH":
        return verdict.automated, verdict.platform
    return verdict.kind == "OTHER", verdict.platform


def identity(row: Dict[str, Any]) -> str:
    """The id a job is listed under; a Naukri job keeps the bare number the Naukri bot uses."""
    board, job_id = extract.job_url_id(row.get("url") or "")
    if job_id:
        return job_id if board == "naukri" else "%s:%s" % (board, job_id)
    return extract.job_key(row.get("platform") or "", row.get("url") or "", row.get("title") or "",
                           row.get("company") or "")


def _fetch_raw(imap: imaplib.IMAP4_SSL, uid: bytes) -> bytes:
    try:
        status, data = imap.uid("FETCH", uid, "(BODY.PEEK[])")
    except imaplib.IMAP4.error as exc:
        logger.warning("Could not read one alert email: %s", exc)
        return b""
    if status != "OK":
        return b""
    for item in data or []:
        if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], bytes):
            return item[1]
    return b""


def account(settings: Settings) -> Tuple[str, str]:
    """(address, app password) the alerts are read from; ("", "") when either is missing."""
    from sites_bot.accounts import account_email

    address = account_email(settings)
    password = (settings.gmail_app_password or "").replace(" ", "")
    return (address, password) if address and password else ("", "")


def read_alerts(settings: Settings, days: int, known: Callable[[str], bool], limit: int = MAX_MAILS,
                connect: Callable[[str, str], Any] = gmail._connect) -> Tuple[List[Tuple[extract.AlertMail, str]], str]:
    """([(email, platform)] for the newest unread-by-us alert emails, error text or "")."""
    address, password = account(settings)
    if not address or not password:
        return [], ("Job alerts are read with a Gmail app password. Put GMAIL_APP_PASSWORD and your Gmail "
                    "address (COMPANY_SITE_EMAIL) in .env.")
    imap = connect(address, password)
    if imap is None:
        return [], "Gmail sign-in failed (wrong app password, IMAP turned off, or no network)."
    found: List[Tuple[extract.AlertMail, str]] = []
    try:
        if not gmail._select(imap, SEARCH_FOLDER):
            return [], "Could not open %s in Gmail." % SEARCH_FOLDER
        uids = gmail._search(imap, "X-GM-RAW", '"%s"' % query(days))
        headers = gmail._fetch_headers(imap, uids)
        headers.sort(key=lambda item: str(item[1].get("date") or ""), reverse=True)
        for uid, header in headers:
            if len(found) >= limit:
                break
            message_id = header.get("message_id") or ""
            if message_id and known(message_id):
                continue
            wanted, platform = is_alert(header.get("from", ""), header.get("subject", ""))
            if not wanted:
                continue
            raw = _fetch_raw(imap, uid)
            if not raw:
                continue
            mail = extract.parse_message(raw)
            mail.message_id = mail.message_id or message_id
            mail.date = mail.date or header.get("date", "")
            found.append((mail, platform))
    finally:
        try:
            imap.logout()
        except (OSError, imaplib.IMAP4.error):
            pass
    return found, ""


Scorer = Callable[[List[Dict[str, Any]]], Dict[str, Dict[str, Any]]]


def collect(settings: Settings, days: int = 2, client: Any = None, limit: int = MAX_MAILS,
            score: Optional[Scorer] = None,
            connect: Callable[[str, str], Any] = gmail._connect, now: Optional[datetime] = None) -> Dict[str, Any]:
    """Read the new alert emails, add their jobs to the list, score the new ones. Returns the counts.

    `score(new jobs)` returns {id: {"score", "why", "gaps"}}, which is saved onto the list.
    """
    data = store.load(settings)
    known = set(data.get("mails", {}))
    mails, error = read_alerts(settings, days, lambda message_id: message_id in known, limit, connect)
    result: Dict[str, Any] = {"mails": len(mails), "jobs": 0, "added": 0, "error": error, "how": {}}
    checked = store._now(now)
    if error:
        store.save(settings, lambda current: current.update(checked_at=checked, check_error=error))
        return result
    batches: List[Tuple[extract.AlertMail, List[Dict[str, Any]], str]] = []
    for mail, platform in mails:
        rows, how = extract.jobs_in(mail, platform, client)
        for row in rows:
            row["id"] = identity(row)
        batches.append((mail, rows, how))
        result["jobs"] += len(rows)
        result["how"][how] = result["how"].get(how, 0) + 1
        logger.info("  %s: %d job%s (%s) - %s", platform, len(rows), "" if len(rows) == 1 else "s", how,
                    mail.subject[:90])

    def change(current: Dict[str, Any]) -> List[str]:
        added: List[str] = []
        for mail, rows, how in batches:
            meta = {"from": mail.sender, "subject": mail.subject, "date": mail.date, "message_id": mail.message_id}
            added += store.merge(current, rows, meta, now)
            store.remember_mail(current, mail.message_id, mail.subject, len(rows), how, now)
        store.prune(current, now)
        current.update(checked_at=checked, check_error="")
        return added

    added = store.save(settings, change)
    result["added"] = len(added)
    if added and score is not None:
        result["scored"] = score_listed(settings, added, score)
    return result


def score_listed(settings: Settings, ids: List[str], score: Scorer) -> int:
    """Score these listed jobs and save the scores; how many were saved (a failure leaves them unscored)."""
    wanted = set(ids)
    jobs = [job for job in store.load(settings).get("jobs", {}).values() if job.get("id") in wanted]
    try:
        scores = score(jobs) if jobs else {}
    except Exception as exc:  # noqa: BROAD_EXCEPT_OK - a failed score leaves the jobs listed, unscored
        logger.warning("Scoring the new jobs failed: %s", exc)
        return 0
    return store.save(settings, lambda current: store.set_scores(current, scores)) if scores else 0


def add_found(settings: Settings, rows: List[Dict[str, Any]], source: str, why: str,
              now: Optional[datetime] = None) -> List[str]:
    """Jobs found some other way (a startup post whose link is on a site Idrjo stays away from) to apply to by hand."""
    for row in rows:
        row["id"] = identity(row)
    meta = {"from": source, "subject": "", "date": "", "message_id": ""}
    return store.save(settings, lambda current: store.merge(current, rows, meta, now, why=why))
