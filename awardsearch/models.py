"""Core data models for the award-flight search tool."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Optional


# Cabins, ordered from cheapest to most premium.
CABINS = ["economy", "premium", "business", "first"]


@dataclass(frozen=True)
class PointsBalance:
    """A balance the user holds in one loyalty currency.

    ``program`` is a program code (e.g. ``UA``, ``AMEX_MR``) that must match a
    key in ``transfers.PROGRAMS``.
    """

    program: str
    amount: int


@dataclass(frozen=True)
class AwardOption:
    """A single bookable award result returned by a provider.

    ``program`` is the loyalty program you would actually *book through* (the
    one whose miles are charged), which is not necessarily the operating
    airline. ``miles`` and ``taxes_usd`` are the out-of-pocket cost in that
    program.
    """

    origin: str
    destination: str
    depart_date: date
    airline: str          # operating carrier, e.g. "United", "ANA"
    program: str          # program you book through, e.g. "UA", "ANA_AMC"
    cabin: str            # one of CABINS
    miles: int
    taxes_usd: float
    seats: int = 1
    stops: int = 0
    notes: str = ""

    def __post_init__(self) -> None:
        if self.cabin not in CABINS:
            raise ValueError(f"unknown cabin {self.cabin!r}; expected one of {CABINS}")


@dataclass
class Payment:
    """How the user would pay for an award: directly, or via a point transfer."""

    program: str                      # program the award is booked in
    miles_required: int
    taxes_usd: float
    source_currency: str              # currency the user actually spends from
    source_points_spent: int          # amount debited from source_currency
    via_transfer: bool
    transfer_ratio: Optional[str] = None   # e.g. "1:1", "3:1" (source:program)
    leftover_source: int = 0          # remaining balance in source after paying


@dataclass
class Result:
    """An award option paired with the cheapest way the user can pay for it."""

    option: AwardOption
    payment: Payment
    # Valuation, filled in after matching. ``cpp`` is cents per point: live when
    # a cash fare was found (redemption value = cash - taxes, per point), else a
    # baseline estimate for the currency spent. ``cash_usd`` is the comparison
    # cash fare, if one was retrieved.
    cpp: Optional[float] = None
    cpp_is_live: bool = False
    cash_usd: Optional[float] = None

    @property
    def sort_key(self):
        return (self.payment.source_points_spent, self.payment.taxes_usd)


@dataclass
class SearchQuery:
    origins: list[str]
    destinations: list[str]
    dates: list[date]
    cabins: list[str] = field(default_factory=lambda: list(CABINS))
    passengers: int = 1
    max_stops: Optional[int] = None
    # Restrict the search to these program codes (None = no restriction). A
    # provider may use this to avoid querying programs the user can't pay with.
    sources: Optional[list[str]] = None
