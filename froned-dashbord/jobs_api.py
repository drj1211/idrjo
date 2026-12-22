"""The Job list and profile drafts for the dashboard: /api/jobs, /api/jobs/state, /api/jobs/applied, /api/drafts.

The list is joblist's file (jobs from the job-alert emails). "I applied" also goes into the bots'
ledger, so a job applied to by hand counts in Overview and Records like any other application.
"""

from __future__ import annotations

from typing import Any, Dict

from web import state

#: Bot Crew entries safe mode turns into "you do this by hand", with the site each opens. The LinkedIn
#: writer is not among them: its card only drafts a post; publishing is refused when it is asked for.
SAFE_MODE_BOTS = {"naukri": "naukri", "hirist": "hirist", "instahyre": "instahyre", "cutshort": "cutshort",
                  "wellfound": "wellfound", "profile": "naukri", "linkedin_profile": "linkedin",
                  "hirist_profile": "hirist", "instahyre_profile": "instahyre", "cutshort_profile": "cutshort",
                  "wellfound_profile": "wellfound"}


def safe_mode_bots(closed):
    """The Bot Crew entries the closed sites (safe_mode.closed_sites) leave to the person."""
    return [bot for bot, site in SAFE_MODE_BOTS.items() if site in closed]
#: Boards whose own "applied" is an application on the platform (Naukri's counts against its daily quota).
PLATFORMS = ("hirist", "instahyre", "cutshort", "wellfound", "linkedin", "foundit", "indeed", "iimjobs", "shine")
NAMES = {"linkedin": "LinkedIn", "naukri": "Naukri", "iimjobs": "IIMJobs", "foundit": "Foundit", "mail": "Email",
         "startups": "Startups", "company": "Company site"}
PUBLIC = ("id", "platform", "title", "company", "location", "experience", "salary", "skills", "posted", "url",
          "links", "mail", "first_seen", "updated_at", "score", "why", "gaps", "state", "applied_at", "ats")
#: The job board systems joblist.boards reads, as people write them.
ATS_NAMES = {"greenhouse": "Greenhouse", "lever": "Lever", "ashby": "Ashby", "workable": "Workable",
             "smartrecruiters": "SmartRecruiters"}


def _settings():
    from common.config import load_settings

    return load_settings(overrides={"db_path": str(state.database())})


def platform_name(platform: str) -> str:
    return NAMES.get(platform or "", (platform or "").capitalize() or "Email")


def public(job: Dict[str, Any]) -> Dict[str, Any]:
    entry = {key: job.get(key) for key in PUBLIC}
    entry["skills"] = list(job.get("skills") or [])
    entry["links"] = list(job.get("links") or [])
    entry["gaps"] = list(job.get("gaps") or [])
    entry["mail"] = dict(job.get("mail") or {})
    entry["state"] = job.get("state") or "new"
    entry["platform_name"] = platform_name(job.get("platform") or "")
    if job.get("ats"):  # a company's own job board: which system it runs on (Greenhouse, Lever, ...)
        entry["ats_name"] = ATS_NAMES.get(str(job["ats"]), str(job["ats"]).capitalize())
    if job.get("description"):  # the posting itself, for Tailor resume (company boards send it)
        entry["description"] = str(job["description"])[:4000]
    return entry


def boards_status(data: Dict[str, Any]) -> Dict[str, Any]:
    """The company job boards' last reading (python3 -m joblist.boards), for one line on the Job list."""
    found = data.get("boards") if isinstance(data.get("boards"), dict) else {}
    status: Dict[str, Any] = {key: found[key] if isinstance(found.get(key), int) else 0
                              for key in ("total", "read", "matched", "added")}
    status["failed"] = [{"name": str(item.get("name") or ""), "why": str(item.get("why") or "")}
                        for item in found.get("failed") or [] if isinstance(item, dict)][:10]
    status.update(checked_at=str(found.get("checked_at") or ""), error=str(found.get("error") or ""))
    return status


