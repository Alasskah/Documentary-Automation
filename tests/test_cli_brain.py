"""The whole brain through the command line, with fake Gemini/Wikipedia so nothing leaves the machine."""
import pytest

import docuauto.cli as cli
from brain_fixtures import FakeSource, ScriptedLLM
from docuauto.cli import main


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for k in ("BUDGET_MODE", "GEMINI_MODEL", "GEMINI_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("JOBS_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("STATE_DIR", str(tmp_path / "state"))
    llm = ScriptedLLM()
    monkeypatch.setattr(cli, "GeminiProvider", lambda model, limit: llm)
    monkeypatch.setattr(cli, "WikipediaSource", lambda: FakeSource())
    return llm


def test_brain_without_a_key_explains_how_to_get_one(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("JOBS_DIR", str(tmp_path / "jobs"))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert main(["new", "Brightwater", "--minutes", "1"]) == 0
    job = next((tmp_path / "jobs").iterdir()).name
    capsys.readouterr()
    assert main(["brain", job]) == 1
    err = capsys.readouterr().err
    assert "GEMINI_API_KEY" in err and "NO billing" in err


def test_full_phone_style_flow_by_job_name(env, tmp_path, capsys):
    assert main(["new", "The Brightwater Light", "--style", "mystery", "--minutes", "1"]) == 0
    name = next((tmp_path / "jobs").iterdir()).name
    capsys.readouterr()
    assert main(["brain", name, "--no-ai-review"]) == 0
    out = capsys.readouterr().out
    assert "Privacy note" in out and "human" in out and "reviewers" in out
    assert "Waiting for YOUR approval: 'script_review'" in out
    assert main(["approve", name, "script_review"]) == 0
    assert "[approved]" in capsys.readouterr().out
    job = tmp_path / "jobs" / name
    for rel in ("research/report.md", "research/claims.json", "research/sources.json", "script/script.md",
                "script/script.json", "script/factcheck.md", "job.json"):
        assert (job / rel).is_file(), rel


def test_running_brain_twice_does_not_repeat_ai_calls(env, tmp_path, capsys):
    main(["new", "The Brightwater Light", "--minutes", "1"])
    name = next((tmp_path / "jobs").iterdir()).name
    main(["brain", name, "--no-ai-review"])
    first = len(env.calls)
    capsys.readouterr()
    assert main(["brain", name, "--no-ai-review"]) == 0
    assert len(env.calls) == first and "AI calls this run: 0" in capsys.readouterr().out


def test_script_rewrite_flow(env, tmp_path, capsys):
    main(["new", "The Brightwater Light", "--minutes", "1"])
    name = next((tmp_path / "jobs").iterdir()).name
    main(["brain", name, "--no-ai-review"])
    capsys.readouterr()
    assert main(["script", name]) == 1 and "--rewrite" in capsys.readouterr().err
    assert main(["script", name, "--rewrite", "--notes", "more suspense"]) == 0
    assert "'fact_check'" in capsys.readouterr().out


def test_unknown_job_is_a_friendly_error(env, capsys):
    assert main(["brain", "no-such-job"]) == 1
    assert "No job folder" in capsys.readouterr().err


def test_gemini_models_needs_key(env, capsys):
    assert main(["gemini-models"]) == 1 and "GEMINI_API_KEY" in capsys.readouterr().err
