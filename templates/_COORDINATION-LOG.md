# Coordination log

Append-only. Add new lines at the bottom. Do not edit or delete a prior line.

Line form: `timestamp | actor | action | verification | summary`

timestamp is ISO-8601 with a zone. actor is `ENV:agent`. action is `HANDOFF`, `OFFLOAD`, or `NOTE`. verification is `verified` or `unverified`.

Shape of one entry (replace the angle brackets, then append the line for real):

`- <YYYY-MM-DDThh:mm:ss+00:00> | ENV-A:archivist | HANDOFF | verified | <summary>`
