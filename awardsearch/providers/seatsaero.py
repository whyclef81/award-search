"""seats.aero provider: live award availability via the Partner API.

seats.aero aggregates award availability across most major mileage programs.
This provider queries its cached-search endpoint and converts each result into
AwardOption objects the matcher understands.

Requirements:
  * A seats.aero **Partner API** key (paid). Provide it via the
    ``SEATS_AERO_API_KEY`` environment variable or ``--seats-api-key``.
  * Nothing else — this uses only the Python standard library.

Docs: https://developer.seats.aero/  (Partner API → Cached Search)

Notes / honest limits:
  * "Cached search" returns seats.aero's most recent cached availability, which
    is how their API is designed to be polled; it is near-real-time, not a live
    hit against the airline at request time.
  * Remaining-seat counts are only present for some programs; when absent we
    can't filter reliably by passenger count and assume the space is bookable.
  * Mileage costs and taxes come straight from seats.aero; always confirm on the
    airline's site before booking.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime

from ..models import AwardOption, SearchQuery
from .base import SearchProvider
from .browser import ProviderUnavailable  # reuse the same "can't run" signal


API_BASE = "https://seats.aero/partnerapi"

# seats.aero "Source" code -> our program code (transfers.PROGRAMS keys).
# Sources with no useful mapping to the user's currencies are skipped.
SOURCE_TO_PROGRAM = {
    "united": "UA",
    "american": "AA",
    "delta": "DL",
    "alaska": "AS",
    "aeroplan": "AC_AEROPLAN",
    "virginatlantic": "VS",
    "flyingblue": "AF_FB",
    "ana": "ANA_AMC",
    "singapore": "SQ_KF",
    "krisflyer": "SQ_KF",
    "britishairways": "BA_AVIOS",
    "avios": "BA_AVIOS",
    "qatar": "BA_AVIOS",  # Qatar Privilege Club uses Avios
}

# Canonical seats.aero source codes accepted by the API's `sources` filter.
# (SOURCE_TO_PROGRAM above also carries aliases for robust *response* parsing;
# only these canonical codes are safe to send in a *request*.)
VALID_API_SOURCES = {
    "united", "american", "delta", "alaska", "aeroplan", "virginatlantic",
    "flyingblue", "ana", "singapore", "britishairways", "qatar",
}

# Program code -> the seats.aero source code(s) to query for it. Derived from
# SOURCE_TO_PROGRAM, keeping only codes the API's filter accepts.
PROGRAM_TO_SOURCES: dict[str, list[str]] = {}
for _src, _prog in SOURCE_TO_PROGRAM.items():
    if _src in VALID_API_SOURCES:
        PROGRAM_TO_SOURCES.setdefault(_prog, []).append(_src)


def api_sources_for(program_codes) -> list[str]:
    """Map our program codes to the seats.aero source codes to query."""
    out: list[str] = []
    for code in program_codes:
        out.extend(PROGRAM_TO_SOURCES.get(str(code).upper(), []))
    # de-dup, stable order
    seen = set()
    return [s for s in out if not (s in seen or seen.add(s))]


# seats.aero fare-class letter -> (our cabin, availability field, cost field,
# taxes field, airlines field, direct field, seats field).
CABIN_LETTERS = {
    "Y": "economy",
    "W": "premium",
    "J": "business",
    "F": "first",
}

# Friendly airline label per program when seats.aero doesn't give operating
# carriers for a fare.
PROGRAM_DEFAULT_AIRLINE = {
    "UA": "United", "AA": "American", "DL": "Delta", "AS": "Alaska",
    "AC_AEROPLAN": "Aeroplan", "VS": "Virgin Atlantic", "AF_FB": "Air France-KLM",
    "ANA_AMC": "ANA", "SQ_KF": "Singapore", "BA_AVIOS": "British Airways",
}


def _to_int(value) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return 0


def _parse_date(item: dict) -> date | None:
    raw = item.get("Date") or item.get("ParsedDate")
    if not raw:
        return None
    raw = str(raw)[:10]
    try:
        return datetime.strptime(raw, "%Y-%m-%d").date()
    except ValueError:
        return None


def parse_availability(item: dict, query_dates: set[date],
                       query_cabins: set[str], passengers: int) -> list[AwardOption]:
    """Convert one seats.aero availability record into AwardOption(s).

    Pure function (no I/O) so it can be unit-tested against fixture JSON.
    """
    source = str(item.get("Source", "")).lower()
    program = SOURCE_TO_PROGRAM.get(source)
    if program is None:
        return []  # not payable from any currency we model; skip

    d = _parse_date(item)
    if d is None or (query_dates and d not in query_dates):
        return []

    route = item.get("Route") or {}
    origin = route.get("OriginAirport") or item.get("OriginAirport") or ""
    dest = route.get("DestinationAirport") or item.get("DestinationAirport") or ""

    taxes_currency = item.get("TaxesCurrency", "USD")

    out: list[AwardOption] = []
    for letter, cabin in CABIN_LETTERS.items():
        if cabin not in query_cabins:
            continue
        if not item.get(f"{letter}Available"):
            continue
        miles = _to_int(item.get(f"{letter}MileageCost"))
        if miles <= 0:
            continue

        # Taxes are in the smallest unit of TaxesCurrency (cents for USD).
        taxes = _to_int(item.get(f"{letter}TotalTaxes")) / 100.0

        remaining = _to_int(item.get(f"{letter}RemainingSeats"))
        if remaining and remaining < passengers:
            continue  # we KNOW there aren't enough seats
        seats = remaining if remaining > 0 else passengers  # unknown -> assume ok

        airlines = str(item.get(f"{letter}Airlines", "")).strip()
        airline = airlines or PROGRAM_DEFAULT_AIRLINE.get(program, program)

        direct = bool(item.get(f"{letter}Direct"))
        note = "seats.aero cached availability"
        if taxes_currency and taxes_currency != "USD":
            note += f"; taxes in {taxes_currency}"
        if not remaining:
            note += "; seat count unknown"

        out.append(AwardOption(
            origin=origin.upper(), destination=dest.upper(), depart_date=d,
            airline=airline, program=program, cabin=cabin, miles=miles,
            taxes_usd=round(taxes, 2), seats=seats,
            stops=0 if direct else 1, notes=note,
        ))
    return out


class SeatsAeroProvider(SearchProvider):
    name = "seats"

    def __init__(self, api_key: str | None = None, take: int = 500,
                 max_pages: int = 20, rate_limit_seconds: float = 0.6,
                 timeout: float = 30.0):
        self.api_key = api_key or os.environ.get("SEATS_AERO_API_KEY")
        self.take = take
        self.max_pages = max_pages
        self.rate_limit_seconds = rate_limit_seconds
        self.timeout = timeout

    # -- HTTP ----------------------------------------------------------------
    def _get(self, params: dict) -> dict:
        url = f"{API_BASE}/search?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={
            "Partner-Authorization": self.api_key,
            "Accept": "application/json",
            "User-Agent": "award-search/0.1",
        })
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")[:300]
            if exc.code == 401:
                raise ProviderUnavailable(
                    "seats.aero rejected the API key (401). Check SEATS_AERO_API_KEY "
                    "or --seats-api-key, and that your Partner API subscription is active."
                ) from exc
            if exc.code == 429:
                raise ProviderUnavailable(
                    "seats.aero rate limit hit (429). Slow down or try again later."
                ) from exc
            raise ProviderUnavailable(
                f"seats.aero request failed (HTTP {exc.code}): {body}"
            ) from exc
        except urllib.error.URLError as exc:
            raise ProviderUnavailable(
                f"Could not reach seats.aero: {exc.reason}"
            ) from exc

    # -- SearchProvider ------------------------------------------------------
    def search(self, query: SearchQuery) -> list[AwardOption]:
        if not self.api_key:
            raise ProviderUnavailable(
                "No seats.aero API key. Set SEATS_AERO_API_KEY in your environment "
                "or pass --seats-api-key. (No key? Run --provider demo for sample data.)"
            )

        start = min(query.dates)
        end = max(query.dates)
        query_dates = set(query.dates)
        query_cabins = set(query.cabins)

        base_params = {
            "origin_airport": ",".join(a.upper() for a in query.origins),
            "destination_airport": ",".join(a.upper() for a in query.destinations),
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "take": str(self.take),
        }

        # Narrow the query to programs the user can actually pay with, so we
        # don't spend API quota fetching availability we could never book.
        if query.sources is not None:
            sources = api_sources_for(query.sources)
            if not sources:
                # Nothing the user holds/transfers to is on seats.aero -> no
                # point calling the API at all.
                return []
            base_params["sources"] = ",".join(sources)

        options: list[AwardOption] = []
        cursor: str | None = None
        for page in range(self.max_pages):
            params = dict(base_params)
            if cursor:
                params["cursor"] = cursor
            payload = self._get(params)

            for item in payload.get("data", []):
                options.extend(
                    parse_availability(item, query_dates, query_cabins, query.passengers)
                )

            if not payload.get("hasMore"):
                break
            cursor = payload.get("cursor")
            if not cursor:
                break
            time.sleep(self.rate_limit_seconds)  # be polite to the API

        return options
