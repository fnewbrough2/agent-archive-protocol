# Shared rules

Participants: STUDIO-A and STUDIO-B.
Archive root: this directory.
Prefixes: `STUDIO-A-` and `STUDIO-B-`.
Outboxes: `workstream-exchange/outbox-STUDIO-A/` and `workstream-exchange/outbox-STUDIO-B/`.

These two environments follow agent-archive-protocol 0.1.

- Only STUDIO-A creates files whose names start with `STUDIO-A-`, and only STUDIO-A writes `outbox-STUDIO-A/`.
- Only STUDIO-B creates files whose names start with `STUDIO-B-`, and only STUDIO-B writes `outbox-STUDIO-B/`.
- A new drop uses a new folder and a new dated handoff name. Existing files stay in place.
- Stage on durable storage. Do not stage under `/tmp`, `/var/tmp`, or a directory named `build`, `dist`, or `cache`.
- Every package carries `MANIFEST.tsv`. Verify byte size and MD5 after every copy.
- Update `CATALOG.md` and `_COORDINATION-LOG.md` only while holding `.LOCK`.
- Snapshot the previous file into `_index-backups/` before an edit, re-read the edit, then remove `.LOCK`.
- A lock older than 30 minutes is stale and may be taken over.
- Memory crosses the root only as one named workstream file. Exported bullets stay at or below 420 characters.
- Do not place credentials, tokens, keys, private contact details, or payment details in the archive.
