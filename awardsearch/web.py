"""A friendly local web UI for award-search.

Runs a small localhost-only server (Python standard library only — nothing to
install beyond PyYAML) that serves a single-page form and a JSON search API
backed by the same ``service.execute_search`` the CLI uses.

Run it:
    python -m awardsearch.web              # opens http://127.0.0.1:8000
    python -m awardsearch.web --port 9000 --no-browser

The page pre-fills your balances from config/balances.yaml (editable in the
browser). Your seats.aero API key, if you enter one, is sent only to your local
server for that request and never written to disk.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import transfers
from .balances import BalancesError, load_balances
from .cashfares import available as cash_sources
from .matcher import SORT_OPTIONS
from .models import CABINS, PointsBalance
from .providers import available
from .providers.browser import ProviderUnavailable
from .service import execute_search, parse_dates


# Balance input groups shown in the UI, in display order.
BALANCE_GROUPS = [
    ("Transferable bank points", ["AMEX_MR", "CHASE_UR", "CAP1", "BILT", "CITI_TYP"]),
    ("US airlines", ["UA", "AA", "DL", "AS", "WN"]),
    ("International airlines", ["AC_AEROPLAN", "BA_AVIOS", "AF_FB", "VS", "ANA_AMC", "SQ_KF"]),
    ("Hotels", ["MARRIOTT", "HILTON", "HYATT"]),
]

# Module-level config set by main() so the request handler can read it.
_CONFIG = {"balances_path": "config/balances.yaml"}


def _prefill_balances() -> dict[str, int]:
    # On a public deployment, don't embed the owner's real balances in the page.
    # Set AWARDSEARCH_PREFILL_BALANCES=0 (the deploy configs do this) to start empty.
    if os.environ.get("AWARDSEARCH_PREFILL_BALANCES", "1") == "0":
        return {}
    try:
        loaded = load_balances(_CONFIG["balances_path"])
        return {b.program: b.amount for b in loaded}
    except BalancesError:
        return {}


# --- HTML rendering ---------------------------------------------------------
def _render_balance_inputs(prefill: dict[str, int]) -> str:
    blocks = []
    for title, codes in BALANCE_GROUPS:
        rows = []
        for code in codes:
            name = html.escape(transfers.program_name(code))
            val = prefill.get(code, 0)
            rows.append(
                f'<label class="bal-row"><span>{name}</span>'
                f'<input type="number" min="0" step="1000" data-code="{code}" value="{val}"></label>'
            )
        blocks.append(
            f'<fieldset><legend>{html.escape(title)}</legend>'
            f'<div class="bal-grid">{"".join(rows)}</div></fieldset>'
        )
    return "".join(blocks)


def _render_page() -> str:
    prefill = _prefill_balances()
    balances_html = _render_balance_inputs(prefill)
    cabin_boxes = "".join(
        f'<label class="chk"><input type="checkbox" name="cabin" value="{c}" checked> {c}</label>'
        for c in CABINS
    )
    # Default the data source to 'demo' (works with no key), not whatever sorts first.
    ordered_providers = ["demo"] + [p for p in available() if p != "demo"]
    provider_opts = "".join(
        f'<option value="{p}"{" selected" if p == "demo" else ""}>{p}</option>'
        for p in ordered_providers
    )
    sort_opts = "".join(f'<option value="{s}">{s}</option>' for s in SORT_OPTIONS)
    cash_opts = "".join(f'<option value="{c}">{c}</option>' for c in cash_sources())
    return PAGE_TEMPLATE.format(
        balances=balances_html,
        cabins=cabin_boxes,
        providers=provider_opts,
        sorts=sort_opts,
        cash=cash_opts,
    )


# --- request handling -------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep the console quiet
        pass

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self._send(200, _render_page().encode("utf-8"), "text/html; charset=utf-8")
        elif self.path == "/favicon.ico":
            self._send(204, b"", "image/x-icon")
        else:
            self._send(404, b"Not found", "text/plain; charset=utf-8")

    def do_POST(self):
        if self.path != "/api/search":
            self._send(404, b'{"error":"not found"}', "application/json")
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, TypeError):
            self._send(400, b'{"error":"invalid JSON body"}', "application/json")
            return

        try:
            result = self._run_search(payload)
        except _BadRequest as exc:
            self._send(400, json.dumps({"error": str(exc)}).encode(), "application/json")
            return
        except Exception as exc:  # never leak a traceback to the browser
            self._send(500, json.dumps({"error": f"internal error: {exc}"}).encode(),
                       "application/json")
            return

        self._send(200, json.dumps(result).encode(), "application/json")

    # -- search glue ---------------------------------------------------------
    def _run_search(self, payload: dict) -> dict:
        balances = _balances_from_payload(payload.get("balances", {}))
        if not balances:
            raise _BadRequest("Enter at least one positive balance.")

        try:
            dates = parse_dates(str(payload.get("dates", "")))
        except ValueError as exc:
            raise _BadRequest(f"Bad dates: {exc}")
        if not dates:
            raise _BadRequest("Enter at least one date (YYYY-MM-DD, a list, or START:END).")

        origins = _split(payload.get("origins", ""))
        destinations = _split(payload.get("destinations", ""))
        if not origins or not destinations:
            raise _BadRequest("Enter both an origin and a destination airport.")

        cabins = payload.get("cabins") or list(CABINS)
        cabins = [c for c in cabins if c in CABINS] or list(CABINS)

        provider = payload.get("provider", "demo")
        provider_kwargs = {}
        if provider == "seats" and payload.get("api_key"):
            provider_kwargs["api_key"] = payload["api_key"]
        if provider == "browser":
            provider_kwargs["headed"] = False  # don't pop a window from a web request

        # Per-visitor key model: on a public site nobody shares the owner's key,
        # so tell the visitor to enter their own — in web terms, not CLI terms.
        if (provider == "seats" and not payload.get("api_key")
                and not os.environ.get("SEATS_AERO_API_KEY")):
            raise _BadRequest(
                "Live award data needs a seats.aero API key — enter yours in the "
                "field above, or choose the 'demo' data source to try it out."
            )

        max_taxes = payload.get("max_taxes")
        max_taxes = float(max_taxes) if max_taxes not in (None, "", "null") else None

        cash_source = payload.get("cash_source", "none") or "none"
        cash_kwargs = {}
        if cash_source == "amadeus":
            if payload.get("amadeus_id"):
                cash_kwargs["client_id"] = payload["amadeus_id"]
            if payload.get("amadeus_secret"):
                cash_kwargs["client_secret"] = payload["amadeus_secret"]

        try:
            outcome = execute_search(
                origins=origins,
                destinations=destinations,
                dates=dates,
                balances=balances,
                cabins=cabins,
                passengers=int(payload.get("passengers", 1) or 1),
                sources_spec=payload.get("sources", "auto") or "auto",
                provider_name=provider,
                provider_kwargs=provider_kwargs,
                max_taxes=max_taxes,
                sort_by=payload.get("sort", "points") or "points",
                cash_source=cash_source,
                cash_kwargs=cash_kwargs,
            )
        except ValueError as exc:            # bad sort / unknown source code
            raise _BadRequest(str(exc))
        except ProviderUnavailable as exc:   # missing key, no adapters, etc.
            raise _BadRequest(str(exc))

        # Rephrase the cash-source note in web terms (the provider text mentions
        # env vars, which is meaningless to someone using the form).
        if outcome.cash_note and "AMADEUS_CLIENT_ID" in outcome.cash_note:
            outcome.cash_note = (
                "Enter your Amadeus API key and secret above for live "
                "cents-per-point — showing baseline estimates for now."
            )

        return _serialize_outcome(outcome)


class _BadRequest(Exception):
    """A user-facing 400 error."""


def _split(value: str) -> list[str]:
    return [c.strip().upper() for c in str(value).replace(" ", ",").split(",") if c.strip()]


def _balances_from_payload(raw: dict) -> list[PointsBalance]:
    out = []
    for code, amount in (raw or {}).items():
        code = str(code).strip().upper()
        if code not in transfers.PROGRAMS:
            continue
        try:
            amt = int(float(amount))
        except (TypeError, ValueError):
            continue
        if amt > 0:
            out.append(PointsBalance(code, amt))
    return out


def _serialize_outcome(outcome) -> dict:
    results = []
    for r in outcome.results:
        o, p = r.option, r.payment
        if p.via_transfer:
            pay_with = (f"{transfers.program_name(p.source_currency)} "
                        f"({p.transfer_ratio}→{transfers.program_name(o.program)})")
        else:
            pay_with = transfers.program_name(p.source_currency)
        results.append({
            "route": f"{o.origin}-{o.destination}",
            "date": o.depart_date.isoformat(),
            "airline": o.airline,
            "cabin": o.cabin,
            "points": p.source_points_spent,
            "pay_with": pay_with,
            "via_transfer": p.via_transfer,
            "program": transfers.program_name(o.program),
            "award_miles": o.miles,
            "taxes": round(o.taxes_usd, 2),
            "seats": o.seats,
            "stops": o.stops,
            "notes": o.notes,
            "cpp": r.cpp,
            "cpp_is_live": r.cpp_is_live,
            "cash_usd": r.cash_usd,
        })
    near = [{
        "route": f"{o.origin}-{o.destination}",
        "date": o.depart_date.isoformat(),
        "airline": o.airline,
        "cabin": o.cabin,
        "program": transfers.program_name(o.program),
        "award_miles": o.miles,
        "short": gap,
    } for gap, o in outcome.near_misses]
    return {
        "results": results,
        "near_misses": near,
        "sources_label": outcome.sources_label,
        "total_options": outcome.total_options,
        "affordable_count": outcome.affordable_count,
        "cash_label": outcome.cash_label,
        "cash_note": outcome.cash_note,
    }


def main(argv: list[str] | None = None) -> int:
    # Hosting platforms (Render, Railway, Heroku, …) inject PORT and expect the
    # server to bind 0.0.0.0. Fall back to localhost-only defaults for local use.
    env_port = int(os.environ.get("PORT", "8000"))
    env_host = os.environ.get("HOST", "127.0.0.1")
    deployed = "PORT" in os.environ  # a platform is running us

    p = argparse.ArgumentParser(prog="award-search-web",
                                description="Friendly local web UI for award-search.")
    p.add_argument("--port", type=int, default=env_port)
    p.add_argument("--host", default=env_host, help="Bind address (default: localhost only).")
    p.add_argument("--balances", default="config/balances.yaml",
                   help="Balances file used to pre-fill the form.")
    p.add_argument("--no-browser", action="store_true", help="Don't auto-open a browser.")
    args = p.parse_args(argv)

    # When a platform runs us, bind all interfaces and never try to open a browser.
    if deployed:
        if "HOST" not in os.environ:
            args.host = "0.0.0.0"
        args.no_browser = True

    _CONFIG["balances_path"] = args.balances
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    url = f"http://{args.host}:{args.port}"
    print(f"award-search web UI running at {url}  (Ctrl+C to stop)", flush=True)
    if not args.no_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
    finally:
        server.server_close()
    return 0


# --- the page (single self-contained HTML string) ---------------------------
PAGE_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Award Flight Finder</title>
<style>
  :root {{
    --bg: #f6f7f9; --card: #fff; --ink: #1a1d21; --muted: #6b7280;
    --line: #e5e7eb; --accent: #2563eb; --accent-ink: #fff; --good: #067647;
    --chip: #eef2ff;
  }}
  @media (prefers-color-scheme: dark) {{
    :root {{
      --bg: #0f1115; --card: #1a1d23; --ink: #e8eaed; --muted: #9aa0a6;
      --line: #2a2e37; --accent: #3b82f6; --accent-ink: #fff; --good: #34d399;
      --chip: #1e293b;
    }}
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: var(--bg); color: var(--ink);
    font: 15px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }}
  header {{ padding: 22px 20px 6px; max-width: 1100px; margin: 0 auto; }}
  header h1 {{ margin: 0; font-size: 22px; }}
  header p {{ margin: 4px 0 0; color: var(--muted); }}
  main {{ max-width: 1100px; margin: 0 auto; padding: 16px 20px 60px;
    display: grid; grid-template-columns: 1fr 1fr; gap: 16px; align-items: start; }}
  .bal-scroll {{ max-height: 520px; overflow-y: auto; padding-right: 4px; }}
  .card {{ background: var(--card); border: 1px solid var(--line); border-radius: 12px;
    padding: 16px; }}
  .card h2 {{ margin: 0 0 12px; font-size: 15px; text-transform: uppercase;
    letter-spacing: .04em; color: var(--muted); }}
  .full {{ grid-column: 1 / -1; }}
  fieldset {{ border: 1px solid var(--line); border-radius: 10px; margin: 0 0 12px; padding: 10px 12px; }}
  legend {{ padding: 0 6px; color: var(--muted); font-size: 13px; }}
  .bal-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 8px 14px; }}
  .bal-row {{ display: flex; align-items: center; justify-content: space-between; gap: 8px; }}
  .bal-row span {{ font-size: 13px; color: var(--muted); }}
  .bal-row input {{ width: 96px; }}
  label.field {{ display: block; margin: 0 0 10px; }}
  label.field > span {{ display: block; font-size: 13px; color: var(--muted); margin-bottom: 4px; }}
  input, select {{ font: inherit; color: inherit; background: var(--bg);
    border: 1px solid var(--line); border-radius: 8px; padding: 8px 10px; }}
  input[type=number], input[type=text], input[type=password], select {{ width: 100%; }}
  .row {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }}
  .chks {{ display: flex; flex-wrap: wrap; gap: 10px; }}
  .chk {{ display: inline-flex; align-items: center; gap: 6px; font-size: 14px;
    background: var(--bg); border: 1px solid var(--line); border-radius: 999px; padding: 5px 12px; }}
  .hint {{ font-size: 12px; color: var(--muted); margin-top: 3px; }}
  button {{ background: var(--accent); color: var(--accent-ink); border: 0; border-radius: 10px;
    padding: 11px 18px; font: inherit; font-weight: 600; cursor: pointer; width: 100%; margin-top: 4px; }}
  button:disabled {{ opacity: .6; cursor: progress; }}
  #meta {{ color: var(--muted); font-size: 13px; margin: 4px 0 10px; }}
  #error {{ display: none; background: #fee2e2; color: #991b1b; border-radius: 8px;
    padding: 10px 12px; margin-bottom: 10px; }}
  @media (prefers-color-scheme: dark) {{ #error {{ background: #3b1113; color: #fca5a5; }} }}
  table {{ width: 100%; border-collapse: collapse; font-size: 14px; }}
  th, td {{ text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--line); white-space: nowrap; }}
  th {{ color: var(--muted); font-weight: 600; font-size: 12px; text-transform: uppercase; letter-spacing: .03em; }}
  td.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  .pts {{ font-weight: 600; }}
  .tag {{ background: var(--chip); border-radius: 6px; padding: 1px 7px; font-size: 12px; }}
  .tag.live {{ background: var(--good); color: #fff; }}
  .table-wrap {{ overflow-x: auto; }}
  #near h3 {{ font-size: 13px; color: var(--muted); margin: 16px 0 6px; }}
  #near li {{ color: var(--muted); font-size: 13px; }}
  .seatsbox {{ display: none; }}
  @media (max-width: 780px) {{ main {{ grid-template-columns: 1fr; }} .bal-grid {{ grid-template-columns: 1fr; }} }}
</style>
</head>
<body>
<header>
  <h1>✈️ Award Flight Finder</h1>
  <p>Find award flights you can book with your current points &amp; miles.</p>
</header>
<main>
  <section class="card">
    <h2>Your balances</h2>
    <div class="bal-scroll">{balances}</div>
    <p class="hint">Pre-filled from your balances file. Edit freely — changes stay in the browser.</p>
  </section>

  <section class="card">
    <h2>Search</h2>
    <div class="row">
      <label class="field"><span>From</span><input id="origins" type="text" placeholder="JFK" value="JFK"></label>
      <label class="field"><span>To</span><input id="destinations" type="text" placeholder="LHR" value="LHR"></label>
    </div>
    <label class="field"><span>Dates</span>
      <input id="dates" type="text" placeholder="2026-09-01 or 2026-09-01:2026-09-07" value="2026-09-01:2026-09-04">
      <div class="hint">One date, a comma list, or a START:END range.</div>
    </label>
    <label class="field"><span>Cabins</span><div class="chks">{cabins}</div></label>
    <div class="row">
      <label class="field"><span>Passengers</span><input id="passengers" type="number" min="1" value="1"></label>
      <label class="field"><span>Max taxes (USD)</span><input id="max_taxes" type="number" min="0" placeholder="no limit"></label>
    </div>
    <div class="row">
      <label class="field"><span>Sort by</span><select id="sort">{sorts}</select></label>
      <label class="field"><span>Programs</span><input id="sources" type="text" value="auto">
        <div class="hint">auto, all, or codes like UA,AF_FB</div>
      </label>
    </div>
    <label class="field"><span>Data source</span><select id="provider">{providers}</select>
      <div class="hint">demo = sample data · seats = live (needs key) · browser = scraping scaffold</div>
    </label>
    <label class="field seatsbox" id="seatsbox"><span>seats.aero API key</span>
      <input id="api_key" type="password" placeholder="used for this request only, never stored" autocomplete="off">
    </label>
    <label class="field"><span>Cash fares (for live cents-per-point)</span><select id="cash_source">{cash}</select>
      <div class="hint">none = baseline estimate · demo = estimated fares · amadeus = live (needs free key)</div>
    </label>
    <div class="seatsbox" id="amadeusbox">
      <div class="row">
        <label class="field"><span>Amadeus API key</span>
          <input id="amadeus_id" type="password" placeholder="AMADEUS_CLIENT_ID" autocomplete="off"></label>
        <label class="field"><span>Amadeus API secret</span>
          <input id="amadeus_secret" type="password" placeholder="AMADEUS_CLIENT_SECRET" autocomplete="off"></label>
      </div>
    </div>
    <button id="go">Search flights</button>
  </section>

  <section class="card full">
    <h2>Results</h2>
    <div id="error"></div>
    <div id="meta">Enter a search and press <strong>Search flights</strong>.</div>
    <div class="table-wrap"><table id="results" style="display:none">
      <thead><tr>
        <th>Route</th><th>Date</th><th>Airline</th><th>Cabin</th>
        <th class="num">You pay</th><th class="num">¢/pt</th><th>Pay with</th>
        <th class="num">Taxes</th><th class="num">Cash</th><th class="num">Seats</th>
      </tr></thead><tbody></tbody>
    </table></div>
    <div id="near"></div>
  </section>
</main>
<script>
  const $ = (id) => document.getElementById(id);
  const provider = $("provider"), seatsbox = $("seatsbox");
  provider.addEventListener("change", () => {{
    seatsbox.style.display = provider.value === "seats" ? "block" : "none";
  }});
  const cashSel = $("cash_source"), amadeusbox = $("amadeusbox");
  cashSel.addEventListener("change", () => {{
    amadeusbox.style.display = cashSel.value === "amadeus" ? "block" : "none";
  }});

  function collectBalances() {{
    const out = {{}};
    document.querySelectorAll("input[data-code]").forEach(el => {{
      const v = parseInt(el.value, 10);
      if (v > 0) out[el.dataset.code] = v;
    }});
    return out;
  }}
  function collectCabins() {{
    return [...document.querySelectorAll("input[name=cabin]:checked")].map(e => e.value);
  }}
  function fmt(n) {{ return n.toLocaleString(); }}

  async function search() {{
    const btn = $("go"); btn.disabled = true; btn.textContent = "Searching…";
    $("error").style.display = "none";
    const body = {{
      origins: $("origins").value, destinations: $("destinations").value,
      dates: $("dates").value, passengers: $("passengers").value,
      max_taxes: $("max_taxes").value, sort: $("sort").value,
      sources: $("sources").value, provider: provider.value,
      cabins: collectCabins(), balances: collectBalances(),
      api_key: $("api_key").value,
      cash_source: cashSel.value,
      amadeus_id: $("amadeus_id").value, amadeus_secret: $("amadeus_secret").value,
    }};
    try {{
      const res = await fetch("/api/search", {{
        method: "POST", headers: {{"Content-Type": "application/json"}},
        body: JSON.stringify(body),
      }});
      const data = await res.json();
      if (!res.ok) {{ showError(data.error || "Search failed."); return; }}
      render(data);
    }} catch (e) {{
      showError("Could not reach the local server: " + e.message);
    }} finally {{
      btn.disabled = false; btn.textContent = "Search flights";
    }}
  }}

  function showError(msg) {{
    const e = $("error"); e.textContent = msg; e.style.display = "block";
    $("results").style.display = "none";
    $("meta").textContent = ""; $("near").innerHTML = "";
  }}

  function render(data) {{
    const tbody = $("results").querySelector("tbody");
    tbody.innerHTML = "";
    if (!data.results.length) {{
      $("results").style.display = "none";
      $("meta").textContent = "No affordable options found for these balances and filters.";
    }} else {{
      for (const r of data.results) {{
        const tr = document.createElement("tr");
        const transferTag = r.via_transfer ? ' <span class="tag">transfer</span>' : '';
        const cppMark = r.cpp_is_live ? '<span class="tag live">live</span>' : '';
        const cppCell = (r.cpp != null) ? `${{r.cpp.toFixed(1)}}¢ ${{cppMark}}` : '—';
        const cashCell = (r.cash_usd != null) ? `$${{fmt(Math.round(r.cash_usd))}}` : '—';
        tr.innerHTML =
          `<td>${{r.route}}</td><td>${{r.date}}</td><td>${{r.airline}}</td><td>${{r.cabin}}</td>` +
          `<td class="num pts">${{fmt(r.points)}}</td><td class="num">${{cppCell}}</td>` +
          `<td>${{r.pay_with}}${{transferTag}}</td>` +
          `<td class="num">$${{r.taxes.toFixed(2)}}</td><td class="num">${{cashCell}}</td>` +
          `<td class="num">${{r.seats}}</td>`;
        tbody.appendChild(tr);
      }}
      $("results").style.display = "table";
      $("meta").textContent =
        `${{data.affordable_count}} affordable option(s) · ${{data.sources_label}} · ` +
        `¢/pt from ${{data.cash_label}}.`;
      if (data.cash_note) $("meta").textContent += ` (${{data.cash_note}})`;
    }}
    const near = $("near");
    if (data.near_misses && data.near_misses.length) {{
      near.innerHTML = "<h3>Close calls (not quite affordable)</h3><ul>" +
        data.near_misses.map(n =>
          `<li>${{n.route}} ${{n.date}} — ${{n.airline}} ${{n.cabin}}: ` +
          `${{fmt(n.award_miles)}} ${{n.program}}, about ${{fmt(n.short)}} points short</li>`
        ).join("") + "</ul>";
    }} else {{ near.innerHTML = ""; }}
  }}

  $("go").addEventListener("click", search);
  document.addEventListener("keydown", e => {{ if (e.key === "Enter" && e.target.tagName === "INPUT") search(); }});
</script>
</body>
</html>
"""


if __name__ == "__main__":
    raise SystemExit(main())
