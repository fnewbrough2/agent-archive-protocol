# Two-studio handoff

A sanitized walkthrough of agent-archive-protocol 0.1.

`STUDIO-A` finishes picture lock on the short film **North Water** and hands the package to `STUDIO-B`. A week later `STUDIO-A` refreshes the same workstream with grade pass 2. The first files stay in place. The refresh is a new package directory and a new dated memory file.

Both sides are fictional. No credentials, contact details, or payment details appear in the drop.

## What happened

1. `STUDIO-A:editor` staged drop 001 on durable storage at `/archives/STUDIO-A/projects/north-water/staging/drop-001/` and packed it (`4` payload files, adjacent `.md5` sidecars).
2. The package was copied to `packages/STUDIO-A-north-water-001/`. That is an `OFFLOAD`.
3. The workstream file was copied, byte for byte, into `workstream-exchange/outbox-STUDIO-A/`. That is a `HANDOFF`.
4. `STUDIO-B:producer` verified the package, linted the bullets, and imported 5 new facts (`added 5, skipped 0, conflicts 0`). That is a `NOTE`.
5. On 2026-04-09 `STUDIO-A` packed drop 002 (`3` payload files) into `packages/STUDIO-A-north-water-002/` and added `north-water__STUDIO-A-editor__2026-04-09.md` beside the April 2 file.
6. `STUDIO-B` took the refresh: the picture-lock bullet matched and was skipped, the color-grade bullet was new, and the master file name conflicted. The newer name won (`added 1, skipped 1, conflicts 1`).

## Layout

```text
archive-root/
  _SHARED-RULES.md
  CATALOG.md
  _COORDINATION-LOG.md
  _index-backups/                 snapshots taken before each index edit
  packages/
    STUDIO-A-north-water-001/     picture lock (manifest 4/4)
    STUDIO-A-north-water-002/     grade pass 2 (manifest 3/3)
  workstream-exchange/
    outbox-STUDIO-A/              both dated handoff files, neither overwritten
    outbox-STUDIO-B/              empty of returns; STUDIO-B has not shipped a reply
```

`_index-backups/` holds the catalog and the log as they were before each append. Every backup is a byte prefix of the current file.

## Verify the packages

From the repository root:

```bash
python scripts/verify_handoff.py examples/two-studio-handoff/archive-root/packages/STUDIO-A-north-water-001
python scripts/verify_handoff.py examples/two-studio-handoff/archive-root/packages/STUDIO-A-north-water-002
```

Expected summaries: `4/4 OK` and `3/3 OK`, both with exit code 0.

On Windows the same folders can be checked with `scripts/Verify-Handoff.ps1`.
