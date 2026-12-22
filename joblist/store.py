"""The job list on disk: user/inputs/joblist.json.

    {
      "jobs": {
        "<id>": {
          "id": "linkedin:3812345678",          # the board's own job id when the link names one
          "platform": "linkedin",
          "title": "", "company": "", "location": "", "experience": "", "salary": "",
          "skills": [], "posted": "", "url": "", "links": [],     # links: the same job sent by another alert
          "mail": {"from": "", "subject": "", "date": "", "message_id": ""},
          "first_seen": ISO, "updated_at": ISO,
          "score": 0-100 or null, "why": "", "gaps": [],
          "state": "new" | "applied" | "skipped", "applied_at": "",
          "history": [{"at": ISO, "state": "...", "why": "..."}]
        }
      },
      "mails": {"<Message-ID>": {"at": ISO, "subject": "", "jobs": 3, "how": "model" | "links" | "none"}},
      "checked_at": ISO, "check_error": "",     # the last time Gmail was read, and its problem if any
      "boards": {"checked_at": ISO, "total": 0, "read": 0, "failed": [...], ...}  # joblist.boards' last reading
    }

Jobs from company job boards (joblist.boards) also carry "ats", "board" and "description".

A job is the same job when its id matches, or when another alert names the same
title at the same company; the second link is kept under "links". A job keeps its
state when it is seen again, so "Not for me" stays hidden and "I applied" stays applied.
"""

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from common.models import Settings
from common.shared_files import atomic_write_text, locked_file

FILE_NAME = "joblist.json"
STATES = ("new", "applied", "skipped")
HISTORY_LIMIT = 12
#: How long a job nobody acted on stays on the list.
KEEP_DAYS = 30
#: How long a read email is remembered, so the next run does not read it again.
MAIL_DAYS = 45
#: Kept from a row when it has them: a company board's system and name, and the posting's text.
EXTRA_FIELDS = ("ats", "board", "description")


def path(settings: Settings) -> Path:
    return Path(settings.data_dir) / FILE_NAME


def _now(now: Optional[datetime] = None) -> str:
    return (now or datetime.now()).isoformat(timespec="seconds")


