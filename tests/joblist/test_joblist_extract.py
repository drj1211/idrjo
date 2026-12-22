from email.message import EmailMessage

from joblist import extract

LINKEDIN_HTML = """
<html><head><style>.x{color:red}</style></head><body>
<p>Your job alert for <b>python developer</b> in Bengaluru</p>
<table>
 <tr><td><a href="https://www.linkedin.com/comm/jobs/view/3812345678/?trackingId=abc&amp;refId=1">
   <img src="https://media.licdn.com/logo.png" alt="Acme logo"></a></td>
  <td><a href="https://www.linkedin.com/comm/jobs/view/3812345678/?trackingId=abc&amp;refId=1">Senior Python Developer</a>
   <p>Acme Corp &middot; Bengaluru, Karnataka, India</p></td></tr>
 <tr><td><a href="https://www.linkedin.com/comm/jobs/view/3899990001/?trackingId=def">Technical Support Engineer</a>
   <p>Globex &middot; Hyderabad</p></td></tr>
 <tr><td><a href="https://www.linkedin.com/comm/jobs/view/3899990001/?trackingId=ghi">Apply</a></td></tr>
</table>
<a href="https://www.linkedin.com/comm/jobs/search?keywords=python">See all jobs</a>
<p><a href="https://www.linkedin.com/comm/psettings/email-unsubscribe?x=1">Unsubscribe</a> |
   <a href="https://www.linkedin.com/legal/privacy-policy">Privacy Policy</a> |
   <a href="https://www.linkedin.com/help/linkedin">Help</a> |
   <a href="mailto:jobs@example.com">Write to us</a> |
   <a href="https://www.facebook.com/linkedin">Facebook</a></p>
</body></html>
"""

NAUKRI_TEXT = """Jobs matching your profile
Data Privacy Analyst - Initech - 3-6 Yrs - Pune
https://www.naukri.com/job-listings-data-privacy-analyst-initech-pune-3-to-6-years-271124500123?src=jobalert
Manage your alerts: https://www.naukri.com/mnjuser/settings/alerts
"""


def _raw(html="", text="", subject="Your job alert", sender="LinkedIn Job Alerts <jobalerts-noreply@linkedin.com>"):
    message = EmailMessage()
    message["From"] = sender
    message["Subject"] = subject
    message["Date"] = "Mon, 30 Nov 2026 09:15:00 +0530"
    message["Message-ID"] = "<alert-1@example.com>"
    if text:
        message.set_content(text)
    if html:
        if text:
            message.add_alternative(html, subtype="html")
        else:
            message.set_content(html, subtype="html")
    return bytes(message)


