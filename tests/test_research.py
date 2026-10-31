import json
from pathlib import Path

import pytest

from brain_fixtures import BAD_CLAIMS, EXTRACT_REPLY, GOOD_CLAIMS, SOURCE_TEXT, FakeSource, ScriptedLLM, claim
from docuauto.brain.llm import LLMRunner
from docuauto.brain.models import DISPUTED, REJECTED, SPECULATION, VERIFIED, load_claims, read_json
from docuauto.brain.research import (gather_sources, load_source_texts, min_verified_needed, run_research,
                                     validate_extract, verify_claims)
from docuauto.errors import BrainError
from docuauto.ledger import CostLedger
from docuauto.pipeline.job import PipelineJob
from docuauto.quota import QuotaTracker


def make_runner(job, llm):
    return LLMRunner(llm, QuotaTracker(job.dir / "q.json"), job.ledger, job.dir / "checkpoints")


@pytest.fixture
def job(tmp_path):
    return PipelineJob.create(tmp_path, "The Brightwater Light", "mystery", 1)


def test_sources_saved_with_stable_ids_and_no_duplicates(job):
    first = gather_sources(job.dir, [FakeSource()], "t")
    again = gather_sources(job.dir, [FakeSource()], "t")
    assert [s.id for s in first] == ["S1"] and [s.id for s in again] == ["S1"]
    assert (job.dir / "research" / "sources" / "S1.txt").read_text() == SOURCE_TEXT
    assert first[0].sha256 and first[0].retrieved_at and first[0].url == "https://example.org/brightwater"
    other = gather_sources(job.dir, [FakeSource(url="https://example.org/two", text=SOURCE_TEXT + " More.")], "t")
    assert [s.id for s in other] == ["S1", "S2"]


def test_changed_source_text_keeps_id_but_updates_hash(job):
    a = gather_sources(job.dir, [FakeSource()], "t")[0]
    b = gather_sources(job.dir, [FakeSource(text=SOURCE_TEXT + " Edited.")], "t")[0]
    assert a.id == b.id and a.sha256 != b.sha256


def test_verify_labels_and_rejections(job):
    sources = gather_sources(job.dir, [FakeSource()], "t")
    claims = verify_claims(EXTRACT_REPLY["claims"], load_source_texts(job.dir, sources))
    by = {c.id: c for c in claims}
    assert by["C1"].label == VERIFIED and by["C1"].single_source
    assert by["C6"].label == DISPUTED and all(a["verified"] for a in by["C6"].accounts)
    assert by["C8"].label == SPECULATION
    assert by["C11"].label == REJECTED and "verbatim" in by["C11"].note      # fabricated quote
    assert by["C12"].label == REJECTED and "Duplicate" in by["C12"].note
    assert by["C11"].model_label == VERIFIED          # we remember what the AI claimed


def test_dispute_needs_two_verified_accounts(job):
    texts = {"S1": SOURCE_TEXT}
    real = {"summary": "x", "source_id": "S1", "quote": "Some historians argue that Falk rowed to the mainland in the storm"}
    fake = {"summary": "y", "source_id": "S1", "quote": "Everyone agrees she was swept away by a giant wave"}
    one = verify_claims([claim("Disputed.", label="disputed", accounts=[real, fake])], texts)[0]
    assert one.label == SPECULATION and "Only one" in one.note
    none = verify_claims([claim("Disputed.", label="disputed", accounts=[fake, fake])], texts)[0]
    assert none.label == REJECTED


def test_quote_from_unknown_source_is_rejected():
    c = claim("It was completed in 1871.", quote="It was completed in 1871 after four years of construction.")
    c["evidence"][0]["source_id"] = "S9"
    assert verify_claims([c], {"S1": SOURCE_TEXT})[0].label == REJECTED


def test_validate_extract_messages():
    for bad in ({}, {"claims": []}, {"claims": [{"text": ""}]}, {"claims": [{"text": "a", "label": "maybe"}]},
                {"claims": [{"text": "a", "label": "verified", "evidence": [{"quote": "x"}]}]}):
        with pytest.raises(BrainError):
            validate_extract(bad)
    validate_extract(EXTRACT_REPLY)


def test_min_verified_scales_with_length():
    assert min_verified_needed(1) == 4 and min_verified_needed(10) == 12 and min_verified_needed(15) == 19


def test_run_research_writes_claims_and_report_with_evidence(job):
    llm = ScriptedLLM()
    claims, needed = run_research(job, make_runner(job, llm), [FakeSource()])
    assert llm.calls == ["extract_claims"] and needed == 4
    saved = {c.id: c for c in load_claims(job.dir)}
    assert len(saved) == 12 and saved["C11"].label == REJECTED
    report = (job.dir / "research" / "report.md").read_text()
    assert "https://example.org/brightwater" in report and "## Verified facts" in report
    assert "## Speculation" in report and "## Disputed claims" in report and "## Rejected" in report
    assert "It was completed in 1871 after four years" in report          # evidence shown
    assert "NOT prove" in report                                          # honest limits stated
    assert json.loads((job.dir / "research" / "sources.json").read_text())[0]["provider"] == "fake-source"


def test_no_sources_gives_actionable_error(job):
    class Empty(FakeSource):
        def find(self, topic, *, limit=3):
            return []
    with pytest.raises(BrainError, match="inputs/"):
        run_research(job, make_runner(job, ScriptedLLM()), [Empty()])


def test_too_few_verified_claims_pauses_instead_of_padding(job):
    thin = {"claims": GOOD_CLAIMS[:2] + BAD_CLAIMS}
    llm = ScriptedLLM(extract_claims=thin)
    with pytest.raises(BrainError, match="Only 2 verified"):
        run_research(job, make_runner(job, llm), [FakeSource()])
    assert (job.dir / "research" / "report.md").is_file()        # the evidence is still saved for review
