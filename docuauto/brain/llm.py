"""The one gateway for every AI call: quota, ledger, saved answers, JSON repair.

- Before a real call, the daily allowance is checked and counted.
- Every real call is written to the cost ledger.
- Valid answers are saved in the job's `checkpoints/` folder. Asking the same
  question again reuses the saved answer for free, so a job that paused when the
  allowance ran out resumes without repeating work.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Callable, Optional, Union

from ..errors import BrainError, QuotaExceeded
from ..ledger import CostLedger
from ..providers.base import LLMProvider
from ..quota import QuotaTracker
from .models import read_json, write_json
from .textutil import parse_json_reply

Validator = Callable[[Any], None]


class LLMRunner:
    def __init__(
        self, provider: LLMProvider, tracker: QuotaTracker, ledger: CostLedger,
        cache_dir: Union[str, Path], on_call: Optional[Callable[[], None]] = None,
    ) -> None:
        self.provider = provider
        self.tracker = tracker
        self.ledger = ledger
        self.cache_dir = Path(cache_dir)
        self.on_call = on_call or (lambda: None)
        self.real_calls = 0
        # A retry inside the provider is a real extra call: count it against the daily allowance too.
        if hasattr(provider, "before_retry"):
            provider.before_retry = lambda: self.tracker.consume(self.provider.info)

    def _key(self, task: str, system: str, prompt: str, salt: str) -> str:
        model = getattr(self.provider, "model", self.provider.info.name)
        digest = hashlib.sha256("\x1f".join([model, task, salt, system, prompt]).encode()).hexdigest()[:24]
        return f"{task}-{digest}"

    def ask_json(
        self, task: str, prompt: str, validate: Validator, *, system: str = "", salt: str = "",
        max_output_tokens: int = 8192, temperature: float = 0.7,
    ) -> Any:
        """Ask for JSON, validate it, allow ONE repair attempt, save the valid answer."""
        cache_file = self.cache_dir / f"{self._key(task, system, prompt, salt)}.json"
        if cache_file.is_file():
            try:
                return read_json(cache_file)
            except (OSError, ValueError):
                pass   # damaged cache file: ask again
        current_prompt, last_problem = prompt, ""
        for attempt in (1, 2):
            self.tracker.consume(self.provider.info)          # raises QuotaExceeded, never pays
            try:
                result = self.provider.generate(current_prompt, system=system, json_mode=True,
                                                max_output_tokens=max_output_tokens, temperature=temperature)
            except QuotaExceeded as exc:
                if exc.daily_exhausted:
                    self.tracker.mark_exhausted(self.provider.info)   # no more network calls today
                raise
            self.ledger.record(self.provider.info, note=f"{task} (try {attempt})")
            self.real_calls += 1
            self.on_call()
            try:
                data = parse_json_reply(result.text)
                validate(data)
            except BrainError as exc:
                last_problem = str(exc)
                current_prompt = (prompt + "\n\nYOUR PREVIOUS REPLY WAS REJECTED: " + last_problem +
                                  "\nReply again with ONLY the corrected JSON.")
                continue
            write_json(cache_file, data)
            return data
        raise BrainError(f"The AI could not produce usable '{task}' output after a repair attempt: {last_problem}")


def prompt_fingerprint(*parts: str) -> str:
    return hashlib.sha256("".join(parts).encode()).hexdigest()[:12]
