# Handoff

From: <ENV>:<agent>
To: <ENV>
Workstream: <workstream-slug>
Drop: <id>
Packed: <YYYY-MM-DDThh:mm:ss+00:00>

Verify this folder after copy:

    python scripts/verify_handoff.py <this-folder>

On Windows PowerShell 5.1 or 7:

    powershell -File scripts/Verify-Handoff.ps1 -PackageDir <this-folder>

Accept the copy only when the summary is `N/N OK` and the exit code is 0.
Do not overwrite files in this folder. A later refresh uses a new directory and a new dated workstream name.
