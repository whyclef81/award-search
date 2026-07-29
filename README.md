# award-search

A command-line tool that finds **award flights you can actually book with your
current points and miles** — across transferable bank points (Amex, Chase,
Capital One, Bilt, Citi), US and international airline programs, and hotel
points. You give it a route, dates, and your balances; it returns a ranked list
of award options you can afford, including options reachable by **transferring**
points into the right program.

```
Route       Date       Airline          Cabin        Miles  Pay with                   Taxes  Seats
---------------------------------------------------------------------------------------------------
JFK-LHR     2026-09-01 Virgin Atlantic  business    48,000  Amex Membership Rewa…  $ 350.00  4
JFK-LHR     2026-09-01 Lufthansa        business    60,000  Amex Membership Rewa…  $ 180.00  4
JFK-LHR     2026-09-01 United           business    88,000  Chase Ultimate Rewar…  $   5.60  4
```

## Quick start

```bash
cd award-search
pip install -r requirements.txt        # just PyYAML for the demo
```

Your balances have a sample file to start from; edit it with your real numbers:
`config/balances.yaml` (copy from `config/balances.example.yaml`).

### Option A — Web UI (friendliest)

```bash
python award_web.py
```

This starts a small local server (localhost only) and opens a browser page with
forms for your balances, route, dates, cabins, sort, and filters — no flags to
remember. It's the same search engine as the CLI under the hood. Your balances
pre-fill from `config/balances.yaml` and are editable in the page; a seats.aero
API key, if you enter one, is used only for that request and never saved.

Options: `python award_web.py --port 9000 --no-browser`.

**Put it online:** see [DEPLOY.md](DEPLOY.md) — deploy to Render (free tier) or
Railway in a few steps. Netlify can't host it (it's a Python server, not static
files). The deploy configs default to *not* embedding your balances or keys on a
public URL; read the safety notes there first.

### Option B — Command line

```bash
python award_search.py --from JFK --to LHR --dates 2026-09-01:2026-09-04 --cabin business
```

Run `python award_search.py --help` for all options.

### Common examples

```bash
# One date, all cabins
python award_search.py --from SFO --to NRT --dates 2026-10-10

# Multiple origins/dests and a date range, 2 seats, business only
python award_search.py -o JFK,EWR -d LHR,CDG -w 2026-09-01:2026-09-07 -p 2 -c business

# Show options you're just short of affording
python award_search.py -o SFO -d NRT -w 2026-10-10 --show-near-misses

# Search only specific programs (skips everything else)
python award_search.py -o JFK -d LHR -w 2026-09-01 --sources AC_AEROPLAN,VS

# Rank by cash out of pocket, and hide anything over $200 in taxes/fees
python award_search.py -o JFK -d LHR -w 2026-09-01 -c business --sort taxes --max-taxes 200
```

### Ranking and filtering results

| Flag | Effect |
|------|--------|
| `--sort points` *(default)* | Fewest points you actually spend first |
| `--sort taxes` | Least cash (taxes/fees) first |
| `--sort miles` | Lowest award price in the booking program first |
| `--sort value` | Lowest estimated all-in dollar cost first |
| `--sort cpp` | Best value per point (highest cents-per-point) first |
| `--max-taxes USD` | Hide options whose taxes/fees exceed this many dollars |

`--max-taxes` is useful for programs like British Airways/Avios that can carry
high fuel surcharges — cap it and those options drop out.

### Cents-per-point value (`--cash-source`)

Each result shows a **¢/pt** figure — the value you get per point. How it's
computed depends on the cash-fare source:

| `--cash-source` | ¢/pt basis | Marker |
|-----------------|-----------|--------|
| `none` *(default)* | Editable baseline valuation of the currency you spend (`awardsearch/valuations.py`) | `~` |
| `demo` | `(estimated cash fare − taxes) ÷ points` | `~` |
| `amadeus` | `(live cash fare − taxes) ÷ points` | `*` / "live" |

**Live cents-per-point** needs real fares. The `amadeus` source uses the
[Amadeus Self-Service API](https://developers.amadeus.com/) (free tier, real
prices). Create a free app to get an API Key + Secret, then:

```bash
export AMADEUS_CLIENT_ID=your_key
export AMADEUS_CLIENT_SECRET=your_secret
python award_search.py -o JFK -d LHR -w 2026-09-01 -c business --cash-source amadeus --sort cpp
```

(or pass `--amadeus-id` / `--amadeus-secret`). The default host is Amadeus's
**test** environment, which has partial inventory; set `AMADEUS_HOST=api.amadeus.com`
with production credentials for full coverage. If a fare can't be fetched (bad
key, no coverage, offline), that row quietly falls back to the baseline estimate
and a note explains why — the search never fails over cash fares. Fares are
cached per route/date/cabin within a run, and cpp = (cash − award taxes) ÷ points.

### Limiting which programs are searched (`--sources`)

By default the tool only searches programs you can actually pay with — ones you
**hold** or can **transfer into**. With the `seats` provider this also means it
only asks seats.aero for those programs, saving API quota. Options:

| `--sources` value | Behavior |
|-------------------|----------|
| `auto` *(default)* | Only programs you hold or can transfer to |
| `all` | No restriction — search every program |
| `UA,AF_FB,…` | Only the listed program codes |

