"""The startup bot also applies to the company job boards' matches, and the Job list shows what it did.

The jobs come from the Job list (joblist.boards puts them there); the bot applies through the same
company-site path as its YC and Hacker News posts, in its own browser and within its own limits.
"""

from common.models import ApplyStatus, JobPosting, ScoredJob, Settings
from joblist import boards, store
from sites_bot import startup_jobs as sj
from sites_bot.external import GONE, ExternalResult
from startup_bot import cli

GOOD = "company:greenhouse:acme:1"
SKIPPED = "company:lever:beta:2"
STARTUP = "hn:3"


class _Ledger:
    def __init__(self):
        self.attempts = []

    def record_seen(self, *a, **k):
        pass

    def waiting_on_you(self, facts):
        return set()

    def sent_unconfirmed(self):
        return set()

    def has_applied(self, job_id):
        return False

    def open_per_company(self, days=None):
        return {}

    def record_attempt(self, result, **k):
        self.attempts.append(result)


class _Engine:
    def set_job_context(self, job):
        self.job = job


def _setup(monkeypatch, tmp_path, status=ApplyStatus.APPLIED_EXTERNAL):
    from naukri_bot import ranking
    from sites_bot import browser_agent
    from sites_bot import external as ext

    settings = Settings(data_dir=str(tmp_path))
    rows = [{"id": GOOD, "platform": "company", "ats": "greenhouse", "board": "greenhouse:acme",
             "title": "Flutter Developer", "company": "Acme", "location": "Gurugram",
             "url": "https://job-boards.greenhouse.io/acme/jobs/1", "description": "Build apps."},
            {"id": SKIPPED, "platform": "company", "ats": "lever", "board": "lever:beta", "title": "SDE",
             "company": "Beta", "location": "Noida", "url": "https://jobs.lever.co/beta/2/apply"}]
    store.save(settings, lambda data: store.merge(data, rows, {}))
    store.set_state(settings, SKIPPED, "skipped", "not for me")
    startup = sj.StartupPost(job=JobPosting(job_id=STARTUP, url="https://news.ycombinator.com/item?id=3",
                                            title="Engineer", company="Startup", source="hn:whoishiring:2026-12"),
                             apply_url="https://startup.example/apply", text="post")
    monkeypatch.setattr(sj, "collect", lambda profile, fetch: [startup])
    monkeypatch.setattr(ranking, "drop_stale_candidates", lambda jobs, s, **kw: (jobs, []))
    monkeypatch.setattr(ranking, "rank", lambda p, jobs, c, s, **kw: [ScoredJob(job=j, score=70) for j in jobs])
    monkeypatch.setattr(ranking, "select_for_application", lambda ranked, s, applied, **kw: ranked)
    monkeypatch.setattr("sites_bot.application_brain.blocked", lambda s, job: "")
    monkeypatch.setattr("common.answers.facts_fingerprint", lambda p, s: "f")
    visited = []
    monkeypatch.setattr(ext, "resume_to_attach", lambda *a: None)
    monkeypatch.setattr(ext, "safe_get", lambda d, url: visited.append(url) or True)
    monkeypatch.setattr(ext, "human_pause", lambda *a: None)
    monkeypatch.setattr(ext, "apply_here", lambda d, job, *a: ExternalResult(
        status=status, url=job.url, detail="done", missing=[]))
    monkeypatch.setattr(browser_agent, "take_over", lambda d, job, p, s, pdf, dry, result: result)

    class _Driver:
        def quit(self):
            pass

    return settings, visited, (lambda s: _Driver())


def test_boards_only_applies_to_the_new_board_jobs_and_marks_them_applied(monkeypatch, tmp_path):
    settings, visited, browser = _setup(monkeypatch, tmp_path)
    ledger = _Ledger()
    counts = cli.run(settings, None, ledger, None, _Engine(), 10, False, open_browser=browser, fetch=None)
    assert visited == ["https://job-boards.greenhouse.io/acme/jobs/1"]  # not the skipped one, not the HN post
    assert counts["applied"] == 1 and len(ledger.attempts) == 1
    job = store.load(settings)["jobs"][GOOD]
    assert job["state"] == "applied" and job["applied_at"]
    assert job["history"][-1]["why"] == "the bot applied on the company's own site"
    # Applied: the next run has nothing left to apply to.
    visited.clear()
    assert cli.run(settings, None, _Ledger(), None, _Engine(), 10, False, open_browser=browser, fetch=None)["chosen"] == 0
    assert visited == []


def test_with_startup_jobs_both_kinds_are_chosen_and_a_closed_job_leaves_the_list(monkeypatch, tmp_path):
    settings, visited, browser = _setup(monkeypatch, tmp_path, status=GONE)
    cli.run(settings, None, _Ledger(), None, _Engine(), 10, False, open_browser=browser)
    assert sorted(visited) == ["https://job-boards.greenhouse.io/acme/jobs/1", "https://startup.example/apply"]
    assert store.load(settings)["jobs"][GOOD]["state"] == "skipped"


def test_a_job_that_needs_you_stays_new_on_the_list_and_goes_to_the_to_do_file(monkeypatch, tmp_path):
    settings, _, browser = _setup(monkeypatch, tmp_path, status=ApplyStatus.EXTERNAL_MANUAL)
    cli.run(settings, None, _Ledger(), None, _Engine(), 10, False, open_browser=browser, fetch=None)
    assert store.load(settings)["jobs"][GOOD]["state"] == "new"
    assert "Flutter Developer" in (tmp_path / cli.PENDING_FILE).read_text()


def test_a_dry_run_changes_nothing_on_the_list(monkeypatch, tmp_path):
    settings, visited, browser = _setup(monkeypatch, tmp_path, status="dry_run")
    cli.run(settings, None, _Ledger(), None, _Engine(), 10, True, open_browser=browser, fetch=None)
    assert visited and store.load(settings)["jobs"][GOOD]["state"] == "new"


def test_the_boards_are_read_first_only_when_stale_and_a_failure_does_not_stop_the_bot(monkeypatch, tmp_path):
    settings = Settings(data_dir=str(tmp_path))
    calls = []
    monkeypatch.setattr(boards, "refresh", lambda s, p, c, force=True: calls.append(force) or {"skipped": True})
    cli.read_company_boards(settings, None, None)
    assert calls == [False]

    def broken(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(boards, "refresh", broken)
    cli.read_company_boards(settings, None, None)  # logged, not raised
    boards.path(settings).write_text("# nothing to read\n")
    monkeypatch.setattr(boards, "refresh", lambda *a, **k: calls.append("read") or {})
    cli.read_company_boards(settings, None, None)
    assert calls == [False]
    assert cli.parse_args(["--boards-only"]).boards_only and not cli.parse_args([]).boards_only
