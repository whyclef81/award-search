"""Match award options against the user's balances.

For each award option (priced in some program P), find every way the user could
pay for it — directly from a balance in P, or by transferring from a bank/hotel
currency they hold — and keep the cheapest option in points.
"""
from __future__ import annotations

from .models import AwardOption, Payment, PointsBalance, Result
from . import transfers, valuations


# How to rank affordable results. Each maps to a sort key over a Result; all are
# ascending (cheapest / least first), with sensible tie-breakers.
SORT_OPTIONS = ("points", "taxes", "miles", "value", "cpp")


def _est_total_usd(r: Result) -> float:
    """Estimated all-in dollar cost: value of points spent + cash taxes."""
    pts_value = valuations.points_value_usd(
        r.payment.source_currency, r.payment.source_points_spent
    )
    return pts_value + r.payment.taxes_usd


def _sort_key(sort_by: str):
    if sort_by == "taxes":
        # least cash out of pocket first, then fewest points
        return lambda r: (r.payment.taxes_usd, r.payment.source_points_spent)
    if sort_by == "miles":
        # lowest award price in the booking program, then cash
        return lambda r: (r.option.miles, r.payment.taxes_usd)
    if sort_by == "value":
        # best estimated deal: lowest all-in dollar cost, then fewest points
        return lambda r: (_est_total_usd(r), r.payment.source_points_spent)
    if sort_by == "cpp":
        # best redemption value per point first (highest cpp). Results without a
        # cpp yet (unenriched) sort last. Enrich results before using this.
        return lambda r: (-(r.cpp if r.cpp is not None else -1.0),
                          r.payment.source_points_spent)
    # "points" (default): fewest points you actually spend, then cash
    return lambda r: r.sort_key


def _direct_payment(option: AwardOption, balances: dict[str, int]) -> Payment | None:
    held = balances.get(option.program)
    if held is None or held < option.miles:
        return None
    return Payment(
        program=option.program,
        miles_required=option.miles,
        taxes_usd=option.taxes_usd,
        source_currency=option.program,
        source_points_spent=option.miles,
        via_transfer=False,
        transfer_ratio=None,
        leftover_source=held - option.miles,
    )


def _transfer_payments(option: AwardOption, balances: dict[str, int]) -> list[Payment]:
    payments: list[Payment] = []
    for source, held in balances.items():
        if source == option.program:
            continue
        edge = transfers.can_reach(source, option.program)
        if edge is None:
            continue
        needed = transfers.points_needed(source, option.program, option.miles)
        if needed is None or needed > held:
            continue
        payments.append(Payment(
            program=option.program,
            miles_required=option.miles,
            taxes_usd=option.taxes_usd,
            source_currency=source,
            source_points_spent=needed,
            via_transfer=True,
            transfer_ratio=edge.label,
            leftover_source=held - needed,
        ))
    return payments


def cheapest_payment(option: AwardOption, balances: dict[str, int]) -> Payment | None:
    """Return the least-points way to pay for ``option``, or None if unaffordable."""
    candidates: list[Payment] = []
    direct = _direct_payment(option, balances)
    if direct is not None:
        candidates.append(direct)
    candidates.extend(_transfer_payments(option, balances))
    if not candidates:
        return None
    # Prefer direct redemption on a tie (avoids an unnecessary transfer), then
    # fewest source points, then lowest taxes.
    return min(
        candidates,
        key=lambda p: (p.source_points_spent, p.via_transfer, p.taxes_usd),
    )


def match(
    options: list[AwardOption],
    balances: list[PointsBalance],
    sort_by: str = "points",
) -> list[Result]:
    """Pair each affordable award option with its cheapest payment, ranked.

    ``sort_by`` is one of ``SORT_OPTIONS``. Only affordable results are returned
    (Result requires a Payment); unaffordable filtering/reporting is handled by
    the CLI so it can explain the shortfall.
    """
    if sort_by not in SORT_OPTIONS:
        raise ValueError(f"unknown sort {sort_by!r}; expected one of {SORT_OPTIONS}")

    bal_map: dict[str, int] = {}
    for b in balances:
        bal_map[b.program] = bal_map.get(b.program, 0) + b.amount

    results: list[Result] = []
    for opt in options:
        pay = cheapest_payment(opt, bal_map)
        if pay is not None:
            results.append(Result(option=opt, payment=pay))

    results.sort(key=_sort_key(sort_by))
    return results


def shortfall(option: AwardOption, balances: list[PointsBalance]) -> int:
    """Smallest points gap to afford ``option`` across all routes (0 if affordable).

    Useful for a "you're X points short" hint on near-misses.
    """
    bal_map: dict[str, int] = {}
    for b in balances:
        bal_map[b.program] = bal_map.get(b.program, 0) + b.amount

    gaps: list[int] = []
    held_direct = bal_map.get(option.program, 0)
    gaps.append(max(0, option.miles - held_direct))
    for source, held in bal_map.items():
        needed = transfers.points_needed(source, option.program, option.miles)
        if needed is not None:
            gaps.append(max(0, needed - held))
    return min(gaps) if gaps else option.miles
