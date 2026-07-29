"""Provider interface: a data source that returns award availability.

A provider takes a SearchQuery and yields AwardOption results. The rest of the
program does not care whether those came from a demo fixture, a scraper, or a
paid API — that is the whole point of this seam. To add a new source, subclass
SearchProvider, implement search(), and register it in providers/__init__.py.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from ..models import AwardOption, SearchQuery


class SearchProvider(ABC):
    #: short id used on the command line, e.g. "demo", "browser"
    name: str = "base"

    @abstractmethod
    def search(self, query: SearchQuery) -> list[AwardOption]:
        """Return award options matching the query. May return an empty list."""
        raise NotImplementedError

    def close(self) -> None:
        """Release any resources (browser, session). Default is a no-op."""
