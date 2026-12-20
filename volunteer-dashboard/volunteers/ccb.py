"""Client for the Church Community Builder (CCB) API.

CCB's API is XML over HTTPS at ``https://<subdomain>.ccbchurch.com/api.php``,
authenticated with HTTP Basic auth using an *API user* (created by a CCB admin
under Settings -> API). Each call names a service with ``srv=``.

Services used here (the API user must be granted each of them):

* ``group_profiles``      list groups, to find your serving teams
* ``group_participants``  current members of one group, with date added
* ``individual_profiles`` (optional) count active people for the denominator

This is CCB API v1. For Pushpay's OAuth-based ChMS API v2 see ``ccb_v2.py``;
both produce the same ``Snapshot``.

CCB models volunteer teams as *groups*. Which groups count as serving teams is
set in config: by explicit group ids, by group type (e.g. "Serving Team"), or
by department (e.g. "Volunteers").

Only the standard library is used. Rate limits are respected: CCB answers 429
with ``Retry-After`` when the per-minute limit is hit, and reports
``X-RateLimit-Remaining`` on every response.
"""
from __future__ import annotations

import base64
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Callable, Iterable, Iterator


class CCBError(RuntimeError):
    """An error returned by CCB or the transport."""


@dataclass
class Team:
    group_id: str
    name: str
    group_type: str = ""
    department: str = ""
    inactive: bool = False


@dataclass
class Participant:
    individual_id: str
    name: str
    email: str = ""
    phone: str = ""
    status: str = ""
    date_added: date | None = None


@dataclass
class Snapshot:
    """Everything one sync pulls: serving teams and who is on each."""

    taken_on: date
    teams: list[Team]
    rosters: dict[str, list[Participant]] = field(default_factory=dict)
    active_attenders: int | None = None


# --- XML helpers -------------------------------------------------------------

def _text(el: ET.Element | None, tag: str, default: str = "") -> str:
    if el is None:
        return default
    child = el.find(tag)
    if child is None or child.text is None:
        return default
    return child.text.strip()


def _parse_date(value: str) -> date | None:
    value = (value or "").strip()
    if not value:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(value[:19], fmt).date()
        except ValueError:
            continue
    return None


def _truthy(value: str) -> bool:
    return value.strip().lower() in {"true", "1", "yes"}


def check_errors(root: ET.Element) -> None:
    errors = root.find("./response/errors")
    if errors is not None and len(errors):
        msgs = [f"{e.get('number', '?')}: {(e.text or '').strip()}" for e in errors]
        raise CCBError("CCB returned errors: " + "; ".join(msgs))


def parse_groups(root: ET.Element) -> list[Team]:
    teams = []
    for g in root.iter("group"):
        gid = g.get("id")
        if not gid:
            continue
        teams.append(
            Team(
                group_id=gid,
                name=_text(g, "name"),
                group_type=_text(g, "group_type"),
                department=_text(g, "department"),
                inactive=_truthy(_text(g, "inactive", "false")),
            )
        )
    return teams


def parse_participants(root: ET.Element) -> list[Participant]:
    people = []
    for p in root.iter("participant"):
        pid = p.get("id")
        if not pid:
            continue
        name = _text(p, "name") or " ".join(
            x for x in (_text(p, "first_name"), _text(p, "last_name")) if x
        )
        phone = _text(p, "phone") or _text(p, "mobile_phone")
        people.append(
            Participant(
                individual_id=pid,
                name=name,
                email=_text(p, "email"),
                phone=phone,
                status=_text(p, "status"),
                # CCB's docs name the join date "date_joined"; older responses
                # and other services use "date_added" or "created".
                date_added=_parse_date(
                    _text(p, "date_joined") or _text(p, "date_added") or _text(p, "created")
                ),
            )
        )
    return people


def count_active_individuals(root: ET.Element, membership_types: set[str]) -> int:
    n = 0
    for ind in root.iter("individual"):
        if _truthy(_text(ind, "inactive", "false")):
            continue
        if membership_types and _text(ind, "membership_type") not in membership_types:
            continue
        n += 1
    return n


# --- client ------------------------------------------------------------------

Fetcher = Callable[[str, dict[str, str]], bytes]