def _norm(text: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").casefold()).strip()


def _empty() -> Dict[str, Any]:
    return {"jobs": {}, "mails": {}}


def _read(target: Path) -> Dict[str, Any]:
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _empty()
    except ValueError as exc:
        raise ValueError("The job list %s is not valid JSON: %s" % (target, exc))
    if not isinstance(payload, dict):
        raise ValueError("The job list %s is not a JSON object" % target)
    jobs = payload.get("jobs") if isinstance(payload.get("jobs"), dict) else {}
    mails = payload.get("mails") if isinstance(payload.get("mails"), dict) else {}
    data = {"jobs": {key: value for key, value in jobs.items() if isinstance(value, dict)},
            "mails": {key: value for key, value in mails.items() if isinstance(value, dict)}}
    for key in ("checked_at", "check_error"):  # when Gmail was last read, and what went wrong then
        if isinstance(payload.get(key), str):
            data[key] = payload[key]
    if isinstance(payload.get("boards"), dict):  # the company job boards' last reading
        data["boards"] = payload["boards"]
    return data


def load(settings: Settings) -> Dict[str, Any]:
    """The whole list; an empty one when the file does not exist yet."""
    return _read(path(settings))


def _same_job(jobs: Dict[str, Dict[str, Any]]) -> Dict[Tuple[str, str], str]:
    index: Dict[Tuple[str, str], str] = {}
    for identity, job in jobs.items():
        title, company = _norm(job.get("title")), _norm(job.get("company"))
        if title and company:
            index.setdefault((title, company), identity)
    return index


def merge(data: Dict[str, Any], rows: Iterable[Dict[str, Any]], mail: Dict[str, str],
          now: Optional[datetime] = None, why: str = "from a job-alert email") -> List[str]:
    """Add the jobs not on the list yet (in place); returns the ids added.

    A job already listed keeps its state and score; empty fields are filled from the
    new alert, and a different link to it is remembered under "links".
    """
    stamp = _now(now)
    jobs: Dict[str, Dict[str, Any]] = data.setdefault("jobs", {})
    by_name = _same_job(jobs)
    added: List[str] = []
    for row in rows:
        identity = str(row.get("id") or "")
        if not identity or not row.get("title"):
            continue
        key = (_norm(row.get("title")), _norm(row.get("company")))
        known = identity if identity in jobs else (by_name.get(key) if all(key) else None)
        if known:
            current = jobs[known]
            for field in ("company", "location", "experience", "salary", "posted", "url"):
                if row.get(field) and not current.get(field):
                    current[field] = row[field]
            if row.get("skills") and not current.get("skills"):
                current["skills"] = list(row["skills"])
            for field in EXTRA_FIELDS:
                if row.get(field) and not current.get(field):
                    current[field] = str(row[field])
            link = row.get("url") or ""
            if link and link != current.get("url") and link not in current.setdefault("links", []):
                current["links"] = (current["links"] + [link])[-5:]
            current["updated_at"] = stamp
            continue
        jobs[identity] = {
            "id": identity, "platform": row.get("platform") or "mail",
            "title": row.get("title", ""), "company": row.get("company", ""), "location": row.get("location", ""),
            "experience": row.get("experience", ""), "salary": row.get("salary", ""),
            "skills": list(row.get("skills") or []), "posted": row.get("posted", ""),
            "url": row.get("url", ""), "links": [],
            "mail": {field: str(mail.get(field) or "")[:200] for field in ("from", "subject", "date", "message_id")},
            "first_seen": stamp, "updated_at": stamp,
            "score": None, "why": "", "gaps": [],
            "state": "new", "applied_at": "",
            "history": [{"at": stamp, "state": "new", "why": why}],
        }
        jobs[identity].update({field: str(row[field]) for field in EXTRA_FIELDS if row.get(field)})
        if all(key):
            by_name[key] = identity
        added.append(identity)
    return added


def remember_mail(data: Dict[str, Any], message_id: str, subject: str, jobs: int, how: str,
                  now: Optional[datetime] = None) -> None:
    if message_id:
        data.setdefault("mails", {})[message_id] = {"at": _now(now), "subject": (subject or "")[:160],
                                                   "jobs": int(jobs), "how": how}


def prune(data: Dict[str, Any], now: Optional[datetime] = None) -> int:
    """Forget jobs nobody acted on after KEEP_DAYS and emails read before MAIL_DAYS. Returns jobs dropped."""
    moment = now or datetime.now()
    job_cut = (moment - timedelta(days=KEEP_DAYS)).isoformat(timespec="seconds")
    mail_cut = (moment - timedelta(days=MAIL_DAYS)).isoformat(timespec="seconds")
    jobs = data.get("jobs", {})
    stale = [identity for identity, job in jobs.items()
             if job.get("state") != "applied" and str(job.get("updated_at") or job.get("first_seen") or "") < job_cut]
    for identity in stale:
        del jobs[identity]
    mails = data.get("mails", {})
    for message_id in [key for key, value in mails.items() if str(value.get("at") or "") < mail_cut]:
        del mails[message_id]
    return len(stale)


def save(settings: Settings, change) -> Any:
    """Read the list under the file lock, let change(data) edit it, write it back; returns change's result."""
    with locked_file(path(settings)) as target:
        data = _read(target)
        result = change(data)
        atomic_write_text(target, json.dumps(data, indent=1, ensure_ascii=False))
    return result


def set_scores(data: Dict[str, Any], scores: Dict[str, Dict[str, Any]]) -> int:
    """Write {id: {"score", "why", "gaps"}} onto the listed jobs (in place); returns how many were found."""
    jobs = data.get("jobs", {})
    done = 0
    for identity, found in scores.items():
        job = jobs.get(identity)
        if job is None or not isinstance(found, dict):
            continue
        job["score"] = found.get("score")
        job["why"] = str(found.get("why") or "")[:300]
        job["gaps"] = [str(gap)[:120] for gap in (found.get("gaps") or [])][:3]
        done += 1
    return done


def set_state(settings: Settings, identity: str, state: str, why: str = "",
              now: Optional[datetime] = None) -> Dict[str, Any]:
    """Move one job to new, applied or skipped; returns the job. KeyError when it is not listed."""
    if state not in STATES:
        raise ValueError("state must be one of %s" % ", ".join(STATES))
    stamp = _now(now)

    def change(data: Dict[str, Any]) -> Dict[str, Any]:
        job = data.get("jobs", {}).get(identity)
        if job is None:
            raise KeyError(identity)
        job["state"] = state
        job["updated_at"] = stamp
        if state == "applied":
            job["applied_at"] = job.get("applied_at") or stamp
        elif state == "new":
            job["applied_at"] = ""
        job["history"] = (job.get("history") or [])[-(HISTORY_LIMIT - 1):] + [
            {"at": stamp, "state": state, "why": (why or "")[:200]}]
        return dict(job)

    return save(settings, change)


def listing(data: Dict[str, Any], states: Iterable[str] = STATES) -> List[Dict[str, Any]]:
    """The jobs in the given states: new ones best score first, then newest; applied and skipped newest first."""
    wanted = set(states)
    jobs = [job for job in data.get("jobs", {}).values() if job.get("state", "new") in wanted]

    def order(job: Dict[str, Any]) -> Tuple[int, float]:
        score = job.get("score")
        if job.get("state", "new") != "new":
            return 1, 0.0
        return 0, -(float(score) if isinstance(score, (int, float)) else -1.0)

    # Newest first, then (a stable sort) new jobs by best score; applied and skipped keep newest first.
    jobs.sort(key=lambda job: str(job.get("updated_at") if job.get("state", "new") != "new"
                                   else job.get("first_seen") or ""), reverse=True)
    jobs.sort(key=order)
    return jobs
