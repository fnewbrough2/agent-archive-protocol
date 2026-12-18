from __future__ import annotations

import os
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from catalog_lock import (
    DEFAULT_STALE_SECONDS,
    CatalogLock,
    LockError,
    VerifyError,
    acquire,
    append_line,
    main,
    read_text,
    release,
)

NOW = datetime(2026, 4, 2, 15, 0, 0, tzinfo=timezone.utc)


def test_default_stale_window_is_thirty_minutes():
    assert DEFAULT_STALE_SECONDS == 30 * 60


def test_append_snapshots_rereads_and_releases(durable_dir: Path):
    catalog = durable_dir / "CATALOG.md"
    catalog.write_text("# Catalog\n", encoding="utf-8")
    result = append_line(
        durable_dir,
        "CATALOG.md",
        "- row one",
        "ENV-A:archivist",
        now=NOW,
    )
    assert not (durable_dir / ".LOCK").exists()
    assert read_text(catalog) == "# Catalog\n- row one\n"
    backup = result["backup"]
    assert backup is not None
    assert backup.name == "2026-04-02T150000Z__CATALOG.md"
    assert read_text(backup) == "# Catalog\n"
    assert result["stolen"] is False


def test_append_creates_missing_file_without_backup(durable_dir: Path):
    result = append_line(durable_dir, "CATALOG.md", "first", "STUDIO-A:editor", now=NOW)
    assert result["backup"] is None
    assert read_text(durable_dir / "CATALOG.md") == "first\n"
    assert not (durable_dir / ".LOCK").exists()


def test_fresh_lock_blocks_second_writer(durable_dir: Path):
    acquire(durable_dir, "ENV-A:archivist", NOW)
    with pytest.raises(LockError) as caught:
        acquire(durable_dir, "ENV-B:archivist", NOW + timedelta(minutes=29))
    assert "lock held by ENV-A:archivist" in str(caught.value)
    body = read_text(durable_dir / ".LOCK")
    assert "actor: ENV-A:archivist" in body


def test_stale_lock_is_taken_over_at_thirty_minutes(durable_dir: Path):
    acquire(durable_dir, "ENV-A:archivist", NOW)
    info = acquire(durable_dir, "ENV-B:archivist", NOW + timedelta(minutes=30))
    assert info["stolen"] is True
    body = read_text(durable_dir / ".LOCK")
    assert "actor: ENV-B:archivist" in body
    assert "previous_actor: ENV-A:archivist" in body
    assert "previous_acquired_at: 2026-04-02T15:00:00+00:00" in body


def test_future_lock_is_still_fresh(durable_dir: Path):
    acquire(durable_dir, "ENV-A:archivist", NOW + timedelta(minutes=5))
    with pytest.raises(LockError):
        acquire(durable_dir, "ENV-B:archivist", NOW)


def test_corrupt_lock_is_stale(durable_dir: Path):
    (durable_dir / ".LOCK").write_text("not a lock\n", encoding="utf-8")
    info = acquire(durable_dir, "ENV-A:archivist", NOW)
    assert info["stolen"] is True
    assert "actor: ENV-A:archivist" in read_text(durable_dir / ".LOCK")


def test_reread_mismatch_keeps_the_lock(durable_dir: Path, monkeypatch):
    catalog = durable_dir / "CATALOG.md"
    catalog.write_text("header\n", encoding="utf-8")
    calls = {"n": 0}
    real = read_text

    def wrapped(path: Path) -> str:
        # snapshot() also calls read_text. Count only the index path.
        if Path(path).name == "CATALOG.md" and "_index-backups" not in Path(path).parts:
            calls["n"] += 1
            if calls["n"] >= 2:
                return "tampered\n"
        return real(path)

    monkeypatch.setattr("catalog_lock.read_index", wrapped)
    with pytest.raises(VerifyError):
        append_line(durable_dir, "CATALOG.md", "row", "ENV-A:archivist", now=NOW)
    assert (durable_dir / ".LOCK").is_file()


