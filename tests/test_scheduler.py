"""Scheduler tests. ALL SIMULATED: fake Gemini, fake Wikipedia, fake clock. No real call is ever made,
so they prove the decision logic, budget handling and records, not that Google or GitHub behave the same way."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from brain_fixtures import FakeSource, ScriptedLLM
from docuauto import scheduler as sch
from docuauto.errors import NetworkError
from docuauto.pipeline.job import PipelineJob
from docuauto.providers.base import CostClass, Kind, ProviderInfo, SourceDoc, SourceProvider
from docuauto.quota import QuotaTracker

T0 = datetime(2026, 11, 2, 6, 23, tzinfo=timezone.utc)


def cand(topic, style="history", i=8, o=8, s=8, hook="h"):
    return {"topic": topic, "style": style, "interest": i, "originality": o, "storytelling": s, "hook": hook}


def more(best):
    """Three candidates (the validator needs at least 3) with `best` clearly on top."""
    return [cand(best, "history", 9, 9, 9), cand("Quarry Towns of the North", "history", 5, 5, 5), cand("Heron Colonies of Marren", "nature", 5, 5, 5)]


class AutoLLM(ScriptedLLM):
    info = ProviderInfo("fake-gemini", Kind.LLM, CostClass.FREE_TIER, daily_quota=20, quota_reset_tz="America/Los_Angeles")

    def __init__(self, candidates=None, **kw):
        super().__init__(**kw)
        self.replies["discover_topics"] = {"candidates": candidates or [
            cand("The Keeper of Gull Rock", "mystery", 9, 8, 9), cand("The Tide Mills of Marren", "history", 6, 7, 6),
            cand("Salt Roads of the Old Coast", "history", 5, 6, 5)]}


class Wiki(SourceProvider):
    """Fake Wikipedia: plenty of text for every topic unless listed in `thin`."""
    info = ProviderInfo("fake-wiki", Kind.SOURCE, CostClass.LOCAL_FREE)

    def __init__(self, thin=(), fail=()):
        self.thin, self.fail, self.asked = set(thin), set(fail), []

    def find(self, topic, *, limit=3):
        self.asked.append(topic)
        if topic in self.fail:
            raise NetworkError("down", status=503)
        n, size = (1, 500) if topic in self.thin else (3, 6000)
        return [SourceDoc(f"{topic} {i}", f"https://example.org/{i}", "x" * size, "fake-wiki", "encyclopedia") for i in range(n)]


def run(tmp_path, llm=None, wiki=None, now=T0, **kw):
    llm = llm or AutoLLM()
    args = dict(jobs_dir=tmp_path / "jobs", state_dir=tmp_path / "state", provider=llm,
                sources_factory=lambda job: [FakeSource()], wikipedia=wiki or Wiki(), now=now,
                enabled=True, minutes=1)
    args.update(kw)
    return sch.run_auto(**args), llm


def registry(tmp_path):
    return sch.Registry(tmp_path / "state" / "schedule.json")


# ---------------------------------------------------------------- topic evaluation
@pytest.mark.parametrize("a,b", [("Mary Celeste", "The Mary Celeste: the ghost ship"), ("The Roanoke Colony", "Roanoke"),
                                 ("Lost colony of Roanoke", "Roanoke Colony mystery")])
def test_near_duplicates_are_detected(a, b):
    assert sch.is_duplicate(a, [b])


def test_different_topics_are_not_duplicates():
    assert sch.is_duplicate("The Dyatlov Pass incident", ["Mary Celeste", "Roanoke Colony"]) is None


def test_availability_is_measured_from_real_text_amounts():
    doc = lambda n: type("D", (), {"text": "x" * n})
    assert sch.availability_score([]) == 0
    assert sch.availability_score([doc(40000)] * 3) == 10
    assert 0 < sch.availability_score([doc(1000)]) < 3


def test_score_uses_all_four_criteria():
    assert sch.final_score(10, 10, 10, 10) == 10
    assert sch.final_score(10, 0, 0, 0) == 3.0 and sch.final_score(0, 10, 0, 0) == 2.5
    assert sch.final_score(0, 0, 10, 0) == 2.5 and sch.final_score(0, 0, 0, 10) == 2.0


# ---------------------------------------------------------------- planner (pure logic)
def test_disabled_does_nothing(tmp_path):
    out, llm = run(tmp_path, enabled=False)
    assert out.status == "skipped" and "switched off" in out.message and llm.calls == []
    assert not (tmp_path / "jobs").exists()


def test_dry_run_makes_no_calls_and_creates_nothing(tmp_path):
    out, llm = run(tmp_path, dry_run=True)
    assert out.status == "dry_run:new" and llm.calls == []
    assert not (tmp_path / "jobs").exists() and not (tmp_path / "state" / "schedule.json").exists()


# ---------------------------------------------------------------- a full simulated weekly run
def test_new_run_picks_best_topic_creates_one_job_and_stops_at_review(tmp_path):
    out, llm = run(tmp_path)
    assert out.status == "awaiting_review" and out.topic == "The Keeper of Gull Rock"
    jobs = list((tmp_path / "jobs").iterdir())
    assert len(jobs) == 1 and jobs[0].name == out.job_id
    job = PipelineJob.load(jobs[0])
    assert job.stage_status("fact_check") == "done" and not job.gate_approved("script_review")   # never auto-approved
    assert job.stage_status("scene_plan") == "pending"                                          # nothing past the gate
    rec = registry(tmp_path).runs[0]
    assert rec["status"] == "awaiting_review" and rec["job_id"] == out.job_id and rec["topic"] == out.topic
    assert rec["sources"] and rec["sources"][0]["url"].startswith("https://") and rec["gemini_calls"] == len(llm.calls)
    assert rec["scores"]["score"] >= sch.MIN_SCORE and len(rec["considered"]) == 3


def test_topic_discovery_costs_one_call_and_all_calls_count_against_the_shared_cap(tmp_path):
    out, llm = run(tmp_path)
    used = QuotaTracker(tmp_path / "state" / "quota.json").used(AutoLLM.info)
    assert llm.calls.count("discover_topics") == 1 and used == len(llm.calls) == out.calls
    assert used <= sch.MAX_DAILY_CALLS


def test_only_one_new_film_per_week_and_no_duplicate_job(tmp_path):
    run(tmp_path)
    out, llm = run(tmp_path, now=T0 + timedelta(days=1))
    assert out.status == "skipped" and "One new documentary per week" in out.message and llm.calls == []
    assert len(list((tmp_path / "jobs").iterdir())) == 1
    out, _ = run(tmp_path, now=T0 + timedelta(days=7, minutes=1), llm=AutoLLM(more("The Lamp Makers of Ostrava")))
    assert out.status == "awaiting_review" and len(list((tmp_path / "jobs").iterdir())) == 2


def test_existing_manual_jobs_are_never_repeated_or_touched(tmp_path):
    mary = PipelineJob.create(tmp_path / "jobs", "The Mary Celeste", "history", 10, now=T0)
    before = (mary.dir / "job.json").read_text()
    llm = AutoLLM([cand("The Mary Celeste: the ghost ship", "mystery", 10, 10, 10), cand("The Wreck of the Alder", "history", 7, 7, 7),
                   cand("Bell Founders of Tula", "history", 6, 6, 6)])
    out, _ = run(tmp_path, llm=llm)
    assert out.topic != "The Mary Celeste: the ghost ship" and out.topic == "The Wreck of the Alder"
    assert (mary.dir / "job.json").read_text() == before
    prompt_rejected = [c for c in registry(tmp_path).runs[0]["considered"] if "similar" in c["rejected"]]
    assert prompt_rejected and prompt_rejected[0]["topic"].startswith("The Mary Celeste")


def test_topic_with_thin_sources_is_rejected_for_the_better_documented_one(tmp_path):
    out, _ = run(tmp_path, wiki=Wiki(thin=["The Keeper of Gull Rock"]))
    assert out.topic == "The Tide Mills of Marren"
    rejected = [c for c in registry(tmp_path).runs[0]["considered"] if c["topic"] == "The Keeper of Gull Rock"][0]
    assert "not enough public source text" in rejected["rejected"]


def test_wikipedia_outage_on_one_topic_does_not_stop_the_run(tmp_path):
    out, _ = run(tmp_path, wiki=Wiki(fail=["The Keeper of Gull Rock"]))
    assert out.status == "awaiting_review" and out.topic == "The Tide Mills of Marren"


def test_no_good_topic_starts_nothing_and_next_time_asks_for_new_ideas(tmp_path):
    weak = [cand("Boring A", "history", 2, 2, 2), cand("Boring B", "history", 3, 2, 2), cand("Boring C", "nature", 2, 3, 2)]
    out, llm = run(tmp_path, llm=AutoLLM(weak))
    assert out.status == "skipped" and "No topic reached" in out.message
    assert not (tmp_path / "jobs").exists() and registry(tmp_path).runs == []
    assert {"Boring A", "Boring B", "Boring C"} <= set(registry(tmp_path).data["topics_seen"])


# ---------------------------------------------------------------- budget
def test_not_enough_allowance_waits_without_any_call(tmp_path):
    tracker = QuotaTracker(tmp_path / "state" / "quota.json", now_fn=lambda: T0)
    tracker.consume(AutoLLM.info, 10)               # e.g. manual runs already used 10 today
    out, llm = run(tmp_path)
    assert out.status == "skipped" and "10 AI calls remain" in out.message and llm.calls == []


def test_a_provider_cap_above_20_is_refused(tmp_path):
    class Big(AutoLLM):
        info = ProviderInfo("fake-gemini", Kind.LLM, CostClass.FREE_TIER, daily_quota=50, quota_reset_tz="America/Los_Angeles")
    with pytest.raises(Exception, match="at most 20"):
        run(tmp_path, llm=Big())


def test_quota_stop_mid_job_is_paused_then_resumed_with_saved_answers(tmp_path):
    llm1 = AutoLLM()
    real_consume = QuotaTracker.consume
    state = {"n": 0}

    def limited(self, info, units=1):             # simulate the allowance ending after 4 calls
        state["n"] += 1
        if state["n"] > 4:
            from docuauto.errors import QuotaExceeded
            raise QuotaExceeded("daily allowance used up")
        return real_consume(self, info, units)
    QuotaTracker.consume = limited
    try:
        out, _ = run(tmp_path, llm=llm1)
    finally:
        QuotaTracker.consume = real_consume
    rec = registry(tmp_path).runs[0]
    assert out.status == "paused_quota" and rec["status"] == "paused_quota"
    llm2 = AutoLLM()
    out2, _ = run(tmp_path, llm=llm2, now=T0 + timedelta(days=1))
    assert out2.status == "awaiting_review" and out2.job_id == out.job_id
    assert len(list((tmp_path / "jobs").iterdir())) == 1                      # same job, no duplicate
    assert "discover_topics" not in llm2.calls                                 # no second topic hunt
    # Nothing was asked twice: the two partial runs together cost exactly what one uninterrupted run costs.
    import tempfile, pathlib
    full_dir = pathlib.Path(tempfile.mkdtemp())
    _, full = run(full_dir)
    assert len(llm1.calls) + len(llm2.calls) == len(full.calls)
    assert registry(tmp_path).runs[0]["gemini_calls"] == len(llm1.calls) + len(llm2.calls)


# ---------------------------------------------------------------- failures
class Broken(AutoLLM):
    def generate(self, prompt, **kw):
        if prompt.startswith("[TASK:extract_claims"):
            from docuauto.errors import BrainError
            raise BrainError("Could not get an answer from Gemini: HTTP 500 boom")
        return super().generate(prompt, **kw)


def test_failure_is_recorded_with_reason_progress_kept_and_never_retried(tmp_path):
    out, _ = run(tmp_path, llm=Broken())
    assert out.status == "failed" and "boom" in out.message
    rec = registry(tmp_path).runs[0]
    assert rec["status"] == "failed" and "boom" in rec["reason"] and rec["sources"]      # sources saved before the failure
    job = PipelineJob.load(tmp_path / "jobs" / out.job_id)
    assert job.stage_status("research") == "blocked"
    # even a week later, with a healthy provider, the failed job is NOT resumed
    out2, _ = run(tmp_path, now=T0 + timedelta(days=8), llm=AutoLLM(more("The Lamp Makers of Ostrava")))
    assert out2.job_id != out.job_id
    assert PipelineJob.load(tmp_path / "jobs" / out.job_id).stage_status("research") == "blocked"


def test_two_failures_in_a_row_pause_the_schedule_until_acknowledged(tmp_path):
    run(tmp_path, llm=Broken())
    run(tmp_path, llm=Broken(), now=T0 + timedelta(days=8))
    out, llm = run(tmp_path, now=T0 + timedelta(days=16))
    assert out.status == "skipped" and "Paused after 2 failed runs" in out.message and llm.calls == []
    out, _ = run(tmp_path, now=T0 + timedelta(days=16), clear_failures=True,
                 llm=AutoLLM(more("The Lamp Makers of Ostrava")))
    assert out.status == "awaiting_review"


def test_an_interrupted_run_is_marked_failed_and_not_retried(tmp_path):
    out, _ = run(tmp_path)
    reg = registry(tmp_path)
    reg.runs[0]["status"] = "running"
    reg.save()
    out2, llm = run(tmp_path, now=T0 + timedelta(days=1))
    assert registry(tmp_path).runs[0]["status"] == "failed" and "interrupted" in registry(tmp_path).runs[0]["reason"]
    assert llm.calls == []


# ---------------------------------------------------------------- secrets and publishing
def test_scheduler_code_has_no_publishing_or_approval_calls():
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(sch))
    imported = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | \
               {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not any(w in m.lower() for m in imported for w in ("youtube", "upload", "googleapi", "requests", "urllib", "http"))
    called = {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert "approve" not in called and "approve_script" not in called
    assert "GEMINI_API_KEY" not in inspect.getsource(sch)


def test_error_reasons_are_scrubbed_of_keys(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSy-LEAK-TEST-99887766")

    class Leaky(AutoLLM):
        def generate(self, prompt, **kw):
            if prompt.startswith("[TASK:extract_claims"):
                from docuauto.errors import BrainError
                raise BrainError("failed key=AIzaSy-LEAK-TEST-99887766")
            return super().generate(prompt, **kw)
    out, _ = run(tmp_path, llm=Leaky())
    assert "AIzaSy-LEAK" not in out.message
    assert "AIzaSy-LEAK" not in (tmp_path / "state" / "schedule.json").read_text()
