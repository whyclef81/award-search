"""Baseline point valuations, in cents per point.

We can't compute a true redemption value (cash fare minus taxes, divided by
points) because the availability sources don't return the cash price of each
flight. Instead we use a per-program *baseline* valuation — a rough estimate of
what one point in that currency is worth — to:

  * show a "cents per point" figure for the currency you'd spend, and
  * rank options by estimated all-in dollar cost (``--sort value``).

These are opinions, not facts: they vary by traveler and change over time. Edit
``BASELINE_CPP`` to match how *you* value your points. Values are cents per point
(e.g. 1.8 means 1.8 cents each, i.e. $18 per 1,000 points).
"""
from __future__ import annotations

BASELINE_CPP: dict[str, float] = {
    # Transferable bank points (flexible, generally worth more)
    "AMEX_MR": 1.8, "CHASE_UR": 1.8, "CAP1": 1.7, "BILT": 1.8, "CITI_TYP": 1.6,
    # US airline miles
    "UA": 1.3, "AA": 1.4, "DL": 1.2, "AS": 1.4, "WN": 1.3,
    # International airline miles
    "AC_AEROPLAN": 1.5, "BA_AVIOS": 1.3, "AF_FB": 1.2, "VS": 1.3,
    "ANA_AMC": 1.4, "SQ_KF": 1.3,
    # Hotel points (usually worth less per point)
    "MARRIOTT": 0.8, "HILTON": 0.5, "HYATT": 1.7,
}

# Used for any program without an explicit entry.
DEFAULT_CPP = 1.0


def cpp(program: str) -> float:
    """Baseline cents-per-point for a program."""
    return BASELINE_CPP.get(program, DEFAULT_CPP)


def points_value_usd(program: str, points: int) -> float:
    """Estimated dollar value of ``points`` in ``program`` at the baseline rate."""
    return points * cpp(program) / 100.0
