"""Volunteer metrics computed from stored snapshots.

Definitions (as of a day D, over a period of P days starting at S = D - P):

* **Active volunteer**  on at least one serving team in the latest snapshot on/before D.
* **New**               active, and first served after S.
* **Existing**          active, and first served on or before S.
* **Departing**         on a serving team at S or in any snapshot during the period,
                        and on no serving team at D. (Moving between teams is not leaving.)
* **Engagement rate**   active volunteers / active attenders. The church health
                        target is 40%.
* **Period churn**      departing people who were serving at S / volunteers serving at S.
* **90-day retention**  of people who first served 90-180 days before D, the share
                        still serving at D.
"""
from __future__ import annotations

import math
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta

from .store import Store

DEFAULT_TARGET = 0.40


@dataclass
class Window:
    as_of: date
    start: date
    active: dict[str, set[str]]
    previous: dict[str, set[str]]
    seen_in_window: dict[str, set[str]]
    last_seen: dict[str, str]
    history_complete: bool


def _window(store: Store, as_of: date, days: int) -> Window | None:
    cur = store.snapshot_on_or_before(as_of)
    if cur is None:
        return None
    start = as_of - timedelta(days=days)
    active = store.roster(cur["id"])
    prev_row = store.snapshot_on_or_before(start)
    previous = store.roster(prev_row["id"]) if prev_row else {}
    seen: dict[str, set[str]] = {k: set(v) for k, v in previous.items()}
    last_seen: dict[str, str] = {k: prev_row["taken_on"] for k in previous} if prev_row else {}
    for row in store.snapshots_between(start + timedelta(days=1), as_of):
        if row["id"] == cur["id"]:
            continue
        for pid, groups in store.roster(row["id"]).items():
            seen.setdefault(pid, set()).update(groups)
            last_seen[pid] = row["taken_on"]
    return Window(as_of, start, active, previous, seen, last_seen, prev_row is not None)


def _pct(num: float, den: float) -> float | None:
    return round(num / den, 4) if den else None


def summarize(store: Store, as_of: date | None = None, period_days: int = 30,
              target: float = DEFAULT_TARGET, include_people: bool = True) -> dict:
    dates = store.snapshot_dates()
    if not dates:
        return {"empty": True}
    as_of = as_of or dates[-1]
    w = _window(store, as_of, period_days)
    if w is None:
        return {"empty": True}
    people = store.people()
    teams = store.teams()

    def first_served(pid: str) -> date:
        fs = people[pid]["first_served"] if pid in people else None
        return date.fromisoformat(fs) if fs else as_of

    active_ids = set(w.active)
    new_ids = {p for p in active_ids if first_served(p) > w.start}
    existing_ids = active_ids - new_ids
    departing_ids = set(w.seen_in_window) - active_ids

    attenders = store.latest_attenders(as_of)
    engagement = _pct(len(active_ids), attenders or 0)
    churn = _pct(len(departing_ids & set(w.previous)), len(w.previous))

    # 90-day retention of new volunteers (cohort that started 90-180 days ago).
    lo, hi = as_of - timedelta(days=180), as_of - timedelta(days=90)
    cohort = {p for p in people if lo < first_served(p) <= hi}
    retention = _pct(len(cohort & active_ids), len(cohort))
    earliest = store.snapshot_dates()[0]

    multi = sum(1 for g in w.active.values() if len(g) >= 2)
    overloaded = sum(1 for g in w.active.values() if len(g) >= 3)

    # Per-team breakdown. "Left team" counts moves too, which is useful for leaders.
    team_rows = []
    for gid, t in teams.items():
        on_team = {p for p, g in w.active.items() if gid in g}
        was_on = {p for p, g in w.seen_in_window.items() if gid in g}
        if not on_team and not was_on:
            continue
        team_rows.append({
            "group_id": gid, "name": t["name"], "department": t["department"] or "",
            "active": len(on_team),
            "new": len(on_team & new_ids),
            "left_team": len(was_on - on_team),
            "left_serving": len((was_on - on_team) & departing_ids),
        })
    team_rows.sort(key=lambda r: (-r["active"], r["name"]))

    goal = goal_plan(len(active_ids), attenders, target, store, as_of, retention)

    out = {
        "empty": False,
        "as_of": as_of.isoformat(),
        "period_days": period_days,
        "period_start": w.start.isoformat(),
        "history_complete": w.history_complete,
        "first_snapshot": earliest.isoformat(),
        "last_snapshot": dates[-1].isoformat(),
        "counts": {
            "active": len(active_ids),
            "new": len(new_ids),
            "existing": len(existing_ids),
            "departing": len(departing_ids),
            "net_change": len(new_ids) - len(departing_ids),
            "serving_2plus_teams": multi,
            "serving_3plus_teams": overloaded,
        },
        "active_attenders": attenders,
        "engagement_rate": engagement,
        "target": target,
        "period_churn": churn,
        "retention_90d": retention,
        "retention_cohort_size": len(cohort),
        "retention_history_ok": earliest <= lo,
        "teams": team_rows,
        "goal": goal,
    }
    if include_people:
        def person(pid: str, groups: set[str], status: str) -> dict:
            row = people.get(pid)
            return {
                "individual_id": pid,
                "name": row["name"] if row else pid,
                "email": (row["email"] or "") if row else "",
                "phone": (row["phone"] or "") if row else "",
                "first_served": first_served(pid).isoformat(),
                "teams": sorted(teams[g]["name"] for g in groups if g in teams),
                "status": status,
                "last_seen": w.last_seen.get(pid, ""),
            }
        out["people"] = {
            "new": sorted((person(p, w.active[p], "new") for p in new_ids), key=lambda r: r["first_served"], reverse=True),
            "existing": sorted((person(p, w.active[p], "existing") for p in existing_ids), key=lambda r: r["name"]),
            "departing": sorted((person(p, w.seen_in_window[p], "departing") for p in departing_ids), key=lambda r: r["last_seen"], reverse=True),
        }
    return out


