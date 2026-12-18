from __future__ import annotations

import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from pack_handoff import (
    COLUMNS,
    DEFAULT_MAX_FACT_CHARS,
    HARD_CAP,
    MANIFEST_NAME,
    PackError,
    extract_facts,
    file_md5,
    is_ephemeral_path,
    is_workstream_name,
    main,
    pack,
)

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "/archives/ENV-A/staging/drop-001"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _workstream(bullets: str) -> str:
    return (
        "# Workstream: demo\n\n"
        "Authority: one-off scoped handoff from ENV-A/archivist dated 2026-04-02. "
        "This file is not a full memory merge.\n\n"
        "## Final results\n\n"
        f"{bullets}"
    )


def test_ephemeral_paths_are_rejected_by_component():
    assert is_ephemeral_path("/tmp/drop/a.txt")
    assert is_ephemeral_path("/var/tmp/drop/a.txt")
    assert is_ephemeral_path("/private/tmp/drop/a.txt")
    assert is_ephemeral_path("/archives/ENV-A/build/drop/a.txt")
    assert is_ephemeral_path("/archives/ENV-A/dist/drop/a.txt")
    assert is_ephemeral_path("/archives/ENV-A/cache/drop/a.txt")
    assert is_ephemeral_path("/archives/ENV-A/.cache/drop/a.txt")
    assert is_ephemeral_path("C:/Windows/Temp/drop/a.txt")
    assert is_ephemeral_path("")
    assert not is_ephemeral_path("/archives/ENV-A/staging/drop-001/a.txt")
    assert not is_ephemeral_path("/archives/ENV-A/rebuild/drop/a.txt")


def test_pack_writes_manifest_and_sidecars(durable_dir: Path):
    _write(durable_dir / "notes.txt", "hello\n")
    nested = durable_dir / "reel" / "a.txt"
    _write(nested, "a\n")
    os.utime(durable_dir / "notes.txt", (1_700_000_000, 1_700_000_000))
    os.utime(nested, (1_700_000_000, 1_700_000_000))

    rows = pack(durable_dir, write_md5=True, original_root=ORIGIN)
    assert [row["path"] for row in rows] == ["notes.txt", "reel/a.txt"]
    assert list(rows[0]) == list(COLUMNS)
    notes = next(row for row in rows if row["path"] == "notes.txt")
    assert notes["size"] == str((durable_dir / "notes.txt").stat().st_size)
    assert notes["md5"] == file_md5(durable_dir / "notes.txt")
    assert notes["md5"] == notes["md5"].lower()
    assert notes["original_path"] == f"{ORIGIN}/notes.txt"
    assert notes["mtime"].endswith("+00:00")

    manifest = (durable_dir / MANIFEST_NAME).read_text(encoding="utf-8")
    assert manifest.startswith("path\tsize\tmd5\toriginal_path\tmtime\n")
    assert "notes.txt.md5" not in manifest
    assert f"{MANIFEST_NAME}" not in manifest.splitlines()[1:]
    sidecar = (durable_dir / "notes.txt.md5").read_text(encoding="utf-8")
    assert sidecar == f"{notes['md5']}  notes.txt\n"
    nested_side = (durable_dir / "reel" / "a.txt.md5").read_text(encoding="utf-8")
    assert nested_side.endswith("  a.txt\n")

    again = pack(durable_dir, write_md5=True, original_root=ORIGIN)
    assert again == rows


def test_default_original_path_is_the_staged_file(durable_dir: Path):
    _write(durable_dir / "notes.txt", "hello\n")
    rows = pack(durable_dir)
    assert Path(rows[0]["original_path"]).is_absolute()
    assert rows[0]["original_path"].endswith("/notes.txt")
    assert not is_ephemeral_path(rows[0]["original_path"])


def test_origins_override_original_root(durable_dir: Path):
    _write(durable_dir / "notes.txt", "hello\n")
    _write(durable_dir / "other.txt", "x\n")
    origins = durable_dir.parent / "origins.tsv"
    _write(
        origins,
        "path\toriginal_path\n"
        "notes.txt\t/archives/ENV-A/projects/edit/notes.txt\n",
    )
    rows = pack(durable_dir, original_root=ORIGIN, origins_file=origins)
    by_path = {row["path"]: row["original_path"] for row in rows}
    assert by_path["notes.txt"] == "/archives/ENV-A/projects/edit/notes.txt"
    assert by_path["other.txt"] == f"{ORIGIN}/other.txt"


def test_rejects_ephemeral_staging_directory():
    path = Path(tempfile.mkdtemp(prefix="handoff-"))
    try:
        _write(path / "a.txt", "a\n")
        with pytest.raises(PackError) as caught:
            pack(path, original_root=ORIGIN)
        assert any("ephemeral staging directory" in message for message in caught.value.messages)
        assert not (path / MANIFEST_NAME).exists()
    finally:
        import shutil

        shutil.rmtree(path, ignore_errors=True)


