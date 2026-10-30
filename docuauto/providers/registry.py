"""Registry of providers, with the free-only rule enforced at the door."""

from __future__ import annotations

from typing import Dict, List

from ..errors import PaidProviderBlocked, ProviderNotFound
from .base import CostClass, Kind, Provider, ProviderInfo


def ensure_free(info: ProviderInfo) -> None:
    """Raise if this provider needs payment. There is deliberately no override."""
    if info.cost_class is CostClass.PAID:
        raise PaidProviderBlocked(
            f"'{info.name}' ({info.kind.value}) requires payment, and this project runs in "
            f"free-only mode, so it was not used. Pick a free provider instead "
            f"(run: python -m docuauto providers)."
        )


class ProviderRegistry:
    def __init__(self) -> None:
        self._providers: Dict[Kind, Dict[str, Provider]] = {k: {} for k in Kind}

    def register(self, provider: Provider) -> None:
        ensure_free(provider.info)       # fail early, before any call can happen
        self._providers[provider.info.kind][provider.info.name] = provider

    def get(self, kind: Kind, name: str) -> Provider:
        found = self._providers[kind].get(name)
        if found is None:
            available = ", ".join(sorted(self._providers[kind])) or "none registered"
            raise ProviderNotFound(f"No {kind.value} provider named '{name}'. Available: {available}.")
        ensure_free(found.info)          # belt and braces
        return found

    def names(self, kind: Kind) -> List[str]:
        return sorted(self._providers[kind])
