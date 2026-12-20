"""Pull today's serving-team rosters from CCB and store a snapshot.

    python -m volunteers.sync                 # uses config.yaml
    python -m volunteers.sync --dry-run       # fetch and report, store nothing
    python -m volunteers.sync --demo          # fill the database with made-up demo data

Schedule it weekly (or daily), e.g. with cron:
    15 5 * * 1  cd /path/to/volunteer-dashboard && python -m volunteers.sync
"""
from __future__ import annotations

import argparse
import sys
from datetime import date

from .ccb import CCBClient, CCBError, take_snapshot
from .ccb_v2 import CCBv2Client, TokenStore
from .config import ConfigError, load_config
from .demo import build_demo
from .store import Store


def make_client(ccb: dict):
    """CCB API v1 (API user) or v2 (OAuth), per ccb.api_version in config.yaml."""
    if int(ccb.get("api_version", 1)) == 2:
        return CCBv2Client(ccb["client_id"], ccb["client_secret"], TokenStore(ccb["token_file"]))
    return CCBClient(ccb["subdomain"], ccb["username"], ccb["password"])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--db", help="override the database path")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--demo", action="store_true", help="write made-up demo data instead of calling CCB")
    args = ap.parse_args(argv)

    if args.demo:
        db = args.db or "data/demo.db"
        store = Store(db)
        store.db.executescript("DELETE FROM assignments; DELETE FROM snapshots; DELETE FROM people; DELETE FROM teams;")
        build_demo(store, end=date.today())
        print(f"Demo data written to {db} ({len(store.snapshot_dates())} weekly snapshots)")
        return 0

    try:
        cfg = load_config(args.config)
        ccb = cfg["ccb"]
        client = make_client(ccb)
        snap = take_snapshot(client, cfg)
    except (ConfigError, CCBError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    people = {p.individual_id for r in snap.rosters.values() for p in r}
    print(f"{len(snap.teams)} serving teams, {len(people)} volunteers"
          + (f", {snap.active_attenders} active attenders" if snap.active_attenders else ""))
    if args.dry_run:
        for t in snap.teams:
            print(f"  {t.group_id:>6}  {t.name}  ({len(snap.rosters.get(t.group_id, []))})")
        return 0
    store = Store(args.db or cfg["database"])
    store.save(snap)
    print(f"Snapshot for {snap.taken_on} saved to {store.path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
