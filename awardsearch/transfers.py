"""Loyalty program registry and transfer-partner graph.

This encodes which *transferable* currencies (bank points, hotel points) can be
moved into which airline mileage programs, and at what ratio. Given an award
priced in program P, we use this to work out every currency the user could pay
from and how many of those points it would cost.

Ratios are expressed as (source_units : program_units). "1:1" means 1000 source
points become 1000 program miles. "3:1" (Marriott) means 3 source points become
1 program mile. Data is a best-effort snapshot and WILL drift as programs change
partners and ratios; treat it as a starting point and correct it against the
current transfer charts before relying on a booking.
"""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Program:
    code: str
    name: str
    kind: str  # "airline", "bank", or "hotel"


# --- Program registry -------------------------------------------------------
# Airline mileage programs (you can redeem directly in these).
AIRLINE_PROGRAMS = {
    "UA": Program("UA", "United MileagePlus", "airline"),
    "AA": Program("AA", "American AAdvantage", "airline"),
    "DL": Program("DL", "Delta SkyMiles", "airline"),
    "AS": Program("AS", "Alaska Mileage Plan", "airline"),
    "AC_AEROPLAN": Program("AC_AEROPLAN", "Air Canada Aeroplan", "airline"),
    "BA_AVIOS": Program("BA_AVIOS", "British Airways / Avios", "airline"),
    "AF_FB": Program("AF_FB", "Air France-KLM Flying Blue", "airline"),
    "VS": Program("VS", "Virgin Atlantic Flying Club", "airline"),
    "ANA_AMC": Program("ANA_AMC", "ANA Mileage Club", "airline"),
    "SQ_KF": Program("SQ_KF", "Singapore KrisFlyer", "airline"),
    "WN": Program("WN", "Southwest Rapid Rewards", "airline"),
}

# Transferable bank currencies.
BANK_PROGRAMS = {
    "AMEX_MR": Program("AMEX_MR", "Amex Membership Rewards", "bank"),
    "CHASE_UR": Program("CHASE_UR", "Chase Ultimate Rewards", "bank"),
    "CAP1": Program("CAP1", "Capital One Miles", "bank"),
    "BILT": Program("BILT", "Bilt Rewards", "bank"),
    "CITI_TYP": Program("CITI_TYP", "Citi ThankYou Points", "bank"),
}

# Hotel currencies (some transfer to airlines, usually poorly).
HOTEL_PROGRAMS = {
    "MARRIOTT": Program("MARRIOTT", "Marriott Bonvoy", "hotel"),
    "HILTON": Program("HILTON", "Hilton Honors", "hotel"),
    "HYATT": Program("HYATT", "World of Hyatt", "hotel"),
}

PROGRAMS: dict[str, Program] = {
    **AIRLINE_PROGRAMS,
    **BANK_PROGRAMS,
    **HOTEL_PROGRAMS,
}


# --- Transfer graph ---------------------------------------------------------
# Maps source_currency -> {destination_program: TransferEdge}. Ratio is stored
# as program_units gained per 1 source_unit, plus the minimum transfer increment
# in source units.
@dataclass(frozen=True)
class TransferEdge:
    dest: str
    per_source: float   # program miles received per 1 source point
    increment: int      # minimum transfer increment, in source points
    label: str          # human-readable ratio, e.g. "1:1", "3:1"


def _one_to_one(dests: list[str], increment: int = 1000) -> dict[str, TransferEdge]:
    return {d: TransferEdge(d, 1.0, increment, "1:1") for d in dests}


TRANSFERS: dict[str, dict[str, TransferEdge]] = {
    # Amex MR: 1:1 to most partners (Marriott/Bonvoy is not a standard MR route).
    "AMEX_MR": _one_to_one([
        "DL", "AC_AEROPLAN", "BA_AVIOS", "AF_FB", "VS", "ANA_AMC", "SQ_KF",
    ]),
    # Chase UR: 1:1 airline partners + Hyatt (hotel, handled separately) + WN.
    "CHASE_UR": _one_to_one([
        "UA", "AC_AEROPLAN", "BA_AVIOS", "AF_FB", "VS", "SQ_KF", "WN",
    ]),
    # Capital One: 1:1 to most, plus a couple at 2:1.5 (treated as 1:1 here for
    # simplicity; correct against the live chart before booking).
    "CAP1": _one_to_one([
        "AC_AEROPLAN", "BA_AVIOS", "AF_FB", "VS", "SQ_KF",
    ]),
    "BILT": _one_to_one([
        "UA", "AC_AEROPLAN", "BA_AVIOS", "AF_FB", "VS", "AA",
    ]),
    "CITI_TYP": _one_to_one([
        "AC_AEROPLAN", "BA_AVIOS", "AF_FB", "VS", "SQ_KF",
    ]),
    # Marriott: 3:1 to many airlines, with a 5,000-mile bonus per 60,000
    # transferred. The bonus is modeled in points_needed() below.
    "MARRIOTT": {
        d: TransferEdge(d, 1.0 / 3.0, 3000, "3:1")
        for d in ["UA", "AA", "DL", "AS", "AC_AEROPLAN", "BA_AVIOS", "AF_FB", "VS", "ANA_AMC", "SQ_KF"]
    },
    # Hilton: ~10:1 to airlines (poor value, but real).
    "HILTON": {
        d: TransferEdge(d, 0.1, 10000, "10:1")
        for d in ["UA", "AA", "AS", "AF_FB", "VS"]
    },
    # Hyatt does not transfer to airlines at a useful ratio; omitted on purpose.
    "HYATT": {},
}

MARRIOTT_BONUS_PER = 60000   # source points
MARRIOTT_BONUS_MILES = 5000  # bonus destination miles


def can_reach(source: str, dest: str) -> TransferEdge | None:
    """Return the transfer edge from ``source`` to ``dest``, or None."""
    return TRANSFERS.get(source, {}).get(dest)


def points_needed(source: str, dest: str, miles_required: int) -> int | None:
    """How many ``source`` points are needed to end up with ``miles_required``
    miles in ``dest``, honoring transfer increments and known bonuses.

    Returns None if there is no transfer route.
    """
    edge = can_reach(source, dest)
    if edge is None:
        return None

    if source == "MARRIOTT":
        # Account for the 5k bonus per 60k transferred: solve for the smallest
        # multiple of the increment whose (base + bonus) miles >= required.
        inc = edge.increment
        n = 0
        while True:
            src = n * inc
            base = src / 3.0
            bonus = (src // MARRIOTT_BONUS_PER) * MARRIOTT_BONUS_MILES
            if base + bonus >= miles_required:
                return int(src)
            n += 1
            if src > miles_required * 3 + MARRIOTT_BONUS_PER:  # safety bound
                return int(math.ceil(miles_required / edge.per_source))

    raw = miles_required / edge.per_source
    inc = edge.increment
    return int(math.ceil(raw / inc) * inc)


def program_name(code: str) -> str:
    prog = PROGRAMS.get(code)
    return prog.name if prog else code


def reachable_programs(held_codes) -> set[str]:
    """Airline programs the user could book an award in, given what they hold.

    A program is reachable if the user holds it directly (and it's an airline
    program you can redeem in) or holds a currency that transfers into it. Bank
    and hotel currencies are not themselves redeemable, so only their transfer
    destinations count. Used to narrow a live search to programs worth querying.
    """
    held = {str(c).strip().upper() for c in held_codes}
    result: set[str] = set()
    for code in held:
        if code in AIRLINE_PROGRAMS:
            result.add(code)
        for dest in TRANSFERS.get(code, {}):
            result.add(dest)
    return result