class CCBClient:
    def __init__(
        self,
        subdomain: str,
        username: str,
        password: str,
        *,
        fetcher: Fetcher | None = None,
        timeout: float = 60.0,
        max_retries: int = 4,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not subdomain or not username or not password:
            raise CCBError("CCB subdomain, API username and password are all required")
        self.base_url = f"https://{subdomain}.ccbchurch.com/api.php"
        token = base64.b64encode(f"{username}:{password}".encode()).decode()
        self._auth = f"Basic {token}"
        self._timeout = timeout
        self._max_retries = max_retries
        self._sleep = sleep
        self._fetch = fetcher or self._http_fetch

    # Transport ------------------------------------------------------------
    def _http_fetch(self, srv: str, params: dict[str, str]) -> bytes:
        query = urllib.parse.urlencode({"srv": srv, **params})
        req = urllib.request.Request(
            f"{self.base_url}?{query}",
            headers={"Authorization": self._auth, "Accept": "application/xml"},
        )
        for attempt in range(self._max_retries + 1):
            try:
                with urllib.request.urlopen(req, timeout=self._timeout) as resp:
                    body = resp.read()
                    remaining = resp.headers.get("X-RateLimit-Remaining")
                    if remaining is not None and remaining.isdigit() and int(remaining) <= 1:
                        reset = resp.headers.get("X-RateLimit-Reset")
                        wait = max(1.0, float(reset) - time.time()) if reset and reset.isdigit() else 5.0
                        self._sleep(min(wait, 60.0))
                    return body
            except urllib.error.HTTPError as exc:
                if exc.code == 429 and attempt < self._max_retries:
                    retry_after = exc.headers.get("Retry-After", "")
                    self._sleep(float(retry_after) if retry_after.isdigit() else 2 ** attempt * 5)
                    continue
                if exc.code == 401:
                    raise CCBError("CCB rejected the API credentials (401)") from exc
                raise CCBError(f"CCB HTTP {exc.code} for srv={srv}") from exc
            except urllib.error.URLError as exc:
                if attempt < self._max_retries:
                    self._sleep(2 ** attempt)
                    continue
                raise CCBError(f"Could not reach CCB: {exc.reason}") from exc
        raise CCBError(f"CCB rate limit: gave up on srv={srv}")

    def call(self, srv: str, **params: str) -> ET.Element:
        raw = self._fetch(srv, {k: str(v) for k, v in params.items()})
        try:
            root = ET.fromstring(raw)
        except ET.ParseError as exc:
            raise CCBError(f"CCB returned non-XML for srv={srv}") from exc
        check_errors(root)
        return root

    def _paged(self, srv: str, item_tag: str, per_page: int = 100, **params: str) -> Iterator[ET.Element]:
        page = 1
        while True:
            root = self.call(srv, page=str(page), per_page=str(per_page), **params)
            yield root
            if sum(1 for _ in root.iter(item_tag)) < per_page:
                return
            page += 1

    # Services -------------------------------------------------------------
    def groups(self) -> list[Team]:
        teams: list[Team] = []
        for root in self._paged("group_profiles", "group", include_participants="false"):
            teams.extend(parse_groups(root))
        return teams

    def participants(self, group_id: str) -> list[Participant]:
        people: list[Participant] = []
        for root in self._paged("group_participants", "participant", id=group_id):
            people.extend(parse_participants(root))
        return people

    def active_individuals(self, membership_types: Iterable[str] = ()) -> int:
        wanted = set(membership_types)
        return sum(
            count_active_individuals(root, wanted)
            for root in self._paged("individual_profiles", "individual", per_page=500)
        )

    def count_attenders(self, denom_cfg: dict) -> int:
        """Active people for the engagement-rate denominator (v1: by membership type name)."""
        return self.active_individuals(denom_cfg.get("membership_types", []) or [])


# --- selection & sync --------------------------------------------------------

def select_serving_teams(teams: Iterable[Team], selection: dict) -> list[Team]:
    """Pick the serving teams from all groups, per the config's ``serving_teams``."""
    ids = {str(x) for x in selection.get("group_ids", []) or []}
    types = {t.lower() for t in selection.get("group_types", []) or []}
    depts = {d.lower() for d in selection.get("departments", []) or []}
    exclude = {str(x) for x in selection.get("exclude_group_ids", []) or []}
    if not (ids or types or depts):
        raise CCBError(
            "config serving_teams must list group_ids, group_types or departments"
        )
    picked = []
    for t in teams:
        if t.inactive or t.group_id in exclude:
            continue
        if t.group_id in ids or t.group_type.lower() in types or t.department.lower() in depts:
            picked.append(t)
    return picked


def take_snapshot(client, config: dict, today: date | None = None) -> Snapshot:
    """Pull serving teams and rosters. ``client`` is a CCBClient (API v1) or CCBv2Client."""
    teams = select_serving_teams(client.groups(), config.get("serving_teams", {}))
    # Statuses to leave out, e.g. "Invited" or "Requesting to join"; leaders count by default.
    skip_statuses = {s.lower() for s in config.get("ignore_participant_statuses", []) or []}
    rosters = {}
    for t in teams:
        rosters[t.group_id] = [
            p for p in client.participants(t.group_id) if p.status.lower() not in skip_statuses
        ]

    denom_cfg = config.get("active_attenders", {}) or {}
    attenders = None
    if denom_cfg.get("source") == "ccb_individuals":
        attenders = client.count_attenders(denom_cfg)
    elif denom_cfg.get("value"):
        attenders = int(denom_cfg["value"])
    return Snapshot(taken_on=today or date.today(), teams=teams, rosters=rosters, active_attenders=attenders)
