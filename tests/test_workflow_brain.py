"""Tests for .github/workflows/brain.yml.

The REAL shell scripts from the workflow are extracted and run in bash (inputs check, jobs-data branch
creation, saving results, the action runner). This is a SIMULATION of GitHub: it cannot prove GitHub itself
accepts or runs the workflow, nor that secrets are configured.
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")
pytestmark = pytest.mark.skipif(not (shutil.which("bash") and shutil.which("git")), reason="needs bash and git")

ROOT = Path(__file__).resolve().parents[1]
WF = yaml.safe_load((ROOT / ".github" / "workflows" / "brain.yml").read_text())
STEPS = WF["jobs"]["brain"]["steps"]
TRIGGERS = WF.get("on", WF.get(True))


def step(name):
    return next(s for s in STEPS if s.get("name") == name)


def bash(script, cwd, env=None, check=False):
    full = {**os.environ, **(env or {})}
    return subprocess.run(["bash", "-e", "-c", script], cwd=cwd, env=full, capture_output=True, text=True, check=check)


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


# ---------------------------------------------------------------- structure and safety
def test_can_only_be_started_by_hand_and_inputs_are_declared():
    assert set(TRIGGERS) == {"workflow_dispatch"}
    inputs = TRIGGERS["workflow_dispatch"]["inputs"]
    assert set(inputs) == {"action", "topic", "style", "minutes", "job", "rewrite", "notes"}
    assert set(inputs["action"]["options"]) == {"new-and-brain", "brain", "research", "script", "factcheck",
                                                "approve-script", "status", "gemini-models"}
    assert inputs["style"]["options"] == ["history", "mystery", "true-story", "nature"]


def test_permissions_are_minimal_and_runs_never_overlap():
    assert WF["permissions"] == {"contents": "write"}
    assert WF["concurrency"]["group"] == "documentary-brain-data" and WF["concurrency"]["cancel-in-progress"] is False
    assert WF["jobs"]["brain"]["timeout-minutes"] <= 20


def test_no_user_input_is_pasted_into_shell_code():
    """Script-injection guard: ${{ ... }} may appear only in env/with blocks, never inside a run script."""
    for s in STEPS:
        assert "${{" not in s.get("run", ""), s.get("name")


def test_the_secret_is_only_given_to_steps_that_need_it_and_never_echoed():
    holders = [s["name"] for s in STEPS if "GEMINI_API_KEY" in s.get("env", {})]
    assert holders == ["Check the inputs", "Run the chosen action"]
    for s in STEPS:
        run = s.get("run", "")
        assert not re.search(r"echo[^\n]*\$\{?GEMINI_API_KEY", run) and "set -x" not in run and "env |" not in run
    assert "secrets." not in str(WF["jobs"]["brain"].get("env", "")) and "env" not in WF


def test_no_paid_or_billing_hooks_anywhere():
    text = (ROOT / ".github" / "workflows" / "brain.yml").read_text().lower()
    for word in ("billing", "gcloud", "stripe", "payment", "vertex"):
        assert word not in text


def test_results_go_to_jobs_data_and_never_to_main():
    text = (ROOT / ".github" / "workflows" / "brain.yml").read_text()
    assert "ref: jobs-data" in text and "HEAD:jobs-data" in text and "HEAD:main" not in text
    assert step("Run the chosen action")["env"]["JOBS_DIR"] == "data/jobs"
    assert step("Run the chosen action")["env"]["STATE_DIR"] == "data/state"   # quota counter persists too
    assert step("Save the text files to the jobs-data branch")["if"] == "always()"   # blocked jobs are saved too


# ---------------------------------------------------------------- the inputs check, really executed
GOOD_JOB = "the-mary-celeste-20261031-120000"
CASES = [
    # (env, expect_ok, message fragment)
    ({"ACTION": "new-and-brain", "TOPIC": "Mary Celeste", "MINUTES": "5", "GEMINI_API_KEY": "k"}, True, "look fine"),
    ({"ACTION": "new-and-brain", "TOPIC": "", "MINUTES": "5", "GEMINI_API_KEY": "k"}, False, "type a topic"),
    ({"ACTION": "new-and-brain", "TOPIC": "x" * 201, "MINUTES": "5", "GEMINI_API_KEY": "k"}, False, "200"),
    ({"ACTION": "new-and-brain", "TOPIC": "t", "MINUTES": "abc", "GEMINI_API_KEY": "k"}, False, "whole number"),
    ({"ACTION": "new-and-brain", "TOPIC": "t", "MINUTES": "", "GEMINI_API_KEY": "k"}, False, "whole number"),
    ({"ACTION": "new-and-brain", "TOPIC": "t", "MINUTES": "0", "GEMINI_API_KEY": "k"}, False, "1 to 20"),
    ({"ACTION": "new-and-brain", "TOPIC": "t", "MINUTES": "21", "GEMINI_API_KEY": "k"}, False, "1 to 20"),
    ({"ACTION": "new-and-brain", "TOPIC": "t", "MINUTES": "5", "GEMINI_API_KEY": ""}, False, "GEMINI_API_KEY is not set"),
    ({"ACTION": "brain", "JOB": GOOD_JOB, "GEMINI_API_KEY": "k"}, True, "look fine"),
    ({"ACTION": "brain", "JOB": "", "GEMINI_API_KEY": "k"}, False, "job folder name"),
    ({"ACTION": "brain", "JOB": "../etc", "GEMINI_API_KEY": "k"}, False, "lowercase"),
    ({"ACTION": "brain", "JOB": "-rf", "GEMINI_API_KEY": "k"}, False, "lowercase"),
    ({"ACTION": "brain", "JOB": "UPPER", "GEMINI_API_KEY": "k"}, False, "lowercase"),
    ({"ACTION": "brain", "JOB": GOOD_JOB, "GEMINI_API_KEY": ""}, False, "GEMINI_API_KEY is not set"),
    ({"ACTION": "script", "JOB": GOOD_JOB, "NOTES": "n" * 501, "GEMINI_API_KEY": "k"}, False, "500"),
    ({"ACTION": "status", "JOB": GOOD_JOB, "GEMINI_API_KEY": ""}, True, "look fine"),          # never calls Gemini
    ({"ACTION": "approve-script", "JOB": GOOD_JOB, "GEMINI_API_KEY": ""}, True, "look fine"),   # never calls Gemini
    ({"ACTION": "gemini-models", "GEMINI_API_KEY": "k"}, True, "look fine"),
    ({"ACTION": "gemini-models", "GEMINI_API_KEY": ""}, False, "GEMINI_API_KEY is not set"),
    ({"ACTION": "format-disk", "GEMINI_API_KEY": "k"}, False, "Unknown action"),
]


@pytest.mark.parametrize("env,ok,fragment", CASES)
def test_inputs_check_script(tmp_path, env, ok, fragment):
    base = {"TOPIC": "", "MINUTES": "", "JOB": "", "NOTES": "", "GEMINI_API_KEY": "", "GITHUB_STEP_SUMMARY": str(tmp_path / "sum.md")}
    result = bash(step("Check the inputs")["run"], tmp_path, {**base, **env})
    assert (result.returncode == 0) is ok, result.stdout + result.stderr
    assert fragment in result.stdout
    assert "'k'" not in result.stdout and "=k" not in result.stdout          # the key value is never echoed
    if not ok:
        assert fragment in (tmp_path / "sum.md").read_text()                   # visible on the phone summary page


# ---------------------------------------------------------------- jobs-data branch, really executed against a local origin
@pytest.fixture
def origin(tmp_path):
    bare = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    work = tmp_path / "work"
    subprocess.run(["git", "clone", "-q", str(bare), str(work)], check=True, capture_output=True)
    git("config", "user.name", "t", cwd=work)
    git("config", "user.email", "t@example.org", cwd=work)
    (work / "README.md").write_text("code lives on main")
    git("add", "-A", cwd=work)
    git("commit", "-q", "-m", "init", cwd=work)
    git("push", "-q", "origin", "HEAD:main", cwd=work)
    return bare, work


def test_jobs_data_branch_is_created_empty_and_main_is_untouched(origin):
    bare, work = origin
    main_before = git("rev-parse", "main", cwd=bare)
    script = step("Make sure the jobs-data branch exists")["run"]
    result = bash(script, work)
    assert result.returncode == 0, result.stderr
    tip = git("rev-parse", "jobs-data", cwd=bare)
    assert git("ls-tree", "-r", tip, cwd=bare) == ""                       # starts empty: no code on it
    assert git("rev-parse", "main", cwd=bare) == main_before
    assert bash(script, work).returncode == 0 and git("rev-parse", "jobs-data", cwd=bare) == tip   # idempotent


def test_results_are_saved_to_jobs_data_only_and_unchanged_runs_do_nothing(origin, tmp_path):
    bare, work = origin
    bash(step("Make sure the jobs-data branch exists")["run"], work, check=True)
    data = tmp_path / "data"
    subprocess.run(["git", "clone", "-q", "-b", "jobs-data", str(bare), str(data)], check=True, capture_output=True)
    (data / "jobs" / "j1").mkdir(parents=True)
    (data / "jobs" / "j1" / "job.json").write_text("{}")
    (data / "state").mkdir()
    (data / "state" / "quota.json").write_text('{"gemini-text": {"used": 3}}')
    save = step("Save the text files to the jobs-data branch")["run"]
    assert bash(save, data, {"ACTION": "brain"}).returncode == 0
    files = git("ls-tree", "-r", "--name-only", "jobs-data", cwd=bare).splitlines()
    assert files == ["jobs/j1/job.json", "state/quota.json"]
    assert git("log", "-1", "--format=%s", "jobs-data", cwd=bare) == "Documentary brain: brain"
    assert "README.md" in git("ls-tree", "-r", "--name-only", "main", cwd=bare)          # main still has only its own files
    tip = git("rev-parse", "jobs-data", cwd=bare)
    out = bash(save, data, {"ACTION": "brain"})
    assert "Nothing new" in out.stdout and git("rev-parse", "jobs-data", cwd=bare) == tip


# ---------------------------------------------------------------- the action runner, really executed
@pytest.fixture
def runner_env(tmp_path):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "python").symlink_to(sys.executable)
    cwd = tmp_path / "ws"
    cwd.mkdir()
    env = {"PATH": f"{bindir}:{os.environ['PATH']}", "PYTHONPATH": str(ROOT), "JOBS_DIR": str(tmp_path / "jobs"),
           "STATE_DIR": str(tmp_path / "state"), "GEMINI_API_KEY": "", "ACTION": "", "TOPIC": "", "STYLE": "history",
           "MINUTES": "5", "JOB": "", "REWRITE": "false", "NOTES": "", "GITHUB_STEP_SUMMARY": str(tmp_path / "s.md")}
    return cwd, env, tmp_path


def run_action(runner_env, **env):
    cwd, base, _ = runner_env
    return bash(step("Run the chosen action")["run"], cwd, {**base, **env})


def test_topic_starting_with_dashes_is_a_topic_not_an_option(runner_env):
    result = run_action(runner_env, ACTION="new-and-brain", TOPIC="--help")
    jobs = list((runner_env[2] / "jobs").iterdir())
    assert len(jobs) == 1 and jobs[0].name.startswith("help-")                 # the job was created for topic "--help"
    assert result.returncode != 0 and "GEMINI_API_KEY" in result.stdout        # then stopped, because no key is configured
    assert "ERROR" in result.stdout and "Traceback" not in result.stdout + result.stderr


def test_missing_topic_is_refused_by_the_runner_too(runner_env):
    result = run_action(runner_env, ACTION="new-and-brain", TOPIC="")
    assert result.returncode != 0 and "type a topic" in result.stdout


def test_status_works_and_approve_never_happens_automatically(runner_env):
    run_action(runner_env, ACTION="new-and-brain", TOPIC="Anything")
    name = next((runner_env[2] / "jobs").iterdir()).name
    status = run_action(runner_env, ACTION="status", JOB=name)
    assert status.returncode == 0 and "Waiting" not in status.stdout and "research" in status.stdout
    approve = run_action(runner_env, ACTION="approve-script", JOB=name)
    assert approve.returncode != 0 and "fact-check has not passed" in approve.stdout   # cannot bypass the fact-check
    assert "[approved]" not in run_action(runner_env, ACTION="status", JOB=name).stdout


def test_rewrite_notes_that_start_with_a_dash_do_not_break_the_command(runner_env):
    run_action(runner_env, ACTION="new-and-brain", TOPIC="Anything")
    name = next((runner_env[2] / "jobs").iterdir()).name
    result = run_action(runner_env, ACTION="script", JOB=name, REWRITE="true", NOTES="-more suspense")
    assert "unrecognized arguments" not in result.stdout + result.stderr and "expected one argument" not in result.stdout + result.stderr
