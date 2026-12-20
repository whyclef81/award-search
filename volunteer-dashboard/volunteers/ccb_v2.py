"""Client for Pushpay's ChMS API v2 (CCB's JSON REST API, OAuth 2.0).

All calls go to ``https://api.ccbchurch.com`` with ``Authorization: Bearer
<access token>`` and ``Accept: application/vnd.ccbchurch.v2+json``.

Getting access (once per church):

1. Pushpay issues your OAuth application a client id and secret, after you
   request API access. Register a redirect URI such as
   ``http://localhost:8765/oauth/callback``.
2. A CCB Master Administrator (or someone who can edit system-wide settings)
   runs ``python -m volunteers.ccb_auth`` and approves the app in the browser
   (System Auth). That stores an access token and a refresh token.
3. From then on the sync refreshes tokens by itself. Access tokens last two
   hours. Refresh tokens are single use: every refresh returns a new pair and
   revokes the old one, so the new pair is saved before it is used.

Endpoints used (scope ``read:groups``, plus ``read:individuals`` only if the
denominator is counted from CCB):

* ``GET /groups``                 groups, with group type and department
* ``GET /groups/{id}/members``    participants, with status and date added
* ``GET /individuals``            active people, for the denominator

Lists are paged with ``page`` and ``per_page`` (25, 50, 75 or 100) and report
``X-Total-Pages``. Rate limits are per endpoint (1 request a second, bursts of
60, by default); ``retry-after`` is honoured on 429.
"""
from __future__ import annotations

import json
import os
import secrets
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Callable, Iterator

from .ccb import CCBError, Participant, Team

API_BASE = "https://api.ccbchurch.com"
AUTHORIZE_URL = "https://oauth.ccbchurch.com/oauth/authorize"
TOKEN_URL = f"{API_BASE}/oauth/token"
ACCEPT = "application/vnd.ccbchurch.v2+json"
SCOPES = "read:groups read:individuals"
PER_PAGE = 100

# Group statuses that mean someone is not (yet, or not directly) serving:
# invitations and join requests, and coaches/directors listed only because
# they oversee the group.
NOT_SERVING = {"INVITED", "REQUESTING", "COACH", "DIRECTOR"}


@dataclass
class Response:
    status: int
    headers: dict[str, str]
    body: bytes

    def json(self):
        try:
            return json.loads(self.body or b"null")
        except ValueError as exc:
            raise CCBError(f"CCB returned non-JSON (HTTP {self.status})") from exc


# (method, url, headers, body) -> Response
Transport = Callable[[str, str, dict[str, str], bytes | None], Response]


