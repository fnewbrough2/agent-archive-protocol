# Handoff

From: STUDIO-A:editor
To: STUDIO-B
Workstream: north-water
Drop: 001
Packed: 2026-04-02T14:50:00+00:00

Picture-lock package for the short film North Water. Verify this folder after copy:

    python scripts/verify_handoff.py <this-folder>

A clean result is `4/4 OK` and exit code 0. The memory file in this folder is also copied into `workstream-exchange/outbox-STUDIO-A/`. Do not overwrite either copy. A later refresh uses a new dated file name.
