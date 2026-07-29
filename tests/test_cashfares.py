"""Tests for cash-fare providers, cpp enrichment, and the cpp sort (no network)."""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from awardsearch.cashfares import get_cash_provider, available
from awardsearch.cashfares.amadeus import parse_cheapest_fare, AmadeusCashProvider
from awardsearch.cashfares.demo import DemoCashProvider
from awardsearch.models import AwardOption, PointsBalance
from awardsearch.service import execute_search


def _opt(program="UA", miles=88000, cabin="business", taxes=5.60, airline="United"):
    return AwardOption(origin="JFK", destination="LHR", depart_date=date(2026, 9, 1),
                       airline=airline, program=program, cabin=cabin, miles=miles, taxes_usd=taxes)


# --- Amadeus parser (fixture, no network) -----------------------------------
def test_amadeus_parser_picks_cheapest_grand_total():
    payload = {"data": [
        {"price": {"grandTotal": "2599.30", "currency": "USD"}},
        {"price": {"grandTotal": "2100.00"}},
        {"price": {"total": "9999.00"}},
    ]}
    fare = parse_cheapest_fare(payload, "amadeus")
    assert fare is not None
    assert fare.price_usd == 2100.00


def test_amadeus_parser_empty_returns_none():
    assert parse_cheapest_fare({"data": []}, "amadeus") is None


def test_amadeus_missing_creds_flag():
    prov = AmadeusCashProvider(client_id=None, client_secret=None)
    # is_live True; but without creds it can't fetch — that surfaces on use.
    assert prov.is_live is True


# --- registry ---------------------------------------------------------------
def test_registry_none_returns_no_provider():
    assert get_cash_provider("none") is None
    assert get_cash_provider("") is None


def test_registry_lists_sources():
    assert "none" in available() and "demo" in available() and "amadeus" in available()


# --- demo provider ----------------------------------------------------------
def test_demo_provider_returns_positive_fare():
    fare = DemoCashProvider().get_fare("JFK", "LHR", date(2026, 9, 1), "business")
    assert fare is not None and fare.price_usd > 0
    assert fare.source == "demo"


# --- cpp enrichment via execute_search --------------------------------------
def test_baseline_cpp_when_no_cash_source():
    out = execute_search(
        origins=["JFK"], destinations=["LHR"], dates=[date(2026, 9, 1)],
        balances=[PointsBalance("UA", 100000)], cabins=["business"],
        provider_name="demo", cash_source="none",
    )
    assert out.results, "expected at least one affordable result"
    r = out.results[0]
    assert r.cpp is not None
    assert r.cpp_is_live is False
    assert r.cash_usd is None
    assert "baseline" in out.cash_label


def test_cpp_computed_from_cash_fare():
    out = execute_search(
        origins=["JFK"], destinations=["LHR"], dates=[date(2026, 9, 1)],
        balances=[PointsBalance("UA", 100000)], cabins=["business"],
        provider_name="demo", cash_source="demo",
    )
    r = next(r for r in out.results if r.option.program == "UA")
    # cpp = (cash - taxes) / points * 100
    expected = round((r.cash_usd - r.payment.taxes_usd) / r.payment.source_points_spent * 100, 2)
    assert r.cpp == expected
    assert r.cash_usd is not None
    assert "demo" in out.cash_label


def test_cpp_sort_orders_best_value_first():
    out = execute_search(
        origins=["JFK"], destinations=["LHR"], dates=[date(2026, 9, 1)],
        balances=[PointsBalance("AMEX_MR", 200000), PointsBalance("CHASE_UR", 200000)],
        cabins=["business"], provider_name="demo", cash_source="demo", sort_by="cpp",
    )
    cpps = [r.cpp for r in out.results]
    assert cpps == sorted(cpps, reverse=True)  # highest cpp first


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
