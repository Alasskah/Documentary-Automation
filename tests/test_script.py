import json

import pytest

from brain_fixtures import FakeSource, ScriptedLLM, beats_for
from docuauto.brain.llm import LLMRunner
from docuauto.brain.models import load_claims, read_json
from docuauto.brain.research import run_research
from docuauto.brain.script import (allocate_words, build_outline_prompt, build_section_prompt, direction,
                                   make_outline_validator, make_section_validator, run_script)
from docuauto.errors import BrainError
from docuauto.pipeline.job import PipelineJob
from docuauto.quota import QuotaTracker


@pytest.fixture
def setup(tmp_path):
    job = PipelineJob.create(tmp_path, "The Brightwater Light", "mystery", 1)
    llm = ScriptedLLM()
    runner = LLMRunner(llm, QuotaTracker(job.dir / "q.json"), job.ledger, job.dir / "cp")
    run_research(job, runner, [FakeSource()])
    return job, llm, runner, load_claims(job.dir)


def test_script_saved_with_beats_tagged_by_claim(setup):
    job, llm, runner, claims = setup
    script = run_script(job, runner, claims)
    assert [s["role"] for s in script["sections"]] == ["hook", "context", "rising", "dispute", "theory", "conclusion"]
    beats = [b for s in script["sections"] for b in s["beats"]]
    assert [b["id"] for b in beats] == [f"B{i}" for i in range(1, 7)]
    assert all(b["claim_ids"] for b in beats)
    md = (job.dir / "script" / "script.md").read_text()
    assert "# The Light That Went Dark" in md and "[C3, C4]" in md and "Cold Open" in md
    assert read_json(job.dir / "script" / "script.json")["words"] == script["words"] == 153
    assert llm.calls.count("write_section") == 6 and llm.calls.count("outline") == 1


def test_rejected_claims_are_never_offered_to_the_writer(setup):
    job, llm, runner, claims = setup
    prompts = []
    original = llm.generate
    llm.generate = lambda p, **k: (prompts.append(p), original(p, **k))[1]
    run_script(job, runner, claims)
    assert prompts and all("C11" not in p and "C12" not in p for p in prompts)


def test_outline_validator_rules():
    ids = {"C1", "C2", "C3"}
    ok = {"title": "T", "sections": [
        {"name": "a", "role": "hook", "purpose": "p", "tension": "t", "claim_ids": ["C1"]},
        {"name": "b", "role": "rising", "purpose": "p", "tension": "t", "claim_ids": ["C2"]},
        {"name": "c", "role": "conclusion", "purpose": "p", "tension": "t", "claim_ids": ["C3"]}]}
    make_outline_validator(ids)(ok)
    def broken(**change):
        d = json.loads(json.dumps(ok)); d["sections"][change.get("i", 0)].update({k: v for k, v in change.items() if k != "i"}); return d
    for bad, msg in ((broken(claim_ids=["C99"]), "do not exist"), (broken(role="conclusion"), "first section"),
                     (broken(i=2, role="hook"), "last section"), (broken(role="nonsense"), "role"),
                     (broken(claim_ids=[]), "claim_ids"), ({"title": "T", "sections": ok["sections"][:2]}, "at least 3")):
        with pytest.raises(BrainError, match=msg):
            make_outline_validator(ids)(bad)


def test_section_validator_rules():
    v = make_section_validator({"C1"})
    v({"beats": [{"text": "A short beat.", "claim_ids": ["C1"]}]})
    v({"beats": [{"text": "Hand-off.", "claim_ids": [], "kind": "transition"}]})
    for bad, msg in (({"beats": []}, "at least one"), ({"beats": [{"text": " "}]}, "no text"),
                     ({"beats": [{"text": "x " * 100, "claim_ids": ["C1"]}]}, "longer than"),
                     ({"beats": [{"text": "x", "claim_ids": ["C2"]}]}, "not assigned"),
                     ({"beats": [{"text": "x", "claim_ids": ["C1"], "kind": "poem"}]}, "kind")):
        with pytest.raises(BrainError, match=msg):
            v(bad)


def test_word_budget_follows_story_shape():
    words = allocate_words(["hook", "rising", "turn", "conclusion"], 1500)
    assert abs(sum(words) - 1500) <= 4 and words[0] < words[1] and words[3] < words[2]


def test_prompts_carry_the_craft_and_safety_rules(setup):
    job, llm, runner, claims = setup
    outline = build_outline_prompt("T", "mystery", 1500, claims, "")
    assert "cold open" in outline.lower() and "callback" not in outline.lower() or "calls back" in outline
    assert "AVAILABLE CLAIMS" in outline and "single-source" in outline
    sec_prompt = build_section_prompt("T", "mystery", __import__("docuauto.brain.models", fromlist=["Section"]).Section(
        "Open", "hook", "p", "t", 100, ["C3"]), {c.id: c for c in claims}, "", "next", 1, 6)
    assert "MUST be worded as unproven" in sec_prompt and "ONLY facts allowed" in sec_prompt


def test_owner_direction_is_capped_and_cannot_override_rules():
    text = direction("make it  scarier " + "x" * 900)
    assert len(text) < 700 and "never overrides" in text and direction("   ") == ""


def test_rewrite_notes_change_the_question_so_cache_is_not_reused(setup):
    job, llm, runner, claims = setup
    run_script(job, runner, claims, attempt=0)
    calls = runner.real_calls
    run_script(job, runner, claims, attempt=0)
    assert runner.real_calls == calls                              # identical request: free replay
    run_script(job, runner, claims, attempt=1, notes="more suspense")
    assert runner.real_calls == calls + 7                          # new draft: outline + 6 sections
