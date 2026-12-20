"""Authorize this dashboard to read a church's CCB data (ChMS API v2, System Auth).

Run once, by (or next to) a CCB Master Administrator:

    python -m volunteers.ccb_auth

It opens the CCB approval page in the browser, waits for CCB to send the
browser back to this computer, exchanges the one-time code for tokens and
saves them to the token file named in config.yaml. The sync keeps them fresh
from then on.

The redirect URI in config.yaml must match the one registered with Pushpay
for your OAuth application character for character (for example
``http://localhost:8765/oauth/callback``).
"""
from __future__ import annotations

import argparse
import html
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

from .ccb import CCBError
from .ccb_v2 import TokenStore, authorize_url, exchange_code, http_transport, new_state
from .config import ConfigError, load_config


def _page(title: str, text: str) -> bytes:
    return (f"<!DOCTYPE html><meta charset='utf-8'><title>{html.escape(title)}</title>"
            f"<body style='font:16px system-ui;max-width:36em;margin:4em auto'>"
            f"<h1 style='font-size:22px'>{html.escape(title)}</h1><p>{html.escape(text)}</p>").encode()


def run(cfg: dict, open_browser: bool = True, timeout: float = 600.0) -> int:
    ccb = cfg["ccb"]
    redirect = ccb.get("redirect_uri") or "http://localhost:8765/oauth/callback"
    target = urlparse(redirect)
    if target.scheme != "http" or target.hostname not in {"localhost", "127.0.0.1"}:
        print(f"error: redirect_uri must be a local http://localhost address for this command, not {redirect}")
        return 1
    state = new_state()
    store = TokenStore(ccb["token_file"])
    url = authorize_url(ccb["client_id"], redirect, state, ccb.get("subdomain", ""))
    result: dict = {}

    class Callback(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def do_GET(self) -> None:
            u = urlparse(self.path)
            if u.path != target.path:
                self.send_response(404)
                self.end_headers()
                return
            q = parse_qs(u.query)
            if q.get("state", [""])[0] != state:
                body, result["error"] = _page("Authorization failed", "The response did not match this request. Run the command again."), "state mismatch"
            elif "code" not in q:
                reason = q.get("error_description", q.get("error", ["no code returned"]))[0]
                body, result["error"] = _page("Authorization was not completed", reason), reason
            else:
                try:
                    exchange_code(http_transport(), ccb["client_id"], ccb["client_secret"],
                                  q["code"][0], redirect, store)
                    body, result["ok"] = _page("Connected to CCB", "You can close this tab. The volunteer dashboard can now sync."), True
                except CCBError as exc:
                    body, result["error"] = _page("Authorization failed", str(exc)), str(exc)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            threading.Thread(target=self.server.shutdown, daemon=True).start()

    server = HTTPServer((target.hostname, target.port or 80), Callback)
    print("Open this address and approve the volunteer dashboard in CCB:\n")
    print(f"  {url}\n")
    print(f"Waiting for CCB to return to {redirect} …")
    if open_browser:
        threading.Timer(0.5, webbrowser.open, args=(url,)).start()
    timer = threading.Timer(timeout, server.shutdown)
    timer.start()
    try:
        server.serve_forever()
    finally:
        timer.cancel()
        server.server_close()
    if result.get("ok"):
        print(f"Connected. Tokens saved to {store.path} (keep this file private).")
        return 0
    print(f"error: {result.get('error', 'timed out waiting for the approval')}", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--no-browser", action="store_true", help="print the address instead of opening it")
    args = ap.parse_args(argv)
    try:
        cfg = load_config(args.config)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if int(cfg["ccb"].get("api_version", 1)) != 2:
        print("error: set ccb.api_version: 2 in config.yaml to use OAuth", file=sys.stderr)
        return 1
    if not cfg["ccb"].get("client_id") or not cfg["ccb"].get("client_secret"):
        print("error: set CCB_CLIENT_ID and CCB_CLIENT_SECRET (or ccb.client_id / client_secret)", file=sys.stderr)
        return 1
    return run(cfg, open_browser=not args.no_browser)


if __name__ == "__main__":
    raise SystemExit(main())