@pytest.mark.parametrize(
    "original_root",
    [
        "/tmp/drop",
        "/var/tmp/drop",
        "/archives/ENV-A/build/drop",
        "/archives/ENV-A/dist/drop",
        "/archives/ENV-A/cache/drop",
    ],
)
def test_rejects_ephemeral_original_path(durable_dir: Path, original_root: str):
    _write(durable_dir / "a.txt", "a\n")
    with pytest.raises(PackError) as caught:
        pack(durable_dir, original_root=original_root)
    assert any("ephemeral original_path" in message for message in caught.value.messages)
    assert not (durable_dir / MANIFEST_NAME).exists()


def test_origins_ephemeral_path_fails(durable_dir: Path):
    _write(durable_dir / "a.txt", "a\n")
    origins = durable_dir.parent / "bad-origins.tsv"
    _write(origins, "path\toriginal_path\na.txt\t/tmp/a.txt\n")
    with pytest.raises(PackError) as caught:
        pack(durable_dir, original_root=ORIGIN, origins_file=origins)
    assert any("ephemeral original_path" in message for message in caught.value.messages)


def test_bad_origins_header(durable_dir: Path):
    _write(durable_dir / "a.txt", "a\n")
    origins = durable_dir.parent / "bad-header.tsv"
    _write(origins, "file\tfrom\na.txt\t/archives/ENV-A/staging/a.txt\n")
    with pytest.raises(PackError) as caught:
        pack(durable_dir, origins_file=origins)
    assert any("origins file header" in message for message in caught.value.messages)


def test_rejects_symlink_and_lock(durable_dir: Path):
    _write(durable_dir / "notes.txt", "hi\n")
    (durable_dir / "link.txt").symlink_to(durable_dir / "notes.txt")
    with pytest.raises(PackError) as caught:
        pack(durable_dir, original_root=ORIGIN)
    assert any("symlink" in message for message in caught.value.messages)

    (durable_dir / "link.txt").unlink()
    _write(durable_dir / ".LOCK", "actor: ENV-A:archivist\n")
    with pytest.raises(PackError) as caught:
        pack(durable_dir, original_root=ORIGIN)
    assert any("lock" in message for message in caught.value.messages)


def test_empty_package_is_header_only(durable_dir: Path):
    rows = pack(durable_dir, original_root=ORIGIN)
    assert rows == []
    text = (durable_dir / MANIFEST_NAME).read_text(encoding="utf-8")
    assert text == "path\tsize\tmd5\toriginal_path\tmtime\n"


def test_long_bullet_in_ordinary_markdown_is_allowed(durable_dir: Path):
    _write(durable_dir / "README.md", "- " + ("x" * 600) + "\n")
    rows = pack(durable_dir, original_root=ORIGIN)
    assert [row["path"] for row in rows] == ["README.md"]


def test_fenced_bullet_is_not_a_fact(durable_dir: Path):
    body = "```\n- " + ("x" * 600) + "\n```\n- short\n"
    _write(
        durable_dir / "demo__ENV-A-archivist__2026-04-02.md",
        _workstream(body),
    )
    facts = extract_facts((durable_dir / "demo__ENV-A-archivist__2026-04-02.md").read_text(encoding="utf-8"))
    assert any(fact == "short" for _, fact in facts)
    assert all(len(fact) < HARD_CAP for _, fact in facts)
    pack(durable_dir, original_root=ORIGIN)


def test_decision_prose_is_not_linted(durable_dir: Path):
    prose = "2026-04-02 - " + ("y" * 800) + ". Reason: needed.\n"
    _write(
        durable_dir / "demo__ENV-A-archivist__2026-04-02.md",
        _workstream("- short fact\n") + "\n## Decisions\n\n" + prose,
    )
    pack(durable_dir, original_root=ORIGIN)


@pytest.mark.parametrize(
    ("length", "kwargs", "fragment"),
    [
        (420, {}, None),
        (421, {}, "fact budget of 420"),
        (499, {}, "fact budget of 420"),
        (500, {}, "hard cap of 499"),
        (499, {"max_fact_chars": 499}, None),
        (500, {"max_fact_chars": 499}, "hard cap of 499"),
    ],
)
def test_fact_budget_and_hard_cap(durable_dir: Path, length: int, kwargs: dict, fragment: str | None):
    name = "demo__ENV-A-archivist__2026-04-02.md"
    _write(durable_dir / name, _workstream("- " + ("a" * length) + "\n"))
    if fragment is None:
        pack(durable_dir, original_root=ORIGIN, **kwargs)
        return
    with pytest.raises(PackError) as caught:
        pack(durable_dir, original_root=ORIGIN, **kwargs)
    assert any(fragment in message for message in caught.value.messages)
    if "hard cap" in fragment:
        assert all("fact budget" not in message for message in caught.value.messages)
    assert not (durable_dir / MANIFEST_NAME).exists()


