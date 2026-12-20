import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from volunteers.ccb import (CCBClient, CCBError, Participant, Snapshot, Team,
                            select_serving_teams, take_snapshot)
from volunteers.metrics import summarize
from volunteers.store import Store
from volunteers.web import people_csv, render_markdown

GROUPS_XML = b"""<?xml version="1.0"?>
<ccb_api><request/><response><service>group_profiles</service>
<groups count="3">
 <group id="10"><name>Greeters</name><group_type id="2">Serving Team</group_type><department id="1">Guest Services</department><inactive>false</inactive></group>
 <group id="11"><name>Men's Bible Study</name><group_type id="3">Small Group</group_type><department id="4">Groups</department><inactive>false</inactive></group>
 <group id="12"><name>Old Choir</name><group_type id="2">Serving Team</group_type><department/><inactive>true</inactive></group>
</groups></response></ccb_api>"""

PARTICIPANTS_XML = b"""<?xml version="1.0"?>
<ccb_api><request/><response><service>group_participants</service>
<groups><group id="10"><participants count="3">
 <participant id="1"><name>Ann Lee</name><email>ann@example.org</email><status id="1">Leader</status><date_added>2024-03-01 10:00:00</date_added></participant>
 <participant id="2"><name>Bo Ray</name><email>bo@example.org</email><status id="2">Member</status><date_joined>2026-11-30</date_joined></participant>
 <participant id="3"><name>Cy Fox</name><status id="4">Invited</status></participant>
</participants></group></groups></response></ccb_api>"""

ERROR_XML = b"""<?xml version="1.0"?><ccb_api><request/><response>
<errors><error number="002" type="Service Permission">Service not permitted</error></errors></response></ccb_api>"""


def fake_client(responses):
    calls = []

    def fetch(srv, params):
        calls.append((srv, params))
        return responses[srv]

    return CCBClient("demo", "user", "pw", fetcher=fetch), calls


def test_select_serving_teams_by_type_skips_inactive():
    client, _ = fake_client({"group_profiles": GROUPS_XML})
    teams = select_serving_teams(client.groups(), {"group_types": ["serving team"]})
    assert [t.group_id for t in teams] == ["10"]


def test_select_requires_some_rule():
    with pytest.raises(CCBError):
        select_serving_teams([Team("1", "x")], {})


def test_snapshot_parses_participants_and_ignores_statuses():
    client, calls = fake_client({"group_profiles": GROUPS_XML, "group_participants": PARTICIPANTS_XML})
    cfg = {"serving_teams": {"group_ids": ["10"]}, "ignore_participant_statuses": ["Invited"],
           "active_attenders": {"source": "manual", "value": 100}}
    snap = take_snapshot(client, cfg, today=date(2026, 12, 1))
    roster = snap.rosters["10"]
    assert [p.individual_id for p in roster] == ["1", "2"]
    assert roster[0].date_added == date(2024, 3, 1)
    assert snap.active_attenders == 100
    assert roster[1].date_added == date(2026, 11, 30)  # read from date_joined
    assert ("group_participants", {"page": "1", "per_page": "100", "id": "10"}) in calls


def test_participants_are_paged():
    page = b"<ccb_api><response><groups><group id='10'><participants>%s</participants></group></groups></response></ccb_api>"
    first = page % b"".join(b"<participant id='%d'><name>P%d</name></participant>" % (i, i) for i in range(100))
    second = page % b"<participant id='100'><name>P100</name></participant>"
    pages = {"1": first, "2": second}
    client = CCBClient("demo", "u", "p", fetcher=lambda srv, params: pages[params["page"]])
    assert len(client.participants("10")) == 101


def test_ccb_errors_raise():
    client, _ = fake_client({"group_profiles": ERROR_XML})
    with pytest.raises(CCBError, match="not permitted"):
        client.groups()


def _snap(day, members, attenders=10):
    teams = [Team("A", "Alpha"), Team("B", "Beta")]
    rosters = {"A": [], "B": []}
    for pid, groups, added in members:
        for g in groups:
            rosters[g].append(Participant(pid, f"Person {pid}", f"{pid}@x.org", "", "Member", added))
    return Snapshot(day, teams, rosters, attenders)


def test_new_existing_departing():
    s = Store(":memory:")
    old = date(2025, 1, 1)
    s.save(_snap(date(2026, 1, 1), [("1", "A", old), ("2", "A", old), ("3", "B", old)]))
    # Mid-period: 2 moves to team B (not a departure); 4 joins and leaves within the period.
    s.save(_snap(date(2026, 1, 15), [("1", "A", old), ("2", "B", old), ("3", "B", old), ("4", "A", None)]))
    # End: 3 has left; 5 is new.
    s.save(_snap(date(2026, 1, 31), [("1", "A", old), ("2", "B", old), ("5", "A", None)]))
    r = summarize(s, date(2026, 1, 31), period_days=30)
    c = r["counts"]
    assert (c["active"], c["new"], c["existing"]) == (3, 1, 2)
    assert {p["individual_id"] for p in r["people"]["departing"]} == {"3", "4"}
    assert r["engagement_rate"] == 0.3
    assert r["period_churn"] == round(1 / 3, 4)  # only 3 was serving at the start
    alpha = next(t for t in r["teams"] if t["name"] == "Alpha")
    assert alpha["left_team"] == 2 and alpha["left_serving"] == 1  # 2 moved, 4 stopped
    assert r["goal"]["gap"] == 1


def test_first_served_uses_ccb_date_added_before_first_sync():
    s = Store(":memory:")
    s.save(_snap(date(2026, 1, 31), [("1", "A", date(2026, 1, 20)), ("2", "A", date(2020, 1, 1))]))
    r = summarize(s, date(2026, 1, 31), period_days=30)
    assert [p["individual_id"] for p in r["people"]["new"]] == ["1"]
    assert r["history_complete"] is False


def test_people_csv_and_markdown():
    s = Store(":memory:")
    s.save(_snap(date(2026, 1, 31), [("1", "A", None)]))
    out = people_csv(summarize(s, date(2026, 1, 31)), "new")
    assert out.splitlines()[1].startswith("new,Person 1,1@x.org")
    html = render_markdown("# T\n\n- **a**\n  - b\n\n| x | y |\n|---|---|\n| 1 | <2> |\n")
    assert "<h1>T</h1>" in html and "<strong>a</strong>" in html and "<td>&lt;2&gt;</td>" in html
    assert "<ul><li><strong>a</strong><ul><li>b</li></ul></li></ul>" in html