def test_context_manager_updates_two_indexes(durable_dir: Path):
    with CatalogLock(durable_dir, "ENV-A:archivist", now=NOW) as lock:
        first = lock.append("CATALOG.md", "| ENV-A-drop-001 | ENV-A | demo | packages/ENV-A-drop-001 | 1 | verified | 2026-04-02T15:00:00+00:00 |")
        second = lock.append(
            "_COORDINATION-LOG.md",
            "- 2026-04-02T15:00:00+00:00 | ENV-A:archivist | HANDOFF | verified | shipped",
        )
    assert first is None
    assert second is None
    assert not (durable_dir / ".LOCK").exists()
    assert "ENV-A-drop-001" in read_text(durable_dir / "CATALOG.md")
    assert "HANDOFF" in read_text(durable_dir / "_COORDINATION-LOG.md")


def test_second_snapshot_in_the_same_second_is_numbered(durable_dir: Path):
    (durable_dir / "CATALOG.md").write_text("h\n", encoding="utf-8")
    with CatalogLock(durable_dir, "ENV-A:archivist", now=NOW) as lock:
        first = lock.append("CATALOG.md", "one")
        second = lock.append("CATALOG.md", "two")
    assert first is not None and first.name.endswith("__CATALOG.md")
    assert second is not None and second.name.endswith("__CATALOG.md.2")
    assert read_text(second) == "h\none\n"


def test_actor_must_include_environment(durable_dir: Path):
    with pytest.raises(LockError):
        acquire(durable_dir, "archivist", NOW)


def test_multiline_append_is_rejected(durable_dir: Path):
    with pytest.raises(LockError):
        append_line(durable_dir, "CATALOG.md", "one\ntwo", "ENV-A:archivist", now=NOW)
    assert not (durable_dir / ".LOCK").exists()


def test_cli_append_and_stale_takeover(durable_dir: Path, capsys):
    catalog = durable_dir / "CATALOG.md"
    catalog.write_text("# Catalog\n", encoding="utf-8")
    assert main(
        [
            "acquire",
            "--root",
            str(durable_dir),
            "--actor",
            "ENV-A:archivist",
            "--now",
            "2026-04-02T15:00:00+00:00",
        ]
    ) == 0
    code = main(
        [
            "append",
            "--root",
            str(durable_dir),
            "--catalog",
            "CATALOG.md",
            "--actor",
            "ENV-B:archivist",
            "--text",
            "| ENV-B-drop-001 |",
            "--now",
            "2026-04-02T15:31:00+00:00",
        ]
    )
    captured = capsys.readouterr()
    assert code == 0
    assert "stale lock taken over from ENV-A:archivist" in captured.err
    assert "appended 1 line" in captured.out
    assert "ENV-B-drop-001" in catalog.read_text(encoding="utf-8")
    assert not (durable_dir / ".LOCK").exists()


def _lock_token(root: Path) -> str:
    for line in read_text(root / ".LOCK").splitlines():
        if line.startswith("token: "):
            return line.split(":", 1)[1].strip()
    raise AssertionError("lock token missing")


def test_cli_release(durable_dir: Path, capsys):
    acquire(durable_dir, "ENV-A:archivist", NOW)
    token = _lock_token(durable_dir)
    assert main(["release", "--root", str(durable_dir), "--token", token]) == 0
    assert not (durable_dir / ".LOCK").exists()
    assert "released .LOCK" in capsys.readouterr().out


def test_release_checks_owner_token(durable_dir: Path):
    info = acquire(durable_dir, "ENV-A:archivist", NOW)
    with pytest.raises(LockError, match="another writer"):
        release(durable_dir, "0" * 32)
    assert (durable_dir / ".LOCK").is_file()
    assert "actor: ENV-A:archivist" in read_text(durable_dir / ".LOCK")
    release(durable_dir, str(info["token"]))
    assert not (durable_dir / ".LOCK").exists()


def test_young_empty_lock_is_not_stolen(durable_dir: Path, monkeypatch):
    monkeypatch.setattr("catalog_lock.time.sleep", lambda _seconds: None)
    (durable_dir / ".LOCK").write_bytes(b"")
    with pytest.raises(LockError, match="held by another writer"):
        acquire(durable_dir, "ENV-A:archivist", NOW)
    assert (durable_dir / ".LOCK").read_bytes() == b""


