"""python3 -m drafts: exit codes and the files it leaves, with no model and no browser."""

import pytest

from common.run import EXIT_CONFIG, EXIT_FAILED, EXIT_OK
from drafts import cli, profiles

PROFILE = """full_name: Asha Rao
titles: [Senior Data Engineer, Data Engineer]
skills: [Python, SQL, Spark, Kafka, AWS, Airflow]
total_experience_years: 8
current_company: Acme
current_designation: Senior Data Engineer
"""
RESUME = "Asha Rao\nExperience\nSenior Data Engineer, Acme: Spark pipelines on AWS.\nSkills\nPython, SQL, Spark\n"


@pytest.fixture
def env(tmp_path, monkeypatch):
    """No model (the repo .env is already in the environment, so each value is set here), files in tmp."""
    (tmp_path / "profile.yaml").write_text(PROFILE, encoding="utf-8")
    (tmp_path / "resume.txt").write_text(RESUME, encoding="utf-8")
    monkeypatch.setenv("LLM_BACKEND", "none")
    monkeypatch.setenv("PROFILE_PATH", str(tmp_path / "profile.yaml"))
    monkeypatch.setenv("RESUME_PATH", str(tmp_path / "resume.txt"))
    monkeypatch.setenv("IDRJO_USER_DIR", str(tmp_path / "user"))
    monkeypatch.setattr(cli, "keep_log", lambda *_args, **_kwargs: None)
    return tmp_path


def test_writes_a_basic_draft_without_a_model(env):
    assert cli.main([]) == EXIT_OK

    where = env / "user" / "drafts"
    data = profiles.load(None, where)
    assert data is not None and data["ai"] is False and data["resume"] == "resume.txt"
    assert data["naukri"]["headline"].startswith("Senior Data Engineer | Python, SQL, Spark")
    assert data["linkedin"]["roles"] == [{"title": "Senior Data Engineer", "company": "Acme", "description": ""}]
    assert (where / "naukri.md").is_file() and (where / "linkedin.md").is_file()


def test_no_profile_is_a_configuration_problem(env, monkeypatch):
    monkeypatch.setenv("PROFILE_PATH", str(env / "missing.yaml"))
    assert cli.main([]) == EXIT_CONFIG
    assert not (env / "user" / "drafts" / "profiles.json").exists()


def test_an_empty_resume_is_a_configuration_problem(env):
    (env / "resume.txt").write_text("   \n", encoding="utf-8")
    assert cli.main(["--only", "linkedin"]) == EXIT_CONFIG


def test_nothing_written_is_a_failure(env, monkeypatch):
    def refuse(*_args, **_kwargs):
        raise OSError("read-only folder")

    monkeypatch.setattr(profiles, "atomic_write_text", refuse)
    assert cli.main(["--only", "naukri"]) == EXIT_FAILED


def test_only_accepts_the_two_sites():
    assert cli.parse_args(["--only", "linkedin", "--fresh"]).only == "linkedin"
    with pytest.raises(SystemExit):
        cli.parse_args(["--only", "indeed"])
