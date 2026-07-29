"""Provider registry.

Look up a provider by its CLI name. To add a source, implement a SearchProvider
and add it to ``_REGISTRY``.
"""
from __future__ import annotations

from .base import SearchProvider
from .demo import DemoProvider
from .browser import BrowserProvider
from .seatsaero import SeatsAeroProvider

_REGISTRY = {
    DemoProvider.name: DemoProvider,
    SeatsAeroProvider.name: SeatsAeroProvider,
    BrowserProvider.name: BrowserProvider,
}


def available() -> list[str]:
    return sorted(_REGISTRY)


def get_provider(name: str, **kwargs) -> SearchProvider:
    try:
        cls = _REGISTRY[name]
    except KeyError:
        raise ValueError(
            f"Unknown provider {name!r}. Available: {', '.join(available())}"
        )
    return cls(**kwargs)
