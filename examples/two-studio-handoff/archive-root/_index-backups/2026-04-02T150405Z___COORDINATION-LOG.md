# Coordination log

Append-only. Add new lines at the bottom. Do not edit or delete a prior line.

Line form: `timestamp | actor | action | verification | summary`

timestamp is ISO-8601 with a zone. actor is `ENV:agent`. action is `HANDOFF`, `OFFLOAD`, or `NOTE`. verification is `verified` or `unverified`.

- 2026-04-02T14:50:00+00:00 | STUDIO-A:editor | OFFLOAD | verified | Staged drop 001 of north-water into packages/STUDIO-A-north-water-001 (manifest 4/4 OK).
