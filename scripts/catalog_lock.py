#!/usr/bin/env python3
"""Cooperative .LOCK for shared catalog and coordination-log edits.

Hold `.LOCK` at the archive root, snapshot the previous file into
`_index-backups/` as raw bytes, write the append atomically, read the file
back, then remove the lock only if this process still owns it.

A lock whose timestamp is 30 minutes old or older is stale. Taking over a
stale lock renames it to `.LOCK.stale.<id>` and checks that the moved file is
the one just inspected, so only one writer can win. An empty or unreadable
lock younger than 5 seconds is a writer still creating the file: retry
briefly, and do not treat it as corrupt. A lock that cannot be parsed and is
older than that grace period is stale.

The lock payload includes a nonce. `release` deletes `.LOCK` only when that
nonce matches, and it will not delete another writer's lock.

If the re-read does not match the bytes just written, the lock stays in place.

Importable as a library and usable from the command line.
Python 3.9+ standard library only.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

LOCK_FILENAME = ".LOCK"
BACKUP_DIRNAME = "_index-backups"
DEFAULT_STALE_SECONDS = 30 * 60
EMPTY_LOCK_GRACE_SECONDS = 5.0
_EMPTY_LOCK_BACKOFF_SECONDS = (0.01, 0.02, 0.04)
ACTOR = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*:[A-Za-z0-9][A-Za-z0-9._-]*$")
_TOKEN = re.compile(r"^[0-9a-f]{32}$")
_Identity = tuple[int, int]


class LockError(Exception):
    """The lock could not be acquired, or the request was rejected."""


class VerifyError(Exception):
    """The post-edit re-read did not match the bytes just written."""


def parse_iso(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("timestamp must include a zone offset")
    return parsed


def format_iso(moment: datetime) -> str:
    if moment.tzinfo is None:
        raise ValueError("timestamp must include a zone offset")
    utc = moment.astimezone(timezone.utc).replace(microsecond=0)
    return utc.isoformat()


def backup_stamp(moment: datetime) -> str:
    utc = moment.astimezone(timezone.utc).replace(microsecond=0)
    return utc.strftime("%Y-%m-%dT%H%M%SZ")


def read_text(path: Path) -> str:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return handle.read()


def write_text(path: Path, text: str) -> None:
    """Replace path atomically with UTF-8 bytes. The previous file stays until rename."""

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(text.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def read_index(path: Path) -> str:
    return read_text(path)


def parse_lock(text: str) -> dict[str, str]:
    data: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        if ":" not in line:
            raise ValueError("malformed lock")
        key, value = line.split(":", 1)
        data[key.strip()] = value.strip()
    if "actor" not in data or "acquired_at" not in data:
        raise ValueError("malformed lock")
    parse_iso(data["acquired_at"])
    return data


def render_lock(
    actor: str,
    acquired_at: datetime,
    purpose: str,
    token: str,
    previous: dict[str, str] | None = None,
) -> str:
    lines = [
        f"actor: {actor}",
        f"acquired_at: {format_iso(acquired_at)}",
        f"purpose: {purpose}",
        f"token: {token}",
    ]
    if previous:
        lines.append(f"previous_actor: {previous.get('actor', 'unknown')}")
        if previous.get("acquired_at"):
            lines.append(f"previous_acquired_at: {previous['acquired_at']}")
    return "\n".join(lines) + "\n"


def safe_child(root: Path, relative: str) -> Path:
    if not relative or relative.startswith(("/", "\\")) or "\\" in relative or ":" in relative:
        raise LockError(f"unsafe catalog path: {relative}")
    parts = relative.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise LockError(f"unsafe catalog path: {relative}")
    if parts[-1] == LOCK_FILENAME:
        raise LockError("refusing to update .LOCK")
    if BACKUP_DIRNAME in parts:
        raise LockError("refusing to update a file inside _index-backups/")
    target = root.joinpath(*parts)
    try:
        target.resolve().relative_to(root.resolve())
    except ValueError as exc:
        raise LockError(f"unsafe catalog path: {relative}") from exc
    return target


def _require_actor(actor: str) -> None:
    if not ACTOR.match(actor):
        raise LockError(f"actor must look like ENV:agent, got {actor!r}")


def _require_now(now: datetime) -> None:
    if now.tzinfo is None:
        raise LockError("timestamp must include a zone offset")


def _lock_present(path: Path) -> bool:
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def _identity(stat_result: os.stat_result) -> _Identity:
    return (stat_result.st_dev, stat_result.st_ino)


def _snapshot_lock(path: Path) -> tuple[bytes, _Identity] | None:
    """Read the lock bytes only when the directory entry stays the same inode."""

    try:
        before = path.lstat()
        payload = path.read_bytes()
        after = path.lstat()
    except OSError:
        return None
    if _identity(before) != _identity(after) or before.st_size != len(payload):
        return None
    return payload, _identity(after)


def _mtime_age(path: Path) -> float | None:
    try:
        return time.time() - path.lstat().st_mtime
    except OSError:
        return None


def _restore_displaced(displaced: Path, lock_path: Path) -> None:
    """Put a moved lock back when `.LOCK` is still absent. Never clobber a new lock."""

    try:
        os.link(displaced, lock_path)
    except FileExistsError:
        return
    except OSError:
        return
    try:
        displaced.unlink()
    except OSError:
        pass


def _displace_lock(lock_path: Path, payload: bytes, identity: _Identity, suffix: str) -> Path:
    displaced = lock_path.with_name(suffix)
    try:
        current = lock_path.lstat()
    except OSError as exc:
        raise LockError("lock is held by another writer") from exc
    if _identity(current) != identity:
        raise LockError("lock is held by another writer")
    try:
        os.rename(lock_path, displaced)
    except OSError as exc:
        raise LockError("lock is held by another writer") from exc
    try:
        moved = displaced.lstat()
        moved_bytes = displaced.read_bytes()
    except OSError as exc:
        raise LockError("lock is held by another writer") from exc
    if _identity(moved) != identity or moved_bytes != payload:
        _restore_displaced(displaced, lock_path)
        raise LockError("lock is held by another writer")
    return displaced


def _inspect_existing_lock(
    lock_path: Path,
    moment: datetime,
    stale_after: int,
) -> tuple[str, dict[str, str] | None, bytes, _Identity | None]:
    """Classify `.LOCK` as fresh, stale, corrupt, in_progress, or absent."""

    attempt = 0
    while True:
        if not _lock_present(lock_path):
            return "absent", None, b"", None
        snapshot = _snapshot_lock(lock_path)
        if snapshot is None:
            text = None
            payload = b""
            identity = None
        else:
            payload, identity = snapshot
            try:
                text = payload.decode("utf-8")
            except UnicodeError:
                text = None
        if text is not None and text.strip():
            try:
                current = parse_lock(text)
            except ValueError:
                return "corrupt", {"actor": "unknown", "acquired_at": ""}, payload, identity
            acquired = parse_iso(current["acquired_at"])
            age = (moment - acquired).total_seconds()
            if age < stale_after:
                return "fresh", current, payload, identity
            return "stale", current, payload, identity
        age = _mtime_age(lock_path)
        young = age is None or age < EMPTY_LOCK_GRACE_SECONDS
        if young and attempt < len(_EMPTY_LOCK_BACKOFF_SECONDS):
            time.sleep(_EMPTY_LOCK_BACKOFF_SECONDS[attempt])
            attempt += 1
            continue
        if young:
            return "in_progress", None, payload, identity
        return "corrupt", {"actor": "unknown", "acquired_at": ""}, payload, identity


def _take_over_stale_lock(lock_path: Path, payload: bytes, identity: _Identity) -> None:
    displaced = _displace_lock(
        lock_path,
        payload,
        identity,
        ".LOCK.stale." + uuid.uuid4().hex,
    )
    try:
        displaced.unlink()
    except OSError:
        pass


def acquire(
    root: Path | str,
    actor: str,
    now: datetime | None = None,
    *,
    purpose: str = "index-update",
    stale_after: int = DEFAULT_STALE_SECONDS,
) -> dict[str, object]:
    """Create `.LOCK`. Replace it when the existing lock is stale or corrupt."""

    root = Path(root)
    _require_actor(actor)
    moment = now or datetime.now(timezone.utc)
    _require_now(moment)
    if stale_after <= 0:
        raise LockError("stale window must be greater than 0 seconds")
    root.mkdir(parents=True, exist_ok=True)
    lock_path = root / LOCK_FILENAME
    previous: dict[str, str] | None = None
    if _lock_present(lock_path):
        status, previous, payload, identity = _inspect_existing_lock(
            lock_path, moment, stale_after
        )
        if status == "fresh":
            holder = previous or {}
            raise LockError(
                f"lock held by {holder.get('actor', 'unknown')} since {holder.get('acquired_at', '')}"
            )
        if status == "in_progress":
            raise LockError("lock is held by another writer")
        if status == "absent":
            previous = None
        else:
            if identity is None:
                raise LockError("lock is held by another writer")
            _take_over_stale_lock(lock_path, payload, identity)

    token = uuid.uuid4().hex
    body = render_lock(actor, moment, purpose, token, previous)
    try:
        fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError as exc:
        raise LockError("lock is held by another writer") from exc
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(body)
        handle.flush()
        os.fsync(handle.fileno())
    return {
        "path": lock_path,
        "stolen": previous is not None,
        "previous": previous,
        "token": token,
    }


def release(root: Path | str, token: str) -> None:
    """Delete `.LOCK` only when `token` is the nonce stored in that file."""

    if not isinstance(token, str) or not _TOKEN.fullmatch(token):
        raise LockError("release requires the lock token")
    lock_path = Path(root) / LOCK_FILENAME
    if not _lock_present(lock_path):
        return
    snapshot = _snapshot_lock(lock_path)
    if snapshot is None:
        raise LockError("refusing to release an unreadable lock")
    payload, identity = snapshot
    try:
        current = parse_lock(payload.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise LockError("refusing to release an unreadable lock") from exc
    if current.get("token") != token:
        raise LockError("refusing to release a lock held by another writer")
    displaced = _displace_lock(lock_path, payload, identity, ".LOCK.releasing." + token)
    try:
        displaced.unlink()
    except OSError as exc:
        raise LockError("refusing to release an unreadable lock") from exc


def snapshot(root: Path, catalog: Path, now: datetime) -> Path | None:
    """Copy catalog bytes into `_index-backups/` before an edit. Skip missing files."""

    if not catalog.is_file():
        return None
    backup_dir = root / BACKUP_DIRNAME
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = backup_stamp(now)
    candidate = backup_dir / f"{stamp}__{catalog.name}"
    counter = 2
    while candidate.exists():
        candidate = backup_dir / f"{stamp}__{catalog.name}.{counter}"
        counter += 1
    shutil.copyfile(catalog, candidate)
    return candidate


class CatalogLock:
    """Context manager for one or more verified index edits under one lock."""

    def __init__(
        self,
        root: Path | str,
        actor: str,
        now: datetime | None = None,
        *,
        purpose: str = "index-update",
        stale_after: int = DEFAULT_STALE_SECONDS,
    ) -> None:
        self.root = Path(root)
        self.actor = actor
        self.now = now or datetime.now(timezone.utc)
        self.purpose = purpose
        self.stale_after = stale_after
        self.info: dict[str, object] | None = None
        self.token: str | None = None
        self._dirty = False

    def __enter__(self) -> "CatalogLock":
        self.info = acquire(
            self.root,
            self.actor,
            self.now,
            purpose=self.purpose,
            stale_after=self.stale_after,
        )
        self.token = str(self.info["token"])
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        if (exc_type is None or not self._dirty) and self.token:
            release(self.root, self.token)
        return False

    def append(self, catalog_rel: str, line: str) -> Path | None:
        if "\n" in line or "\r" in line:
            raise LockError("appended text must be a single line")
        catalog = safe_child(self.root, catalog_rel)
        prior = read_index(catalog) if catalog.exists() else ""
        backup = snapshot(self.root, catalog, self.now)
        if prior and not prior.endswith("\n"):
            prior += "\n"
        updated = prior + line.rstrip("\n") + "\n"
        write_text(catalog, updated)
        self._dirty = True
        seen = read_index(catalog)
        if seen != updated:
            raise VerifyError(f"re-read mismatch for {catalog_rel}")
        self._dirty = False
        return backup


def append_line(
    root: Path | str,
    catalog_rel: str,
    line: str,
    actor: str,
    now: datetime | None = None,
    *,
    purpose: str = "index-update",
    stale_after: int = DEFAULT_STALE_SECONDS,
) -> dict[str, object]:
    """Acquire, snapshot, append, re-read, and release."""

    lock = CatalogLock(
        root,
        actor,
        now=now,
        purpose=purpose,
        stale_after=stale_after,
    )
    with lock:
        backup = lock.append(catalog_rel, line)
    return {"backup": backup, "stolen": bool(lock.info and lock.info["stolen"]), "info": lock.info}


def _parse_now(value: str | None) -> datetime | None:
    if value is None:
        return None
    try:
        return parse_iso(value)
    except ValueError as exc:
        raise LockError(str(exc)) from exc


def _stale_after_seconds(minutes: float) -> int:
    if minutes <= 0:
        raise LockError("--stale-minutes must be greater than 0")
    seconds = int(minutes * 60)
    if seconds <= 0:
        raise LockError("--stale-minutes must be greater than 0")
    return seconds


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Update a shared index under .LOCK with a dated backup and a re-read."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    append = sub.add_parser("append", help="Backup, append one line, re-read, and release")
    append.add_argument("--root", required=True, type=Path)
    append.add_argument("--catalog", required=True, help="Index path relative to the archive root")
    append.add_argument("--text", required=True, help="Single line to append")
    append.add_argument("--actor", required=True, help="ENV:agent")
    append.add_argument("--purpose", default="index-update")
    append.add_argument("--stale-minutes", type=float, default=30)
    append.add_argument("--now", help="ISO-8601 timestamp with a zone, for replays")

    acquire_cmd = sub.add_parser("acquire", help="Create .LOCK and leave it held")
    acquire_cmd.add_argument("--root", required=True, type=Path)
    acquire_cmd.add_argument("--actor", required=True)
    acquire_cmd.add_argument("--purpose", default="index-update")
    acquire_cmd.add_argument("--stale-minutes", type=float, default=30)
    acquire_cmd.add_argument("--now")

    release_cmd = sub.add_parser("release", help="Remove .LOCK when the nonce matches")
    release_cmd.add_argument("--root", required=True, type=Path)
    release_cmd.add_argument("--token", required=True, help="Nonce stored in the lock this process acquired")

    args = parser.parse_args(argv)
    try:
        if args.command == "release":
            release(args.root, args.token)
            print("released .LOCK")
            return 0
        stale_after = _stale_after_seconds(args.stale_minutes)
        now = _parse_now(args.now)
        if args.command == "acquire":
            info = acquire(
                args.root,
                args.actor,
                now,
                purpose=args.purpose,
                stale_after=stale_after,
            )
            if info["stolen"]:
                previous = info["previous"] or {}
                print(
                    f"stale lock taken over from {previous.get('actor', 'unknown')}",
                    file=sys.stderr,
                )
            print("acquired .LOCK")
            print(f"token: {info['token']}")
            return 0
        result = append_line(
            args.root,
            args.catalog,
            args.text,
            args.actor,
            now,
            purpose=args.purpose,
            stale_after=stale_after,
        )
        if result["stolen"]:
            previous = (result["info"] or {}).get("previous") or {}
            print(
                f"stale lock taken over from {previous.get('actor', 'unknown')}",
                file=sys.stderr,
            )
        backup = result["backup"]
        print(f"appended 1 line to {args.catalog}")
        if backup is not None:
            print(f"backup: {backup.relative_to(args.root).as_posix()}")
        return 0
    except (LockError, VerifyError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
