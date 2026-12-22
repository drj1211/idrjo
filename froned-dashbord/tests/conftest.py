"""Shared fixtures for the dashboard's Python tests."""
import pytest


@pytest.fixture(autouse=True)
def _safe_mode_off_unless_a_test_turns_it_on(monkeypatch):
    """These tests drive every bot's controls; SAFE_MODE (on when .env is silent) is turned on only by its own tests."""
    monkeypatch.setenv("SAFE_MODE", "false")
    # Empty: a test that turns safe mode on gets all six sites closed, whatever this computer's .env says.
    monkeypatch.setenv("SAFE_MODE_SITES", "")
    yield
