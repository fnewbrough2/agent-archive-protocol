# agent-archive-protocol

Version 0.1. This document is the normative specification for coordinating work products between two or more separate AI-agent environments that share one archive root.

Words in capitals are conformance terms. **MUST** and **MUST NOT** are requirements. **SHOULD** is a strong recommendation. A package, catalog, or log that violates a MUST requirement is not a conforming handoff.

The companion specification for scoped memory is [WORKSTREAM-EXCHANGE.md](WORKSTREAM-EXCHANGE.md).

## 1. Participants and prefixes

An **environment** is one agent runtime boundary: a personal account, a work account, or an independent team. Each environment has a stable id such as `ENV-A`, `ENV-B`, or `STUDIO-A`. Ids use letters, digits, and single hyphens. They do not contain spaces.

Every environment MUST own a prefix of the form `<ENV-ID>-` (for example `ENV-A-` and `ENV-B-`).

- A new package directory MUST be named with the sending environment's prefix (`ENV-A-drop-001`, `STUDIO-A-north-water-001`).
- An environment MUST NOT create or modify a file whose name starts with another environment's prefix.
- An environment MUST NOT write into another environment's outbox.

Two environments can therefore copy into the same root at the same time without choosing the same filename.

## 2. One archive root

All shared state lives under a single **archive root**. The root may be a local disk, a NAS mount, or a synced folder. Every participant MUST use the same root for a given collaboration.

When the root is a synced folder (OneDrive, Dropbox, or iCloud), only one environment writes a given file at a time. Sync clients can create conflicted copies. Those copies are not protocol files, and a writer MUST NOT pack, verify, or append through one. Wait until the sync client is idle before acquiring `.LOCK`.

A conforming root contains:

```text
<archive-root>/
  _SHARED-RULES.md
  CATALOG.md
  _COORDINATION-LOG.md
  .LOCK                          # present only while an index edit is in progress
  _index-backups/
  packages/
    ENV-A-drop-001/
    ENV-B-return-001/
  workstream-exchange/
    outbox-ENV-A/
    outbox-ENV-B/
```

`packages/` holds verifiable bundles. `workstream-exchange/outbox-<ENV-ID>/` holds scoped memory files. The names `outbox-ENV-A/` and `outbox-ENV-B/` are the canonical pair when the ids are `ENV-A` and `ENV-B`. Further environments add `outbox-<ENV-ID>/` beside them.

## 3. Durable staging

The sender MUST stage a drop in a durable directory before packing. Durable means the directory still exists after a reboot and is not a build product.

The staging directory MUST NOT be any of the following:

- `/tmp`, `/var/tmp`, `/private/tmp`, or `/dev/shm`
- a Windows temporary directory (`Temp` or `tmp` as a path component)
- a directory whose own name is `build`, `dist`, `cache`, or `.cache`

`pack_handoff.py` MUST refuse to write `MANIFEST.tsv` when the staging directory or any recorded `original_path` is ephemeral. A path is ephemeral when any whole component matches that list, or when it sits under a temporary prefix above. A directory named `rebuild` or `staging` is durable. A directory named `build` is not.

Recommended staging locations:

```text
<archive-root>/staging/ENV-A/drop-001/
/archives/ENV-A/staging/drop-001/
```

The receiver MUST treat `original_path` as provenance recorded on the sender. The path may not exist on the receiver, and verifiers MUST NOT open it.

## 4. Package layout

A package is one directory. It MUST contain `MANIFEST.tsv` at its top. Payload files MAY sit in subdirectories. Relative paths in the manifest MUST use `/` separators, MUST be relative, and MUST NOT contain `..`.

Reserved names inside a package:

- `MANIFEST.tsv` is the manifest, not a payload.
- A file whose name ends in `.md5` is a sidecar for the payload of the same name without `.md5`, not a payload.
- `.LOCK` MUST NOT appear in a package that is being packed or verified.

Symlinks MUST NOT appear in a package. The copy MUST be the bytes themselves, so a transfer cannot depend on a link target that exists on only one machine.

## 5. MANIFEST.tsv

