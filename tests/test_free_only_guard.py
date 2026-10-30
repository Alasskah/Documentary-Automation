import pytest

from docuauto.config import load_settings
from docuauto.errors import ConfigError, PaidProviderBlocked, ProviderNotFound
from docuauto.ledger import CostLedger
from docuauto.providers.base import Kind
from docuauto.providers.catalog import CATALOG
from docuauto.providers.registry import ProviderRegistry
from fakes import FakeLLM, FakeVoice, PaidImage


def test_free_providers_register_and_resolve():
    reg = ProviderRegistry()
    reg.register(FakeLLM())
    reg.register(FakeVoice())
    assert reg.names(Kind.LLM) == ["fake-llm"]
    assert reg.get(Kind.VOICE, "fake-voice").info.name == "fake-voice"


def test_paid_provider_cannot_even_be_registered():
    reg = ProviderRegistry()
    with pytest.raises(PaidProviderBlocked, match="free-only"):
        reg.register(PaidImage())
    assert reg.names(Kind.IMAGE) == []
    assert PaidImage.called is False


def test_unknown_provider_message_lists_choices():
    reg = ProviderRegistry()
    reg.register(FakeLLM())
    with pytest.raises(ProviderNotFound, match="fake-llm"):
        reg.get(Kind.LLM, "nope")


def test_paid_provider_cannot_be_written_to_ledger():
    with pytest.raises(PaidProviderBlocked):
        CostLedger().record(PaidImage.info)


def test_ledger_totals_stay_zero():
    ledger = CostLedger()
    ledger.record(FakeLLM.info, units=2, note="draft")
    ledger.record(FakeVoice.info, unit_name="sentence")
    assert ledger.total_cost_usd == 0.0
    assert ledger.calls_by_provider() == {"fake-llm": 2, "fake-voice": 1}
    assert all(e["est_cost_usd"] == 0.0 for e in ledger.entries)


def test_only_free_only_budget_mode_is_accepted():
    assert load_settings(env={}, dotenv_path=None).budget_mode == "free_only"
    with pytest.raises(ConfigError, match="free_only"):
        load_settings(env={"BUDGET_MODE": "pay_as_you_go"}, dotenv_path=None)


def test_every_paid_catalog_entry_names_a_free_alternative():
    paid = [e for e in CATALOG if e.cost_class.value == "paid"]
    assert paid
    assert all(e.free_alternative for e in paid)


def test_catalog_never_embeds_secrets():
    for e in CATALOG:
        assert "sk-" not in e.note and "key=" not in e.note.lower()
