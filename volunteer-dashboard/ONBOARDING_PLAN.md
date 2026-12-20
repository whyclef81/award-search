# Volunteer onboarding plan: reaching 40% engagement

## The goal

**Volunteer engagement rate = active volunteers ÷ active attenders.** A healthy church sits
**above 40%**: four in ten people who call the church home are serving on a team. The
dashboard shows this number, its 12-month trend and the gap to 40%.

Three numbers move it:

| Lever | What it measures | Healthy target |
|---|---|---|
| **Intake** | New volunteers a month | Gap ÷ months + monthly departures (the dashboard's goal panel works this out) |
| **90-day retention** | New volunteers still serving 90 days after their first serve | **85% or more** |
| **Monthly churn** | Existing volunteers who stop serving each month | **3% or less** |

Most churches try to close the gap with recruiting alone. The numbers say otherwise. In
the demo data, a church at 32.5% with 898 attenders needs 360 volunteers, so it is 68
short and loses about 12 volunteers a month. Suppose it recruits 18 new volunteers a month
and established volunteers keep leaving at about 3% a month. If it keeps only 68% of new
volunteers past 90 days, as it does now, reaching 40% takes about **26 months**. If it keeps
85%, it takes about **12 months**, with the same recruiting effort. **Onboarding is the
lever with the biggest effect,** which is why it is the centre of this plan.

## Phase 0: Set up (weeks 1-2)

1. **Tidy CCB so the data is trustworthy.**
   - Give every serving team the same CCB group type (e.g. *Serving Team*), or put them all
     in one department. List any odd ones by group id in `config.yaml`.
   - Remove people who no longer serve from team rosters. The dashboard counts what is in
     CCB, so a stale roster hides departures.
   - Set a real denominator: average weekly adult and student attendance for the last 8
     weeks, or the count of active CCB profiles for the membership types you treat as
     "part of the church".
2. **Build the onboarding pipeline in CCB** as a *Process* named **Volunteer Onboarding**,
   with one queue for each step of the journey below. Each queue gets an owner and a due
   time, so nobody falls through.
3. **Name the owners.** One volunteer coordinator owns the whole pipeline. Each team leader
   owns their own team's step 4 onward.
4. **Run the first sync** and schedule it weekly. Write down the baseline: engagement rate,
   90-day retention, monthly churn.

## The new volunteer journey (every new volunteer, every time)

| Step | When | What happens | Owner | CCB queue |
|---|---|---|---|---|
| 1. Interest | Day 0 | Serve card, web form or Next Steps class. They say what they love doing and when they can serve | Coordinator | *Interested* |
| 2. Personal contact | **Within 48 hours** | A phone call or text from a real person, not an automated email. Ask about their story, gifts and schedule, and suggest two teams | Coordinator | *Contacted* |
| 3. Clearances | Week 1 | Background check and child-safety training for kids and students teams only. Everyone else skips this step | Coordinator | *Clearance* |
| 4. Shadow shift | Week 1-2 | They serve alongside an experienced buddy with no responsibility of their own. Afterwards, ask "Was this a fit?" | Team leader | *Shadow* |
| 5. Placed | Week 2-3 | Added to the CCB team group. The dashboard now counts them as **new** | Team leader | *Placed* |
| 6. First 30 days | Day 7, 14, 30 | They serve with the same buddy. The leader sends a thank-you after their first serve and calls at day 30 | Team leader | *30-day check-in* |
| 7. Day 60 | Day 60 | Public appreciation (a team huddle shout-out or a handwritten note), and they get the team's "why" story | Team leader | *60-day* |
| 8. Day 90 fit conversation | Day 90 | "Keep, switch or rest?" A switch to another team is a win: they stay a volunteer | Team leader | *90-day* |

**Why this works:** most new volunteers who quit leave in their first 90 days because
nobody followed up, they felt unprepared, or the team was a poor fit. The shadow shift, the
buddy and the day-90 conversation each target one of those reasons.

## Phase 1: Build the front door (months 1-3)

- **Make one clear ask.** Every Sunday, give one way to start serving (a card, a QR code or a
  text keyword) that feeds the *Interested* queue.
- **Run a monthly "Discover Serving" lunch** after the service: 45 minutes to cover the
  church's vision for serving, spiritual gifts and team tours, then sign up for a shadow shift
  on the spot.
- **Hold to the 48-hour rule.** Track it weekly. Interest that waits a week goes cold.
- **Start with entry-level roles.** Greeters, parking, cafe and setup need no special skill.
  Advertise these first.
- **Tell stories from the stage** once a month: one volunteer, two minutes, what serving
  changed for them.
- **Milestone:** 34% engagement, 75% 90-day retention, intake on the dashboard's 12-month
  pace.

## Phase 2: Keep the volunteers you have (months 4-6)

- **Serve twice a month, not every week.** Build rotations so nobody serves every week by
  default. Weekly serving causes burnout.
- **Cap people at two teams.** The dashboard counts people on 3 or more teams. Ask each of
  them which team to step back from, and invite someone new to fill the spot.
- **Keep the leader ratio:** one team leader or coach for every 8-10 volunteers. Recruit
  apprentice leaders from people who have served for 6 months or more.
- **Hold team huddles** for 10 minutes before every serve: a win, a prayer and the plan.
  This is where belonging happens.
- **Follow up on every departure within 7 days.** The dashboard's *Departing* list is a call
  list. Ask "What would have helped?", thank them, and offer a different team or a planned
  rest with a return date. Log the reasons and review them every quarter.
- **Milestone:** 36% engagement, 80% 90-day retention, monthly churn of 3% or less.

## Phase 3: Make serving the culture (months 7-12)

- **Run two recruiting pushes a year:** September (the fall launch) and January (the new
  year). Plan them so each brings in about two months' worth of intake.
- **Make "serve" part of membership.** Membership and Next Steps classes end with a shadow
  shift sign-up.
- **Offer family and student serving.** Some roles can be filled by a parent and teen
  together, which doubles reach and builds habits early.
- **Use small groups to serve together.** Each group takes one serve day a quarter, such as
  the food pantry or setup. It is a low-pressure first step that often turns into a regular
  role.
- **Hold an appreciation night every year,** and send a personal thank-you on each
  volunteer's anniversary.
- **Milestone:** 38% by month 9, **40% or more by month 12**, then holding there.

## Weekly and monthly rhythm with the dashboard

**Every Monday (15 minutes, coordinator):**
1. The *New* list. Has every new volunteer been through steps 6-8 on time?
2. The *Departing* list. Is a follow-up call scheduled for everyone on it?
3. The CCB *Interested* and *Contacted* queues. Was everyone contacted within 48 hours?

**Monthly (30 minutes, staff and team leaders):**
1. Engagement rate against the milestone for this phase.
2. The team table: which teams are shrinking (more *left* than *new*) and which are
   growing. Have the leaders of growing teams coach the leaders of shrinking ones.
3. Intake against the dashboard's "new per month needed" number. If it falls short, run a
   targeted ask for the teams with gaps.

**Quarterly:** check 90-day retention and churn against the targets, review the reasons
people gave for leaving, and adjust the journey.

## Scorecard

| Metric | Red | Amber | Green |
|---|---|---|---|
| Engagement rate | below 30% | 30-40% | **40% or more** |
| 90-day retention | below 70% | 70-85% | 85% or more |
| Monthly churn | above 5% | 3-5% | 3% or less |
| Contacted within 48 hours | below 70% | 70-90% | 90% or more |
| People on 3 or more teams | above 5% of volunteers | 2-5% | below 2% |
