"""Command-line entry point for award-search."""
from __future__ import annotations

import argparse
import sys

from . import __version__, transfers
from .balances import BalancesError, load_balances
from .cashfares import available as cash_sources
from .matcher import SORT_OPTIONS
from .models import CABINS
from .providers import available
from .providers.browser import ProviderUnavailable
from .service import execute_search, parse_dates as _parse_dates


def _codes(spec: str) -> list[str]:
    return [c.strip().upper() for c in spec.split(",") if c.strip()]


def _fmt_miles(n: int) -> str:
    return f"{n:,}"


def _print_table(results, balances, passengers: int) -> None:
    if not results:
        print("\nNo affordable award options found for your balances.\n")
        return

    header = (
        f"{'Route':<11} {'Date':<10} {'Airline':<16} {'Cabin':<9} "
        f"{'Points':>8} {'¢/pt':>7}  {'Pay with':<22} {'Taxes':>9} {'Cash$':>8}  Seats"
    )
    print("\n" + header)
    print("-" * len(header))
    for r in results:
        o, p = r.option, r.payment
        route = f"{o.origin}-{o.destination}"
        if p.via_transfer:
            pay = f"{transfers.program_name(p.source_currency)} ({p.transfer_ratio}→{o.program})"
        else:
            pay = transfers.program_name(p.source_currency)
        # keep the pay column from blowing out the row
        pay = (pay[:20] + "…") if len(pay) > 21 else pay
        cpp_val = r.cpp if r.cpp is not None else 0.0
        cpp_str = f"{cpp_val:.1f}{'*' if r.cpp_is_live else '~'}"
        cash_str = f"${r.cash_usd:,.0f}" if r.cash_usd else "—"
        print(
            f"{route:<11} {o.depart_date.isoformat():<10} {o.airline[:16]:<16} "
            f"{o.cabin:<9} {_fmt_miles(p.source_points_spent):>8} {cpp_str:>7}  {pay:<22} "
            f"${o.taxes_usd:>7.2f} {cash_str:>8}  {o.seats}"
        )
    print(f"\n{len(results)} option(s). Points are debited from the 'Pay with' currency"
          + ("." if passengers == 1 else f" for {passengers} passengers.")
          + "\n¢/pt = value per point: * live (cash−taxes)/points, ~ baseline estimate. Cash$ = comparison fare.")


