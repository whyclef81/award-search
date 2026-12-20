"""SQLite history of serving-team snapshots.

CCB reports who is on a team *now*; it does not keep a history of who left.
Each sync stores one snapshot, and comparing snapshots over time is what tells
new, continuing and departing volunteers apart. Run the sync on a schedule
(weekly is enough; daily is fine) so departures are caught close to when they
happen.
"""
from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

from .ccb import Snapshot

SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY,
    taken_on TEXT NOT NULL UNIQUE,
    active_attenders INTEGER
);
CREATE TABLE IF NOT EXISTS teams (
    group_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    department TEXT
);
CREATE TABLE IF NOT EXISTS people (
    individual_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT,
    phone TEXT,
    first_served TEXT
);
CREATE TABLE IF NOT EXISTS assignments (
    snapshot_id INTEGER NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
    individual_id TEXT NOT NULL,
    group_id TEXT NOT NULL,
    date_added TEXT,
    PRIMARY KEY (snapshot_id, individual_id, group_id)
);
CREATE INDEX IF NOT EXISTS idx_assign_person ON assignments(individual_id);
"""


class Store:
    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    def save(self, snap: Snapshot) -> int:
        """Store a snapshot, replacing any earlier one taken the same day."""
        day = snap.taken_on.isoformat()
        with self.db:
            self.db.execute("DELETE FROM snapshots WHERE taken_on = ?", (day,))
            cur = self.db.execute(
                "INSERT INTO snapshots (taken_on, active_attenders) VALUES (?, ?)",
                (day, snap.active_attenders),
            )
            sid = cur.lastrowid
            for t in snap.teams:
                self.db.execute(
                    "INSERT INTO teams (group_id, name, department) VALUES (?, ?, ?) "
                    "ON CONFLICT(group_id) DO UPDATE SET name=excluded.name, department=excluded.department",
                    (t.group_id, t.name, t.department),
                )
            for gid, roster in snap.rosters.items():
                for p in roster:
                    # First time serving: the earliest of CCB's "date added" and the
                    # first snapshot that saw them, so history before the first sync counts.
                    first = min(d for d in (p.date_added, snap.taken_on) if d).isoformat()
                    self.db.execute(
                        "INSERT INTO people (individual_id, name, email, phone, first_served) "
                        "VALUES (?, ?, ?, ?, ?) ON CONFLICT(individual_id) DO UPDATE SET "
                        "name=excluded.name, email=excluded.email, phone=excluded.phone, "
                        "first_served=MIN(COALESCE(people.first_served, excluded.first_served), excluded.first_served)",
                        (p.individual_id, p.name, p.email, p.phone, first),
                    )
                    self.db.execute(
                        "INSERT OR IGNORE INTO assignments (snapshot_id, individual_id, group_id, date_added) "
                        "VALUES (?, ?, ?, ?)",
                        (sid, p.individual_id, gid, p.date_added.isoformat() if p.date_added else None),
                    )
        return sid

    # Reads used by metrics -------------------------------------------------
    def snapshot_dates(self) -> list[date]:
        return [date.fromisoformat(r[0]) for r in self.db.execute("SELECT taken_on FROM snapshots ORDER BY taken_on")]

    def snapshot_on_or_before(self, day: date):
        return self.db.execute(
            "SELECT id, taken_on, active_attenders FROM snapshots WHERE taken_on <= ? ORDER BY taken_on DESC LIMIT 1",
            (day.isoformat(),),
        ).fetchone()

    def snapshots_between(self, start: date, end: date):
        """Snapshots with start <= taken_on <= end."""
        return self.db.execute(
            "SELECT id, taken_on FROM snapshots WHERE taken_on >= ? AND taken_on <= ? ORDER BY taken_on",
            (start.isoformat(), end.isoformat()),
        ).fetchall()

    def roster(self, snapshot_id: int) -> dict[str, set[str]]:
        """individual_id -> set of group_ids in one snapshot."""
        out: dict[str, set[str]] = {}
        for r in self.db.execute(
            "SELECT individual_id, group_id FROM assignments WHERE snapshot_id = ?", (snapshot_id,)
        ):
            out.setdefault(r[0], set()).add(r[1])
        return out

    def people(self) -> dict[str, sqlite3.Row]:
        return {r["individual_id"]: r for r in self.db.execute("SELECT * FROM people")}

    def teams(self) -> dict[str, sqlite3.Row]:
        return {r["group_id"]: r for r in self.db.execute("SELECT * FROM teams")}

    def latest_attenders(self, day: date) -> int | None:
        row = self.db.execute(
            "SELECT active_attenders FROM snapshots WHERE taken_on <= ? AND active_attenders IS NOT NULL "
            "ORDER BY taken_on DESC LIMIT 1",
            (day.isoformat(),),
        ).fetchone()
        return row[0] if row else None
