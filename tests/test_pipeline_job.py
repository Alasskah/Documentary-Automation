import pytest

from docuauto.errors import ConfigError, GateError
from docuauto.pipeline.job import STAGES, PipelineJob, slugify


def run(job, *stages):
    for s in stages:
        job.start(s)
        job.complete(s)


@pytest.fixture
def job(tmp_path):
    return PipelineJob.create(tmp_path, "The Mary Celeste!", "mystery", 12)


def test_create_validates_input(tmp_path):
    for args in (("", "history", 10), ("x" * 201, "history", 10), ("t", "comedy", 10), ("t", "history", 0),
                 ("t", "history", 99)):
        with pytest.raises(ConfigError):
            PipelineJob.create(tmp_path, *args)
    assert slugify("The Mary Celeste!") == "the-mary-celeste"


def test_create_saves_and_never_overwrites(tmp_path):
    a = PipelineJob.create(tmp_path, "Same", now=None)
    b = PipelineJob.create(tmp_path, "Same", now=None)
    assert a.dir != b.dir and (a.dir / "job.json").is_file()
    loaded = PipelineJob.load(a.dir)
    assert loaded.manifest.data["request"]["topic"] == "Same"
    assert loaded.manifest.data["budget_mode"] == "free_only"
    assert loaded.manifest.data["upload"]["status"] == "not_attempted"


def test_stages_must_run_in_order(job):
    with pytest.raises(GateError, match="'research' is not finished"):
        job.start("script")


def test_script_gate_blocks_scene_planning_until_approved(job):
    run(job, "research", "script", "fact_check")
    with pytest.raises(GateError, match="script_review"):
        job.start("scene_plan")
    assert "approval" in job.next_action()
    job.approve("script_review")
    run(job, "scene_plan")


def test_cannot_approve_before_the_work_is_done(job):
    with pytest.raises(GateError, match="not finished"):
        job.approve("script_review")
    with pytest.raises(GateError, match="Unknown gate"):
        job.approve("nope")


def test_expensive_stages_need_plan_approval(job):
    run(job, "research", "script", "fact_check")
    job.approve("script_review")
    run(job, "scene_plan")
    with pytest.raises(GateError, match="plan_review"):
        job.start("narration")      # first stage that would spend free quota
    job.approve("plan_review")
    run(job, "narration", "visuals", "sound", "preview")
    with pytest.raises(GateError, match="preview_review"):
        job.start("final_render")
    job.approve("preview_review")
    run(job, "final_render")
    assert all(job.stage_status(s) == "done" for s in STAGES)
    assert job.next_action() == "All stages finished."


def test_rerunning_a_stage_cancels_later_work_and_approvals(job):
    run(job, "research", "script", "fact_check")
    job.approve("script_review")
    run(job, "scene_plan")
    job.start("script")             # rewrite the script
    assert job.gate_approved("script_review") is False
    assert job.stage_status("fact_check") == "pending"
    assert job.stage_status("scene_plan") == "pending"


def test_block_pauses_and_is_recorded(job):
    job.start("research")
    job.block("research", "quota used up")
    assert job.manifest.data["status"] == "blocked"
    assert "BLOCKED" in job.next_action() and "quota used up" in job.next_action()
    saved = PipelineJob.load(job.dir)
    assert saved.stage_status("research") == "blocked"
    assert saved.manifest.data["errors"]
    with pytest.raises(GateError, match="not running"):
        job.complete("research")


def test_ledger_persists_with_job(job):
    from fakes import FakeLLM
    job.ledger.record(FakeLLM.info, note="draft")
    job.save()
    again = PipelineJob.load(job.dir)
    assert again.ledger.calls_by_provider() == {"fake-llm": 1}
    assert again.manifest.data["costs"]["estimated_cost_usd"] == 0.0
    assert again.manifest.data["costs"]["paid_api_calls"] == 0


def test_load_rejects_phase1_sample_jobs(tmp_path):
    from docuauto.manifest import JobManifest
    JobManifest(tmp_path, "s").save()
    with pytest.raises(ConfigError, match="not a documentary job"):
        PipelineJob.load(tmp_path)
    with pytest.raises(ConfigError, match="No job found"):
        PipelineJob.load(tmp_path / "missing")
