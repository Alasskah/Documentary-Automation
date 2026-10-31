import copy

import pytest

from brain_fixtures import FakeSource, ScriptedLLM
from docuauto.brain.factcheck import mechanical_checks, render_factcheck_md, run_factcheck
from docuauto.brain.llm import LLMRunner
from docuauto.brain.models import load_claims
from docuauto.brain.research import run_research
from docuauto.brain.script import run_script
from docuauto.errors import BrainError
from docuauto.pipeline.job import PipelineJob
from docuauto.providers.base import CostClass, Kind, ProviderInfo
from docuauto.quota import QuotaTracker


@pytest.fixture
def made(tmp_path):
    job = PipelineJob.create(tmp_path, "The Brightwater Light", "mystery", 1)
    llm = ScriptedLLM()
    runner = LLMRunner(llm, QuotaTracker(job.dir / "q.json"), job.ledger, job.dir / "cp")
    run_research(job, runner, [FakeSource()])
    claims = load_claims(job.dir)
    script = run_script(job, runner, claims)
    return job, llm, runner, claims, script


def codes(issues, severity=None):
    return {i["code"] for i in issues if severity is None or i["severity"] == severity}


def edit(script, beat_id, **change):
    s = copy.deepcopy(script)
    for sec in s["sections"]:
        for b in sec["beats"]:
            if b["id"] == beat_id:
                b.update(change)
    return s


def test_clean_script_has_no_errors(made):
    _, _, _, claims, script = made
    issues = mechanical_checks(script, claims, ["fake-source"])
    assert codes(issues, "error") == set()
    assert "SINGLE_SOURCE" in codes(issues, "warning") and "ONE_SOURCE_PROVIDER" in codes(issues, "warning")


@pytest.mark.parametrize("beat,change,expected", [
    ("B2", {"text": "The tower was built in 1871, and for twenty years Edda Falk kept the lamp.", "claim_ids": ["C1", "C2"]}, "NUMBER_NOT_IN_CLAIMS"),
    ("B2", {"text": "It was 1999 when the tower opened.", "claim_ids": ["C1"]}, "NUMBER_NOT_IN_CLAIMS"),
    ("B1", {"text": 'Her note read "I will never come back to this cold rock again".', "claim_ids": ["C3", "C4"]}, "INVENTED_QUOTE"),
    ("B5", {"text": "A giant wave put out the lamp.", "claim_ids": ["C8"]}, "UNHEDGED_SPECULATION"),
    ("B4", {"text": "Falk rowed to the mainland.", "claim_ids": ["C6"]}, "ONE_SIDED_DISPUTE"),
    ("B3", {"text": "Nobody was there.", "claim_ids": [], "kind": "narration"}, "NO_CLAIM"),
    ("B3", {"text": "By 1904 nothing remained.", "claim_ids": [], "kind": "transition"}, "BAD_TRANSITION"),
    ("B3", {"text": "Something happened.", "claim_ids": ["C99"]}, "UNKNOWN_CLAIM"),
    ("B3", {"text": "She left a note.", "claim_ids": ["C11"]}, "REJECTED_CLAIM"),
])
def test_each_mechanical_check_catches_its_problem(made, beat, change, expected):
    _, _, _, claims, script = made
    assert expected in codes(mechanical_checks(edit(script, beat, **change), claims), "error")


def test_real_quote_is_allowed(made):
    _, _, _, claims, script = made
    good = edit(script, "B1", text='The log says "the lamp went dark at ten past nine and I could not relight it".',
                claim_ids=["C4"])
    assert "INVENTED_QUOTE" not in codes(mechanical_checks(good, claims))


def test_length_errors_and_cliche_warnings(made):
    _, _, _, claims, script = made
    long = copy.deepcopy(script); long["target_words"] = 1500
    assert "LENGTH" in codes(mechanical_checks(long, claims), "error")
    near = copy.deepcopy(script); near["target_words"] = 150 * 1.18
    assert "LENGTH" in codes(mechanical_checks(near, claims), "warning")
    cliche = edit(script, "B3", text="Let's dive in. Two days later the supply ship Corrin found the tower empty.")
    assert "CLICHE" in codes(mechanical_checks(cliche, claims), "warning")


