# agent-archive-protocol

Version 0.1. A small, tool-agnostic protocol for two or more separate AI-agent environments that share a disk.

Use it when a personal environment and a work environment, or two independent agent teams, need to exchange work products and a scoped memory handoff. The protocol keeps their files from colliding, prevents silent overwrites, and makes a broken copy visible before anyone registers it.

The normative rules live in [PROTOCOL.md](PROTOCOL.md). Scoped memory handoffs live in [WORKSTREAM-EXCHANGE.md](WORKSTREAM-EXCHANGE.md).

`agent-archive-protocol` is part of **grok-kit**, an independent community utility suite for Grok Bot, alongside **botmove-export** and **memfix**. It is not affiliated with or endorsed by xAI.

## Quick start

Five steps: **pack, copy, verify, register, log.**

1. **Pack** on the sending side. Stage the drop in a durable folder whose name starts with that environment's prefix. Do not stage under `/tmp` or inside `build/`, `dist/`, or `cache/`.

   ```bash
   python scripts/pack_handoff.py /archives/ENV-A/staging/drop-001 \
     --write-md5 \
     --original-root /archives/ENV-A/staging/drop-001
   ```

2. **Copy** the staged folder into the single shared archive root, under a new prefixed directory. Copy the workstream file into that environment's outbox. Never overwrite a file that is already there. A refresh is a new folder and a new dated filename.

   ```text
   <archive-root>/packages/ENV-A-drop-001/
   <archive-root>/workstream-exchange/outbox-ENV-A/<workstream>__ENV-A-<agent>__<YYYY-MM-DD>.md
   ```

3. **Verify** on the receiving side, after the copy, against `MANIFEST.tsv`. Accept the copy only when the summary is `N/N OK` and the process exits 0.

   ```bash
   python scripts/verify_handoff.py /archives/shared/packages/ENV-A-drop-001
   ```

   ```powershell
   powershell -File scripts/Verify-Handoff.ps1 -PackageDir C:\archives\shared\packages\ENV-A-drop-001
   ```

4. **Register** the package in `CATALOG.md`. The helper takes `.LOCK`, writes a dated snapshot under `_index-backups/`, appends the row, reads the file back, and removes the lock.

   ```bash
   python scripts/catalog_lock.py append \
     --root /archives/shared \
     --catalog CATALOG.md \
     --actor ENV-A:archivist \
     --text "| ENV-A-drop-001 | ENV-A | <workstream> | packages/ENV-A-drop-001 | 4 | verified | 2026-04-02T15:04:05+00:00 |"
   ```

5. **Log** the same way, appending one line to `_COORDINATION-LOG.md`. Action is `HANDOFF`, `OFFLOAD`, or `NOTE`.

   ```bash
   python scripts/catalog_lock.py append \
     --root /archives/shared \
     --catalog _COORDINATION-LOG.md \
     --actor ENV-A:archivist \
     --text "- 2026-04-02T15:04:05+00:00 | ENV-A:archivist | HANDOFF | verified | Drop 001 placed in outbox-ENV-A (manifest 4/4 OK)."
   ```

Copy [templates/](templates/) into a new archive root before the first drop. A full two-drop walkthrough is in [examples/two-studio-handoff/](examples/two-studio-handoff/).

## Repository map

```text
PROTOCOL.md                  Cross-environment coordination rules
WORKSTREAM-EXCHANGE.md       Scoped memory handoff rules
templates/                   Starter files for a new archive root
scripts/pack_handoff.py      Build MANIFEST.tsv and optional .md5 sidecars
scripts/verify_handoff.py    Check sizes, MD5s, sidecars, and leftover locks
scripts/Verify-Handoff.ps1   The same check for Windows PowerShell 5.1+ and 7+
scripts/catalog_lock.py      .LOCK, dated backup, append, re-read, release
examples/two-studio-handoff/ STUDIO-A picture lock, then a grade refresh for STUDIO-B
tests/                       pytest suite, including the anonymization check
.github/workflows/ci.yml     pytest on Python 3.10, 3.11, and 3.12; Verify-Handoff.ps1 on windows-latest
```

Run the tests from the repository root:

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

## Alongside botmove-export and memfix

**botmove-export** moves a whole bot (identity, configuration, and full memory) from one host to another. This protocol coordinates work products, and one named memory handoff at a time, between bots that stay where they are.

**memfix** checks and repairs memory facts so they remain inside an export character limit. `pack_handoff.py` enforces that budget itself (420 characters by default, hard cap 499). To use memfix as the gate instead:

```bash
python scripts/pack_handoff.py /archives/ENV-A/staging/drop-001 \
  --write-md5 \
  --original-root /archives/ENV-A/staging/drop-001 \
  --lint-cmd "memfix lint"
```

The workstream file path is appended as the last argument. The external command then owns the length check. Point `--lint-cmd` at a linter that enforces the same limits.

## License

MIT. See [LICENSE](LICENSE).
