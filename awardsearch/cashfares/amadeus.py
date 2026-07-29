"""Amadeus Self-Service cash-fare provider (live market fares).

Amadeus offers a free Self-Service tier with real flight prices. Get free
credentials at https://developers.amadeus.com/ (create an app -> API Key +
API Secret). Provide them via the AMADEUS_CLIENT_ID / AMADEUS_CLIENT_SECRET
environment variables, or pass them in.

Hosts:
  * test.api.amadeus.com  (default; free, but limited/partial inventory)
  * api.amadeus.com       (production; full inventory, needs a prod app)

Uses only the Python standard library. Auth is OAuth2 client-credentials; the
token is cached for its lifetime. Errors degrade to "no fare" (None) so a
missing cash price never kills an award search — but a bad key raises once via
CashProviderError so the caller can surface it.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import date

from .base import CashFare, CashFareProvider


class CashProviderError(RuntimeError):
    pass


# our cabin -> Amadeus travelClass
_CABIN_TO_CLASS = {
    "economy": "ECONOMY",
    "premium": "PREMIUM_ECONOMY",
    "business": "BUSINESS",
    "first": "FIRST",
}


class AmadeusCashProvider(CashFareProvider):
    name = "amadeus"
    is_live = True

    def __init__(self, client_id: str | None = None, client_secret: str | None = None,
                 host: str | None = None, timeout: float = 20.0, max_offers: int = 5):
        self.client_id = client_id or os.environ.get("AMADEUS_CLIENT_ID")
        self.client_secret = client_secret or os.environ.get("AMADEUS_CLIENT_SECRET")
        self.host = host or os.environ.get("AMADEUS_HOST", "test.api.amadeus.com")
        self.timeout = timeout
        self.max_offers = max_offers
        self._token: str | None = None

    # -- auth ----------------------------------------------------------------
    def _get_token(self) -> str:
        if self._token:
            return self._token
        if not (self.client_id and self.client_secret):
            raise CashProviderError(
                "Amadeus credentials missing. Set AMADEUS_CLIENT_ID and "
                "AMADEUS_CLIENT_SECRET (free at developers.amadeus.com)."
            )
        data = urllib.parse.urlencode({
            "grant_type": "client_credentials",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
        }).encode()
        req = urllib.request.Request(
            f"https://{self.host}/v1/security/oauth2/token", data=data,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                payload = json.loads(resp.read().decode())
        except urllib.error.HTTPError as exc:
            raise CashProviderError(
                f"Amadeus auth failed (HTTP {exc.code}). Check your API key/secret."
            ) from exc
        except urllib.error.URLError as exc:
            raise CashProviderError(f"Could not reach Amadeus: {exc.reason}") from exc
        self._token = payload.get("access_token")
        if not self._token:
            raise CashProviderError("Amadeus returned no access token.")
        return self._token

    # -- fares ---------------------------------------------------------------
    def get_fare(self, origin, dest, d: date, cabin, passengers=1):
        travel_class = _CABIN_TO_CLASS.get(cabin)
        if travel_class is None:
            return None
        token = self._get_token()  # may raise CashProviderError (bad creds)
        params = {
            "originLocationCode": origin.upper(),
            "destinationLocationCode": dest.upper(),
            "departureDate": d.isoformat(),
            "adults": str(max(1, passengers)),
            "travelClass": travel_class,
            "currencyCode": "USD",
            "max": str(self.max_offers),
        }
        url = f"https://{self.host}/v2/shopping/flight-offers?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                payload = json.loads(resp.read().decode())
        except urllib.error.HTTPError:
            return None  # no fare / route not covered -> degrade quietly
        except urllib.error.URLError:
            return None
        return parse_cheapest_fare(payload, self.name)


def parse_cheapest_fare(payload: dict, source: str) -> CashFare | None:
    """Pure parser (testable without network): cheapest USD grandTotal in a
    Flight Offers Search response."""
    best = None
    for offer in payload.get("data", []):
        price = offer.get("price", {})
        raw = price.get("grandTotal") or price.get("total")
        if raw is None:
            continue
        try:
            val = float(raw)
        except (TypeError, ValueError):
            continue
        if best is None or val < best:
            best = val
    if best is None:
        return None
    return CashFare(price_usd=round(best, 2), source=source)
