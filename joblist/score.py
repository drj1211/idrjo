"""How well each job on the list fits the person: 0-100, why, and what it asks for that they lack.

The same scoring the Naukri bot ranks with: a keyword score from the profile alone, blended
40/60 with the model's score when a model answers. Every job gets a score (nothing is dropped
here), so a weak match still shows on the list, just lower down.
"""

import logging
from typing import Any, Dict, Iterable, List

from common.models import JobPosting, Profile

logger = logging.getLogger(__name__)

LEXICAL_SHARE = 0.4


def posting(job: Dict[str, Any]) -> JobPosting:
    """A list entry as the JobPosting the rankers read."""
    skills = [str(skill) for skill in job.get("skills") or [] if str(skill).strip()]
    lines = [job.get("title") or "", job.get("company") or "", job.get("location") or "",
             job.get("experience") or "", ("Skills: " + ", ".join(skills)) if skills else "",
             str(job.get("description") or "")[:4000]]  # a company board's posting text
    return JobPosting(
        job_id=str(job.get("id") or ""),
        url=str(job.get("url") or ""),
        title=str(job.get("title") or ""),
        company=str(job.get("company") or ""),
        location=str(job.get("location") or ""),
        experience=str(job.get("experience") or ""),
        salary=str(job.get("salary") or ""),
        description="\n".join(line for line in lines if line),
        tags=skills,
        posted_label=str(job.get("posted") or ""),
        source="alert:%s" % (job.get("platform") or "mail"),
    )


def _clean(items: Any, limit: int) -> List[str]:
    if not isinstance(items, list):
        return []
    return [" ".join(str(item).split())[:120] for item in items if str(item).strip()][:limit]


def score(profile: Profile, client: Any, jobs: Iterable[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """{job id: {"score": 0-100, "why": str, "gaps": [str]}} for each job."""
    from common import llm
    from naukri_bot.ranking import lexical_score

    postings = [posting(job) for job in jobs if job.get("id")]
    if not postings:
        return {}
    model: Dict[str, Dict[str, Any]] = {}
    try:
        if client is not None and client.available():
            model = llm.score_jobs(client, profile, postings)
    except Exception as exc:  # noqa: BROAD_EXCEPT_OK - the keyword score still ranks the list
        logger.warning("The model could not score the jobs (%s); keyword scores only", exc)
        model = {}
    found: Dict[str, Dict[str, Any]] = {}
    for job in postings:
        lexical, reasons = lexical_score(profile, job)
        entry = model.get(job.job_id) or {}
        try:
            judged = max(0.0, min(100.0, float(entry.get("score"))))
        except (TypeError, ValueError):
            judged = None
        if judged is None:
            value, why = lexical, "; ".join(_clean(reasons, 3)) or "keyword match with your profile"
        else:
            value = LEXICAL_SHARE * lexical + (1 - LEXICAL_SHARE) * judged
            why = "; ".join(_clean(entry.get("reasons"), 2)) or "; ".join(_clean(reasons, 2))
        found[job.job_id] = {"score": int(round(max(0.0, min(100.0, value)))), "why": why[:300],
                             "gaps": _clean(entry.get("gaps"), 3)}
    return found
