"""Tests for the transfer graph and the matching engine."""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from awardsearch import transfers
from awardsearch.matcher import cheapest_payment, match, shortfall, SORT_OPTIONS
from awardsearch.models import AwardOption, PointsBalance


def opt(program="UA", miles=30000, cabin="business", taxes=5.6):
    return AwardOption(
        origin="JFK", destination="LHR", depart_date=date(2026, 9, 1),
        airline="United", program=program, cabin=cabin, miles=miles, taxes_usd=taxes,
    )


# --- transfer graph ---------------------------------------------------------
def test_one_to_one_needs_exact_multiple_of_increment():
    # Chase UR -> United is 1:1, min increment 1000. Need 30,000 miles.
    assert transfers.points_needed("CHASE_UR", "UA", 30000) == 30000


def test_one_to_one_rounds_up_to_increment():
    # Need 30,500 -> must transfer 31,000 (rounds up to the 1000 increment).
    assert transfers.points_needed("CHASE_UR", "UA", 30500) == 31000


def test_no_route_returns_none():
    # Amex MR does not transfer to United.
    assert transfers.can_reach("AMEX_MR", "UA") is None
    assert transfers.points_needed("AMEX_MR", "UA", 1000) is None


def test_marriott_three_to_one_with_bonus():
    # 60,000 Marriott -> 20,000 base + 5,000 bonus = 25,000 miles.
    assert transfers.points_needed("MARRIOTT", "UA", 25000) == 60000
    # Just needing 20,000 miles should cost 60,000 (bonus lands exactly at 60k).
    assert transfers.points_needed("MARRIOTT", "UA", 20000) <= 60000


def test_hilton_ten_to_one():
    # 10:1, increment 10,000 -> 10,000 Hilton = 1,000 miles.
    assert transfers.points_needed("HILTON", "UA", 1000) == 10000


# --- matcher ----------------------------------------------------------------
def test_direct_payment_preferred_over_transfer():
    balances = [PointsBalance("UA", 50000), PointsBalance("CHASE_UR", 50000)]
    pay = cheapest_payment(opt(program="UA", miles=30000), {b.program: b.amount for b in balances})
    assert pay is not None
    assert pay.via_transfer is False
    assert pay.source_currency == "UA"
    assert pay.source_points_spent == 30000


def test_transfer_used_when_no_direct_balance():
    balances = [PointsBalance("CHASE_UR", 50000)]
    pay = cheapest_payment(opt(program="UA", miles=30000), {"CHASE_UR": 50000})
    assert pay is not None
    assert pay.via_transfer is True
    assert pay.source_currency == "CHASE_UR"
    assert pay.leftover_source == 20000


def test_unaffordable_returns_none():
    pay = cheapest_payment(opt(program="UA", miles=30000), {"UA": 10000})
    assert pay is None


def test_match_sorts_by_points_spent():
    options = [opt(program="UA", miles=44000), opt(program="AA", miles=20000)]
    balances = [PointsBalance("UA", 50000), PointsBalance("AA", 50000)]
    results = match(options, balances)
    assert len(results) == 2
    assert results[0].option.program == "AA"  # cheaper in points comes first


def test_sort_by_taxes_reorders():
    # UA costs more miles but almost no taxes; AF_FB fewer miles but high taxes.
    cheap_miles_high_tax = opt(program="AA", miles=20000, taxes=350.0)
    high_miles_low_tax = opt(program="UA", miles=44000, taxes=5.60)
    balances = [PointsBalance("UA", 50000), PointsBalance("AA", 50000)]
    options = [cheap_miles_high_tax, high_miles_low_tax]

    by_points = match(options, balances, sort_by="points")
    assert by_points[0].option.program == "AA"   # 20k < 44k points

    by_taxes = match(options, balances, sort_by="taxes")
    assert by_taxes[0].option.program == "UA"     # $5.60 < $350 cash


def test_sort_by_miles_uses_award_price():
    options = [opt(program="UA", miles=44000), opt(program="AA", miles=20000)]
    balances = [PointsBalance("UA", 50000), PointsBalance("AA", 50000)]
    results = match(options, balances, sort_by="miles")
    assert [r.option.miles for r in results] == [20000, 44000]


def test_unknown_sort_raises():
    try:
        match([], [], sort_by="bogus")
        assert False, "expected ValueError"
    except ValueError:
        pass


def test_sort_options_exposed():
    assert set(SORT_OPTIONS) == {"points", "taxes", "miles", "value", "cpp"}


def test_shortfall_reports_gap():
    o = opt(program="UA", miles=30000)
    gap = shortfall(o, [PointsBalance("UA", 25000)])
    assert gap == 5000


def test_shortfall_zero_when_affordable():
    o = opt(program="UA", miles=30000)
    assert shortfall(o, [PointsBalance("UA", 30000)]) == 0


# --- reachable_programs -----------------------------------------------------
def test_reachable_includes_directly_held_airline():
    assert "UA" in transfers.reachable_programs(["UA"])


def test_reachable_includes_transfer_destinations():
    # Chase UR transfers to United and Aeroplan, among others.
    reach = transfers.reachable_programs(["CHASE_UR"])
    assert "UA" in reach and "AC_AEROPLAN" in reach


def test_reachable_excludes_unreachable_program():
    # Holding only Delta miles: you can't reach United.
    reach = transfers.reachable_programs(["DL"])
    assert "DL" in reach and "UA" not in reach


def test_bank_currency_not_listed_as_redeemable_itself():
    # Chase UR is not an airline program you redeem in; only its destinations.
    reach = transfers.reachable_programs(["CHASE_UR"])
    assert "CHASE_UR" not in reach


if __name__ == "__main__":
    import traceback
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except Exception:
            failed += 1
            print(f"FAIL {fn.__name__}")
            traceback.print_exc()
    print(f"\n{len(fns) - failed}/{len(fns)} passed")
    raise SystemExit(1 if failed else 0)