`MANIFEST.tsv` is UTF-8, LF line endings, with a trailing newline. Columns are separated by a single tab. Fields MUST NOT contain tabs or newlines. There is no quoting.

The header row MUST be exactly these five columns, in this order:

```text
path	size	md5	original_path	mtime
```

| Column | Meaning |
| --- | --- |
| `path` | Payload path relative to the package directory, `/`-separated. |
| `size` | Exact size in bytes, decimal, no separators. |
| `md5` | Lowercase hexadecimal MD5 of the raw file bytes (32 digits). |
| `original_path` | Durable path of the file at pack time, `/`-separated. Provenance only. |
| `mtime` | Modification time at pack time, ISO-8601, with a zone designator. UTC SHOULD be recorded as `Z` or `+00:00`. Fractional seconds SHOULD be omitted. |

One row per payload file. Rows SHOULD be sorted by `path`. The manifest MUST NOT list itself, MUST NOT list `.md5` sidecars, and MUST NOT list `_index-backups/`.

`scripts/pack_handoff.py` writes this file. `--original-root` prefixes every relative path. `--origins` is a TSV with header `path` and `original_path` that overrides individual rows. The origins table wins when both are supplied.

Example row (tab-separated):

```text
notes.txt	6	b1946ac92492d2347c6235b4d2611184	/archives/ENV-A/staging/drop-001/notes.txt	2026-04-02T14:50:00+00:00
```

The `md5` column detects corruption introduced by a copy or a sync. It is not a cryptographic signature and it does not resist tampering. A conforming manifest does not claim that a particular author wrote the bytes. An operator who needs tamper resistance uses a separate authenticity mechanism outside this manifest.

## 6. Adjacent MD5 sidecars

When `--write-md5` is set, the packer MUST write `<file>.md5` beside each payload. The sidecar is UTF-8, one line, LF, in md5sum form:

```text
<32 lowercase hex digits><two spaces><payload basename>
```

The label is the basename, not the relative path. `reel/a.txt` gets `reel/a.txt.md5` containing `<digest>  a.txt`.

A sidecar is optional on the wire. A verifier that finds one MUST compare its digest to the payload bytes. A missing sidecar is not a failure. A present sidecar that disagrees is a failure.

Re-pack with `--write-md5` after any payload change. A stale sidecar fails verification even when `MANIFEST.tsv` was rewritten, because the verifier checks both.

## 7. Post-copy verification

After every copy, the receiver MUST run a verifier before registering the package or importing memory.

The verifier MUST:

