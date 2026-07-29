"""Browser provider: drive real award-search pages with Playwright.

READ THIS BEFORE RELYING ON IT
------------------------------
This is the live data source, and it is the hard part. Airline and aggregator
award pages are:

  * behind logins and, often, bot-detection (Akamai, PerimeterX, Cloudflare);
  * rendered by JavaScript with markup that changes without notice;
  * frequently covered by Terms of Service that prohibit automated access.

Because of that, a scraper cannot be written once and left alone, and it cannot
be verified against live sites from inside this repo. What this module gives you
is the *scaffolding* done properly:

  * a Playwright session with a real, persistent browser profile so you can log
    in once by hand and reuse the session;
  * a clean ``SiteAdapter`` seam — one class per site — so each fragile bit is
    isolated and easy to fix when a page changes;
  * a worked (but intentionally inert) example adapter showing the shape of a
    real one.

You are responsible for making sure your use complies with each site's Terms of
Service and applicable law. Keep request rates low and human-like.

To make this actually return data you must:
  1. pip install playwright && playwright install chromium
  2. Implement a SiteAdapter subclass for each program you want to search,
     filling in the selectors/flow for that specific site.
  3. Register your adapters in ``DEFAULT_ADAPTERS`` below.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date
from pathlib import Path

from ..models import AwardOption, SearchQuery
from .base import SearchProvider


class ProviderUnavailable(RuntimeError):
    """Raised when the browser stack or an adapter cannot run."""


# --- Per-site adapter seam --------------------------------------------------
class SiteAdapter(ABC):
    """Encapsulates how to search one specific program's award site.

    Keep everything site-specific (URLs, selectors, login flow, result parsing)
    inside a subclass so that when a site changes, only one file needs fixing.
    """

    #: program code these results are booked through (see transfers.PROGRAMS)
    program: str = ""
    #: airport-search entry URL
    start_url: str = ""

    @abstractmethod
    def search_one(self, page, origin: str, dest: str, d: date,
                   passengers: int) -> list[AwardOption]:
        """Drive ``page`` to search a single origin/dest/date and parse results.

        ``page`` is a Playwright Page already attached to a logged-in context.
        Implementations should navigate, fill the form, submit, wait for the
        results to render, then read the DOM and build AwardOption objects.
        """
        raise NotImplementedError


class ExampleUnitedAdapter(SiteAdapter):
    """Illustrative, INERT adapter for a United-style award search.

    This shows the shape of a real adapter but deliberately raises instead of
    scraping, so nobody mistakes it for a working, ToS-cleared integration.
    Copy it, point it at the real page, fill in the selectors, and remove the
    guard. Selectors below are placeholders and will not match the live site.
    """

    program = "UA"
    start_url = "https://www.united.com/en/us/fly/reservation/award-travel.html"

    def search_one(self, page, origin, dest, d, passengers):
        raise ProviderUnavailable(
            "ExampleUnitedAdapter is a template, not a working scraper. "
            "Implement search_one() against the live page and confirm the "
            "site's Terms of Service permit automated access before enabling it."
        )

        # --- Reference sketch of what a real implementation looks like ------
        # page.goto(self.start_url, wait_until="domcontentloaded")
        # page.fill("input#origin", origin)
        # page.fill("input#destination", dest)
        # page.fill("input#departDate", d.strftime("%m/%d/%Y"))
        # page.check("input#awardTravel")
        # page.click("button#searchButton")
        # page.wait_for_selector(".flight-result", timeout=30_000)
        # options = []
        # for row in page.query_selector_all(".flight-result"):
        #     miles = _parse_int(row.query_selector(".miles").inner_text())
        #     taxes = _parse_money(row.query_selector(".taxes").inner_text())
        #     cabin = _map_cabin(row.query_selector(".cabin").inner_text())
        #     options.append(AwardOption(
        #         origin=origin, destination=dest, depart_date=d,
        #         airline="United", program=self.program, cabin=cabin,
        #         miles=miles, taxes_usd=taxes, seats=passengers,
        #     ))
        # return options


# Register real, working adapters here. Ships empty on purpose: with no working
# adapter, the browser provider is honest about returning nothing rather than
# silently doing so.
DEFAULT_ADAPTERS: list[SiteAdapter] = [
    # ExampleUnitedAdapter(),  # <- enable once you've implemented it for real
]


class BrowserProvider(SearchProvider):
    name = "browser"

    def __init__(self, adapters: list[SiteAdapter] | None = None,
                 profile_dir: str | Path | None = None, headed: bool = True,
                 rate_limit_seconds: float = 3.0):
        self.adapters = adapters if adapters is not None else DEFAULT_ADAPTERS
        self.profile_dir = Path(profile_dir or Path.home() / ".award-search" / "browser-profile")
        self.headed = headed
        self.rate_limit_seconds = rate_limit_seconds
        self._pw = None
        self._context = None

    def _ensure_browser(self):
        if self._context is not None:
            return
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:  # pragma: no cover - depends on optional dep
            raise ProviderUnavailable(
                "Playwright is not installed. To use the browser provider run:\n"
                "  pip install playwright\n"
                "  playwright install chromium"
            ) from exc

        self.profile_dir.mkdir(parents=True, exist_ok=True)
        self._pw = sync_playwright().start()
        # A persistent context keeps cookies/logins between runs, so you log in
        # by hand once (headed) and reuse the session afterward.
        self._context = self._pw.chromium.launch_persistent_context(
            user_data_dir=str(self.profile_dir),
            headless=not self.headed,
        )

    def search(self, query: SearchQuery) -> list[AwardOption]:
        if not self.adapters:
            raise ProviderUnavailable(
                "The browser provider has no site adapters enabled, so it cannot "
                "fetch live availability. Implement a SiteAdapter (see "
                "awardsearch/providers/browser.py) and add it to DEFAULT_ADAPTERS, "
                "or run with --provider demo to try the tool with sample data."
            )

        self._ensure_browser()
        import time

        results: list[AwardOption] = []
        page = self._context.new_page()
        try:
            for adapter in self.adapters:
                for origin in query.origins:
                    for dest in query.destinations:
                        for d in query.dates:
                            try:
                                found = adapter.search_one(
                                    page, origin.upper(), dest.upper(), d,
                                    query.passengers,
                                )
                            except ProviderUnavailable:
                                raise
                            except Exception as exc:  # keep one bad search from killing the run
                                print(f"  ! {adapter.program} {origin}->{dest} {d}: {exc}")
                                found = []
                            results.extend(
                                o for o in found if o.cabin in query.cabins
                            )
                            time.sleep(self.rate_limit_seconds)  # be a polite bot
        finally:
            page.close()
        return results

    def close(self) -> None:
        if self._context is not None:
            self._context.close()
            self._context = None
        if self._pw is not None:
            self._pw.stop()
            self._pw = None
