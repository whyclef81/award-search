"""Demo cash-fare provider: deterministic estimated fares, no network.

Lets the live-cpp pipeline run end to end without an API key. These are rough
estimates from cabin and a crude region guess — plausible, but NOT market prices.
cpp computed from these is marked estimated (not live) in the UI.
"""
from __future__ import annotations

import hashlib
from datetime import date

from .base import CashFare, CashFareProvider

# Rough round-trip-ish one-way cash price bands by region pair and cabin (USD).
_BASE = {
    "domestic": {"economy": 180, "premium": 320, "business": 620, "first": 900},
    "transatlantic": {"economy": 550, "premium": 1100, "business": 2600, "first": 5200},
    "transpacific": {"economy": 700, "premium": 1400, "business": 3200, "first": 7000},
    "default": {"economy": 400, "premium": 800, "business": 1800, "first": 3500},
}

_US = {"JFK", "EWR", "LGA", "BOS", "ORD", "SFO", "LAX", "SEA", "IAD", "DFW", "MIA", "ATL", "DEN"}
_EU = {"LHR", "LGW", "CDG", "AMS", "FRA", "MUC", "MAD", "BCN", "FCO", "ZRH", "DUB"}
_ASIA = {"NRT", "HND", "ICN", "SIN", "HKG", "BKK", "PVG", "PEK", "TPE", "KIX"}


def _bucket(o: str, d: str) -> str:
    o, d = o.upper(), d.upper()
    if o in _US and d in _US:
        return "domestic"
    if (o in _US and d in _EU) or (o in _EU and d in _US):
        return "transatlantic"
    if (o in _US and d in _ASIA) or (o in _ASIA and d in _US):
        return "transpacific"
    return "default"


class DemoCashProvider(CashFareProvider):
    name = "demo"
    is_live = False

    def get_fare(self, origin, dest, d: date, cabin, passengers=1):
        band = _BASE[_bucket(origin, dest)].get(cabin)
        if band is None:
            return None
        # +/-20% deterministic wobble so different dates differ a little.
        key = f"{origin}{dest}{d.isoformat()}{cabin}".encode()
        wobble = (int(hashlib.sha256(key).hexdigest(), 16) % 41 - 20) / 100.0  # -0.20..+0.20
        price = round(band * (1 + wobble), 2)
        return CashFare(price_usd=price, source=self.name)
