from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from pack_handoff import pack
from verify_handoff import COLUMNS, main, verify

PWSH = shutil.which("pwsh") or shutil.which("powershell")

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "/archives/ENV-A/staging/drop-001"


def _write(path: Path, text: str) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _packed(durable_dir: Path) -> Path:
    _write(durable_dir / "notes.txt", "hello\n")
    _write(durable_dir / "more.txt", "more\n")
    pack(durable_dir, write_md5=True, original_root=ORIGIN)
    return durable_dir


def test_verify_success_prints_n_of_n(durable_dir: Path):
    _packed(durable_dir)
    result = verify(durable_dir)
    assert result.errors == []
    assert result.success
    assert result.summary() == "2/2 OK"
    assert main([str(durable_dir)]) == 0


def test_verify_cli_subprocess(durable_dir: Path):
    _packed(durable_dir)
    completed = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "verify_handoff.py"), str(durable_dir)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0
    assert completed.stdout.strip() == "2/2 OK"
    assert completed.stderr == ""


def test_size_mismatch(durable_dir: Path):
    _packed(durable_dir)
    manifest = durable_dir / "MANIFEST.tsv"
    text = manifest.read_text(encoding="utf-8")
    # Bump the size of the first data row without touching the bytes.
    lines = text.splitlines()
    cols = lines[1].split("\t")
    assert cols[0]  # path
    cols[1] = str(int(cols[1]) + 5)
    lines[1] = "\t".join(cols)
    _write(manifest, "\n".join(lines) + "\n")
    result = verify(durable_dir)
    assert result.success is False
    assert result.summary() == "1/2 OK"
    assert any(message.startswith("size mismatch:") for message in result.errors)
    assert main([str(durable_dir)]) == 1


def test_md5_mismatch(durable_dir: Path):
    _packed(durable_dir)
    manifest = durable_dir / "MANIFEST.tsv"
    lines = manifest.read_text(encoding="utf-8").splitlines()
    cols = lines[1].split("\t")
    cols[2] = "0" + cols[2][1:]
    if cols[2] == lines[1].split("\t")[2]:
        cols[2] = "1" + cols[2][1:]
    lines[1] = "\t".join(cols)
    _write(manifest, "\n".join(lines) + "\n")
    result = verify(durable_dir)
    assert any(message.startswith("md5 mismatch:") for message in result.errors)
    assert result.success is False


def test_uppercase_md5_is_accepted(durable_dir: Path):
    _packed(durable_dir)
    manifest = durable_dir / "MANIFEST.tsv"
    lines = manifest.read_text(encoding="utf-8").splitlines()
    cols = lines[1].split("\t")
    cols[2] = cols[2].upper()
    lines[1] = "\t".join(cols)
    _write(manifest, "\n".join(lines) + "\n")
    assert verify(durable_dir).success


def test_missing_file(durable_dir: Path):
    _packed(durable_dir)
    (durable_dir / "notes.txt").unlink()
    result = verify(durable_dir)
    assert any(message == "missing: notes.txt" for message in result.errors)
    assert result.success is False
    assert result.ok == 1
    assert result.total == 2


def test_sidecar_mismatch(durable_dir: Path):
    _packed(durable_dir)
    _write(durable_dir / "notes.txt.md5", "0123456789abcdef0123456789abcdef  notes.txt\n")
    result = verify(durable_dir)
    assert any(message == "sidecar mismatch: notes.txt" for message in result.errors)
    assert result.success is False


def test_missing_sidecar_is_allowed(durable_dir: Path):
    _packed(durable_dir)
    (durable_dir / "notes.txt.md5").unlink()
    result = verify(durable_dir)
    assert result.success
    assert result.summary() == "2/2 OK"


def test_leftover_lock(durable_dir: Path):
    _packed(durable_dir)
    _write(durable_dir / ".LOCK", "actor: ENV-A:archivist\n")
    result = verify(durable_dir)
    assert result.ok == result.total
    assert result.summary() == "2/2 OK"
    assert result.success is False
    assert any(message.startswith("leftover lock:") for message in result.errors)
    assert main([str(durable_dir)]) == 1


