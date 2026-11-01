"""Regression tests for the live-integration audit: 429 handling, secret scrubbing, temperatures, CLI inputs.
All SIMULATED: fake network, fake clock. None of these prove the real Google service behaves the same way."""
import json

import pytest

import docuauto.cli as cli
from brain_fixtures import FakeSource, ScriptedLLM
from docuauto.brain.llm import LLMRunner
from docuauto.cli import main
from docuauto.errors import BrainError, DocuAutoError, NetworkError, QuotaExceeded
from docuauto.ledger import CostLedger
from docuauto.logging_setup import REDACTED, redact_text
from docuauto.providers.base import CostClass, Kind, ProviderInfo
from docuauto.providers.gemini import GeminiProvider, MAX_RATE_LIMIT_WAIT, classify_429
from docuauto.quota import QuotaTracker

KEY = "AIzaSy-AUDIT-KEY-5566778899"
MINUTE = ('{"error":{"code":429,"status":"RESOURCE_EXHAUSTED","details":[{"violations":[{"quotaId":'
          '"GenerateRequestsPerMinutePerProjectPerModel-FreeTier"}]},{"@type":"RetryInfo","retryDelay":"34s"}]}}')
DAY = '{"error":{"code":429,"details":[{"violations":[{"quotaId":"GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}}'


def ok(text='{"a": 1}'):
    return {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}]}


class Seq:
    """Fake network: returns/raises each scripted item in turn."""
    def __init__(self, *items):
        self.items, self.calls = list(items), 0

    def __call__(self, url, **kw):
        self.calls += 1
        item = self.items.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def provider(http, sleeps):
    return GeminiProvider("gemini-2.5-flash", 10, environ={"GEMINI_API_KEY": KEY}, http=http, sleep=sleeps.append)


def err429(body):
    return NetworkError("The server answered HTTP 429.", status=429, body=body)


# ---------------------------------------------------------------- 429 classification
def test_classify_429_variants():
    assert classify_429(MINUTE) == ("minute", 34.0)
    assert classify_429("quota PerMinute exceeded") == ("minute", 60.0)       # no delay given: default wait
    assert classify_429(DAY)[0] == "day"
    assert classify_429("Too many requests") == ("unknown", 0.0)
    assert classify_429("") == ("unknown", 0.0)


def test_per_minute_429_waits_once_then_succeeds():
    http, sleeps = Seq(err429(MINUTE), ok()), []
    assert provider(http, sleeps).generate("x").text == '{"a": 1}'
    assert sleeps == [35.0] and http.calls == 2


def test_per_minute_429_twice_stops_without_looping():
    http, sleeps = Seq(err429(MINUTE), err429(MINUTE), ok()), []
    with pytest.raises(QuotaExceeded, match="Nothing was charged") as stop:
        provider(http, sleeps).generate("x")
    assert http.calls == 2 and len(sleeps) == 1 and stop.value.daily_exhausted is False


def test_wait_is_capped():
    http, sleeps = Seq(err429('quotaId PerMinute, "retryDelay": "500s"'), ok()), []
    provider(http, sleeps).generate("x")
    assert sleeps == [MAX_RATE_LIMIT_WAIT]


def test_daily_429_stops_immediately_and_says_so():
    http, sleeps = Seq(err429(DAY), ok()), []
    with pytest.raises(QuotaExceeded, match="used up") as stop:
        provider(http, sleeps).generate("x")
    assert http.calls == 1 and sleeps == [] and stop.value.daily_exhausted is True


def test_unknown_429_stops_safely_without_marking_the_day_exhausted():
    http, sleeps = Seq(err429("???"), ok()), []
    with pytest.raises(QuotaExceeded) as stop:
        provider(http, sleeps).generate("x")
    assert http.calls == 1 and sleeps == [] and stop.value.daily_exhausted is False


