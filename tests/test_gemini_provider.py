import json

import pytest

from docuauto.config import validate_gemini_model
from docuauto.errors import BrainError, ConfigError, NetworkError, QuotaExceeded
from docuauto.providers.base import CostClass
from docuauto.providers.gemini import GeminiProvider, list_models
from docuauto.providers.registry import ensure_free

KEY = "AIzaSy-TEST-KEY-1234567890"


def reply(text="hello", finish="STOP"):
    return {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": finish}]}


class Recorder:
    def __init__(self, result):
        self.result, self.calls = result, []

    def __call__(self, url, **kw):
        self.calls.append((url, kw))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def make(http, model="gemini-2.5-flash"):
    return GeminiProvider(model, 10, environ={"GEMINI_API_KEY": KEY}, http=http)


def test_request_shape_key_in_header_never_in_url():
    http = Recorder(reply('{"a": 1}'))
    out = make(http).generate("hi", system="be brief", json_mode=True, max_output_tokens=123)
    url, kw = http.calls[0]
    assert out.text == '{"a": 1}' and url.endswith("/models/gemini-2.5-flash:generateContent")
    assert KEY not in url and kw["headers"] == {"x-goog-api-key": KEY} and kw["method"] == "POST"
    body = kw["body"]
    assert body["systemInstruction"]["parts"][0]["text"] == "be brief"
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert body["generationConfig"]["maxOutputTokens"] == 123
    assert "tools" not in body                      # no Google Search grounding, so no grounding allowance is touched


def test_provider_is_free_tier_with_pacific_reset_and_privacy_note():
    info = make(Recorder(reply())).info
    ensure_free(info)
    assert info.cost_class is CostClass.FREE_TIER and info.quota_reset_tz == "America/Los_Angeles"
    assert "human reviewers" in info.license_note and info.secret_env == "GEMINI_API_KEY"


def test_http_429_means_quota_stop_with_no_retry():
    http = Recorder(NetworkError("HTTP 429", status=429))
    with pytest.raises(QuotaExceeded, match="Nothing was charged"):
        make(http).generate("x")
    assert len(http.calls) == 1


@pytest.mark.parametrize("status", [400, 401, 403])
def test_auth_errors_are_friendly_and_never_leak_the_key(status):
    with pytest.raises(BrainError) as info:
        make(Recorder(NetworkError(f"The server answered HTTP {status}.", status=status))).generate("x")
    assert str(status) in str(info.value) and KEY not in str(info.value)


def test_other_failures_are_wrapped():
    with pytest.raises(BrainError, match="Could not get an answer"):
        make(Recorder(NetworkError("Could not reach the server: down", status=0))).generate("x")


@pytest.mark.parametrize("payload,message", [
    ({"promptFeedback": {"blockReason": "SAFETY"}}, "SAFETY"),
    ({"candidates": []}, "no answer"),
    (reply("partial", "MAX_TOKENS"), "cut off"),
    (reply("", "STOP"), "empty"),
])
def test_bad_replies_give_clear_errors(payload, message):
    with pytest.raises(BrainError, match=message):
        make(Recorder(payload)).generate("x")


def test_missing_key_explains_how_to_fix_without_asking_for_it_in_chat():
    with pytest.raises(ConfigError, match="NO billing.*Never paste it into chat"):
        GeminiProvider("gemini-2.5-flash", 10, environ={})


@pytest.mark.parametrize("name", ["gemini-2.5-pro", "gemini-2.5-flash-image", "gemini-2.5-flash-preview-tts",
                                  "veo-3", "imagen-4", "models/gemini-2.5-flash", "gpt-4", ""])
def test_paid_looking_or_non_text_models_are_refused(name):
    with pytest.raises(ConfigError):
        validate_gemini_model(name)
    with pytest.raises(ConfigError):
        make(Recorder(reply()), model=name)


@pytest.mark.parametrize("name", ["gemini-2.5-flash", "gemini-2.5-flash-lite", "gemma-3-27b-it", "Gemini-3.6-Flash"])
def test_ordinary_text_models_are_accepted(name):
    assert validate_gemini_model(name) == name.lower()


def test_list_models_keeps_only_text_generators_and_sends_key_in_header():
    http = Recorder({"models": [
        {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/embedding-001", "supportedGenerationMethods": ["embedContent"]},
        {"name": "models/gemma-3-27b-it", "supportedGenerationMethods": ["generateContent", "countTokens"]}]})
    assert list_models(KEY, http) == ["gemini-2.5-flash", "gemma-3-27b-it"]
    assert KEY not in http.calls[0][0] and http.calls[0][1]["headers"]["x-goog-api-key"] == KEY