def test_missing_manifest(durable_dir: Path):
    result = verify(durable_dir)
    assert result.summary() == "0/0 OK"
    assert result.errors == ["missing MANIFEST.tsv"]
    assert result.success is False


def test_bad_header(durable_dir: Path):
    _write(durable_dir / "MANIFEST.tsv", "path\tsize\n")
    result = verify(durable_dir)
    assert result.success is False
    assert any("header" in message for message in result.errors)


def test_manifest_columns_constant():
    assert COLUMNS == ("path", "size", "md5", "original_path", "mtime")


@pytest.mark.parametrize(
    "path_value",
    ["../notes.txt", "C:/Windows/notes.txt", "C:\\Windows\\notes.txt", "sub\\notes.txt", "/etc/passwd"],
)
def test_rejects_unsafe_manifest_paths(durable_dir: Path, path_value: str):
    _packed(durable_dir)
    manifest = durable_dir / "MANIFEST.tsv"
    lines = manifest.read_text(encoding="utf-8").splitlines()
    cols = lines[1].split("\t")
    cols[0] = path_value
    lines[1] = "\t".join(cols)
    _write(manifest, "\n".join(lines) + "\n")
    result = verify(durable_dir)
    assert any(message.startswith("unsafe path:") for message in result.errors)
    assert result.success is False


def test_rejects_duplicate_path(durable_dir: Path):
    _packed(durable_dir)
    manifest = durable_dir / "MANIFEST.tsv"
    lines = manifest.read_text(encoding="utf-8").splitlines()
    lines.append(lines[1])
    _write(manifest, "\n".join(lines) + "\n")
    result = verify(durable_dir)
    assert any(message.startswith("duplicate path:") for message in result.errors)
    assert result.ok == 2
    assert result.total == 3
    assert result.success is False


def test_rejects_signed_size(durable_dir: Path):
    _packed(durable_dir)
    manifest = durable_dir / "MANIFEST.tsv"
    lines = manifest.read_text(encoding="utf-8").splitlines()
    cols = lines[1].split("\t")
    cols[1] = "+5"
    lines[1] = "\t".join(cols)
    _write(manifest, "\n".join(lines) + "\n")
    result = verify(durable_dir)
    assert any(message.startswith("bad size:") for message in result.errors)
    assert result.success is False


def test_rejects_symlink_payload(durable_dir: Path):
    _write(durable_dir / "notes.txt", "hello\n")
    (durable_dir / "link.txt").symlink_to(durable_dir / "notes.txt")
    _write(
        durable_dir / "MANIFEST.tsv",
        "path\tsize\tmd5\toriginal_path\tmtime\n"
        "link.txt\t6\t"
        + ("0" * 32)
        + "\t/archives/ENV-A/staging/drop-001/link.txt\t2026-04-02T00:00:00+00:00\n",
    )
    result = verify(durable_dir)
    assert result.errors == ["symlink not allowed: link.txt"]


def test_rejects_symlink_parent(durable_dir: Path):
    outside = durable_dir.parent / f"outside-{durable_dir.name}"
    outside.mkdir()
    try:
        _write(outside / "notes.txt", "hello\n")
        (durable_dir / "nested").symlink_to(outside, target_is_directory=True)
        _write(
            durable_dir / "MANIFEST.tsv",
            "path\tsize\tmd5\toriginal_path\tmtime\n"
            "nested/notes.txt\t6\t"
            + ("0" * 32)
            + "\t/archives/ENV-A/staging/drop-001/notes.txt\t2026-04-02T00:00:00+00:00\n",
        )
        result = verify(durable_dir)
        assert result.errors == ["symlink not allowed: nested/notes.txt"]
    finally:
        link = durable_dir / "nested"
        if link.is_symlink():
            link.unlink()
        shutil.rmtree(outside, ignore_errors=True)


@pytest.mark.skipif(PWSH is None, reason="PowerShell is not installed")
def test_powershell_verifier_matches_python(durable_dir: Path):
    _packed(durable_dir)
    completed = subprocess.run(
        [
            PWSH,
            "-File",
            str(ROOT / "scripts" / "Verify-Handoff.ps1"),
            "-PackageDir",
            str(durable_dir),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip().splitlines()[-1] == "2/2 OK"