If none of the searchable programs are covered by the live source (e.g. you can
only pay via Southwest, which seats.aero doesn't carry), the `seats` provider
returns nothing **without making an API call**.

## How it works

1. **A provider** returns raw award availability for your route/dates. Each
   result is priced in the loyalty program you'd *book through* (e.g. 60k Aeroplan).
2. **The matcher** checks every result against your balances. For each one it
   finds the cheapest way to pay — directly, or by transferring from a bank/hotel
   currency you hold — honoring transfer ratios, minimum increments, and known
   bonuses (e.g. Marriott's 5k-per-60k bonus).
3. **The CLI** ranks affordable options by points spent, then taxes, and prints
   them.

The transfer logic lives in [`awardsearch/transfers.py`](awardsearch/transfers.py)
and is the part most worth reviewing/correcting — transfer partners and ratios
change, and this is a best-effort snapshot, not live data.

## Data sources (providers)

The data source is pluggable (`--provider`). Three ship today:

### `demo` (default)
Deterministic, realistic **sample** award pricing so the whole tool runs with no
network and no login. Great for trying it out and developing the logic. **It is
not live availability — do not book off it.**

### `seats` — seats.aero Partner API (recommended live source)
Real award availability across most major programs, via the seats.aero Partner
API. Needs a **paid Partner API key** — provide it one of two ways:

```bash
export SEATS_AERO_API_KEY=your_key_here
python award_search.py --from JFK --to LHR --dates 2026-09-01:2026-09-07 --provider seats
# or:
python award_search.py -o JFK -d LHR -w 2026-09-01:2026-09-07 --provider seats --seats-api-key your_key_here
```

It uses only the Python standard library (no extra installs), paginates through
results, maps seats.aero "sources" to program codes, and converts fare classes
(Y/W/J/F → economy/premium/business/first). Without a key it fails with a clear
message. Notes: this queries seats.aero's **cached** availability (near-real-time,
how the API is meant to be polled), and remaining-seat counts are only present
for some programs — always confirm on the airline site before booking.

### `browser` — live scraping (what you asked for)
Drives real award-search pages with Playwright. This is the honest hard part,
and it ships as a **scaffold, not a finished scraper**, because:

- Airline/aggregator award pages sit behind **logins** and often **bot
  detection** (Akamai/PerimeterX/Cloudflare).
- Their markup is JavaScript-rendered and **changes without notice**, so
  selectors break regularly.
- Many sites' **Terms of Service prohibit automated access** — you are
  responsible for confirming your use is permitted and for keeping request rates
  low and human-like.

What the scaffold gives you, done properly:

- A **persistent browser profile** so you log in by hand once and reuse the
  session.
- A clean **one-class-per-site adapter seam** (`SiteAdapter`) so each fragile bit
  is isolated and easy to fix.
- A worked but intentionally **inert** example adapter showing the exact shape of
  a real one.

To make it return live data:

```bash
pip install playwright
playwright install chromium
```

Then, in [`awardsearch/providers/browser.py`](awardsearch/providers/browser.py):
1. Implement a `SiteAdapter` subclass per program (fill in the URL, form flow,
   and result selectors — start from `ExampleUnitedAdapter`).
2. Add your adapter(s) to `DEFAULT_ADAPTERS`.
3. Run `--provider browser` (headed by default so you can log in the first time).

Until you add a working adapter, `--provider browser` fails with a clear message
rather than silently returning nothing.

> Prefer the `seats` provider above for reliability — scraping is a fallback for
> programs seats.aero doesn't cover.

## Program codes

Use these in `config/balances.yaml`:

| Bank | Airline (US) | Airline (intl) | Hotel |
|------|-------------|----------------|-------|
| `AMEX_MR`, `CHASE_UR`, `CAP1`, `BILT`, `CITI_TYP` | `UA`, `AA`, `DL`, `AS`, `WN` | `AC_AEROPLAN`, `BA_AVIOS`, `AF_FB`, `VS`, `ANA_AMC`, `SQ_KF` | `MARRIOTT`, `HILTON`, `HYATT` |

## Tests

```bash
python tests/test_transfers.py
```

## Project layout

```
award_search.py                 # launcher: python award_search.py ...   (CLI)
award_web.py                    # launcher: python award_web.py          (web UI)
awardsearch/
  cli.py                        # argument parsing + output
  web.py                        # local web server + single-page UI
  service.py                    # shared search core (used by both cli.py and web.py)
  models.py                     # AwardOption, PointsBalance, Payment, Result
  transfers.py                  # program registry + transfer graph  <-- review this
  valuations.py                 # editable baseline cents-per-point per program
  matcher.py                    # balances + options -> ranked affordable results
  balances.py                   # load/validate your YAML balances
  cashfares/                    # live cash-fare sources for real cents-per-point
    base.py                     #   CashFareProvider interface + CashFare
    demo.py                     #   estimated fares (no key)
    amadeus.py                  #   Amadeus Self-Service API (live, needs key)
  providers/
    base.py                     # SearchProvider interface
    demo.py                     # sample-data provider (default)
    seatsaero.py                # seats.aero Partner API provider (live)
    browser.py                  # Playwright scraping scaffold + SiteAdapter seam
config/
  balances.example.yaml         # template
  balances.yaml                 # your balances (sample values to start)
tests/
```

## Important caveats

- **Not live, unless you build the scraper.** The default `demo` provider is
  sample data. Real availability requires the `browser` provider with your own
  site adapters, or a paid API.
- **Transfer data drifts.** Partners, ratios, and award pricing change often.
  Confirm the current numbers before transferring points or booking — transfers
  are usually **irreversible**.
- **This tool never books anything** and never handles your logins or payment.
  It reads availability and does the points math; you book on the airline site.
