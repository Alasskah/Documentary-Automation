"""Daily free-tier allowance tracking.

When an allowance is used up we STOP with a clear message. We never fall
through to a paid route and never retry in a loop.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, Optional, Union
from zoneinfo import ZoneInfo

from .errors import QuotaExceeded
from .providers.base import ProviderInfo


class QuotaTracker:
    def __init__(self, path: Union[str, Path], now_fn: Optional[Callable[[], datetime]] = None) -> None:
        self.path = Path(path)
        self._now = now_fn or (lambda: datetime.now(timezone.utc))
        self._state: Dict[str, dict] = {}
        if self.path.is_file():
            try:
                self._state = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                self._state = {}   # unreadable file: start counting again (safe: limit is ours, not the provider's)

    def _today(self, info: ProviderInfo) -> str:
        return self._now().astimezone(ZoneInfo(info.quota_reset_tz)).date().isoformat()

    def used(self, info: ProviderInfo) -> int:
        entry = self._state.get(info.name, {})
        return entry.get("used", 0) if entry.get("day") == self._today(info) else 0

    def remaining(self, info: ProviderInfo) -> Optional[int]:
        return None if info.daily_quota is None else max(0, info.daily_quota - self.used(info))

    def consume(self, info: ProviderInfo, units: int = 1) -> None:
        """Count a call BEFORE making it. Raises QuotaExceeded if it would not fit."""
        if units < 1:
            raise ValueError("units must be at least 1")
        used = self.used(info)
        if info.daily_quota is not None and used + units > info.daily_quota:
            raise QuotaExceeded(
                f"'{info.name}' free allowance for today is used up ({used} of {info.daily_quota}). "
                f"It resets at midnight {info.quota_reset_tz}. Nothing was charged; wait, or use another "
                f"free provider."
            )
        self._state[info.name] = {"day": self._today(info), "used": used + units}
        self._save()

    def mark_exhausted(self, info: ProviderInfo) -> None:
        """The provider itself said today's allowance is gone: stop calling until it resets."""
        if info.daily_quota is None:
            return
        self._state[info.name] = {"day": self._today(info), "used": max(self.used(info), info.daily_quota)}
        self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._state, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)