# ---------------------------------------------------------------- runner remembers a dead day
def test_daily_429_makes_later_calls_fail_fast_with_no_network(tmp_path):
    http, sleeps = Seq(err429(DAY), ok()), []
    gem = provider(http, sleeps)
    runner = LLMRunner(gem, QuotaTracker(tmp_path / "q.json"), CostLedger(), tmp_path / "cp")
    validate = lambda d: None
    with pytest.raises(QuotaExceeded):
        runner.ask_json("t", "[TASK:t]\na", validate)
    assert runner.tracker.remaining(gem.info) == 0
    with pytest.raises(QuotaExceeded, match="used up"):
        runner.ask_json("t", "[TASK:t]\nb", validate)
    assert http.calls == 1                          # the second attempt never touched the network
    assert runner.ledger.entries == []              # failed calls are not recorded as spend


def test_mark_exhausted_is_a_noop_for_unlimited_providers(tmp_path):
    q = QuotaTracker(tmp_path / "q.json")
    local = ProviderInfo("l", Kind.VOICE, CostClass.LOCAL_FREE)
    q.mark_exhausted(local)
    assert q.remaining(local) is None


# ---------------------------------------------------------------- secrets
def test_server_echoing_the_key_is_scrubbed_from_errors():
    boom = NetworkError("The server answered HTTP 500. key=" + KEY, status=500, body=KEY)
    with pytest.raises(BrainError) as stop:
        provider(Seq(boom, boom), []).generate("x")
    assert KEY not in str(stop.value) and REDACTED in str(stop.value)


def test_redact_text_masks_env_secrets_only():
    env = {"GEMINI_API_KEY": KEY, "OUTPUT_DIR": "output-folder-name"}
    assert redact_text(f"bad {KEY} here", env) == f"bad {REDACTED} here"
    assert redact_text("output-folder-name stays", env) == "output-folder-name stays"