def test_young_empty_lock_waits_for_the_writer(durable_dir: Path, monkeypatch):
    lock = durable_dir / ".LOCK"
    lock.write_bytes(b"")

    def fill(_seconds: float) -> None:
        if lock.read_bytes() == b"":
            lock.write_text(
                "actor: ENV-B:archivist\n"
                "acquired_at: 2026-04-02T15:00:00+00:00\n"
                "purpose: index-update\n"
                "token: " + ("ab" * 16) + "\n",
                encoding="utf-8",
            )

    monkeypatch.setattr("catalog_lock.time.sleep", fill)
    with pytest.raises(LockError, match="ENV-B:archivist"):
        acquire(durable_dir, "ENV-A:archivist", NOW)
    assert "actor: ENV-B:archivist" in read_text(lock)


def test_old_empty_lock_is_corrupt(durable_dir: Path):
    lock = durable_dir / ".LOCK"
    lock.write_bytes(b"")
    old = time.time() - 30
    os.utime(lock, (old, old))
    info = acquire(durable_dir, "ENV-A:archivist", NOW)
    assert info["stolen"] is True
    assert "actor: ENV-A:archivist" in read_text(lock)
    assert not list(durable_dir.glob(".LOCK.stale.*"))


def test_stale_takeover_has_one_winner(durable_dir: Path):
    acquire(durable_dir, "ENV-A:archivist", NOW)
    barrier = threading.Barrier(2)
    outcomes: list[tuple[str, str]] = []
    guard = threading.Lock()

    def worker(actor: str) -> None:
        barrier.wait(timeout=5)
        try:
            info = acquire(durable_dir, actor, NOW + timedelta(minutes=30))
            with guard:
                outcomes.append(("ok", str(info["token"])))
        except LockError:
            with guard:
                outcomes.append(("err", ""))

    threads = [
        threading.Thread(target=worker, args=("ENV-B:archivist",)),
        threading.Thread(target=worker, args=("ENV-C:archivist",)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert [item[0] for item in outcomes].count("ok") == 1
    winner = next(item[1] for item in outcomes if item[0] == "ok")
    assert f"token: {winner}" in read_text(durable_dir / ".LOCK")


def test_snapshot_preserves_crlf_bytes(durable_dir: Path):
    catalog = durable_dir / "CATALOG.md"
    original = b"# Catalog\r\nrow\r\n"
    catalog.write_bytes(original)
    result = append_line(durable_dir, "CATALOG.md", "- added", "ENV-A:archivist", now=NOW)
    backup = result["backup"]
    assert backup is not None
    assert backup.read_bytes() == original
    assert b"- added\n" in catalog.read_bytes()


def test_failed_replace_keeps_the_previous_catalog(durable_dir: Path, monkeypatch):
    catalog = durable_dir / "CATALOG.md"
    catalog.write_bytes(b"# Catalog\n")

    def boom(_src, _dst):
        raise OSError("replace failed")

    monkeypatch.setattr("catalog_lock.os.replace", boom)
    with pytest.raises(OSError, match="replace failed"):
        append_line(durable_dir, "CATALOG.md", "- row", "ENV-A:archivist", now=NOW)
    assert catalog.read_bytes() == b"# Catalog\n"
    assert list(durable_dir.glob(".CATALOG.md.*.tmp")) == []
    assert not (durable_dir / ".LOCK").exists()


def test_refuses_lock_and_backup_paths(durable_dir: Path):
    with pytest.raises(LockError, match=r"\.LOCK"):
        append_line(durable_dir, ".LOCK", "x", "ENV-A:archivist", now=NOW)
    assert not (durable_dir / ".LOCK").exists()
    with pytest.raises(LockError, match="_index-backups"):
        append_line(durable_dir, "_index-backups/CATALOG.md", "x", "ENV-A:archivist", now=NOW)
    assert not (durable_dir / "_index-backups" / "CATALOG.md").exists()
    assert not (durable_dir / ".LOCK").exists()


def test_stale_minutes_must_be_positive(durable_dir: Path, capsys):
    code = main(
        [
            "acquire",
            "--root",
            str(durable_dir),
            "--actor",
            "ENV-A:archivist",
            "--stale-minutes",
            "0",
        ]
    )
    assert code == 1
    assert "greater than 0" in capsys.readouterr().err
    assert not (durable_dir / ".LOCK").exists()
