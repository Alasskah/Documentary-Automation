import pytest

from docuauto.cli import main


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("BUDGET_MODE", raising=False)
    monkeypatch.setenv("JOBS_DIR", str(tmp_path / "jobs"))


def test_new_status_approve_flow(tmp_path, capsys):
    assert main(["new", "Pompeii", "--style", "history", "--minutes", "8"]) == 0
    job = next((tmp_path / "jobs").iterdir())
    assert main(["status", str(job)]) == 0
    assert "free-only" in capsys.readouterr().out
    # approving before the work is done is refused with a friendly error
    assert main(["approve", str(job), "script_review"]) == 1
    assert "fact-check has not passed" in capsys.readouterr().err


def test_bad_input_gives_friendly_error(capsys):
    assert main(["new", "", "--style", "history"]) == 1
    assert "topic" in capsys.readouterr().err.lower()
    with pytest.raises(SystemExit) as stop:        # rejected up front by the argument parser
        main(["new", "x", "--minutes", "99"])
    assert stop.value.code == 2 and "from 1 to 20" in capsys.readouterr().err


def test_paid_budget_mode_is_refused(monkeypatch, capsys):
    monkeypatch.setenv("BUDGET_MODE", "unlimited")
    assert main(["new", "Pompeii"]) == 1
    assert "free_only" in capsys.readouterr().err


def test_providers_command_marks_paid_as_blocked(capsys):
    assert main(["providers"]) == 0
    out = capsys.readouterr().out
    assert "PAID - BLOCKED" in out and "Free alternative" in out
