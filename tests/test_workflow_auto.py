"""Tests for .github/workflows/auto-documentary.yml and the `auto` command. SIMULATED: they run the workflow's
own bash gate script locally and check its structure; they cannot prove GitHub runs the schedule."""
import os
import subprocess
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")
ROOT = Path(__file__).resolve().parents[1]
TEXT = (ROOT / ".github" / "workflows" / "auto-documentary.yml").read_text()
WF = yaml.safe_load(TEXT)
STEPS = WF["jobs"]["auto"]["steps"]
TRIGGERS = WF.get("on", WF.get(True))


def step(name):
    return next(s for s in STEPS if s.get("name") == name)


def test_weekly_style_cron_plus_manual_start_only():
    assert set(TRIGGERS) == {"schedule", "workflow_dispatch"}
    assert len(TRIGGERS["schedule"]) == 1 and TRIGGERS["schedule"][0]["cron"].count(" ") == 4
    inputs = TRIGGERS["workflow_dispatch"]["inputs"]
    assert inputs["mode"]["default"] == "dry-run" and inputs["mode"]["options"] == ["dry-run", "real"]


def test_shares_the_lock_with_the_manual_workflow_and_has_minimal_permissions():
    brain = yaml.safe_load((ROOT / ".github" / "workflows" / "brain.yml").read_text())
    assert WF["concurrency"] == brain["concurrency"] and WF["permissions"] == {"contents": "write"}
    assert WF["jobs"]["auto"]["timeout-minutes"] <= 30


def test_no_expression_is_pasted_into_shell_code():
    for s in STEPS:
        assert "${{" not in s.get("run", ""), s.get("name")


def test_secret_only_reaches_the_two_steps_that_need_it_and_is_never_echoed():
    holders = [s["name"] for s in STEPS if "secrets.GEMINI_API_KEY" in str(s.get("env", {}))]
    assert holders == ["Check the key is set (real runs only)", "Run the scheduler"]
    assert "secrets." not in TEXT.replace("secrets.GEMINI_API_KEY", "")
    for s in STEPS:
        assert "echo \"$GEMINI_API_KEY" not in s.get("run", "") and "echo $GEMINI_API_KEY" not in s.get("run", "")


def test_nothing_in_the_workflow_can_upload_or_publish():
    lowered = TEXT.lower()
    for word in ("youtube", "upload-artifact", "gh release", "twine", "docker push", "curl ", "wget "):
        assert word not in lowered.replace("no upload, publish or youtube step", ""), word
    assert "billing" not in lowered


def run_gate(event, mode="", auto_schedule=""):
    out = ROOT / "gate.out"
    out.write_text("")
    env = {**os.environ, "EVENT": event, "MODE": mode, "AUTO_SCHEDULE": auto_schedule,
           "GITHUB_OUTPUT": str(out), "GITHUB_STEP_SUMMARY": str(ROOT / "gate.summary")}
    try:
        subprocess.run(["bash", "-e", "-c", step("Decide whether to run")["run"]], env=env, check=True, capture_output=True)
        return dict(line.split("=", 1) for line in out.read_text().split("\n") if "=" in line)
    finally:
        for f in (out, ROOT / "gate.summary"):
            f.unlink(missing_ok=True)


def test_schedule_is_off_unless_the_AUTO_SCHEDULE_variable_is_on():
    assert run_gate("schedule", auto_schedule="")["go"] == "no"
    assert run_gate("schedule", auto_schedule="off")["go"] == "no"
    assert run_gate("schedule", auto_schedule="ON ")["go"] == "no"      # exact value only
    assert run_gate("schedule", auto_schedule="on") == {"args": "", "go": "yes"}


def test_manual_start_defaults_to_a_dry_run_and_real_needs_a_deliberate_choice():
    assert run_gate("workflow_dispatch", mode="dry-run") == {"args": "--manual --dry-run", "go": "yes"}
    assert run_gate("workflow_dispatch", mode="") == {"args": "--manual --dry-run", "go": "yes"}
    assert run_gate("workflow_dispatch", mode="real") == {"args": "--manual", "go": "yes"}


def test_everything_after_the_gate_is_skipped_when_it_says_no():
    for s in STEPS:
        if s.get("name") in (None, "Decide whether to run"):
            continue
        assert "steps.gate.outputs.go" in str(s.get("if", "")), s["name"]


def test_save_step_runs_even_after_a_failure_so_failure_records_are_kept():
    assert "always()" in step("Save the text files to the jobs-data branch")["if"]


# ---------------------------------------------------------------- the CLI command
@pytest.fixture
def clienv(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("JOBS_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("STATE_DIR", str(tmp_path / "state"))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("AUTO_SCHEDULE", raising=False)

    def no_network(*a, **k):
        raise AssertionError("A test tried to reach the internet.")
    monkeypatch.setattr("urllib.request.urlopen", no_network)
    return tmp_path


def test_dry_run_needs_no_key_and_writes_nothing(clienv, capsys):
    from docuauto.cli import main
    assert main(["auto", "--dry-run", "--manual"]) == 0
    out = capsys.readouterr().out
    assert "DRY RUN" in out and "Time for a new documentary" in out
    assert not (clienv / "jobs").exists() and not (clienv / "state").exists()


def test_scheduled_style_run_does_nothing_while_the_switch_is_off(clienv, capsys):
    from docuauto.cli import main
    monkey_key = {"GEMINI_API_KEY": "AIzaSy-NOT-USED-123456"}
    os.environ.update(monkey_key)
    try:
        assert main(["auto"]) == 0
    finally:
        os.environ.pop("GEMINI_API_KEY")
    assert "switched off" in capsys.readouterr().out and not (clienv / "jobs").exists()


def test_a_real_run_without_a_key_fails_clearly_and_makes_no_call(clienv, capsys):
    from docuauto.cli import main
    assert main(["auto", "--manual"]) == 1
    assert "GEMINI_API_KEY" in capsys.readouterr().err and not (clienv / "jobs").exists()