def http_transport(timeout: float = 60.0) -> Transport:
    def send(method: str, url: str, headers: dict[str, str], body: bytes | None) -> Response:
        req = urllib.request.Request(url, data=body, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return Response(resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read())
        except urllib.error.HTTPError as exc:
            return Response(exc.code, {k.lower(): v for k, v in (exc.headers or {}).items()}, exc.read() or b"")
        except urllib.error.URLError as exc:
            raise CCBError(f"Could not reach CCB: {exc.reason}") from exc
    return send


# --- tokens --------------------------------------------------------------------

class TokenStore:
    """The OAuth token pair, in a JSON file only the owner can read."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def load(self) -> dict | None:
        try:
            return json.loads(self.path.read_text())
        except FileNotFoundError:
            return None
        except ValueError as exc:
            raise CCBError(f"Token file {self.path} is unreadable; run the authorization again") from exc

    def save(self, token: dict) -> dict:
        """Save a token response from the token endpoint, atomically."""
        record = {
            "access_token": token["access_token"],
            "refresh_token": token["refresh_token"],
            "expires_at": time.time() + float(token.get("expires_in", 7200)),
            "scope": token.get("scope", ""),
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".token-")
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w") as fh:
                json.dump(record, fh)
            os.replace(tmp, self.path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
        return record


def _token_request(transport: Transport, client_id: str, client_secret: str, fields: dict) -> dict:
    body = urllib.parse.urlencode({**fields, "client_id": client_id, "client_secret": client_secret}).encode()
    resp = transport("POST", TOKEN_URL, {
        "Accept": ACCEPT,
        "Content-Type": "application/x-www-form-urlencoded",
    }, body)
    data = resp.json() if resp.body else {}
    if resp.status != 200 or not isinstance(data, dict) or "access_token" not in data:
        err = data.get("error", f"HTTP {resp.status}") if isinstance(data, dict) else f"HTTP {resp.status}"
        desc = data.get("error_description", "") if isinstance(data, dict) else ""
        hint = ""
        if err == "invalid_grant":
            hint = " The church admin needs to authorize the app again: run `python -m volunteers.ccb_auth`."
        raise CCBError(f"CCB token request failed: {err} {desc}".strip() + hint)
    return data


def authorize_url(client_id: str, redirect_uri: str, state: str, subdomain: str = "", scope: str = SCOPES) -> str:
    params = {"client_id": client_id, "response_type": "code", "redirect_uri": redirect_uri, "state": state}
    if subdomain:
        params["subdomain"] = subdomain
    if scope:
        params["scope"] = scope
    return f"{AUTHORIZE_URL}?{urllib.parse.urlencode(params)}"


def new_state() -> str:
    return secrets.token_urlsafe(24)


def exchange_code(transport: Transport, client_id: str, client_secret: str,
                  code: str, redirect_uri: str, store: TokenStore) -> dict:
    token = _token_request(transport, client_id, client_secret, {
        "grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri,
    })
    return store.save(token)


# --- parsing -------------------------------------------------------------------

def _date(value) -> date | None:
    if not value or not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None


def parse_group(g: dict) -> Team:
    return Team(
        group_id=str(g["id"]),
        name=g.get("name") or "",
        group_type=((g.get("group_type") or {}).get("name") or ""),
        department=((g.get("department") or {}).get("name") or ""),
        inactive=bool(g.get("inactive")),
    )


def parse_member(m: dict) -> Participant | None:
    ind = m.get("individual") or {}
    pid = ind.get("id") or m.get("individual_id")
    if not pid:
        return None
    phones = ind.get("phone") or {}
    preferred = ind.get("preferred_number")  # HOME, MOBILE, WORK or NONE
    phone = (phones.get(preferred.lower()) if isinstance(preferred, str) else None) \
        or phones.get("mobile") or phones.get("home") or phones.get("work") or ""
    name = ind.get("name") or " ".join(x for x in (ind.get("first_name"), ind.get("last_name")) if x)
    return Participant(
        individual_id=str(pid),
        name=name,
        email=ind.get("email") or "",
        phone=phone,
        status=m.get("status") or "",
        date_added=_date(m.get("date_added")),
    )


# --- client --------------------------------------------------------------------

class CCBv2Client:
    def __init__(
        self,
        client_id: str,
        client_secret: str,
        store: TokenStore,
        *,
        transport: Transport | None = None,
        max_retries: int = 5,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if not client_id or not client_secret:
            raise CCBError("CCB API v2 needs the OAuth client id and client secret Pushpay issued")
        self.client_id, self.client_secret = client_id, client_secret
        self.store = store
        self._send = transport or http_transport()
        self._max_retries = max_retries
        self._sleep = sleep
        self._clock = clock
        self._token = store.load()
        if not self._token:
            raise CCBError(
                f"No CCB authorization found at {store.path}. A CCB Master Administrator "
                "must approve the app first: run `python -m volunteers.ccb_auth`."
            )

    def _refresh(self) -> None:
        token = _token_request(self._send, self.client_id, self.client_secret, {
            "grant_type": "refresh_token", "refresh_token": self._token["refresh_token"],
        })
        # Refresh tokens rotate: save the new pair before anything uses it.
        self._token = self.store.save(token)

    def get(self, path: str, params: dict | None = None) -> Response:
        if self._token["expires_at"] - 60 <= self._clock():
            self._refresh()
        url = f"{API_BASE}{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params, doseq=True)
        refreshed = False
        for attempt in range(self._max_retries + 1):
            resp = self._send("GET", url, {
                "Authorization": f"Bearer {self._token['access_token']}",
                "Accept": ACCEPT,
            }, None)
            if resp.status == 401 and not refreshed:
                self._refresh()
                refreshed = True
                continue
            if resp.status == 429 and attempt < self._max_retries:
                ra = resp.headers.get("retry-after", "")
                self._sleep(float(ra) if ra.replace(".", "", 1).isdigit() else 2 ** attempt)
                continue
            if resp.status == 401:
                raise CCBError("CCB rejected the access token (401) even after a refresh")
            if resp.status == 403:
                raise CCBError(f"CCB refused {path} (403): check the app's scopes ({SCOPES})")
            if resp.status >= 400:
                raise CCBError(f"CCB HTTP {resp.status} for {path}")
            self._pace(resp.headers)
            return resp
        raise CCBError(f"CCB rate limit: gave up on {path}")

    def _pace(self, headers: dict[str, str]) -> None:
        """Wait for the window to refill before the burst allowance runs out."""
        remaining, reset = headers.get("x-ratelimit-remaining", ""), headers.get("x-ratelimit-reset", "")
        if remaining.isdigit() and int(remaining) <= 1 and reset.isdigit():
            self._sleep(min(60.0, max(1.0, int(reset) - self._clock())))

    def paged(self, path: str, params: dict | None = None) -> Iterator[dict]:
        page = 1
        while True:
            resp = self.get(path, {**(params or {}), "page": page, "per_page": PER_PAGE})
            items = resp.json() or []
            if not isinstance(items, list):
                raise CCBError(f"CCB returned an unexpected shape for {path}")
            yield from items
            total = resp.headers.get("x-total-pages", "")
            if (total.isdigit() and page >= int(total)) or (not total.isdigit() and len(items) < PER_PAGE) or not items:
                return
            page += 1

    # The same interface as the v1 CCBClient --------------------------------------
    def groups(self) -> list[Team]:
        return [parse_group(g) for g in self.paged("/groups", {"inactive_status": "active"})]

    def participants(self, group_id: str) -> list[Participant]:
        out = []
        for m in self.paged(f"/groups/{int(group_id)}/members", {"status": "all"}):
            p = parse_member(m)
            if p and p.status.upper() not in NOT_SERVING:
                out.append(p)
        return out

    def count_attenders(self, denom_cfg: dict) -> int:
        """Active people (not inactive, not deceased), optionally only some membership type ids."""
        wanted = {int(x) for x in denom_cfg.get("membership_type_ids", []) or []}
        return sum(
            1 for ind in self.paged("/individuals")
            if ind.get("active", True) and (not wanted or ind.get("membership_type_id") in wanted)
        )