def test_fact_over_420_is_the_default_budget():
    assert DEFAULT_MAX_FACT_CHARS == 420
    assert HARD_CAP == 500


def test_lint_cmd_delegates(durable_dir: Path):
    name = "demo__ENV-A-archivist__2026-04-02.md"
    _write(durable_dir / name, _workstream("- " + ("a" * 600) + "\n"))
    ok = f'{sys.executable} -c "import sys; raise SystemExit(0)"'
    pack(durable_dir, original_root=ORIGIN, lint_cmd=ok)
    assert (durable_dir / MANIFEST_NAME).is_file()

    (durable_dir / MANIFEST_NAME).unlink()
    bad = f'{sys.executable} -c "import sys; raise SystemExit(1)"'
    with pytest.raises(PackError) as caught:
        pack(durable_dir, original_root=ORIGIN, lint_cmd=bad)
    assert any("lint command failed" in message for message in caught.value.messages)


def test_budget_cannot_reach_hard_cap(durable_dir: Path):
    _write(durable_dir / "demo__ENV-A-archivist__2026-04-02.md", _workstream("- short\n"))
    with pytest.raises(PackError) as caught:
        pack(durable_dir, original_root=ORIGIN, max_fact_chars=500)
    assert any("fact budget must be" in message for message in caught.value.messages)


def test_workstream_name_requires_date_and_hyphen():
    assert is_workstream_name("north-water__STUDIO-A-editor__2026-04-02.md")
    assert not is_workstream_name("HANDOFF-README.md")
    assert not is_workstream_name("demo__editor__2026-04-02.md")


def test_rejects_symlinked_package_directory(durable_dir: Path):
    stage = durable_dir / "stage"
    stage.mkdir()
    _write(stage / "a.txt", "a\n")
    link = durable_dir / "linked"
    link.symlink_to(stage, target_is_directory=True)
    with pytest.raises(PackError) as caught:
        pack(link, original_root=ORIGIN)
    assert any("symlink" in message for message in caught.value.messages)
    assert not (stage / MANIFEST_NAME).exists()


def test_lint_cmd_split_uses_platform_posix(durable_dir: Path, monkeypatch):
    _write(durable_dir / "demo__ENV-A-archivist__2026-04-02.md", _workstream("- short\n"))
    seen: dict[str, object] = {}
    real_split = shlex.split

    def wrapped(command, *args, **kwargs):
        seen["posix"] = kwargs.get("posix")
        return real_split(command, *args, **kwargs)

    monkeypatch.setattr("pack_handoff.shlex.split", wrapped)
    pack(
        durable_dir,
        original_root=ORIGIN,
        lint_cmd=f'{sys.executable} -c "import sys; raise SystemExit(0)"',
    )
    assert seen["posix"] is (os.name != "nt")


def test_size_comes_from_bytes_read(durable_dir: Path, monkeypatch):
    _write(durable_dir / "notes.txt", "hello\n")
    real_stat = os.stat

    class _Stat:
        def __init__(self, real):
            self._real = real

        def __getattr__(self, name):
            if name == "st_size":
                return self._real.st_size + 50
            return getattr(self._real, name)

    def lying(path, *args, **kwargs):
        return _Stat(real_stat(path, *args, **kwargs))

    monkeypatch.setattr(os, "stat", lying)
    rows = pack(durable_dir, original_root=ORIGIN)
    assert rows[0]["size"] == "6"


def test_manifest_replace_is_atomic(durable_dir: Path, monkeypatch):
    _write(durable_dir / "notes.txt", "hello\n")
    calls: list[str] = []
    real_replace = os.replace

    def wrapped(src, dst):
        calls.append(Path(dst).name)
        return real_replace(src, dst)

    monkeypatch.setattr("pack_handoff.os.replace", wrapped)
    pack(durable_dir, original_root=ORIGIN)
    assert "MANIFEST.tsv" in calls
    assert list(durable_dir.glob(".MANIFEST.tsv.*.tmp")) == []

    before = (durable_dir / MANIFEST_NAME).read_bytes()
    _write(durable_dir / "notes.txt", "hello!!\n")

    def boom(_src, _dst):
        raise OSError("replace failed")

    monkeypatch.setattr("pack_handoff.os.replace", boom)
    with pytest.raises(OSError, match="replace failed"):
        pack(durable_dir, original_root=ORIGIN)
    assert (durable_dir / MANIFEST_NAME).read_bytes() == before
    assert list(durable_dir.glob(".MANIFEST.tsv.*.tmp")) == []


def test_cli_pack(durable_dir: Path):
    _write(durable_dir / "notes.txt", "hello\n")
    code = main([str(durable_dir), "--write-md5", "--original-root", ORIGIN])
    assert code == 0
    script = ROOT / "scripts" / "pack_handoff.py"
    completed = subprocess.run(
        [sys.executable, str(script), str(durable_dir), "--original-root", ORIGIN],
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0
    assert completed.stdout.strip() == "wrote MANIFEST.tsv (1 file)"
