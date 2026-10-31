"""Gemini text provider (free tier only).

Safety rules built in:
- Paid-looking or non-text model names are refused (config.validate_gemini_model).
- The key is read from the GEMINI_API_KEY environment variable, sent in a
  header (never in the address), and never printed.
- A 429 (allowance used up) stops immediately: no retry loop, no fallback.
- IMPORTANT: Google treats a key from a Cloud project WITH BILLING enabled as
  paid. Use a key from a project that has no billing at all.

Not yet verified against the live service (no key was used to build this);
the first real run is the live test. Unit tests use a fake `http` function.
"""

from __future__ import annotations

import os
from typing import Any, Callable, Mapping, Optional

from ..config import validate_gemini_model
from ..errors import BrainError, ConfigError, NetworkError, QuotaExceeded
from ..net import http_json
from .base import CostClass, Kind, LLMProvider, LLMResult, ProviderInfo

ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
KEY_ENV = "GEMINI_API_KEY"

HttpFn = Callable[..., Any]


class GeminiProvider(LLMProvider):
    def __init__(
        self, model: str, daily_limit: int, *,
        environ: Optional[Mapping[str, str]] = None, http: HttpFn = http_json,
    ) -> None:
        model = validate_gemini_model(model)
        key = (environ if environ is not None else os.environ).get(KEY_ENV, "").strip()
        if not key:
            raise ConfigError(
                f"{KEY_ENV} is not set. Create a free key in Google AI Studio from a project with NO "
                f"billing, then save it as a GitHub secret named {KEY_ENV}. Never paste it into chat. "
                f"See docs/GEMINI_SETUP_IPHONE.md."
            )
        self.model = model
        self._key = key
        self._http = http
        self.info = ProviderInfo(
            name="gemini-text", kind=Kind.LLM, cost_class=CostClass.FREE_TIER, secret_env=KEY_ENV,
            daily_quota=daily_limit, quota_reset_tz="America/Los_Angeles",
            license_note="Free tier: Google may use content to improve its products; human reviewers may read it.",
            notes=f"model {model}",
        )

    def generate(self, prompt: str, *, system: str = "", json_mode: bool = False,
                 max_output_tokens: int = 8192) -> LLMResult:
        body: dict = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.7, "maxOutputTokens": max_output_tokens},
        }
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if json_mode:
            body["generationConfig"]["responseMimeType"] = "application/json"
        try:
            reply = self._http(ENDPOINT.format(model=self.model), method="POST",
                               headers={"x-goog-api-key": self._key}, body=body, timeout=120)
        except NetworkError as exc:
            if exc.status == 429:
                raise QuotaExceeded(
                    "Google says the free allowance is used up (HTTP 429). Nothing was charged. "
                    "Wait for the reset (midnight Pacific time) and run the same command again; "
                    "finished steps are saved and will not be repeated."
                ) from None
            if exc.status in (400, 401, 403):
                raise BrainError(
                    f"Google rejected the request (HTTP {exc.status}). Check that {KEY_ENV} is a valid "
                    f"AI Studio key and the Gemini API is available for your account/region."
                ) from None
            raise BrainError(f"Could not get an answer from Gemini: {exc}") from None
        return self._parse(reply)

    @staticmethod
    def _parse(reply: Any) -> LLMResult:
        candidates = reply.get("candidates") if isinstance(reply, dict) else None
        if not candidates:
            reason = (reply or {}).get("promptFeedback", {}).get("blockReason", "no answer returned")
            raise BrainError(f"Gemini returned no answer ({reason}). Its safety filters may have blocked "
                             f"the request; try rewording the topic.")
        first = candidates[0]
        finish = first.get("finishReason", "")
        parts = first.get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
        if finish == "MAX_TOKENS":
            raise BrainError("Gemini's answer was cut off (too long). Try a shorter topic or length.")
        if not text:
            raise BrainError(f"Gemini returned an empty answer (finish reason: {finish or 'unknown'}).")
        return LLMResult(text=text, units=1)


def list_models(key: str, http: HttpFn = http_json) -> list:
    """Ask Google which text models this key can use (a read-only call; it generates nothing)."""
    reply = http("https://generativelanguage.googleapis.com/v1beta/models?pageSize=200",
                 headers={"x-goog-api-key": key}, timeout=60)
    names = []
    for m in reply.get("models", []) if isinstance(reply, dict) else []:
        if "generateContent" in m.get("supportedGenerationMethods", []):
            names.append(str(m.get("name", "")).replace("models/", ""))
    return sorted(n for n in names if n)
