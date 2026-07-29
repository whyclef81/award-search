"""Cash-fare provider seam.

A cash-fare provider returns the going *cash* price for a route/date/cabin so we
can compute a real cents-per-point on an award: value = (cash - award taxes),
divided by the points spent. This is a separate seam from award availability —
different sources, different keys — but the same pluggable idea.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class CashFare:
    price_usd: float
    source: str          # provider name that produced it
    currency: str = "USD"


class CashFareProvider(ABC):
    #: short id used on the command line / web selector
    name: str = "base"
    #: True only for genuine live market fares (so the UI can mark cpp "live").
    is_live: bool = False

    @abstractmethod
    def get_fare(self, origin: str, dest: str, d: date, cabin: str,
                 passengers: int = 1) -> CashFare | None:
        """Cheapest cash fare for this itinerary, or None if unavailable."""
        raise NotImplementedError

    def close(self) -> None:
        """Release any resources. Default no-op."""
