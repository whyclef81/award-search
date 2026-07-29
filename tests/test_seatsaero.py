"""Tests for seats.aero response parsing (no network — fixture JSON only)."""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from awardsearch.providers.seatsaero import (
    parse_availability, SeatsAeroProvider, api_sources_for,
)
from awardsearch.providers.browser import ProviderUnavailable


# A representative seats.aero cached-search "Availability" record.
FIXTURE = {
    "ID": "abc123",
    "Route": {"OriginAirport": "JFK", "DestinationAirport": "LHR", "Source": "aeroplan"},
    "Source": "aeroplan",
    "Date": "2026-09-01",
    "YAvailable": True,
    "WAvailable": False,
    "JAvailable": True,
    "FAvailable": False,
    "YMileageCost": "35000",
    "JMileageCost": "60000",
    "YTotalTaxes": 560,      # cents -> $5.60
    "JTotalTaxes": 18000,    # cents -> $180.00
    "TaxesCurrency": "USD",
    "YAirlines": "AC",
    "JAirlines": "LH, AC",
    "YDirect": True,
    "JDirect": False,
    "JRemainingSeats": 4,
}

ALL_CABINS = {"economy", "premium", "business", "first"}


def test_maps_source_to_program_and_cabins():
    opts = parse_availability(FIXTURE, {date(2026, 9, 1)}, ALL_CABINS, 1)
    programs = {o.program for o in opts}
    assert programs == {"AC_AEROPLAN"}
    cabins = {o.cabin for o in opts}
    assert cabins == {"economy", "business"}  # only Y and J were available


def test_parses_miles_and_taxes():
    opts = parse_availability(FIXTURE, {date(2026, 9, 1)}, ALL_CABINS, 1)
    biz = next(o for o in opts if o.cabin == "business")
    assert biz.miles == 60000
    assert biz.taxes_usd == 180.00
    assert biz.airline == "LH, AC"
    assert biz.stops == 1           # JDirect was False
    assert biz.seats == 4


def test_filters_out_of_range_dates():
    opts = parse_availability(FIXTURE, {date(2026, 9, 2)}, ALL_CABINS, 1)
    assert opts == []


def test_respects_cabin_filter():
    opts = parse_availability(FIXTURE, {date(2026, 9, 1)}, {"business"}, 1)
    assert [o.cabin for o in opts] == ["business"]


def test_skips_when_not_enough_known_seats():
    # Economy has no RemainingSeats field (unknown -> assumed ok); business has 4.
    opts = parse_availability(FIXTURE, {date(2026, 9, 1)}, ALL_CABINS, 5)
    cabins = {o.cabin for o in opts}
    assert "business" not in cabins      # 4 known < 5 requested -> dropped
    assert "economy" in cabins           # unknown seat count -> kept


def test_unmapped_source_skipped():
    item = dict(FIXTURE, Source="smiles", Route={"OriginAirport": "JFK", "DestinationAirport": "LHR"})
    assert parse_availability(item, {date(2026, 9, 1)}, ALL_CABINS, 1) == []


def test_api_sources_mapping():
    # Program codes map to canonical seats.aero source codes.
    assert api_sources_for(["UA"]) == ["united"]
    assert api_sources_for(["AF_FB"]) == ["flyingblue"]
    # BA_AVIOS covers both britishairways and qatar (both use Avios).
    assert set(api_sources_for(["BA_AVIOS"])) == {"britishairways", "qatar"}


def test_api_sources_dedups_and_skips_unqueryable():
    # WN (Southwest) isn't a seats.aero source -> contributes nothing.
    out = api_sources_for(["UA", "UA", "WN"])
    assert out == ["united"]


def test_search_returns_empty_when_no_queryable_sources():
    # User can only pay via programs seats.aero doesn't cover -> no API call.
    from awardsearch.models import SearchQuery
    prov = SeatsAeroProvider(api_key="fake-key-not-used")
    q = SearchQuery(origins=["JFK"], destinations=["LHR"], dates=[date(2026, 9, 1)],
                    sources=["WN"])  # Southwest only, not on seats.aero
    assert prov.search(q) == []   # returns [] without hitting the network


def test_no_api_key_raises_provider_unavailable():
    prov = SeatsAeroProvider(api_key=None)
    prov.api_key = None  # ensure env didn't supply one for the test
    from awardsearch.models import SearchQuery
    q = SearchQuery(origins=["JFK"], destinations=["LHR"], dates=[date(2026, 9, 1)])
    try:
        prov.search(q)
        assert False, "expected ProviderUnavailable"
    except ProviderUnavailable:
        pass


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