def _month_end(d: date) -> date:
    return d.replace(day=monthrange(d.year, d.month)[1])


def monthly_trend(store: Store, as_of: date | None = None, months: int = 12) -> list[dict]:
    """One point per calendar month (the last point is the as-of day)."""
    dates = store.snapshot_dates()
    if not dates:
        return []
    as_of = as_of or dates[-1]
    points = []
    y, m = as_of.year, as_of.month
    ends = []
    for _ in range(months):
        end = min(_month_end(date(y, m, 1)), as_of)
        ends.append(end)
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    for end in reversed(ends):
        if end < dates[0]:
            continue
        days = end.day if end != as_of else (end - end.replace(day=1)).days + 1
        s = summarize(store, end, period_days=days, include_people=False)
        if s.get("empty"):
            continue
        points.append({
            "month": end.strftime("%Y-%m"),
            "as_of": end.isoformat(),
            "active": s["counts"]["active"],
            "new": s["counts"]["new"],
            "departing": s["counts"]["departing"],
            "engagement_rate": s["engagement_rate"],
            "history_complete": s["history_complete"],
        })
    return points


def goal_plan(active: int, attenders: int | None, target: float, store: Store, as_of: date,
              retention: float | None = None) -> dict:
    """How far from the target, and the monthly recruiting pace that closes the gap.

    Recruits who drop out in their first 90 days don't close the gap, so the pace
    is divided by 90-day retention, and departures are split into new-volunteer
    dropouts and established volunteers leaving.
    """
    if not attenders:
        return {"available": False, "reason": "No active-attender count configured"}
    needed_total = math.ceil(target * attenders)
    gap = max(0, needed_total - active)
    # Average monthly departures over the last 3 months (falls back to fewer).
    trend = [p for p in monthly_trend_cheap(store, as_of)]
    departures = [p["departing"] for p in trend if p["history_complete"]]
    news = [p["new"] for p in trend if p["history_complete"]]
    avg_dep = sum(departures) / len(departures) if departures else 0.0
    avg_new = sum(news) / len(news) if news else 0.0
    keep = retention if retention else 0.8
    established_dep = max(0.0, avg_dep - avg_new * (1 - keep))
    net = avg_new - avg_dep
    months_at_current = math.ceil(gap / net) if gap and net > 0 else (0 if not gap else None)
    return {
        "available": True,
        "target_volunteers": needed_total,
        "gap": gap,
        "avg_monthly_new": round(avg_new, 1),
        "avg_monthly_departing": round(avg_dep, 1),
        "months_to_target_at_current_pace": months_at_current,
        "new_per_month_needed": {
            str(h): math.ceil((gap / h + established_dep) / keep) for h in (6, 12, 18)
        },
        "retention_assumed": round(keep, 2),
    }


def monthly_trend_cheap(store: Store, as_of: date, months: int = 3) -> list[dict]:
    """Last few *complete* 30-day windows, without recursion into goal_plan."""
    out = []
    for i in range(months):
        end = as_of - timedelta(days=30 * i)
        w = _window(store, end, 30)
        if w is None:
            break
        people = store.people()
        start = w.start
        new = sum(
            1 for p in w.active
            if p in people and people[p]["first_served"] and date.fromisoformat(people[p]["first_served"]) > start
        )
        out.append({"new": new, "departing": len(set(w.seen_in_window) - set(w.active)),
                    "history_complete": w.history_complete})
    return out