def gmail_status(settings: Any, data: Dict[str, Any]) -> Dict[str, Any]:
    from sites_bot.accounts import account_email

    address = account_email(settings) or ""
    password = bool((settings.gmail_app_password or "").strip())
    box = "use Connect Gmail on the Job list (it saves COMPANY_SITE_EMAIL and GMAIL_APP_PASSWORD in .env)"
    if not address and not password:
        problem = "Gmail is not connected: %s." % box
    elif not address:
        problem = "No Gmail address: %s." % box
    elif not password:
        problem = "No app password: %s." % box
    else:
        problem = str(data.get("check_error") or "")
    # joblist.mail's error when Gmail refused the saved address and app password: the Job list offers the box again.
    login_failed = bool(address and password and problem.startswith("Gmail sign-in failed"))
    return {"ready": bool(address and password), "account": address, "problem": problem, "login_failed": login_failed}


def listing() -> Dict[str, Any]:
    from common import safe_mode
    from joblist import store

    settings = _settings()
    data = store.load(settings)
    jobs = data.get("jobs", {})
    counts = {name: sum(1 for job in jobs.values() if (job.get("state") or "new") == name) for name in store.STATES}
    last = data.get("checked_at") or max((str(mail.get("at") or "") for mail in data.get("mails", {}).values()),
                                         default="")
    return {"jobs": [public(job) for job in store.listing(data)], "counts": counts,
            "gmail": gmail_status(settings, data), "last_check": last, "boards": boards_status(data),
            "safe_mode": safe_mode.enabled(settings),
            "safe_mode_sites": [safe_mode.site_name(site) for site in safe_mode.closed_sites(settings)]}


def set_state(body: Dict[str, Any]) -> Dict[str, Any]:
    """Not for me (skipped) or back to new. KeyError for a job not on the list, ValueError for anything else."""
    from joblist import store

    identity, wanted = str(body.get("id") or ""), str(body.get("state") or "")
    if not identity:
        raise ValueError("Choose a job.")
    if wanted not in ("skipped", "new"):
        raise ValueError("Choose Not for me or Restore.")
    why = "not for you" if wanted == "skipped" else "put back on the list"
    return {"ok": True, "job": public(store.set_state(_settings(), identity, wanted, why))}


def ledger_status(identity: str):
    """(status, counts against Naukri's daily quota) for a job applied to by hand."""
    from common.models import ApplyStatus

    board = state._board_of_job(identity)
    if board == "naukri":
        return ApplyStatus.APPLIED, True
    if board in PLATFORMS:
        return ApplyStatus.APPLIED_PLATFORM, False
    return ApplyStatus.APPLIED_EXTERNAL, False


def applied(body: Dict[str, Any]) -> Dict[str, Any]:
    """Mark a job applied: in the bots' ledger (once) and on the list."""
    from common.ledger import Ledger
    from common.models import ApplyResult
    from joblist import score, store

    identity = str(body.get("id") or "")
    if not identity:
        raise ValueError("Choose a job.")
    settings = _settings()
    job = store.load(settings).get("jobs", {}).get(identity)
    if job is None:
        raise KeyError(identity)
    status, quota = ledger_status(identity)
    with Ledger(str(state.database())) as ledger:
        if ledger.has_applied(identity):
            recorded = "already"
        else:
            ledger.record_seen(score.posting(job), score=job.get("score"), gaps=list(job.get("gaps") or []))
            ledger.record_attempt(
                ApplyResult(job_id=identity, url=str(job.get("url") or ""), status=status,
                            detail="Applied by hand (Job list)", quota_consumed=quota),
                title=str(job.get("title") or ""), company=str(job.get("company") or ""))
            recorded = str(getattr(status, "value", status))
    updated = store.set_state(settings, identity, "applied", "you applied by hand")
    return {"ok": True, "job": public(updated), "recorded": recorded}


def drafts() -> Dict[str, Any]:
    """The saved profile drafts (python3 -m drafts), with the sites' length limits."""
    empty = {"exists": False, "path": "user/drafts/profiles.json", "error": "", "made_at": "", "ai": False,
             "limits": {}, "naukri": {}, "linkedin": {}}
    try:
        from drafts import profiles
    except ImportError:
        return dict(empty, error="The drafts writer is not installed.")
    empty["limits"] = getattr(profiles, "LIMITS", {})
    try:
        saved = profiles.load(_settings())
    except (OSError, ValueError) as exc:
        return dict(empty, error="The saved drafts could not be read: %s" % exc)
    if not saved:
        return empty
    return dict(empty, exists=True, made_at=str(saved.get("made_at") or ""), ai=bool(saved.get("ai")),
                naukri=dict(saved.get("naukri") or {}), linkedin=dict(saved.get("linkedin") or {}))
