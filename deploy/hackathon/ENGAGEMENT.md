# Engagement and recognition

The client Momentum and coach Leadership views recognize useful activity
without rewarding purchases or health outcomes. There are no cash rewards,
paid ranking boosts, or automatic notifications.

## Client week (UTC)

- Ten points for each distinct check-in day, capped at three days per week.
- Fifteen points for each completed chess practice, capped at two per week.
- Re-editing the same practice does not create another event.
- Weekly badges reflect the current week. Goals reset without a penalty.
- Guided practice appears as a goal only when a practice is available or the
  client has already completed one this week.

The community board is optional. Members choose an alias and may opt out at
any time. It shows only aliases and capped weekly points, never check-in
values, diagnoses, notes, payment activity, or raw account IDs. It is hidden
until at least five active, non-test clients have opted in. Test accounts
never appear. Clients can read the board without joining it.

## Coach leadership

The coach view shows distinct clients reviewed, completed chess-practice
reviews, and answered session enquiries for the current UTC week. Milestones
are private to the coach. Coaches are not publicly ranked by client health
outcomes, revenue, or message volume.

## Data lifecycle

Only actor, client subject, source identifier, kind, and timestamp are kept
for chess recognition events. No practice text or wellness values are copied
into recognition tables. Deleting a chess game removes its recognition events.
Deleting a client account removes the client's preferences and all recognition
events about that client. Deleted check-ins no longer count toward scores.
