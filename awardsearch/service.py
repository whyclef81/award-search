"""Shared search core used by both the CLI and the web UI.

Keeping the end-to-end flow (resolve sources -> query provider -> filter -> rank)
in one place means the two front-ends can't drift apart in behavior.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from . import transfers, valuations
from .cashfares import get_cash_provider
from .cashfares.amadeus import CashProviderError
from .matcher import SORT_OPTIONS, _sort_key, match, shortfall
from .models import CABINS, AwardOption, PointsBalance, Result, SearchQuery
from .providers import get_provider


def parse_dates(spec: str) -> list[date]:
    """Parse a date spec: a single ``YYYY-MM-DD``, a comma list, or a
    ``YYYY-MM-DD:YYYY-MM-DD`` inclusive range. De-dups, preserves order."""
    out: list[date] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if ":" in part:
            start_s, end_s = part.split(":", 1)
            start = datetime.strptime(start_s.strip(), "%Y-%m-%d").date()
            end = datetime.strptime(end_s.strip(), "%Y-%m-%d").date()
            if end < start:
                raise ValueError(f"date range end {end} is before start {start}")
            d = start
            while d <= end:
                out.append(d)
                d += timedelta(days=1)
        else:
            out.append(datetime.strptime(part, "%Y-%m-%d").date())
    seen = set()
    unique = []
    for d in out:
        if d not in seen:
            seen.add(d)
            unique.append(d)
    return unique


def resolve_sources(spec: str, balances: list[PointsBalance]) -> tuple[list[str] | None, str]:
    """Resolve a --sources / sources spec to (allowed program codes | None, label).

    ``None`` means "no restriction". Raises ValueError on unknown explicit codes.
    """
    spec = (spec or "auto").strip().lower()
    if spec == "all":
        return None, "all programs"
    if spec == "auto":
        allowed = sorted(transfers.reachable_programs(b.program for b in balances))
        label = "programs you hold or can transfer to: " + (
            ", ".join(transfers.program_name(c) for c in allowed) or "(none)"
        )
        return allowed, label
    codes = [c.strip().upper() for c in spec.split(",") if c.strip()]
    bad = [c for c in codes if c not in transfers.PROGRAMS]
    if bad:
        raise ValueError(
            "unknown program code(s): " + ", ".join(bad)
            + "; valid: " + ", ".join(sorted(transfers.PROGRAMS))
        )
    label = "programs: " + ", ".join(transfers.program_name(c) for c in codes)
    return codes, label


@dataclass
class SearchOutcome:
    results: list[Result]
    near_misses: list[tuple[int, AwardOption]]  # (points short, option), sorted
    sources_label: str
    total_options: int = 0
    affordable_count: int = 0
    cash_label: str = ""   # e.g. "live cash fares via amadeus" or "baseline estimates"
    cash_note: str = ""    # non-fatal warning (e.g. bad Amadeus key), if any


def _enrich_valuations(results: list[Result], cash_source: str,
                       cash_kwargs: dict | None, passengers: int) -> tuple[str, str]:
    """Fill in cpp/cash_usd on each result. Returns (label, note).

    With a cash provider, cpp is the live/estimated redemption value:
    (cash - award taxes) / points * 100. Otherwise cpp falls back to the
    baseline valuation of the currency spent. Cash fares are cached per
    (route, date, cabin) so shared itineraries cost one lookup.
    """
    provider = None
    note = ""
    try:
        provider = get_cash_provider(cash_source, **(cash_kwargs or {}))
    except ValueError as exc:
        note = str(exc)

    fare_cache: dict[tuple, float | None] = {}

    def cash_for(r: Result) -> float | None:
        o = r.option
        key = (o.origin, o.destination, o.depart_date, o.cabin)
        if key not in fare_cache:
            fare = provider.get_fare(o.origin, o.destination, o.depart_date,
                                     o.cabin, passengers)
            fare_cache[key] = fare.price_usd if fare else None
        return fare_cache[key]

    live = bool(provider and provider.is_live)
    used_cash = False
    for r in results:
        cash = None
        if provider is not None:
            try:
                cash = cash_for(r)
            except CashProviderError as exc:
                note = str(exc)
                provider = None  # stop retrying once creds are bad
        if cash is not None and r.payment.source_points_spent > 0 and cash > r.payment.taxes_usd:
            r.cash_usd = cash
            r.cpp = round((cash - r.payment.taxes_usd) / r.payment.source_points_spent * 100, 2)
            r.cpp_is_live = live
            used_cash = True
        else:
            r.cpp = round(valuations.cpp(r.payment.source_currency), 2)
            r.cpp_is_live = False

    if provider is None and cash_source in ("", "none", None):
        label = "baseline valuations (no cash source)"
    elif used_cash:
        label = f"{'live' if live else 'estimated'} cash fares via {cash_source}"
    else:
        label = "baseline valuations (no cash fares returned)"
    return label, note


def execute_search(
    *,
    origins: list[str],
    destinations: list[str],
    dates,
    balances: list[PointsBalance],
    cabins: list[str] | None = None,
    passengers: int = 1,
    sources_spec: str = "auto",
    provider_name: str = "demo",
    provider_kwargs: dict | None = None,
    max_taxes: float | None = None,
    sort_by: str = "points",
    cash_source: str = "none",
    cash_kwargs: dict | None = None,
    near_miss_limit: int = 5,
) -> SearchOutcome:
    """Run one search and return ranked results plus near-misses.

    Raises ValueError for bad sort/sources, and providers may raise
    ProviderUnavailable — callers handle those.
    """
    if sort_by not in SORT_OPTIONS:
        raise ValueError(f"unknown sort {sort_by!r}; expected one of {SORT_OPTIONS}")
    cabins = list(cabins) if cabins else list(CABINS)

    allowed_sources, sources_label = resolve_sources(sources_spec, balances)

    query = SearchQuery(
        origins=[o.strip().upper() for o in origins if o.strip()],
        destinations=[d.strip().upper() for d in destinations if d.strip()],
        dates=list(dates),
        cabins=cabins,
        passengers=max(1, passengers),
        sources=allowed_sources,
    )

    provider = get_provider(provider_name, **(provider_kwargs or {}))
    try:
        options = provider.search(query)
    finally:
        provider.close()

    total_options = len(options)

    if allowed_sources is not None:
        allow = set(allowed_sources)
        options = [o for o in options if o.program in allow]
    if max_taxes is not None:
        options = [o for o in options if o.taxes_usd <= max_taxes]

    # Match first (cheapest payment per option), then value the results using a
    # cash source if one is configured, then apply the requested ordering — the
    # cpp sort needs the enriched cpp, so ranking happens after enrichment.
    results = match(options, balances, sort_by="points")
    cash_label, cash_note = _enrich_valuations(results, cash_source, cash_kwargs, passengers)
    results.sort(key=_sort_key(sort_by))

    shown = {r.option for r in results}
    gaps = []
    for o in options:
        if o in shown:
            continue
        g = shortfall(o, balances)
        if g > 0:
            gaps.append((g, o))
    gaps.sort(key=lambda t: t[0])

    return SearchOutcome(
        results=results,
        near_misses=gaps[:near_miss_limit],
        sources_label=sources_label,
        total_options=total_options,
        affordable_count=len(results),
        cash_label=cash_label,
        cash_note=cash_note,
    )
