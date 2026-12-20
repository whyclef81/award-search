"""The dashboard: a small local web server (standard library only).

    python -m volunteers.web                       # config.yaml's database
    python -m volunteers.web --db data/demo.db     # e.g. the demo data
    python -m volunteers.web --port 9000 --no-browser

It listens on 127.0.0.1 only, because the pages show volunteers' names, emails
and phone numbers. To serve it to other staff, put it behind your church's
login (a reverse proxy with SSO), or at minimum set DASHBOARD_PASSWORD and use
--host 0.0.0.0 behind HTTPS.
"""
from __future__ import annotations

import argparse
import base64
import csv
import hmac
import html
import io
import json
import os
import re
import threading
import webbrowser
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .config import ConfigError, load_config
from .metrics import DEFAULT_TARGET, monthly_trend, summarize
from .store import Store

HERE = Path(__file__).parent
PLAN_PATH = HERE.parent / "ONBOARDING_PLAN.md"
_STATE: dict = {"store": None, "target": DEFAULT_TARGET, "church": "", "lock": threading.Lock()}


# --- a small Markdown renderer for the onboarding plan ----------------------

def _inline(text: str) -> str:
    t = html.escape(text, quote=False)
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"(?<!\*)\*(?!\s)(.+?)(?<!\s)\*(?!\*)", r"<em>\1</em>", t)
    t = re.sub(r"`(.+?)`", r"<code>\1</code>", t)
    return t


def render_markdown(md: str) -> str:
    out: list[str] = []
    lines = md.splitlines()
    i = 0
    para: list[str] = []

    def flush_para() -> None:
        if para:
            out.append("<p>" + _inline(" ".join(para)) + "</p>")
            para.clear()

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            flush_para()
            i += 1
            continue
        m = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if m:
            flush_para()
            level = len(m.group(1))
            out.append(f"<h{level}>{_inline(m.group(2))}</h{level}>")
            i += 1
            continue
        if stripped.startswith("|"):
            flush_para()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            head, body = rows[0], [r for r in rows[1:] if not all(re.fullmatch(r":?-{3,}:?", c) for c in r)]
            out.append('<div class="table-wrap"><table><thead><tr>'
                       + "".join(f"<th>{_inline(c)}</th>" for c in head) + "</tr></thead><tbody>"
                       + "".join("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>" for r in body)
                       + "</tbody></table></div>")
            continue
        if re.match(r"^(\d+\.|-)\s", stripped):
            flush_para()
            # A list, possibly with one level of nesting (indented items).
            html_list: list[str] = []
            stack: list[tuple[int, str]] = []
            while i < len(lines) and lines[i].strip():
                raw = lines[i]
                m2 = re.match(r"^(\s*)(\d+\.|-)\s+(.*)$", raw)
                if not m2:
                    # Continuation line of the previous item.
                    html_list[-1] = html_list[-1][:-5] + " " + _inline(raw.strip()) + "</li>"
                    i += 1
                    continue
                indent = len(m2.group(1))
                tag = "ol" if m2.group(2)[0].isdigit() else "ul"
                if not stack or indent > stack[-1][0]:
                    html_list.append(f"<{tag}>")
                    stack.append((indent, tag))
                while stack and indent < stack[-1][0]:
                    html_list.append(f"</{stack.pop()[1]}>")
                html_list.append(f"<li>{_inline(m2.group(3))}</li>")
                i += 1
            while stack:
                html_list.append(f"</{stack.pop()[1]}>")
            # Put nested lists inside the preceding <li>.
            joined = "".join(html_list)
            joined = re.sub(r"</li>(<[ou]l>)", r"\1", joined)
            joined = re.sub(r"(</[ou]l>)(?=<li>|</[ou]l>)", r"\1</li>", joined)
            out.append(joined)
            continue
        para.append(stripped)
        i += 1
    flush_para()
    return "\n".join(out)


# --- request handling ---------------------------------------------------------

def _period(qs: dict) -> int:
    try:
        return max(7, min(365, int(qs.get("period", ["30"])[0])))
    except ValueError:
        return 30


def _as_of(qs: dict) -> date | None:
    v = qs.get("as_of", [""])[0]
    try:
        return date.fromisoformat(v) if v else None
    except ValueError:
        return None


