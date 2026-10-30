"""Record of every outside call: who, what, how much of the free allowance, and cost.

The cost column exists so a future paid upgrade has somewhere to live, but in
free-only mode it is always 0.0 and a paid provider cannot be recorded at all.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .providers.base import ProviderInfo
from .providers.registry import ensure_free


@dataclass
class LedgerEntry:
    time: str
    provider: str
    kind: str
    cost_class: str
    units: int
    unit_name: str
    est_cost_usd: float
    note: str


class CostLedger:
    def __init__(self, entries: Optional[List[Dict[str, Any]]] = None) -> None:
        self.entries: List[Dict[str, Any]] = list(entries or [])

    def record(self, info: ProviderInfo, units: int = 1, unit_name: str = "call", note: str = "") -> None:
        ensure_free(info)   # a paid provider can never be written to the ledger
        entry = LedgerEntry(
            time=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            provider=info.name, kind=info.kind.value, cost_class=info.cost_class.value,
            units=units, unit_name=unit_name, est_cost_usd=0.0, note=note,
        )
        self.entries.append(asdict(entry))

    @property
    def total_cost_usd(self) -> float:
        return round(sum(e["est_cost_usd"] for e in self.entries), 6)

    def calls_by_provider(self) -> Dict[str, int]:
        totals: Dict[str, int] = {}
        for e in self.entries:
            totals[e["provider"]] = totals.get(e["provider"], 0) + e["units"]
        return totals
