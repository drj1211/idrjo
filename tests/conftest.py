"""Keep every test out of the repository's working directory.

The bot writes user/worklists/external_jobs.md and user/worklists/unanswered_questions.md relative to the
current directory, so any test that exercises those paths wrote into the real
files the user reads each morning. Running the suite was appending GCP and Java
questions to user/worklists/unanswered_questions.md, which looked like genuine findings from a
run. Each test now starts in its own temporary directory.
"""

import os

import pytest


@pytest.fixture(autouse=True)
def _isolate_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    yield


@pytest.fixture(autouse=True)
def _run_at_any_hour(monkeypatch):
    """The suite runs whenever it is started; only the run-window tests build their own clock."""
    monkeypatch.setenv("RUN_WINDOW", "")
    yield


@pytest.fixture(autouse=True)
def _reset_model_quota_memo():
    """A recorded model limit is module state: left set it would mute every later test."""
    from common import llm

    llm.allow_quota_again()
    yield
    llm.allow_quota_again()


@pytest.fixture(autouse=True)
def _reset_unanswered_dedup_cache():
    """The record-once cache is module state and would leak between tests."""
    from common import answers

    answers._seen_unanswered.clear()
    answers._unanswered_loaded = False
    answers._book = None
    yield
    answers._seen_unanswered.clear()
    answers._unanswered_loaded = False
    answers._book = None


@pytest.fixture(autouse=True)
def _safe_mode_off_unless_a_test_turns_it_on(monkeypatch):
    """The suite exercises every bot; SAFE_MODE (on when .env is silent) is turned on only by its own tests."""
    monkeypatch.setenv("SAFE_MODE", "false")
    # Empty: a test that turns safe mode on gets all six sites closed, whatever this computer's .env says.
    monkeypatch.setenv("SAFE_MODE_SITES", "")
    yield