def people_csv(summary: dict, status: str) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["status", "name", "email", "phone", "teams", "first_served", "last_seen"])
    groups = ["new", "existing", "departing"] if status == "all" else [status]
    for g in groups:
        for p in summary.get("people", {}).get(g, []):
            w.writerow([p["status"], p["name"], p["email"], p["phone"], "; ".join(p["teams"]),
                        p["first_served"], p["last_seen"]])
    return buf.getvalue()


class Handler(BaseHTTPRequestHandler):
    server_version = "VolunteerDashboard/1.0"

    def log_message(self, fmt: str, *args) -> None:  # quieter console
        pass

    def _authorized(self) -> bool:
        pw = os.environ.get("DASHBOARD_PASSWORD")
        if not pw:
            return True
        header = self.headers.get("Authorization", "")
        if header.startswith("Basic "):
            try:
                _, _, given = base64.b64decode(header[6:]).decode().partition(":")
            except Exception:
                return False
            return hmac.compare_digest(given, pw)
        return False

    def _send(self, code: int, body: str | bytes, ctype: str, extra: dict | None = None) -> None:
        data = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if not self._authorized():
            self._send(401, "Login required", "text/plain", {"WWW-Authenticate": 'Basic realm="Volunteers"'})
            return
        url = urlparse(self.path)
        qs = parse_qs(url.query)
        store: Store = _STATE["store"]
        try:
            if url.path == "/":
                page = (HERE / "static" / "index.html").read_text()
                page = page.replace("{{CHURCH}}", html.escape(_STATE["church"] or "Volunteer health"))
                self._send(200, page, "text/html; charset=utf-8")
            elif url.path == "/api/summary":
                with _STATE["lock"]:
                    s = summarize(store, _as_of(qs), _period(qs), _STATE["target"])
                    if not s.get("empty"):
                        s["trend"] = monthly_trend(store, _as_of(qs))
                self._send(200, json.dumps(s), "application/json")
            elif url.path == "/api/people.csv":
                status = qs.get("status", ["all"])[0]
                if status not in {"all", "new", "existing", "departing"}:
                    status = "all"
                with _STATE["lock"]:
                    s = summarize(store, _as_of(qs), _period(qs), _STATE["target"])
                name = f"volunteers-{status}-{s.get('as_of', 'none')}.csv"
                self._send(200, people_csv(s, status), "text/csv; charset=utf-8",
                           {"Content-Disposition": f'attachment; filename="{name}"'})
            elif url.path == "/api/plan":
                md = PLAN_PATH.read_text() if PLAN_PATH.exists() else "# Onboarding plan not found"
                self._send(200, render_markdown(md), "text/html; charset=utf-8")
            else:
                self._send(404, "Not found", "text/plain")
        except Exception as exc:  # keep the server up; report the error
            self._send(500, json.dumps({"error": str(exc)}), "application/json")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Volunteer health dashboard for CCB")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--db", help="database path (default: from config.yaml)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8050)))
    ap.add_argument("--church", default="", help="name shown in the header")
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args(argv)

    db = args.db
    if os.path.exists(args.config):
        try:
            cfg = load_config(args.config)
            db = db or cfg["database"]
            _STATE["target"] = float(cfg.get("target", DEFAULT_TARGET))
            _STATE["church"] = args.church or cfg.get("church_name", "")
        except ConfigError as exc:
            print(f"error: {exc}")
            return 1
    if not db:
        print("No database: pass --db, or create config.yaml. For demo data run: python -m volunteers.sync --demo")
        return 1
    if not os.path.exists(db):
        print(f"{db} does not exist yet. Run `python -m volunteers.sync` (or `--demo`) first.")
        return 1
    _STATE["church"] = _STATE["church"] or args.church
    if args.host not in {"127.0.0.1", "localhost"} and not os.environ.get("DASHBOARD_PASSWORD"):
        print("Refusing to listen beyond localhost without DASHBOARD_PASSWORD set: the pages show personal details.")
        return 1
    _STATE["store"] = Store(db)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    url = f"http://{'127.0.0.1' if args.host == '0.0.0.0' else args.host}:{args.port}/"
    print(f"Volunteer dashboard on {url}  (Ctrl+C to stop)")
    if not args.no_browser:
        threading.Timer(0.6, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
