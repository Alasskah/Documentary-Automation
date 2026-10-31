"""Daily budget + resume, driven through the real command line (SIMULATED Gemini, real quota file on disk)."""
import json
from pathlib import Path

import pytest

import docuauto.cli as cli
from brain_fixtures import FakeSource, ScriptedLLM
from docuauto.cli import main
from docuauto.providers.base import CostClass, Kind, ProviderInfo


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("JOBS_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("STATE_DIR", str(tmp_path / "state"))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    llm = ScriptedLLM()
    seen = {}

    def factory(model, limit):                       # the CLI hands us the configured daily limit
        seen["limit"] = limit
        llm.info = ProviderInfo("gemini-text", Kind.LLM, CostClass.FREE_TIER, daily_quota=limit,
                                quota_reset_tz="America/Los_Angeles")
        return llm
    monkeypatch.setattr(cli, "GeminiProvider", factory)
    monkeypatch.setattr(cli, "WikipediaSource", lambda: FakeSource())
    return llm, seen, tmp_path


def test_configured_daily_limit_is_enforced_then_job_resumes_next_day(env, monkeypatch, capsys):
    llm, seen, tmp = env
    monkeypatch.setenv("GEMINI_DAILY_REQUEST_LIMIT", "3")
    assert main(["new", "The Brightwater Light", "--style", "mystery", "--minutes", "1"]) == 0
    name = next((tmp / "jobs").iterdir()).name
    capsys.readouterr()

    assert main(["brain", name, "--no-ai-review"]) == 1                       # stops at the cap
    out = capsys.readouterr()
    assert seen["limit"] == 3 and len(llm.calls) == 3
    assert "used up" in out.err and "Nothing was charged" in out.err
    assert "BLOCKED" in out.out and "AI calls this run: 3" in out.out
    saved = json.loads((tmp / "state" / "quota.json").read_text())["gemini-text"]
    assert saved["used"] == 3                                                  # counter persisted for the next run

    assert main(["brain", name, "--no-ai-review"]) == 1                       # same day again: refused with no AI call
    assert len(llm.calls) == 3 and "used up" in capsys.readouterr().err

    saved["day"] = "2000-01-01"                                                # the allowance resets (a new Pacific day)
    (tmp / "state" / "quota.json").write_text(json.dumps({"gemini-text": saved}))
    monkeypatch.setenv("GEMINI_DAILY_REQUEST_LIMIT", "20")
    assert main(["brain", name, "--no-ai-review"]) == 0
    assert "Waiting for YOUR approval: 'script_review'" in capsys.readouterr().out
    assert llm.calls.count("extract_claims") == 1 and llm.calls.count("outline") == 1   # nothing repeated
    assert llm.calls.count("write_section") == 6

    job = json.loads((tmp / "jobs" / name / "job.json").read_text())
    assert job["costs"]["estimated_cost_usd"] == 0.0 and job["costs"]["paid_api_calls"] == 0
    assert sum(e["units"] for e in job["ledger"]["entries"]) == len(llm.calls) == 8
    assert not job["pipeline"]["gates"]["script_review"]["approved"]            # never auto-approved


def test_approval_only_happens_when_you_run_it(env, capsys):
    llm, _, tmp = env
    main(["new", "The Brightwater Light", "--minutes", "1"])
    name = next((tmp / "jobs").iterdir()).name
    main(["brain", name, "--no-ai-review"])
    job = json.loads((tmp / "jobs" / name / "job.json").read_text())
    assert job["pipeline"]["gates"]["script_review"] == {"approved": False}
    assert job["pipeline"]["stages"]["scene_plan"]["status"] == "pending"      # nothing past the gate started
    capsys.readouterr()
    assert main(["approve", name, "script_review"]) == 0
    job = json.loads((tmp / "jobs" / name / "job.json").read_text())
    assert job["pipeline"]["gates"]["script_review"]["approved_by"] == "owner"


def test_no_stage_beyond_the_brain_exists_yet():
    from docuauto.pipeline.job import STAGES
    from docuauto.providers.base import Kind as K
    # Narration/visual/audio stages are only placeholders in the job order; no provider code exists for them.
    import docuauto.providers as pkg
    names = {p.name for p in Path(pkg.__file__).parent.glob("*.py")}
    assert not {n for n in names if any(w in n for w in ("tts", "kokoro", "voice", "image", "flux", "video", "audio"))}
