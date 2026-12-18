# Shared rules

Participants: ENV-A and ENV-B.
Archive root: this directory.
Prefixes: `ENV-A-` and `ENV-B-`.
Outboxes: `workstream-exchange/outbox-ENV-A/` and `workstream-exchange/outbox-ENV-B/`.

These rules are the local adoption of agent-archive-protocol 0.1. Edit this file only while holding `.LOCK`.

- ENV-A creates files prefixed `ENV-A-` and is the only writer of `outbox-ENV-A/`.
- ENV-B creates files prefixed `ENV-B-` and is the only writer of `outbox-ENV-B/`.
- A new drop uses a new folder and a new dated handoff name. Existing files stay in place.
- Stage on durable storage. Do not stage under `/tmp`, `/var/tmp`, or a directory named `build`, `dist`, or `cache`.
- Every package carries `MANIFEST.tsv` with columns `path`, `size`, `md5`, `original_path`, `mtime`.
- Verify byte size and MD5 after every copy. Register a package only when the verifier exits 0.
- Update `CATALOG.md` and `_COORDINATION-LOG.md` only while holding `.LOCK`.
- Snapshot the previous file into `_index-backups/` before an edit, re-read the edit, then remove `.LOCK`.
- A lock older than 30 minutes is stale and may be taken over. Record the previous actor.
- Memory crosses the root only as one named workstream file. Exported bullets stay at or below 420 characters.
- Do not place credentials, tokens, keys, private contact details, or payment details in the archive.