def test_structure_is_required(made):
    _, _, _, claims, script = made
    broken = copy.deepcopy(script); broken["sections"][0]["role"] = "context"
    assert "STRUCTURE" in codes(mechanical_checks(broken, claims), "error")


def test_run_factcheck_passes_and_saves_reports(made):
    job, llm, runner, claims, _ = made
    result = run_factcheck(job, runner, claims)
    assert result["status"] == "passed" and result["ai_review"]["status"] == "done"
    assert (job.dir / "script" / "factcheck.json").is_file()
    md = (job.dir / "script" / "factcheck.md").read_text()
    assert "PASSED" in md and "advisory" in md and "human read" in md


def test_run_factcheck_blocks_a_bad_script_and_names_the_rewrite_command(made):
    job, llm, runner, claims, script = made
    from docuauto.brain.models import write_json
    write_json(job.dir / "script" / "script.json", edit(script, "B5", text="A giant wave put out the lamp.", claim_ids=["C8"]))
    with pytest.raises(BrainError, match="FAILED.*UNHEDGED_SPECULATION.*--rewrite"):
        run_factcheck(job, runner, claims)
    assert "FAILED" in (job.dir / "script" / "factcheck.md").read_text()


def test_ai_review_concerns_become_warnings_not_proof(made):
    job, llm, runner, claims, _ = made
    llm.replies["review_script"] = {"issues": [{"kind": "beat", "id": "B2", "verdict": "embellished", "note": "adds detail"}]}
    result = run_factcheck(job, runner, claims, attempt=1)
    ai = [i for i in result["issues"] if i["code"] == "AI_REVIEW"]
    assert ai and ai[0]["severity"] == "warning" and ai[0]["beat"] == "B2" and result["status"] == "passed"


def test_ai_review_is_skipped_honestly_when_allowance_is_gone(made):
    job, llm, runner, claims, _ = made
    runner.tracker.consume(ProviderInfo("fake-gemini", Kind.LLM, CostClass.FREE_TIER, daily_quota=100, quota_reset_tz="America/Los_Angeles"), 100 - runner.tracker.used(llm.info))
    result = run_factcheck(job, runner, claims, attempt=2)
    assert result["ai_review"]["status"] == "skipped" and "allowance" in result["ai_review"]["reason"]
    assert result["status"] == "passed"                       # mechanical layer still decides
    assert "skipped" in render_factcheck_md(result)


def test_no_ai_review_option(made):
    job, llm, runner, claims, _ = made
    before = len(llm.calls)
    assert run_factcheck(job, runner, claims, use_ai=False)["ai_review"]["reason"] == "not requested"
    assert len(llm.calls) == before


def test_spelled_out_numbers_are_checked_too(made):
    """Regression: changing 'nineteen' to 'twenty' once slipped past a digits-only check."""
    _, _, _, claims, script = made
    wrong = edit(script, "B2", text="The tower was built in 1871, and for twenty years Edda Falk kept the lamp.",
                 claim_ids=["C1", "C2"])
    assert "NUMBER_NOT_IN_CLAIMS" in codes(mechanical_checks(wrong, claims), "error")
    same_fact = edit(script, "B2", text="Edda Falk had kept the lamp for 19 years.", claim_ids=["C2"])
    assert "NUMBER_NOT_IN_CLAIMS" not in codes(mechanical_checks(same_fact, claims))   # '19' == 'nineteen'
    small = edit(script, "B3", text="Three days later the supply ship Corrin found the tower empty.", claim_ids=["C5"])
    issues = mechanical_checks(small, claims)
    assert "SMALL_NUMBER_NOT_IN_CLAIMS" in codes(issues, "warning") and "NUMBER_NOT_IN_CLAIMS" not in codes(issues, "error")
