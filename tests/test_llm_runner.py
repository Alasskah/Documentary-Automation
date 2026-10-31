from datetime import datetime, timezone

import pytest

from brain_fixtures import ScriptedLLM
from docuauto.brain.llm import LLMRunner
from docuauto.errors import BrainError, QuotaExceeded
from docuauto.ledger import CostLedger
from docuauto.providers.base import CostClass, Kind, LLMResult, ProviderInfo
from docuauto.quota import QuotaTracker


def validate(d):
    if "ok" not in d:
        raise BrainError('missing "ok"')


def runner(tmp_path, llm=None, quota=None):
    llm = llm or ScriptedLLM()
    if quota is not None:
        llm.info = ProviderInfo("fake-gemini", Kind.LLM, CostClass.FREE_TIER, daily_quota=quota)
    return llm, LLMRunner(llm, QuotaTracker(tmp_path / "q.json"), CostLedger(), tmp_path / "cp")


def test_answers_are_cached_and_reuse_costs_nothing(tmp_path):
    llm, r = runner(tmp_path)
    llm.replies["t"] = {"ok": 1}
    prompt = "[TASK:t]\nhello"
    assert r.ask_json("t", prompt, validate) == {"ok": 1}
    assert r.ask_json("t", prompt, validate) == {"ok": 1}
    assert llm.calls == ["t"] and r.real_calls == 1
    assert r.tracker.used(llm.info) == 1 and len(r.ledger.entries) == 1


def test_different_prompt_or_salt_is_a_new_question(tmp_path):
    llm, r = runner(tmp_path)
    llm.replies["t"] = {"ok": 1}
    r.ask_json("t", "[TASK:t]\na", validate)
    r.ask_json("t", "[TASK:t]\nb", validate)
    r.ask_json("t", "[TASK:t]\na", validate, salt="attempt1")
    assert r.real_calls == 3


def test_one_repair_attempt_then_success(tmp_path):
    llm, r = runner(tmp_path)
    llm.queue["t"] = ["not json at all", '{"ok": 2}']
    assert r.ask_json("t", "[TASK:t]\nx", validate) == {"ok": 2}
    assert r.real_calls == 2 and len(r.ledger.entries) == 2     # both real calls are recorded


def test_gives_up_after_one_repair(tmp_path):
    llm, r = runner(tmp_path)
    llm.queue["t"] = ['{"nope": 1}', '{"nope": 2}', '{"ok": 3}']
    with pytest.raises(BrainError, match="after a repair attempt"):
        r.ask_json("t", "[TASK:t]\nx", validate)
    assert r.real_calls == 2                                    # never loops


def test_quota_exhausted_stops_before_calling(tmp_path):
    llm, r = runner(tmp_path, quota=1)
    llm.replies["t"] = {"ok": 1}
    r.ask_json("t", "[TASK:t]\na", validate)
    with pytest.raises(QuotaExceeded, match="Nothing was charged"):
        r.ask_json("t", "[TASK:t]\nb", validate)
    assert llm.calls == ["t"]                                   # the second call never happened


def test_corrupt_cache_file_is_ignored(tmp_path):
    llm, r = runner(tmp_path)
    llm.replies["t"] = {"ok": 1}
    r.ask_json("t", "[TASK:t]\na", validate)
    for f in (tmp_path / "cp").glob("*.json"):
        f.write_text("{broken")
    assert r.ask_json("t", "[TASK:t]\na", validate) == {"ok": 1}
    assert r.real_calls == 2
