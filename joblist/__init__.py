"""The job list: openings that reached the candidate as job-alert emails.

Job boards (Naukri, LinkedIn, Instahyre, Hirist, Cutshort, Wellfound, Indeed, ...)
mail alerts of new openings. With safe mode on, the app never opens those sites,
so the alert itself is the lead: joblist.mail reads the alerts from Gmail over
IMAP with an app password, joblist.extract turns each email into job rows,
joblist.store keeps the list, and the dashboard's Job list page shows it with
"Open job", "Tailor resume", "I applied" and "Not for me".
"""