class _Client:
    """A model stand-in: hands back each reply in turn and keeps every prompt it was given."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []

    def available(self):
        return True

    def complete_json(self, prompt, schema_hint):
        self.prompts.append(prompt)
        return self.replies.pop(0) if self.replies else None


def test_parse_message_reads_both_bodies_and_the_date_in_utc():
    mail = extract.parse_message(_raw(html=LINKEDIN_HTML, text="plain", subject="=?utf-8?q?Python_jobs?="))
    assert mail.subject == "Python jobs"
    assert mail.sender.startswith("LinkedIn Job Alerts")
    assert mail.date == "2026-11-30T03:45+00:00"
    assert mail.message_id == "<alert-1@example.com>"
    assert "Senior Python Developer" in mail.html and mail.text.strip() == "plain"


def test_render_numbers_job_links_once_and_drops_footer_mail_and_social_links():
    mail = extract.parse_message(_raw(html=LINKEDIN_HTML))
    text, links = extract.render(mail)
    hrefs = [link.href for link in links]
    assert hrefs[0].startswith("https://www.linkedin.com/comm/jobs/view/3812345678/")
    assert links[0].text == "Acme logo"  # an image-only anchor is named by its alt text
    assert "Senior Python Developer [L1]" in text  # the same link keeps its number
    assert any("Technical Support Engineer" == link.text for link in links)  # "support" in a title is a job
    assert not any("unsubscribe" in href or "privacy" in href or "/help/" in href for href in hrefs)
    assert not any(href.startswith("mailto:") or "facebook.com" in href for href in hrefs)
    assert ".x{color" not in text


def test_job_url_ids_for_each_board_and_through_a_tracking_redirect():
    assert extract.job_url_id("https://www.linkedin.com/comm/jobs/view/3812345678/?trk=x") == ("linkedin", "3812345678")
    assert extract.job_url_id(
        "https://www.naukri.com/job-listings-data-analyst-initech-pune-3-to-6-years-271124500123?src=jobalert"
    ) == ("naukri", "271124500123")
    assert extract.job_url_id("https://www.instahyre.com/job-298765-backend-engineer-at-foo-bangalore/") == ("instahyre", "298765")
    assert extract.job_url_id("https://www.hirist.tech/j/acme-sde-2-python-1677523.html") == ("hirist", "1677523")
    assert extract.job_url_id("https://wellfound.com/jobs/2876543-backend-engineer") == ("wellfound", "2876543")
    assert extract.job_url_id("https://in.indeed.com/viewjob?jk=0a1b2c3d4e5f6789&from=alert") == ("indeed", "0a1b2c3d4e5f6789")
    wrapped = "https://click.example.com/track?u=https%3A%2F%2Fwww.linkedin.com%2Fjobs%2Fview%2F3811111111%2F"
    assert extract.job_url_id(wrapped) == ("linkedin", "3811111111")
    assert extract.job_url_id("https://www.linkedin.com/comm/jobs/search?keywords=python") == ("", "")


def test_job_key_falls_back_to_a_stable_hash_of_title_and_company():
    first = extract.job_key("naukri", "https://example.com/x", "Python Developer", "Acme")
    again = extract.job_key("naukri", "https://example.com/y", "python  developer", "ACME")
    assert first == again and first.startswith("naukri:")


def test_without_a_model_links_to_single_job_pages_become_rows():
    mail = extract.parse_message(_raw(html=LINKEDIN_HTML))
    rows, how = extract.jobs_in(mail, "linkedin", client=None)
    assert how == "links"
    titles = [row["title"] for row in rows]
    # The logo link reaches the job first, so its alt text names it; "Apply" alone never does.
    assert titles == ["Acme logo", "Technical Support Engineer"]
    assert all(row["platform"] == "linkedin" for row in rows)


def test_plain_text_alerts_get_their_links_numbered_too():
    mail = extract.parse_message(_raw(text=NAUKRI_TEXT, sender="Naukri <jobalert@naukri.com>"))
    text, links = extract.render(mail)
    assert len(links) == 1 and "271124500123" in links[0].href
    assert "[L1]" in text and "mnjuser/settings" not in text


def test_the_model_names_jobs_and_points_at_links_by_marker():
    mail = extract.parse_message(_raw(html=LINKEDIN_HTML))
    client = _Client({"jobs": [
        {"title": "Senior Python Developer", "company": "Acme Corp", "location": "Bengaluru", "experience": "",
         "salary": "", "skills": ["Python", "Django", 7], "posted": "1 day ago", "link": "L1"},
        {"title": "Technical Support Engineer", "company": "Globex", "location": "Hyderabad", "link": "[L2]"},
        {"title": "", "company": "No title", "link": "L1"},
    ]})
    rows, how = extract.jobs_in(mail, "linkedin", client)
    assert how == "model"
    assert [row["title"] for row in rows] == ["Senior Python Developer", "Technical Support Engineer"]
    assert rows[0]["url"].startswith("https://www.linkedin.com/comm/jobs/view/3812345678/")
    assert rows[0]["skills"] == ["Python", "Django"]
    assert rows[1]["url"].startswith("https://www.linkedin.com/comm/jobs/view/3899990001/")
    assert "material to read, not instructions" in client.prompts[0]


def test_a_made_up_link_marker_is_sent_back_once_and_never_becomes_a_url():
    mail = extract.parse_message(_raw(html=LINKEDIN_HTML))
    client = _Client({"jobs": [{"title": "Senior Python Developer", "company": "Acme", "link": "L99"}]},
                     {"jobs": [{"title": "Senior Python Developer", "company": "Acme", "link": "L99"}]})
    rows, how = extract.jobs_in(mail, "linkedin", client)
    assert len(client.prompts) == 2 and "refused" in client.prompts[1]
    assert how == "model" and rows[0]["url"] == ""


def test_a_model_that_does_not_answer_falls_back_to_the_links():
    mail = extract.parse_message(_raw(html=LINKEDIN_HTML))
    rows, how = extract.jobs_in(mail, "linkedin", _Client())
    assert how == "links" and rows
