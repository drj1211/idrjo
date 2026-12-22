import re
from datetime import datetime
from email.message import EmailMessage

from common.models import Settings
from joblist import mail, store

LINKEDIN_ALERT = """<html><body>
<a href="https://www.linkedin.com/comm/jobs/view/3812345678/?trk=a">Senior Python Developer</a> Acme Corp
<a href="https://www.linkedin.com/comm/jobs/view/3899990001/?trk=b">Backend Engineer</a> Globex
<a href="https://www.linkedin.com/comm/psettings/email-unsubscribe">Unsubscribe</a>
</body></html>"""
NAUKRI_ALERT = ("Jobs for you\nData Analyst - Initech - Pune\n"
                "https://www.naukri.com/job-listings-data-analyst-initech-pune-2-to-5-years-271124500123?src=jobalert\n")


def _message(uid, sender, subject, html="", text="body"):
    message = EmailMessage()
    message["From"] = sender
    message["Subject"] = subject
    message["Date"] = "Tue, 01 Dec 2026 08:%02d:00 +0530" % uid
    message["Message-ID"] = "<m%d@example.com>" % uid
    message.set_content(text)
    if html:
        message.add_alternative(html, subtype="html")
    return bytes(message)


MESSAGES = {
    11: _message(11, "LinkedIn Job Alerts <jobalerts-noreply@linkedin.com>",
                 "“python developer”: Acme Corp - Senior Python Developer and more", LINKEDIN_ALERT),
    12: _message(12, "LinkedIn <messages-noreply@linkedin.com>", "Priya sent you a message"),
    13: _message(13, "Naukri <jobalert@naukri.com>", "Jobs for you: Data Analyst and 4 more", text=NAUKRI_ALERT),
    14: _message(14, "Naukri <info@naukri.com>", "Your OTP for login is 482913"),
    15: _message(15, "Naukri <jobalert@naukri.com>", "New jobs matching your profile", text=NAUKRI_ALERT),
}


class FakeImap:
    """Just enough of imaplib.IMAP4_SSL for diagnose.gmail's helpers and joblist.mail."""

    def __init__(self):
        self.commands = []

    def select(self, folder, readonly=False):
        self.commands.append(("SELECT", folder, readonly))
        return "OK", [b"%d" % len(MESSAGES)]

    def uid(self, command, *args):
        self.commands.append((command,) + args)
        if command == "SEARCH":
            return "OK", [b" ".join(b"%d" % uid for uid in MESSAGES)]
        uids, what = args
        wanted = [int(uid) for uid in (uids.decode() if isinstance(uids, bytes) else uids).split(",")]
        data = []
        for uid in wanted:
            raw = MESSAGES[uid]
            if "HEADER.FIELDS" in what:
                head = raw.split(b"\n\n", 1)[0] + b"\n\n"
                data += [(b"%d (UID %d BODY[HEADER.FIELDS (FROM)] {%d}" % (uid, uid, len(head)), head), b")"]
            else:
                data += [(b"%d (UID %d BODY[] {%d}" % (uid, uid, len(raw)), raw), b")"]
        return "OK", data

    def logout(self):
        self.commands.append(("LOGOUT",))


def _settings(tmp_path, **over):
    values = dict(data_dir=str(tmp_path / "inputs"), report_dir=str(tmp_path / "reports"),
                  company_site_email="me@gmail.com", gmail_app_password="abcd efgh ijkl mnop")
    values.update(over)
    return Settings(**values)


def test_is_alert_keeps_alerts_and_drops_messages_otps_and_leads():
    assert mail.is_alert("LinkedIn Job Alerts <jobalerts-noreply@linkedin.com>", "“python”: Acme - Dev and more") == (True, "linkedin")
    assert mail.is_alert("LinkedIn <jobs-listings@linkedin.com>", "Acme is hiring for a Python Developer")[0]
    assert mail.is_alert("LinkedIn <messages-noreply@linkedin.com>", "Priya sent you a message")[0] is False
    assert mail.is_alert("LinkedIn <notifications-noreply@linkedin.com>", "New jobs for you")[0] is False
    assert mail.is_alert("Naukri <jobalert@naukri.com>", "Jobs for you: Data Analyst and 4 more") == (True, "naukri")
    assert mail.is_alert("Naukri <info@naukri.com>", "Your OTP for login is 482913")[0] is False
    assert mail.is_alert("Naukri <info@naukri.com>", "Interview scheduled with Initech")[0] is False
    assert mail.is_alert("Recruiter <priya@initech.com>", "Jobs for you")[0] is False  # not a board


def test_query_searches_every_board_domain_over_whole_days():
    text = mail.query(2)
    assert text.startswith("newer_than:2d from:(") and "naukri.com" in text and "linkedin.com" in text


def test_collect_lists_the_jobs_of_new_alerts_read_with_peek_only(tmp_path):
    settings = _settings(tmp_path, gmail_app_password="")
    assert "GMAIL_APP_PASSWORD" in mail.collect(settings)["error"]

    settings = _settings(tmp_path)
    store.save(settings, lambda data: store.remember_mail(data, "<m15@example.com>", "seen before", 1, "links"))
    imap = FakeImap()
    logins = []

    def connect(address, password):
        logins.append((address, password))
        return imap

    result = mail.collect(settings, days=2, client=None, connect=connect, now=datetime(2026, 12, 1, 9, 0))
    assert logins == [("me@gmail.com", "abcdefghijklmnop")]
    assert result["error"] == "" and result["mails"] == 2 and result["added"] == 3
    jobs = store.load(settings)["jobs"]
    assert set(jobs) == {"linkedin:3812345678", "linkedin:3899990001", "271124500123"}
    assert jobs["271124500123"]["platform"] == "naukri"
    assert jobs["linkedin:3812345678"]["mail"]["subject"].startswith("“python developer”")
    fetched = [command for command in imap.commands if command[0] == "FETCH"]
    assert all("PEEK" in str(command[-1]) for command in fetched)  # nothing is marked read
    bodies = {int(command[1]) for command in fetched if command[-1] == "(BODY.PEEK[])"}
    assert bodies == {11, 13}  # the message, the OTP and the email read before are never opened
    assert not any(command[0] in ("STORE", "APPEND", "COPY", "EXPUNGE") for command in imap.commands)

    again = mail.collect(settings, days=2, client=None, connect=lambda address, password: FakeImap())
    assert again["mails"] == 0 and again["added"] == 0


def test_a_failed_sign_in_is_reported(tmp_path):
    result = mail.collect(_settings(tmp_path), connect=lambda address, password: None)
    assert "sign-in failed" in result["error"]
    assert store.load(_settings(tmp_path))["jobs"] == {}


def test_identity_keeps_naukri_ids_bare_like_the_naukri_bot():
    assert mail.identity({"url": "https://www.naukri.com/job-listings-x-y-271124500123"}) == "271124500123"
    assert mail.identity({"url": "https://www.linkedin.com/jobs/view/3812345678/"}) == "linkedin:3812345678"
    assert re.fullmatch(r"hirist:[0-9a-f]{12}", mail.identity({"platform": "hirist", "title": "SDE", "company": "Acme"}))
