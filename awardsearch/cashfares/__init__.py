"""Cash-fare provider registry.

Names: "none" (no cash source -> baseline cpp only), "demo", "amadeus".
"""
from __future__ import annotations

from .base import CashFare, CashFareProvider
from .demo import DemoCashProvider
from .amadeus import AmadeusCashProvider, CashProviderError

_REGISTRY = {
    DemoCashProvider.name: DemoCashProvider,
    AmadeusCashProvider.name: AmadeusCashProvider,
}


def available() -> list[str]:
    return ["none"] + sorted(_REGISTRY)


def get_cash_provider(name: str, **kwargs) -> CashFareProvider | None:
    if not name or name == "none":
        return None
    try:
        cls = _REGISTRY[name]
    except KeyError:
        raise ValueError(
            f"Unknown cash source {name!r}. Available: {', '.join(available())}"
        )
    return cls(**kwargs)
