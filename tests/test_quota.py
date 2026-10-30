from datetime import datetime, timezone

import pytest

from docuauto.errors import QuotaExceeded
from docuauto.providers.base import CostClass, Kind, ProviderInfo
from docuauto.quota import QuotaTracker

INFO = ProviderInfo("q", Kind.LLM, CostClass.FREE_TIER, daily_quota=2)


def clock(box):
    return lambda: box[0]


def test_blocks_at_limit_with_friendly_message(tmp_path):
    t = [datetime(2026, 10, 30, 12, tzinfo=timezone.utc)]
    q = QuotaTracker(tmp_path / "q.json", clock(t))
    q.consume(INFO)
    q.consume(INFO)
    with pytest.raises(QuotaExceeded, match="Nothing was charged"):
        q.consume(INFO)
    assert q.used(INFO) == 2 and q.remaining(INFO) == 0


def test_a_call_that_does_not_fit_is_not_partly_counted(tmp_path):
    q = QuotaTracker(tmp_path / "q.json")
    with pytest.raises(QuotaExceeded):
        q.consume(INFO, units=3)
    assert q.used(INFO) == 0


def test_resets_next_day_and_persists(tmp_path):
    t = [datetime(2026, 10, 30, 23, 0, tzinfo=timezone.utc)]
    q = QuotaTracker(tmp_path / "q.json", clock(t))
    q.consume(INFO, 2)
    assert QuotaTracker(tmp_path / "q.json", clock(t)).used(INFO) == 2   # survives restart
    t[0] = datetime(2026, 10, 31, 0, 30, tzinfo=timezone.utc)
    assert q.used(INFO) == 0
    q.consume(INFO)


def test_reset_uses_the_providers_timezone(tmp_path):
    pacific = ProviderInfo("p", Kind.LLM, CostClass.FREE_TIER, daily_quota=1,
                           quota_reset_tz="America/Los_Angeles")
    t = [datetime(2026, 10, 30, 20, 0, tzinfo=timezone.utc)]   # 13:00 Pacific, Oct 30
    q = QuotaTracker(tmp_path / "q.json", clock(t))
    q.consume(pacific)
    t[0] = datetime(2026, 10, 31, 5, 0, tzinfo=timezone.utc)   # 22:00 Pacific, still Oct 30
    assert q.used(pacific) == 1
    t[0] = datetime(2026, 10, 31, 8, 0, tzinfo=timezone.utc)   # 01:00 Pacific, Oct 31
    assert q.used(pacific) == 0


def test_unlimited_and_corrupt_file(tmp_path):
    local = ProviderInfo("l", Kind.VOICE, CostClass.LOCAL_FREE)
    bad = tmp_path / "q.json"
    bad.write_text("{not json")
    q = QuotaTracker(bad)
    q.consume(local, 50)
    assert q.remaining(local) is None
