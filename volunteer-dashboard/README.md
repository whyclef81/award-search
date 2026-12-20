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

### 1. Choose a CCB API and get access

The dashboard works with either of CCB's APIs. Set `ccb.api_version` in `config.yaml`.

| | API v1 (`api_version: 1`) | ChMS API v2 (`api_version: 2`) |
|---|---|---|
| What it is | XML at `https://<subdomain>.ccbchurch.com/api.php` | JSON REST at `https://api.ccbchurch.com`, OAuth 2.0 |
| Getting access | A church admin creates an API user | Request an OAuth app from Pushpay, then a CCB Master Administrator approves it once |
| Status | Pushpay keeps it for backward compatibility | Pushpay's recommended API for new integrations |
| Limits | 10,000 calls a day per API user | No daily cap; about 1 call a second per endpoint |

**API v1.** A CCB admin goes to **Settings → API**, creates an API user, and gives it these
services: `group_profiles`, `group_participants`, and `individual_profiles` (only if the
denominator is counted from CCB; see below).

**API v2.**
1. Request OAuth credentials from Pushpay with their
   [API access request form](https://vendor.ccbchurch.com/goto/forms/15/responses/new). Ask for
   the scopes `read:groups` and, if the denominator is counted from CCB, `read:individuals`.
   Register the redirect URI `http://localhost:8765/oauth/callback` (or your own; it must match
   `ccb.redirect_uri` exactly).
2. Set `CCB_CLIENT_ID` and `CCB_CLIENT_SECRET` in the environment (or `ccb.client_id` /
   `ccb.client_secret`).
3. On the computer that will run the sync, a CCB Master Administrator (or someone who can edit
   system-wide settings) runs:

   ```bash
   python -m volunteers.ccb_auth
   ```

   It opens CCB in the browser. They sign in and approve the dashboard, CCB sends the browser
   back to this computer, and the tokens are saved to `data/ccb_token.json` (readable only by
   you, git-ignored). This is a one-time step.

From then on the sync renews access by itself. Access tokens last 2 hours, and each refresh
token works once: the sync saves the new pair straight away. If the church removes its
approval, the sync stops with a message to run `ccb_auth` again. Don't run two syncs at the
same time with the same token file, because they would both try to use the same refresh token.

With API v2, people who are only invited to a team, asking to join it, or listed as the
team's coach or director are not counted as volunteers.

### 2. Configure

```bash
cd volunteer-dashboard
pip install -r ../requirements.txt     # just PyYAML
cp config.example.yaml config.yaml
```

Edit `config.yaml`:

- `ccb.api_version`: `1` or `2`, as above.
- `ccb.subdomain`: the part before `.ccbchurch.com`.
- Credentials: for v1 set `CCB_API_USERNAME` and `CCB_API_PASSWORD`, for v2 `CCB_CLIENT_ID`
  and `CCB_CLIENT_SECRET`, in the environment (better), or fill them in. `config.yaml` is
  git-ignored.
- `serving_teams`: which groups are serving teams, chosen by `group_types`, `departments`
  and/or `group_ids`, with `exclude_group_ids` to leave some out.
- `active_attenders`: the denominator. The usual choice is `source: manual` with your average
  weekly adult and student attendance. The alternative is `source: ccb_individuals` to count
  active CCB profiles, optionally only some membership types (`membership_types` by name for
  v1, `membership_type_ids` for v2).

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

- Both CCB clients were built from Pushpay's documentation (for v2, its OpenAPI definitions)
  and tested against sample responses written to match it, **not against a live CCB account**.
  Run `--dry-run` first and check that the team and people counts match what you see in CCB.
- Serving is modeled as membership of a serving *group*. If your church schedules
  volunteers only through CCB's scheduling module, without putting them in team groups,
  add them to team groups (recommended in Phase 0 of the plan), or extend `ccb.py`.
- CCB rate limits are respected (`Retry-After` on 429, and a pause when
  `X-RateLimit-Remaining` runs low). A sync makes about one call per serving team, plus one per
  page of groups.

## Tests

```bash
python -m pytest volunteer-dashboard/tests
```

## Files

| Path | What it is |
|---|---|
| `volunteers/ccb.py` | CCB API v1 client, XML parsing, serving-team selection, snapshot |
| `volunteers/ccb_v2.py` | ChMS API v2 client: OAuth tokens and refresh, groups, members |
| `volunteers/ccb_auth.py` | One-time approval of the app by a CCB admin (API v2) |
| `volunteers/store.py` | SQLite snapshot history |
| `volunteers/metrics.py` | New / existing / departing, engagement, retention, churn, goal pace |
| `volunteers/sync.py` | The sync command (`--dry-run`, `--demo`) |
| `volunteers/web.py`, `volunteers/static/index.html` | The dashboard server and page |
| `volunteers/demo.py` | Made-up demo data |
| `ONBOARDING_PLAN.md` | The plan to reach 40% |
