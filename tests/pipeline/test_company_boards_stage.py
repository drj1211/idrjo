"""The company boards in the morning pipeline: read in the pool, applied to by the startup bot's own lane."""

import argparse
from datetime import date

from pipeline import run


def _args(**kw):
    base = dict(fresh=False, dry_run=False, env=None, verbose=False, cli=None, only=[], skip=[], redo=False,
                agents=2, bots=1, containers=False, no_watch=True, today=date(2026, 12, 3))
    base.update(kw)
    return argparse.Namespace(**base)


def test_the_boards_are_read_in_the_pool_and_the_startup_bot_applies_to_their_matches_only(monkeypatch):
    from joblist import boards
    from startup_bot import cli as startup_cli

    monkeypatch.setattr(run, "_company_boards_on", lambda env: True)
    read, applied = [], []
    monkeypatch.setattr(boards, "main", lambda flags: read.append(flags) or 0)
    monkeypatch.setattr(startup_cli, "main", lambda flags: applied.append(flags) or 0)
    stages = {s.name: s for s in run.build_stages(_args(dry_run=True, verbose=True), ["hirist"])}
    assert stages["boards:company"].parallel and not stages["boards:company"].command  # no browser
    assert stages["apply:startups"].command == ("startup_bot", "--dry-run", "-v", "--boards-only")
    assert stages["boards:company"].work() == 0 and stages["apply:startups"].work() == 0
    assert read == [["-v"]] and applied == [["--dry-run", "-v", "--boards-only"]]


def test_with_startup_jobs_on_the_same_run_also_reads_yc_and_hacker_news(monkeypatch):
    monkeypatch.setattr(run, "_company_boards_on", lambda env: True)
    monkeypatch.setattr(run, "_startup_jobs_on", lambda env: True)
    stages = {s.name: s for s in run.build_stages(_args(), ["hirist"])}
    assert stages["apply:startups"].command == ("startup_bot",)
    assert [name for name in stages if name == "apply:startups"] == ["apply:startups"]


def test_no_boards_listed_means_neither_stage(monkeypatch):
    names = [s.name for s in run.build_stages(_args(), ["hirist"])]
    assert "boards:company" not in names and "apply:startups" not in names