def test_cli_errors_never_print_the_key(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", KEY)
    monkeypatch.setenv("JOBS_DIR", str(tmp_path / "jobs"))

    def explode(*a, **k):
        raise DocuAutoError(f"upstream said: {KEY}")
    monkeypatch.setattr(cli.PipelineJob, "create", explode)
    assert main(["new", "Anything"]) == 1
    err = capsys.readouterr().err
    assert KEY not in err and REDACTED in err


# ---------------------------------------------------------------- temperatures
def test_temperature_reaches_the_request():
    seen = []

    def http(url, **kw):
        seen.append(kw["body"]["generationConfig"]["temperature"])
        return ok()
    provider(http, []).generate("x")
    provider(http, []).generate("x", temperature=0.2)
    assert seen == [0.7, 0.2]


def test_research_and_review_use_low_temperature_script_stays_creative(tmp_path):
    from docuauto.brain import stages
    from docuauto.pipeline.job import PipelineJob
    job = PipelineJob.create(tmp_path, "The Brightwater Light", "mystery", 1)
    llm, temps = ScriptedLLM(), {}
    original = llm.generate
    llm.generate = lambda p, **k: (temps.setdefault(p.split("]", 1)[0], k["temperature"]), original(p, **k))[1]
    runner = LLMRunner(llm, QuotaTracker(tmp_path / "q.json"), job.ledger, job.dir / "cp")
    stages.run_brain(job, runner, [FakeSource()])
    assert temps["[TASK:extract_claims"] == 0.2 and temps["[TASK:review_script"] == 0.2
    assert temps["[TASK:outline"] == 0.7 and temps["[TASK:write_section"] == 0.7


# ---------------------------------------------------------------- CLI inputs and gemini-models
@pytest.fixture
def clienv(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("JOBS_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("STATE_DIR", str(tmp_path / "state"))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)


@pytest.mark.parametrize("bad", ["abc", "0", "21", "-3", "10.5"])
def test_minutes_must_be_a_sensible_whole_number(clienv, bad, capsys):
    with pytest.raises(SystemExit):
        main(["new", "Topic", "--minutes", bad])
    assert "--minutes" in capsys.readouterr().err


def test_job_names_cannot_climb_out_of_the_jobs_folder(clienv, capsys):
    for arg in ("../x", "a/../../b", ".."):
        assert main(["status", arg]) == 1
        assert "cannot contain" in capsys.readouterr().err


def test_topic_that_looks_like_an_option_is_accepted_after_double_dash(clienv, tmp_path, capsys):
    assert main(["new", "--style", "mystery", "--minutes", "5", "--", "--help"]) == 0
    assert "--help" in capsys.readouterr().out


def test_gemini_models_lists_models_and_never_prints_the_key(clienv, monkeypatch, capsys):
    monkeypatch.setenv("GEMINI_API_KEY", KEY)
    monkeypatch.setattr(cli, "list_models", lambda key: ["gemini-2.5-flash", "gemma-3-27b-it"])
    assert main(["gemini-models"]) == 0
    out = capsys.readouterr()
    assert "gemini-2.5-flash" in out.out and "confirm" in out.out.lower() and KEY not in out.out + out.err


@pytest.mark.parametrize("status,hint", [(403, "rejected the key"), (0, "Could not reach")])
def test_gemini_models_failures_are_friendly(clienv, monkeypatch, capsys, status, hint):
    monkeypatch.setenv("GEMINI_API_KEY", KEY)

    def fail(key):
        raise NetworkError(f"x {KEY}", status=status)
    monkeypatch.setattr(cli, "list_models", fail)
    assert main(["gemini-models"]) == 1
    err = capsys.readouterr().err
    assert hint in err and KEY not in err


def test_gemini_models_empty_list_is_an_error(clienv, monkeypatch, capsys):
    monkeypatch.setenv("GEMINI_API_KEY", KEY)
    monkeypatch.setattr(cli, "list_models", lambda key: [])
    assert main(["gemini-models"]) == 1 and "no usable text models" in capsys.readouterr().err


# ---------------------------------------------------------------- timeouts and server hiccups (SIMULATED)
TIMEOUT = NetworkError("Could not reach the server: The read operation timed out")


def test_timeout_is_retried_once_with_backoff_then_succeeds():
    from docuauto.providers.gemini import RETRY_BACKOFF
    http, sleeps = Seq(TIMEOUT, ok()), []
    assert provider(http, sleeps).generate("x").text == '{"a": 1}'
    assert sleeps == [RETRY_BACKOFF] and http.calls == 2


def test_two_timeouts_stop_after_exactly_two_attempts():
    http, sleeps = Seq(TIMEOUT, TIMEOUT, ok()), []
    with pytest.raises(BrainError, match="tried twice"):
        provider(http, sleeps).generate("x")
    assert http.calls == 2 and len(sleeps) == 1


@pytest.mark.parametrize("status", [500, 503])
def test_transient_server_errors_get_one_retry(status):
    http, sleeps = Seq(NetworkError("x", status=status), ok()), []
    provider(http, sleeps).generate("x")
    assert http.calls == 2


@pytest.mark.parametrize("status", [400, 404])
def test_client_errors_are_never_retried(status):
    http, sleeps = Seq(NetworkError("x", status=status), ok()), []
    with pytest.raises(BrainError):
        provider(http, sleeps).generate("x")
    assert http.calls == 1 and sleeps == []


def test_provider_uses_a_long_timeout():
    seen = {}

    def http(url, **kw):
        seen.update(kw)
        return ok()
    provider(http, []).generate("x")
    assert seen["timeout"] >= 180


def test_retry_after_timeout_is_counted_against_the_daily_allowance(tmp_path):
    prov = provider(Seq(TIMEOUT, ok()), [])
    tracker = QuotaTracker(tmp_path / "quota.json")
    runner = LLMRunner(prov, tracker, CostLedger(), tmp_path / "cp")
    runner.ask_json("t", "p", lambda d: None)
    assert tracker.used(prov.info) == 2          # the timed-out attempt AND its retry both count


def test_retry_cannot_exceed_the_daily_cap(tmp_path):
    prov = GeminiProvider("gemini-2.5-flash", 1, environ={"GEMINI_API_KEY": KEY},
                          http=Seq(TIMEOUT, ok()), sleep=lambda s: None)
    runner = LLMRunner(prov, QuotaTracker(tmp_path / "quota.json"), CostLedger(), tmp_path / "cp")
    with pytest.raises(QuotaExceeded):
        runner.ask_json("t", "p", lambda d: None)