def _print_near_misses(near_misses) -> None:
    """Show a few unaffordable options with the smallest points gap."""
    if not near_misses:
        return
    print("\nClose calls (not quite affordable):")
    for g, o in near_misses:
        print(
            f"  {o.origin}-{o.destination} {o.depart_date.isoformat()} "
            f"{o.airline} {o.cabin}: {_fmt_miles(o.miles)} {transfers.program_name(o.program)} "
            f"— about {_fmt_miles(g)} points short"
        )


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="award-search",
        description="Find award flights you can book with your current points and miles.",
    )
    p.add_argument("-o", "--from", dest="origins", required=True,
                   help="Origin airport code(s), comma-separated. e.g. JFK or JFK,EWR")
    p.add_argument("-d", "--to", dest="destinations", required=True,
                   help="Destination airport code(s), comma-separated. e.g. LHR")
    p.add_argument("-w", "--dates", required=True,
                   help="Date(s): YYYY-MM-DD, a comma list, or a range START:END.")
    p.add_argument("-b", "--balances", default="config/balances.yaml",
                   help="Path to your balances YAML (default: config/balances.yaml).")
    p.add_argument("-c", "--cabin", default=None,
                   help="Restrict cabins, comma-separated: " + ",".join(CABINS) + ". Default: all.")
    p.add_argument("-p", "--passengers", type=int, default=1,
                   help="Number of passengers / seats required (default: 1).")
    p.add_argument("-s", "--sources", default="auto",
                   help="Which programs to search: 'auto' (default; only ones you hold or "
                        "can transfer to), 'all', or a comma list of program codes (e.g. UA,AF_FB).")
    p.add_argument("--max-taxes", type=float, default=None, metavar="USD",
                   help="Hide options whose taxes/fees exceed this many US dollars.")
    p.add_argument("--sort", default="points", choices=SORT_OPTIONS,
                   help="Rank by: 'points' (default), 'taxes' (cash out of pocket), 'miles' "
                        "(award price), 'value' (est. all-in $), or 'cpp' (best value per point).")
    p.add_argument("--cash-source", default="none", choices=cash_sources(),
                   help="Source for live cash fares to compute real cents-per-point: 'none' "
                        "(default, baseline estimates), 'demo' (estimated), or 'amadeus' (live, needs key).")
    p.add_argument("--amadeus-id", default=None, help="Amadeus API key (or set AMADEUS_CLIENT_ID).")
    p.add_argument("--amadeus-secret", default=None, help="Amadeus API secret (or set AMADEUS_CLIENT_SECRET).")
    p.add_argument("--provider", default="demo", choices=available(),
                   help="Data source (default: demo). 'browser' needs Playwright + site adapters.")
    p.add_argument("--headless", action="store_true",
                   help="Run the browser provider headless (default: headed so you can log in).")
    p.add_argument("--seats-api-key", default=None,
                   help="seats.aero Partner API key (or set SEATS_AERO_API_KEY). Used by --provider seats.")
    p.add_argument("--show-near-misses", action="store_true",
                   help="Also list options you're just short of affording.")
    p.add_argument("--version", action="version", version=f"award-search {__version__}")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        dates = _parse_dates(args.dates)
    except ValueError as exc:
        print(f"error: bad --dates value: {exc}", file=sys.stderr)
        return 2
    if not dates:
        print("error: no valid dates parsed from --dates", file=sys.stderr)
        return 2

    cabins = list(CABINS)
    if args.cabin:
        cabins = _codes_lower(args.cabin)
        bad = [c for c in cabins if c not in CABINS]
        if bad:
            print(f"error: unknown cabin(s): {', '.join(bad)}; valid: {', '.join(CABINS)}",
                  file=sys.stderr)
            return 2

    try:
        balances = load_balances(args.balances)
    except BalancesError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if not balances:
        print("error: no positive balances found in your balances file.", file=sys.stderr)
        return 2

    provider_kwargs = {}
    if args.provider == "browser":
        provider_kwargs["headed"] = not args.headless
    if args.provider == "seats" and args.seats_api_key:
        provider_kwargs["api_key"] = args.seats_api_key

    print(f"Searching {', '.join(_codes(args.origins))} -> {', '.join(_codes(args.destinations))} "
          f"on {len(dates)} date(s) via '{args.provider}' provider...")
    print("Your balances: " + ", ".join(
        f"{transfers.program_name(b.program)} {b.amount:,}" for b in balances
    ))

    cash_kwargs = {}
    if args.cash_source == "amadeus":
        if args.amadeus_id:
            cash_kwargs["client_id"] = args.amadeus_id
        if args.amadeus_secret:
            cash_kwargs["client_secret"] = args.amadeus_secret

    try:
        outcome = execute_search(
            origins=_codes(args.origins),
            destinations=_codes(args.destinations),
            dates=dates,
            balances=balances,
            cabins=cabins,
            passengers=max(1, args.passengers),
            sources_spec=args.sources,
            provider_name=args.provider,
            provider_kwargs=provider_kwargs,
            max_taxes=args.max_taxes,
            sort_by=args.sort,
            cash_source=args.cash_source,
            cash_kwargs=cash_kwargs,
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except ProviderUnavailable as exc:
        print(f"\nerror: {exc}", file=sys.stderr)
        return 3

    print(f"Searching {outcome.sources_label}.")
    _sort_desc = {"points": "points spent", "taxes": "cash taxes/fees", "miles": "award miles",
                  "value": "est. all-in cost", "cpp": "value per point (cpp)"}
    filt = f", taxes ≤ ${args.max_taxes:,.0f}" if args.max_taxes is not None else ""
    print(f"Ranking by {_sort_desc[args.sort]}{filt}. Valuation: {outcome.cash_label}.")
    if outcome.cash_note:
        print(f"note: {outcome.cash_note}")

    _print_table(outcome.results, balances, max(1, args.passengers))

    if args.show_near_misses:
        _print_near_misses(outcome.near_misses)

    return 0


def _codes_lower(spec: str) -> list[str]:
    return [c.strip().lower() for c in spec.split(",") if c.strip()]


if __name__ == "__main__":
    raise SystemExit(main())
