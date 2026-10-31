from datetime import datetime, timedelta, timezone

import pytest

from brain_fixtures import OUTLINE, SECTIONS, FakeSource, ScriptedLLM, beats_for
from docuauto.brain import stages
from docuauto.brain.llm import LLMRunner
from docuauto.errors import BrainError, GateError, QuotaExceeded
from docuauto.pipeline.job import PipelineJob
from docuauto.providers.base import CostClass, Kind, ProviderInfo
from docuauto.quota import QuotaTracker


@pytest.fixture
def env(tmp_path):
    job = PipelineJob.create(tmp_path / "jobs", "The Brightwater Light", "mystery", 1)
    llm = ScriptedLLM()
    clock = [datetime(2026, 10, 31, 12, tzinfo=timezone.utc)]
    tracker = QuotaTracker(tmp_path / "state" / "quota.json", lambda: clock[0])

    def runner():
        return LLMRunner(llm, tracker, job.ledger, job.dir / "checkpoints", on_call=job.save)
    return job, llm, runner, tracker, clock


def reload(job):
    return PipelineJob.load(job.dir)


def test_full_brain_run_stops_at_your_approval(env):
    job, llm, runner, _, _ = env
    stages.run_brain(job, runner(), [FakeSource()])
    j = reload(job)
    assert [j.stage_status(s) for s in ("research", "script", "fact_check", "scene_plan")] == ["done", "done", "done", "pending"]
    assert "approval" in j.next_action() and "script_review" in j.next_action()
    with pytest.raises(GateError, match="script_review"):
        j.start("scene_plan")                       # nothing past the gate can start unapproved
    assert (job.dir / "research" / "report.md").is_file() and (job.dir / "script" / "script.md").is_file()
    assert (job.dir / "script" / "factcheck.md").is_file()


def test_approval_succeeds_and_is_tied_to_the_exact_script(env):
    job, _, runner, _, _ = env
    stages.run_brain(job, runner(), [FakeSource()])
    stages.approve_script(job)
    j = reload(job)
    assert j.gate_approved("script_review") and stages.approval_is_current(j)
    assert j.gate_info("script_review")["approved_by"] == "owner" and len(j.gate_info("script_review")["fingerprint"]) == 64
    j.start("scene_plan"); j.complete("scene_plan")                  # the next stage may now begin
    (job.dir / "script" / "script.json").write_text((job.dir / "script" / "script.json").read_text() + " ")
    assert stages.approval_is_current(j) is False                    # any change cancels the approval


def test_cannot_approve_before_factcheck_or_after_a_failed_one(env):
    job, llm, runner, _, _ = env
    with pytest.raises(GateError, match="fact-check has not passed"):
        stages.approve_script(job)
    stages.do_research(job, runner(), [FakeSource()])
    bad = {name: {"beats": [{"text": "A giant wave put out the lamp.", "claim_ids": ["C8"], "kind": "narration"}]}
           if name == "The Legend" else beats_for(name) for name in SECTIONS}
    llm.section_beats = lambda name: bad[name]
    stages.do_script(job, runner())
    with pytest.raises(BrainError, match="UNHEDGED_SPECULATION"):
        stages.do_factcheck(job, runner())
    j = reload(job)
    assert j.stage_status("fact_check") == "blocked" and "BLOCKED" in j.next_action()
    with pytest.raises(GateError):
        stages.approve_script(j)
    with pytest.raises(GateError):
        j.approve("script_review")                    # the raw gate refuses too: fact_check is not done


def test_rewrite_cancels_approval_and_needs_new_factcheck(env):
    job, llm, runner, _, _ = env
    stages.run_brain(job, runner(), [FakeSource()])
    stages.approve_script(job)
    with pytest.raises(GateError, match="--rewrite"):
        stages.do_script(job, runner())                     # no silent overwrite of an approved script
    stages.do_script(job, runner(), rewrite=True, notes="more suspense")
    j = reload(job)
    assert j.gate_approved("script_review") is False and j.stage_status("fact_check") == "pending"
    assert j.manifest.data["brain"]["script_attempts"] == 1
    stages.do_factcheck(j, runner())
    stages.approve_script(j)
    assert stages.approval_is_current(j)


def test_quota_pause_then_resume_without_repeating_paid_for_work(env):
    job, llm, runner, tracker, clock = env
    llm.info = ProviderInfo("fake-gemini", Kind.LLM, CostClass.FREE_TIER, daily_quota=3, quota_reset_tz="America/Los_Angeles")
    with pytest.raises(QuotaExceeded, match="Nothing was charged"):
        stages.run_brain(job, runner(), [FakeSource()])
    j = reload(job)
    assert j.stage_status("research") == "done" and j.stage_status("script") == "blocked"
    assert "allowance" in j.next_action() and j.manifest.data["status"] == "blocked"
    assert llm.calls == ["extract_claims", "outline", "write_section"]      # stopped exactly at the cap
    clock[0] += timedelta(days=1)                                           # the allowance resets
    llm.info = ProviderInfo("fake-gemini", Kind.LLM, CostClass.FREE_TIER, daily_quota=20, quota_reset_tz="America/Los_Angeles")
    stages.run_brain(j, runner(), [FakeSource()])
    j = reload(job)
    assert j.stage_status("fact_check") == "done" and j.manifest.data["status"] == "running"
    assert llm.calls.count("extract_claims") == 1 and llm.calls.count("outline") == 1    # reused, not re-asked
    assert llm.calls.count("write_section") == 6
    assert j.ledger.total_cost_usd == 0.0 and j.manifest.data["costs"]["paid_api_calls"] == 0


def test_interrupted_stage_can_be_restarted(env):
    job, _, runner, _, _ = env
    job.start("research")                                   # simulate a crash: stage stuck as 'running'
    stages.do_research(job, runner(), [FakeSource()])
    assert reload(job).stage_status("research") == "done"


def test_order_is_enforced(env):
    job, _, runner, _, _ = env
    with pytest.raises(GateError, match="Research must finish first"):
        stages.do_script(job, runner())
    with pytest.raises(GateError, match="script first"):
        stages.do_factcheck(job, runner())


def test_unexpected_crash_is_recorded_not_lost(env):
    job, _, runner, _, _ = env
    class Boom(FakeSource):
        def find(self, topic, *, limit=3):
            raise RuntimeError("network exploded")
    with pytest.raises(RuntimeError):
        stages.do_research(job, runner(), [Boom()])
    j = reload(job)
    assert j.stage_status("research") == "blocked" and "network exploded" in j.next_action()


def test_every_real_call_is_in_the_ledger_and_cost_is_zero(env):
    job, llm, runner, _, _ = env
    stages.run_brain(job, runner(), [FakeSource()])
    j = reload(job)
    assert sum(j.ledger.calls_by_provider().values()) == len(llm.calls) == 9      # 1 + 1 + 6 + 1
    assert j.manifest.data["costs"]["estimated_cost_usd"] == 0.0
