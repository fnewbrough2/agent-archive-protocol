# Handoff

From: STUDIO-A:editor
To: STUDIO-B
Workstream: north-water
Drop: 002
Packed: 2026-04-09T18:12:40+00:00

Grade pass 2 refresh for the short film North Water. The April 2 package stays where it is. Verify this folder after copy:

    python scripts/verify_handoff.py <this-folder>

A clean result is `3/3 OK` and exit code 0. The memory file in this folder is also copied into `workstream-exchange/outbox-STUDIO-A/` under a new date. Do not overwrite the 2026-04-02 handoff.
