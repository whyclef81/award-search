"""Demo provider: deterministic, realistic sample award data.

This lets the whole tool run end-to-end with no network, no login, and no
scraping — useful for trying the CLI, developing the matching/ranking logic, and
running tests. Numbers are representative of real award pricing but are NOT live
availability. Do not book off these.
"""
from __future__ import annotations

import hashlib
from datetime import date

from ..models import AwardOption, SearchQuery, CABINS


# Representative one-way award pricing by "region pair" and cabin, expressed as
# (program, miles, taxes_usd). These mirror common sweet spots and dynamic
# pricing ranges so the demo output looks plausible.
_SAMPLE_PRICING = {
    "domestic": [
        ("UA", "United", "economy", 12500, 5.60),
        ("AA", "American", "economy", 12500, 5.60),
        ("WN", "Southwest", "economy", 9800, 5.60),
        ("UA", "United", "business", 25000, 5.60),
    ],
    "transatlantic": [
        ("AF_FB", "Air France", "economy", 20000, 220.0),
        ("AC_AEROPLAN", "Lufthansa", "business", 60000, 180.0),
        ("VS", "Virgin Atlantic", "business", 47500, 350.0),
        ("BA_AVIOS", "British Airways", "business", 62000, 620.0),
        ("UA", "United", "business", 88000, 5.60),
    ],
    "transpacific": [
        ("ANA_AMC", "ANA", "business", 75000, 190.0),
        ("SQ_KF", "Singapore", "business", 99000, 210.0),
        ("UA", "United", "economy", 35000, 43.0),
        ("AS", "Cathay Pacific", "business", 50000, 180.0),
    ],
    "default": [
        ("UA", "United", "economy", 22000, 25.0),
        ("AF_FB", "Air France", "economy", 25000, 90.0),
        ("BA_AVIOS", "American", "business", 57500, 300.0),
    ],
}

# Very rough region classification by airport prefix, only for choosing which
# sample pricing bucket to use in the demo.
_US = {"JFK", "EWR", "LGA", "BOS", "ORD", "SFO", "LAX", "SEA", "IAD", "DFW", "MIA", "ATL", "DEN"}
_EU = {"LHR", "LGW", "CDG", "AMS", "FRA", "MUC", "MAD", "BCN", "FCO", "ZRH", "DUB"}
_ASIA = {"NRT", "HND", "ICN", "SIN", "HKG", "BKK", "PVG", "PEK", "TPE", "KIX"}


def _bucket(origin: str, dest: str) -> str:
    o, d = origin.upper(), dest.upper()
    if o in _US and d in _US:
        return "domestic"
    if (o in _US and d in _EU) or (o in _EU and d in _US):
        return "transatlantic"
    if (o in _US and d in _ASIA) or (o in _ASIA and d in _US):
        return "transpacific"
    return "default"


def _seat_count(origin: str, dest: str, d: date, program: str) -> int:
    """Deterministic pseudo-random seat count so results are stable per query."""
    key = f"{origin}{dest}{d.isoformat()}{program}".encode()
    h = int(hashlib.sha256(key).hexdigest(), 16)
    roll = h % 10
    if roll < 2:
        return 0      # no availability
    if roll < 7:
        return 2
    return 4


from .base import SearchProvider


class DemoProvider(SearchProvider):
    name = "demo"

    def search(self, query: SearchQuery) -> list[AwardOption]:
        out: list[AwardOption] = []
        for origin in query.origins:
            for dest in query.destinations:
                bucket = _bucket(origin, dest)
                for d in query.dates:
                    for program, airline, cabin, miles, taxes in _SAMPLE_PRICING[bucket]:
                        if cabin not in query.cabins:
                            continue
                        seats = _seat_count(origin, dest, d, program)
                        if seats < query.passengers:
                            continue
                        out.append(AwardOption(
                            origin=origin.upper(),
                            destination=dest.upper(),
                            depart_date=d,
                            airline=airline,
                            program=program,
                            cabin=cabin,
                            miles=miles,
                            taxes_usd=taxes,
                            seats=seats,
                            stops=0,
                            notes="demo data — not live availability",
                        ))
        return out
