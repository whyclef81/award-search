"""Tests for the ChMS API v2 client, against responses shaped like Pushpay's OpenAPI definitions."""
import json
import os
import stat
import sys
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from volunteers.ccb import CCBError, take_snapshot
from volunteers.ccb_v2 import (ACCEPT, CCBv2Client, Response, TokenStore, authorize_url,
                               exchange_code, parse_member)

GROUPS = [
    {"id": 10, "name": "Greeters", "inactive": False,
     "group_type": {"id": 2, "name": "Serving Team"}, "department": {"id": 7, "name": "Guest Services"}},
    {"id": 11, "name": "Men's Bible Study", "inactive": False, "group_type": {"id": 3, "name": "Small Group"}},
]


def member(pid, status="MEMBER", added="2024-03-10T09:15:00-06:00", **ind):
    return {"group_id": 10, "individual_id": pid, "status": status, "is_main_leader": status == "MAIN_LEADER",
            "date_added": added,
            "individual": {"id": pid, "name": f"Person {pid}", "first_name": "Person", "last_name": str(pid),
                           "email": f"p{pid}@example.org", "phone": {"mobile": "555-0100", "home": "555-0199"},
                           "preferred_number": "HOME", **ind}}


class FakeCCB:
    """Plays api.ccbchurch.com: token endpoint plus a few GET routes."""

    def __init__(self, routes, access="tok-1", refresh="ref-1"):
        self.routes = routes
        self.valid_access = access
        self.valid_refresh = refresh
        self.calls = []
        self.n = 1

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, headers, body))
        u = urlparse(url)
        if u.path == "/oauth/token":
            form = {k: v[0] for k, v in parse_qs(body.decode()).items()}
            assert headers["Accept"] == ACCEPT
            if form["grant_type"] == "refresh_token" and form["refresh_token"] != self.valid_refresh:
                return Response(401, {}, json.dumps({"error": "invalid_grant"}).encode())
            self.n += 1
            self.valid_access, self.valid_refresh = f"tok-{self.n}", f"ref-{self.n}"
            return Response(200, {}, json.dumps({"access_token": self.valid_access, "token_type": "bearer",
                                                 "expires_in": 7200, "scope": "read:groups",
                                                 "refresh_token": self.valid_refresh}).encode())
        assert headers["Accept"] == ACCEPT
        if headers["Authorization"] != f"Bearer {self.valid_access}":
            return Response(401, {}, b"{}")
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        items, extra = self.routes[u.path](q)
        page, per = int(q.get("page", 1)), int(q.get("per_page", 25))
        pages = max(1, -(-len(items) // per))
        chunk = items[(page - 1) * per: page * per]
        return Response(200, {"x-total-pages": str(pages), "x-page": str(page), **extra},
                        json.dumps(chunk).encode())


def store_with(tmp_path, access="tok-1", refresh="ref-1", expires_in=7200):
    s = TokenStore(tmp_path / "data" / "ccb_token.json")
    s.save({"access_token": access, "refresh_token": refresh, "expires_in": expires_in})
    return s


def client(fake, store, **kw):
    return CCBv2Client("cid", "secret", store, transport=fake, sleep=lambda s: None, **kw)


def test_token_file_is_private(tmp_path):
    s = store_with(tmp_path)
    assert stat.S_IMODE(os.stat(s.path).st_mode) == 0o600
    assert s.load()["refresh_token"] == "ref-1"


def test_snapshot_from_v2_filters_statuses_and_pages(tmp_path):
    members = [member(i) for i in range(1, 121)]
    members += [member(500, "INVITED"), member(501, "REQUESTING"), member(502, "COACH"),
                member(503, "MAIN_LEADER", added=None)]
    fake = FakeCCB({
        "/groups": lambda q: (GROUPS, {}),
        "/groups/10/members": lambda q: (members, {}),
    })
    snap = take_snapshot(client(fake, store_with(tmp_path)),
                         {"serving_teams": {"group_types": ["Serving Team"]}}, today=date(2026, 12, 1))
    roster = snap.rosters["10"]
    ids = {p.individual_id for p in roster}
    assert len(roster) == 121 and "503" in ids and not ids & {"500", "501", "502"}
    p1 = next(p for p in roster if p.individual_id == "1")
    assert p1.date_added == date(2024, 3, 10) and p1.phone == "555-0199" and p1.email == "p1@example.org"
    assert [t.department for t in snap.teams] == ["Guest Services"]
    member_calls = [c for c in fake.calls if "/members" in c[1]]
    assert len(member_calls) == 2  # 124 rows at 100 a page
    assert parse_qs(urlparse(member_calls[0][1]).query)["status"] == ["all"]


def test_expired_token_refreshes_and_saves_rotated_pair(tmp_path):
    store = store_with(tmp_path, expires_in=0)
    fake = FakeCCB({"/groups": lambda q: (GROUPS, {})})
    c = client(fake, store)
    assert len(c.groups()) == 2
    saved = store.load()
    assert saved["access_token"] == "tok-2" and saved["refresh_token"] == "ref-2"
    assert fake.calls[0][1].endswith("/oauth/token")


def test_401_triggers_one_refresh_then_retries(tmp_path):
    fake = FakeCCB({"/groups": lambda q: (GROUPS, {})}, access="someone-else")
    c = client(fake, store_with(tmp_path))
    assert len(c.groups()) == 2
    assert [urlparse(x[1]).path for x in fake.calls] == ["/groups", "/oauth/token", "/groups"]


def test_revoked_refresh_token_explains_reauthorization(tmp_path):
    fake = FakeCCB({"/groups": lambda q: (GROUPS, {})}, refresh="other")
    c = client(fake, store_with(tmp_path, expires_in=0))
    with pytest.raises(CCBError, match="ccb_auth"):
        c.groups()


def test_429_waits_for_retry_after(tmp_path):
    waits, state = [], {"n": 0}

    def groups(q):
        state["n"] += 1
        return GROUPS, {}

    fake = FakeCCB({"/groups": groups})
    inner = fake.__call__

    def limited(method, url, headers, body):
        if "/groups" in url and state.get("limited") is None:
            state["limited"] = True
            return Response(429, {"retry-after": "5"}, b'{"error":"Rate limit exceeded","retry_after":5}')
        return inner(method, url, headers, body)

    c = CCBv2Client("cid", "secret", store_with(tmp_path), transport=limited, sleep=waits.append)
    assert len(c.groups()) == 2 and waits == [5.0]


def test_count_attenders_by_membership_type(tmp_path):
    people = [{"id": i, "active": True, "membership_type_id": 1 if i < 30 else 2} for i in range(50)]
    fake = FakeCCB({"/individuals": lambda q: (people, {})})
    c = client(fake, store_with(tmp_path))
    assert c.count_attenders({}) == 50
    assert c.count_attenders({"membership_type_ids": [1]}) == 30


def test_missing_authorization_is_a_clear_error(tmp_path):
    with pytest.raises(CCBError, match="ccb_auth"):
        CCBv2Client("cid", "secret", TokenStore(tmp_path / "none.json"), transport=FakeCCB({}))


def test_authorize_url_and_code_exchange(tmp_path):
    url = authorize_url("cid", "http://localhost:8765/oauth/callback", "st8", "mychurch")
    q = parse_qs(urlparse(url).query)
    assert url.startswith("https://oauth.ccbchurch.com/oauth/authorize?")
    assert q["response_type"] == ["code"] and q["subdomain"] == ["mychurch"] and q["state"] == ["st8"]
    fake = FakeCCB({})
    store = TokenStore(tmp_path / "t.json")
    exchange_code(fake, "cid", "secret", "the-code", "http://localhost:8765/oauth/callback", store)
    form = parse_qs(fake.calls[0][3].decode())
    assert form["grant_type"] == ["authorization_code"] and form["code"] == ["the-code"]
    assert store.load()["access_token"] == "tok-2"


def test_parse_member_without_individual_block():
    p = parse_member({"individual_id": 9, "status": "LEADER", "date_added": None})
    assert p.individual_id == "9" and p.status == "LEADER" and p.date_added is None


def _free_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.mark.parametrize("good_state", [True, False])
def test_ccb_auth_callback_flow(tmp_path, monkeypatch, good_state):
    import threading
    import time
    import urllib.request

    from volunteers import ccb_auth

    fake = FakeCCB({})
    monkeypatch.setattr(ccb_auth, "http_transport", lambda: fake)
    port = _free_port()
    redirect = f"http://127.0.0.1:{port}/oauth/callback"
    cfg = {"ccb": {"client_id": "cid", "client_secret": "secret", "subdomain": "mychurch",
                   "redirect_uri": redirect, "token_file": str(tmp_path / "tok.json")}}
    seen = {}
    monkeypatch.setattr(ccb_auth, "authorize_url",
                        lambda cid, r, state, sub: seen.setdefault("state", state) and "https://example.invalid")
    result = {}
    t = threading.Thread(target=lambda: result.setdefault("rc", ccb_auth.run(cfg, open_browser=False, timeout=10)))
    t.start()
    for _ in range(50):
        if "state" in seen:
            break
        time.sleep(0.05)
    state = seen["state"] if good_state else "forged"
    for _ in range(50):
        try:
            body = urllib.request.urlopen(f"{redirect}?code=abc&state={state}", timeout=5).read().decode()
            break
        except OSError:
            time.sleep(0.05)
    t.join(10)
    if good_state:
        assert result["rc"] == 0 and "Connected to CCB" in body
        assert TokenStore(tmp_path / "tok.json").load()["access_token"] == "tok-2"
    else:
        assert result["rc"] == 1 and "failed" in body
        assert not fake.calls and not (tmp_path / "tok.json").exists()
