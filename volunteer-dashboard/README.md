# Volunteer health dashboard for Church Community Builder (CCB)

Tracks **new**, **existing** and **departing** volunteers from your CCB serving teams, and
measures the church's **volunteer engagement rate** against a healthy target of **40%**.
Comes with an [onboarding plan](ONBOARDING_PLAN.md) for reaching that target. The plan is
also shown in the dashboard's *Onboarding plan* tab.

What the dashboard shows:

- **Engagement rate** (active volunteers ÷ active attenders), with a Healthy / Building /
  Needs attention status, a meter toward 40% and a 12-month trend.
- **New, existing and departing** volunteers for the last 30 days, 90 days or 12 months, as
  of any date in your history.
- **90-day retention** of new volunteers, and **churn** for the period.
- **Path to the target**: the gap in people, and how many new volunteers a month it takes to
  close it in 6, 12 or 18 months, after allowing for departures and early dropouts.
- **New and departing volunteers by month.**
- **A serving teams table**: active, new, left team (including moves) and stopped serving.
- **People lists** to act on (new volunteers to follow up, departing volunteers to call),
  searchable and downloadable as CSV.

## How it works with CCB

CCB keeps track of who is on a team now, but not who used to be. A scheduled **sync**
(`python -m volunteers.sync`) reads your serving-team rosters through the CCB API and stores
a dated snapshot in a local SQLite database. The dashboard compares snapshots:

| Status | Definition |
|---|---|
| **New** | On a serving team now, and first served within the period. The first-serve date is the earlier of CCB's *date added* to the group and the first snapshot that saw them, so people who joined before you installed this still count correctly. |
| **Existing** | On a serving team now, and first served before the period. |
| **Departing** | On a serving team at the start of the period or at some point during it, and on none now. Moving from one team to another is not counted as departing. |

The sync only **reads** from CCB. It never changes anything there.

## Setup

### 1. Create a CCB API user

A CCB admin goes to **Settings → API**, creates an API user, and gives it these services:

- `group_profiles`
- `group_participants`
- `individual_profiles` (only if the denominator is counted from CCB; see below)

### 2. Configure

```bash
cd volunteer-dashboard
pip install -r ../requirements.txt     # just PyYAML
cp config.example.yaml config.yaml
```

Edit `config.yaml`:

- `ccb.subdomain`: the part before `.ccbchurch.com`.
- Credentials: set `CCB_API_USERNAME` and `CCB_API_PASSWORD` in the environment (better), or
  fill them in. `config.yaml` is git-ignored.
- `serving_teams`: which groups are serving teams, chosen by `group_types`, `departments`
  and/or `group_ids`, with `exclude_group_ids` to leave some out.
- `active_attenders`: the denominator. The usual choice is `source: manual` with your average
  weekly adult and student attendance. The alternative is `source: ccb_individuals` to count
  active CCB profiles, optionally only some `membership_types`.

Check what the sync would pick up:

```bash
python -m volunteers.sync --dry-run
```

### 3. Sync on a schedule

```bash
python -m volunteers.sync        # stores today's snapshot
```

Run it weekly, or daily. For example, with cron every Monday at 5:15:

```
15 5 * * 1  cd /path/to/volunteer-dashboard && /usr/bin/python3 -m volunteers.sync >> sync.log 2>&1
```

New and existing counts are right from the first sync. Departures and churn need history,
so they become accurate once the sync has covered a full period, e.g. after 30 days for the
30-day view. The dashboard says so while history is partial.

### 4. Open the dashboard

```bash
python -m volunteers.web          # http://127.0.0.1:8050
```

## Try it with demo data first

```bash
cd volunteer-dashboard
python -m volunteers.sync --demo                  # writes data/demo.db (made-up people)
python -m volunteers.web --db data/demo.db --church "Demo Church"
```

## Privacy and security

The database and the people lists contain volunteers' names, emails and phone numbers.

- The server listens on `127.0.0.1` only by default.
- It refuses `--host 0.0.0.0` unless `DASHBOARD_PASSWORD` is set (HTTP Basic auth). Only do
  that behind HTTPS. Better still, put it behind your church's single sign-on.
- `config.yaml` and `data/` are git-ignored. Keep the database on a staff machine or server,
  not on a shared drive.

## Notes and limits

- **Which CCB API:** this uses the CCB API v1 (`https://<subdomain>.ccbchurch.com/api.php`, XML, an
  API user's username and password), which a church admin can set up alone. Pushpay's newer ChMS API v2
  (`api.ccbchurch.com`, OAuth 2.0) is aimed at vendors: Pushpay's docs say you must become a partner and
  register an OAuth app, then a Master Administrator authorizes it. Supporting v2 would mean a new client
  for `ccb.py`; the snapshots, metrics and dashboard would not change.
- It was built
  against that API's documented services and tested with recorded sample responses, **not
  against a live CCB account**. Run `--dry-run` first and check that the team and people
  counts match what you see in CCB.
- Serving is modeled as membership of a serving *group*. If your church schedules
  volunteers only through CCB's scheduling module, without putting them in team groups,
  add them to team groups (recommended in Phase 0 of the plan), or extend `ccb.py`.
- CCB rate limits are respected (`Retry-After` on 429, and a pause when
  `X-RateLimit-Remaining` runs low). A sync makes about one call per serving team, plus one per page of groups.

## Tests

```bash
python -m pytest volunteer-dashboard/tests
```

## Files

| Path | What it is |
|---|---|
| `volunteers/ccb.py` | CCB API client, XML parsing, serving-team selection, snapshot |
| `volunteers/store.py` | SQLite snapshot history |
| `volunteers/metrics.py` | New / existing / departing, engagement, retention, churn, goal pace |
| `volunteers/sync.py` | The sync command (`--dry-run`, `--demo`) |
| `volunteers/web.py`, `volunteers/static/index.html` | The dashboard server and page |
| `volunteers/demo.py` | Made-up demo data |
| `ONBOARDING_PLAN.md` | The plan to reach 40% |
