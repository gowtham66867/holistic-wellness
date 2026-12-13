# Coaching packs

Aayu's shared platform owns verified identity, client-to-coach assignments,
role checks, audit events, and account deletion. A coaching pack owns its
domain-specific evidence and workflow. Pack data must be private by default;
coach access requires an active assignment and explicit client sharing.

## Chess (implemented)

1. A student imports one PGN. `python-chess` checks that moves are legal and
   records the exact position before each move. No engine score is claimed.
2. The student shares the game with their assigned coach. They can revoke
   sharing or delete the game at any time.
3. The coach selects up to three moves and asks a question about each. The
   student's reasoning is captured before coach feedback is unlocked.
4. The coach adds feedback and a practice task. The student answers; the coach
   reviews the answer.
5. The student can import a follow-up game linked to the earlier one. The coach
   records a comparison backed by the two games.

The chess pack has separate tables and API routes. It does not reuse wellness
check-in or health consent data. Deleting a client account also deletes their
chess games and moments. Client and coach views are in the existing workspace.

## Next packs

Language: imported speech or writing, three teachable excerpts, a student's
explanation, coach corrections, a short rehearsal, and a follow-up sample.

Music: rehearsal recording, timestamped passages, performer intent, teacher
feedback, a targeted drill, and a second recording.

Career: mock interview recording, selected answers, candidate reasoning,
mentor feedback, a retry task, and a later comparison.

Each pack needs its own evidence parser and privacy review. Shared lifecycle
rules can be extracted once a second real pack proves which fields genuinely
belong in the common platform.
