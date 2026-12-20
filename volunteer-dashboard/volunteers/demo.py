"""Made-up demo data, so the dashboard can be seen before connecting CCB.

Simulates a church of ~900 active attenders with 14 serving teams, taking a
weekly snapshot for the last 13 months. Every name is invented. The simulated
church sits around 28-30% engagement and loses about a third of its new
volunteers in their first 90 days, the pattern the onboarding plan targets.
"""
from __future__ import annotations

import random
from datetime import date, timedelta

from .ccb import Participant, Snapshot, Team
from .store import Store

TEAMS = [
    ("101", "Kids Ministry - Sunday", "Children"),
    ("102", "Nursery", "Children"),
    ("103", "Student Small Group Leaders", "Students"),
    ("104", "Greeters", "Guest Services"),
    ("105", "Ushers", "Guest Services"),
    ("106", "Parking Team", "Guest Services"),
    ("107", "Cafe & Hospitality", "Guest Services"),
    ("108", "Worship Band", "Worship Arts"),
    ("109", "Production & Tech", "Worship Arts"),
    ("110", "Prayer Team", "Care"),
    ("111", "Meals Ministry", "Care"),
    ("112", "Food Pantry", "Outreach"),
    ("113", "Small Group Hosts", "Groups"),
    ("114", "Setup & Teardown", "Facilities"),
]
WEIGHTS = [14, 6, 6, 9, 6, 6, 7, 5, 6, 4, 4, 7, 8, 6]

FIRST = ["Ava", "Ben", "Carla", "Dev", "Elena", "Femi", "Grace", "Hector", "Ines", "Jamal", "Kira",
         "Luis", "Maya", "Nate", "Olu", "Priya", "Quinn", "Rosa", "Sam", "Tara", "Uche", "Vera",
         "Wes", "Ximena", "Yusuf", "Zoe", "Abby", "Caleb", "Dana", "Eli", "Faith", "Gabe", "Hana",
         "Isaac", "Joy", "Kofi", "Lena", "Micah", "Nora", "Owen", "Paige", "Reuben", "Selah", "Tomas"]
LAST = ["Abara", "Bennett", "Castillo", "Dunmore", "Eriksen", "Fairley", "Gutierrez", "Haddad",
        "Ilunga", "Jansen", "Kowalski", "Lindqvist", "Mbeki", "Nakamura", "Okafor", "Pereira",
        "Quist", "Ramsey", "Sato", "Tran", "Underwood", "Vasquez", "Whitfield", "Xu", "Yoder", "Zamora"]


def build_demo(store: Store, end: date | None = None, weeks: int = 56, seed: int = 7) -> None:
    rng = random.Random(seed)
    end = end or date.today()
    start = end - timedelta(weeks=weeks)
    teams = [Team(gid, name, "Serving Team", dept) for gid, name, dept in TEAMS]

    next_id = [5000]
    people: dict[str, dict] = {}

    def new_person(joined: date, fragile: bool) -> str:
        next_id[0] += 1
        pid = str(next_id[0])
        first, last = rng.choice(FIRST), rng.choice(LAST)
        k = rng.choices(range(len(TEAMS)), weights=WEIGHTS)[0]
        groups = {TEAMS[k][0]}
        if rng.random() < 0.18:
            groups.add(TEAMS[rng.randrange(len(TEAMS))][0])
        if rng.random() < 0.04:
            groups.add(TEAMS[rng.randrange(len(TEAMS))][0])
        people[pid] = {
            "name": f"{first} {last}",
            "email": f"{first.lower()}.{last.lower()}{pid[-2:]}@example.org",
            "phone": f"555-01{rng.randrange(10, 99)}",
            "joined": joined, "groups": groups, "fragile": fragile, "active": True,
        }
        return pid

    # Existing volunteers before the window: joined 6 months to 8 years ago.
    for _ in range(246):
        new_person(start - timedelta(days=rng.randrange(180, 2900)), fragile=False)

    attenders = 880
    day = start
    while day <= end:
        # Recruiting: seasonal (fall launch, new year push) plus noise.
        month = day.month
        base = {1: 6, 2: 4, 3: 4, 4: 3, 5: 3, 6: 2, 7: 2, 8: 5, 9: 7, 10: 4, 11: 3, 12: 2}[month]
        for _ in range(max(0, int(rng.gauss(base, 1.4)))):
            new_person(day - timedelta(days=rng.randrange(0, 6)), fragile=rng.random() < 0.38)

        for p in people.values():
            if not p["active"]:
                continue
            tenure = (day - p["joined"]).days
            # Fragile new volunteers drop out in their first ~3 months;
            # established ones churn slowly (~3% a month).
            weekly_risk = 0.05 if (p["fragile"] and 14 < tenure < 110) else 0.0068
            if day.month in (6, 7):
                weekly_risk *= 1.4  # summer slide
            if rng.random() < weekly_risk:
                p["active"] = False
            elif rng.random() < 0.004:
                # Team switch: stays a volunteer, changes team.
                p["groups"] = {TEAMS[rng.randrange(len(TEAMS))][0]}

        attenders += rng.choice([-3, -1, 0, 1, 2, 3, 4])
        rosters: dict[str, list[Participant]] = {t.group_id: [] for t in teams}
        for pid, p in people.items():
            if not p["active"] or p["joined"] > day:
                continue
            for g in p["groups"]:
                rosters[g].append(Participant(pid, p["name"], p["email"], p["phone"], "Member", p["joined"]))
        store.save(Snapshot(taken_on=day, teams=teams, rosters=rosters, active_attenders=attenders))
        day += timedelta(days=7)
    # Make sure the final snapshot lands exactly on `end`.
    if store.snapshot_dates()[-1] != end:
        last = store.snapshot_on_or_before(end)
        store.db.execute("UPDATE snapshots SET taken_on = ? WHERE id = ?", (end.isoformat(), last["id"]))
        store.db.commit()