1. Read every data row of `MANIFEST.tsv`.
2. Require the payload to exist at `path`.
3. Require the byte size to equal `size`.
4. Require the MD5 of the raw bytes to equal `md5` (case-insensitive compare).
5. When `<path>.md5` exists, require its digest to equal the payload MD5.
6. Fail if any file named `.LOCK` remains anywhere under the package directory.
7. Reject a `path` that is absolute, contains `\`, contains `:`, contains `..`, or resolves outside the package directory. Manifest paths use `/`.
8. Reject a payload that is a symlink or another reparse point, and reject a symlink in any parent directory between the package directory and that payload.
9. Reject a duplicate `path`. Each payload path appears once.

The verifier MUST NOT require the filesystem mtime to equal the `mtime` column. Copy tools and sync clients rewrite timestamps. `mtime` is a provenance record of the source at pack time.

`scripts/verify_handoff.py` and `scripts/Verify-Handoff.ps1` are conforming verifiers. Both print a one-line summary:

```text
N/N OK
```

`N` is the number of manifest rows whose size and MD5 (and sidecar, if present) matched. The total is the number of data rows. The process MUST exit 0 only when the summary is `N/N OK` with no row errors and no leftover lock. Any mismatch, missing file, bad manifest, or leftover lock MUST produce a non-zero exit. Row errors and lock errors go to standard error. The summary line goes to standard output.

The PowerShell script uses `Get-FileHash -Algorithm MD5` and runs on Windows PowerShell 5.1 and PowerShell 7.

An operator MUST ignore a package whose verifier exits non-zero. Do not register it and do not import its workstream file.

## 8. Catalog, lock, and backups

`CATALOG.md` is the shared index of packages. A conforming catalog is a Markdown table with at least these columns:

```text
package_id | env | workstream | relpath | files | verification | added
```

`added` is ISO-8601 with a zone. `verification` is `verified` only after a verifier exits 0 for that package. `relpath` is relative to the archive root.

Any edit to `CATALOG.md`, `_COORDINATION-LOG.md`, or `_SHARED-RULES.md` MUST follow this sequence. `scripts/catalog_lock.py` implements it.

1. **Acquire** `<archive-root>/.LOCK` by exclusive create. The file is UTF-8 text:

   ```text
   actor: ENV-A:archivist
   acquired_at: 2026-04-02T15:04:05+00:00
   purpose: index-update
   token: <opaque nonce>
   ```

   `actor` MUST match `ENV:agent` (letters, digits, `.`, `_`, `-`, with a single colon between environment and agent). `acquired_at` MUST be ISO-8601 with a zone. `token` is an opaque nonce unique to this hold. Release MUST delete `.LOCK` only when the caller presents the same token, and MUST NOT delete a lock whose token does not match.

2. **Refuse** a lock whose age is under 30 minutes. Age is `now - acquired_at`. A lock of exactly 30 minutes, or older, is **stale**. A lock that cannot be parsed is stale, except an empty or unreadable `.LOCK` younger than 5 seconds, which is a writer still creating the file and MUST be left in place. A stale lock MAY be removed and replaced. The taker MUST rename that file aside before deleting it, so only one writer can win the takeover, and MUST check that the renamed file is the one just inspected. The replacement MUST record `previous_actor` (and `previous_acquired_at` when it was readable). Thirty minutes is the default threshold. Operators MAY set a different threshold, but they MUST document it in `_SHARED-RULES.md`, and the threshold MUST be greater than zero.

   The 30-minute window assumes clocks agree within a few minutes. Environments that share a root SHOULD use a synchronized clock. Skew near 30 minutes can make a live lock look stale, or a stale lock look fresh, so a second writer can take over a lock that is still in use.

3. **Snapshot** the previous bytes of each file about to change into `_index-backups/`. The snapshot name MUST be dated and Windows-safe (no `:`):

   ```text
   _index-backups/2026-04-02T150405Z__CATALOG.md
   _index-backups/2026-04-02T150405Z___COORDINATION-LOG.md
   ```

   The stamp is UTC `YYYY-MM-DDTHHMMSSZ`, then `__`, then the filename. A second snapshot in the same second MUST use a numeric suffix (`.2`, `.3`, ...). When the file does not exist yet, there is nothing to snapshot. The snapshot MUST be a raw byte copy. The writer MUST NOT transcode newlines while copying.

4. **Write** the edit. Catalog and log writers MUST append. They MUST NOT rewrite earlier rows or earlier log lines. Replacing `CATALOG.md`, `_COORDINATION-LOG.md`, or `_SHARED-RULES.md` MUST be atomic: write a temporary file in the same directory, flush and fsync it, then rename it over the target.

5. **Re-read** the file. The bytes read back MUST equal the bytes just written.

6. **Release** by deleting `.LOCK` after a matching re-read, and only when the nonce in the file is the nonce this writer stored. If the re-read differs, the writer MUST leave `.LOCK` in place and stop. A later writer MAY take over only after the lock is stale, and SHOULD restore from `_index-backups/` before appending anything new.

The lock is cooperative. It prevents two conforming writers from editing at once. It is not a network lock service. Exclusive create (`O_CREAT|O_EXCL`) is the race control between two writers that both see no lock.

A single lock hold SHOULD cover every index change that belongs to one drop (the catalog row and the log line together).

## 9. Coordination log

`_COORDINATION-LOG.md` is append-only. Writers MUST add lines at the bottom and MUST NOT edit or delete a prior line. Each entry is one Markdown bullet:

```text
- <timestamp> | <actor> | <action> | <verification> | <summary>
```

| Field | Values |
| --- | --- |
| timestamp | ISO-8601 with a numeric zone offset or `Z`. |
| actor | `ENV:agent`, the same form as the lock actor. |
| action | `HANDOFF`, `OFFLOAD`, or `NOTE`. |
| verification | `verified` or `unverified`. |
| summary | One line describing what moved and, when known, the manifest result. |

Action meanings:

- `OFFLOAD` — a package was placed in the archive (storage). It does not by itself import memory.
- `HANDOFF` — a scoped workstream file was placed in the sender's outbox for another environment to read.
- `NOTE` — an intake result or any other observation that later readers need.

`verified` means a verifier exited 0 for the package named in the summary, or the intake checks in [WORKSTREAM-EXCHANGE.md](WORKSTREAM-EXCHANGE.md) passed. `unverified` means the log line was written before that check. A later `NOTE` SHOULD record the check once it has run. Do not rewrite the earlier line.

## 10. Outboxes do not overwrite

Memory files cross the root only through outboxes:

```text
workstream-exchange/outbox-ENV-A/
workstream-exchange/outbox-ENV-B/
```

Rules:

- `ENV-A` is the only writer of `outbox-ENV-A/`. `ENV-B` is the only writer of `outbox-ENV-B/`.
- A writer MUST create a new filename for each handoff. The name is defined in [WORKSTREAM-EXCHANGE.md](WORKSTREAM-EXCHANGE.md).
- A writer MUST NOT replace, truncate, or delete an existing file in any outbox. A refresh is a new dated file beside the previous one.
- The bytes in the outbox MUST match the bytes of the same workstream file inside the verified package, including the adjacent `.md5` when one was packed.
- The receiver reads the sender's outbox. The receiver writes its own reaction, if it needs to send one, into its own outbox.

## 11. What a conforming tool checks

`scripts/pack_handoff.py` (Python 3.9+ standard library only):

- Walks a staged package directory.
- Writes `MANIFEST.tsv` with the five columns above.
- Writes adjacent `.md5` files when `--write-md5` is set.
- Refuses ephemeral staging directories and ephemeral `original_path` values.
- Refuses symlinks, including a symlink used as the package directory itself, and a leftover `.LOCK`.
- Lints workstream-exchange bullets. The built-in budget is `<= 420` characters. The hard cap is `< 500` (a fact of 500 or more characters fails). `--max-fact-chars` may raise the budget up to 499. `--lint-cmd` delegates the bullet check to an external command such as `memfix lint`, and then the built-in length check is skipped. The command string is split with the platform's shell rules.
- Counts payload bytes while hashing, and writes `MANIFEST.tsv` by atomic replace in the package directory.
- Writes nothing when any check fails, leaving an existing manifest in place.

`scripts/verify_handoff.py` and `scripts/Verify-Handoff.ps1`:

- Verify every manifest row (exact byte size and MD5).
- Check adjacent `.md5` files when present.
- Reject unsafe paths, duplicate paths, and symlinks or other reparse points.
- Check that no `.LOCK` file remains.
- Print `N/N OK` and exit non-zero on any mismatch or missing file.

`scripts/catalog_lock.py`:

- Acquires `.LOCK`, including stale-lock takeover at the 30-minute threshold. Takeover renames the stale file aside before deleting it. An empty lock younger than 5 seconds is left in place.
- Stores a nonce in the lock and releases only when that nonce still matches.
- Snapshots the previous index into `_index-backups/` as raw bytes.
- Appends one line, or several lines inside one `CatalogLock` context when used as a library. The new bytes replace the index atomically.
- Refuses a catalog path that is `.LOCK` or that sits inside `_index-backups/`, and refuses a stale window that is not greater than zero.
- Re-reads and releases. On a re-read mismatch it keeps the lock and raises.

## 12. Boundaries

This protocol moves files and one scoped memory handoff between environments. **botmove-export** is the separate tool that moves a whole bot, including identity and full memory, from one host to another. **memfix** is the separate tool that keeps individual memory facts inside an export character limit. Section 11 shows how to invoke memfix as `--lint-cmd` during pack. Neither tool is bundled here, and neither replaces the manifest, the lock, or the outbox rules.
