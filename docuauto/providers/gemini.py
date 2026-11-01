"""Gemini text provider (free tier only).

Safety rules built in:
- Paid-looking or non-text model names are refused (config.validate_gemini_model).
- The key is read from the GEMINI_API_KEY environment variable, sent in a
  header (never in the address), and never printed.
- HTTP 429 is handled safely. A PER-MINUTE limit waits once (at most 90 seconds) and retries once.
  A DAILY limit, or anything we cannot tell, stops immediately: no retry loop, no fallback, no cost.
- IMPORTANT: Google treats a key from a Cloud project WITH BILLING enabled as
  paid. Use a key from a project that has no billing at all.

Not yet verified against the live service (no key was used to build this);
the first real run is the live test. Unit tests use a fake `http` function.
"""

from __future__ import annotations

import os
import re
import time
from typing import Any, Callable, Mapping, Optional, Tuple

from ..config import validate_gemini_model
from ..errors import BrainError, ConfigError, NetworkError, QuotaExceeded
from ..logging_setup import redact_text
from ..net import http_json
from .base import CostClass, Kind, LLMProvider, LLMResult, ProviderInfo

ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
KEY_ENV = "GEMINI_API_KEY"

HttpFn = Callable[..., Any]
MAX_RATE_LIMIT_WAIT = 90   # seconds; one wait-and-retry per call, never a loop
REQUEST_TIMEOUT = 180      # seconds to wait for one answer (long prompts on newer models can be slow)
RETRY_BACKOFF = 15         # seconds to pause before the single retry after a timeout / server hiccup
TRANSIENT_STATUSES = (500, 502, 503, 504)
_RETRY_DELAY_RE = re.compile(r'retrydelay"?\s*[:=]\s*"?(\d+(?:\.\d+)?)s', re.I)


def classify_429(body: str) -> Tuple[str, float]:
    """Read Google's 429 text: ('minute', seconds_to_wait), ('day', 0) or ('unknown', 0).

    Based on the wording Google is known to use (quota ids containing 'PerMinute' / 'PerDay' and a
    'retryDelay'). NOT verified against the live service: anything unclear is treated as 'unknown',
    which stops safely instead of retrying.
    """
    squashed = re.sub(r"[\s_-]", "", body.lower())
    if "perday" in squashed or "daily" in squashed:
        return "day", 0.0
    if "perminute" in squashed:
        match = _RETRY_DELAY_RE.search(body)
        return "minute", float(match.group(1)) if match else 60.0
    return "unknown", 0.0


class GeminiProvider(LLMProvider):
    def __init__(
        self, model: str, daily_limit: int, *,
        environ: Optional[Mapping[str, str]] = None, http: HttpFn = http_json,
        sleep: Callable[[float], None] = time.sleep, timeout: int = REQUEST_TIMEOUT,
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
        self._sleep = sleep
        self._timeout = timeout
        # Set by LLMRunner: counts the retry against the daily allowance (raises QuotaExceeded if none left).
        self.before_retry: Optional[Callable[[], None]] = None
        self.info = ProviderInfo(
            name="gemini-text", kind=Kind.LLM, cost_class=CostClass.FREE_TIER, secret_env=KEY_ENV,
            daily_quota=daily_limit, quota_reset_tz="America/Los_Angeles",
            license_note="Free tier: Google may use content to improve its products; human reviewers may read it.",
            notes=f"model {model}",
        )

    def _scrub(self, text: str) -> str:
        """Never let the key appear in any message, even if a server echoes it back."""
        return redact_text(text, {"GEMINI_API_KEY": self._key})

    def generate(self, prompt: str, *, system: str = "", json_mode: bool = False,
                 max_output_tokens: int = 8192, temperature: float = 0.7) -> LLMResult:
        body: dict = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": temperature, "maxOutputTokens": max_output_tokens},
        }
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if json_mode:
            body["generationConfig"]["responseMimeType"] = "application/json"
        url = ENDPOINT.format(model=self.model)
        for attempt in (1, 2):
            try:
                reply = self._http(url, method="POST", headers={"x-goog-api-key": self._key},
                                   body=body, timeout=self._timeout)
                break
            except NetworkError as exc:
                if exc.status == 429:
                    kind, delay = classify_429(exc.body or str(exc))
                    if kind == "minute" and attempt == 1:
                        self._sleep(min(delay + 1, MAX_RATE_LIMIT_WAIT))   # brief pause, then one retry
                        self._count_retry()
                        continue
                    where = ("today's free allowance is used up" if kind == "day"
                             else "Google says you are over a free limit")
                    raise QuotaExceeded(
                        f"{where} (HTTP 429). Nothing was charged. Wait for the reset (daily limits reset at "
                        f"midnight Pacific time) and run the same command again; finished steps are saved and "
                        f"will not be repeated.", daily_exhausted=(kind == "day")) from None
                if exc.status in (400, 401, 403):
                    raise BrainError(
                        f"Google rejected the request (HTTP {exc.status}). Check that {KEY_ENV} is a valid "
                        f"AI Studio key, the model name is available to you (run: python -m docuauto "
                        f"gemini-models) and the Gemini API is available for your account/region."
                    ) from None
                if (exc.status == 0 or exc.status in TRANSIENT_STATUSES) and attempt == 1:
                    # Timeout, dropped connection or a Google-side hiccup: pause, then try ONCE more.
                    # The retry is counted against the daily allowance, so it can never loop or hide usage.
                    self._sleep(RETRY_BACKOFF)
                    self._count_retry()
                    continue
                hint = (" It tried twice. Google may be busy; run the same command again later (finished "
                        "steps are saved).") if (exc.status == 0 or exc.status in TRANSIENT_STATUSES) else ""
                raise BrainError(self._scrub(f"Could not get an answer from Gemini: {exc}.{hint}")) from None
        return self._parse(reply)

    def _count_retry(self) -> None:
        if self.before_retry is not None:
            self.before_retry()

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
