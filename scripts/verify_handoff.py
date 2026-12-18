#!/usr/bin/env python3
"""Verify a copied handoff package against MANIFEST.tsv.

Checks every row for exact byte size and MD5, compares adjacent <file>.md5
sidecars when they exist, and rejects a leftover .LOCK. Manifest paths must
stay inside the package: no drive letters, backslashes, or `..`. A symlink
in the payload or in a parent directory under the package is rejected.
Duplicate path rows are rejected. Prints "N/N OK". Exits 0 only when every
row matches and no lock remains.

Python 3.9+ standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from dataclasses import dataclass
from pathlib import Path

MANIFEST_NAME = "MANIFEST.tsv"
COLUMNS = ("path", "size", "md5", "original_path", "mtime")
MD5_TOKEN = re.compile(r"^([0-9a-fA-F]{32})\b")
_DRIVE_PREFIX = re.compile(r"^[A-Za-z]:")


@dataclass
class VerifyResult:
    ok: int
    total: int
    errors: list[str]

    def summary(self) -> str:
        return f"{self.ok}/{self.total} OK"

    @property
    def success(self) -> bool:
        return self.ok == self.total and not self.errors


def file_md5(path: Path) -> str:
    digest = hashlib.md5()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_sidecar(text: str) -> str | None:
    stripped = text.strip()
    if not stripped:
        return None
    match = MD5_TOKEN.match(stripped.splitlines()[0].strip())
    if not match:
        return None
    return match.group(1).lower()


def read_manifest(path: Path) -> list[dict[str, str]]:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    if not lines:
        raise ValueError("MANIFEST.tsv is empty")
    header = lines[0].split("\t")
    if tuple(header) != COLUMNS:
        raise ValueError(
            "MANIFEST.tsv header must be: path<TAB>size<TAB>md5<TAB>original_path<TAB>mtime"
        )
    rows: list[dict[str, str]] = []
    for index, line in enumerate(lines[1:], start=2):
        if not line.strip():
            continue
        cols = line.split("\t")
        if len(cols) != 5:
            raise ValueError(f"MANIFEST.tsv row {index} must have 5 columns")
        rows.append(dict(zip(COLUMNS, cols)))
    return rows


def unsafe_relative(rel: str) -> bool:
    """True for absolute paths, drive letters, backslashes, and `..` segments."""

    if not rel or rel.startswith(("/", "\\")):
        return True
    if "\\" in rel or ":" in rel:
        return True
    if _DRIVE_PREFIX.match(rel):
        return True
    parts = rel.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return True
    return False


def _inside(package_dir: Path, target: Path) -> bool:
    try:
        target.resolve().relative_to(package_dir.resolve())
    except ValueError:
        return False
    return True


def _chain_has_symlink(package_dir: Path, target: Path) -> bool:
    """True when the payload or a parent under the package is a symlink."""

    if target.is_symlink():
        return True
    root = package_dir.absolute()
    current = target.absolute().parent
    while current != root:
        try:
            current.relative_to(root)
        except ValueError:
            return False
        if current.is_symlink():
            return True
        if current.parent == current:
            return False
        current = current.parent
    return False


def check_row(package_dir: Path, row: dict[str, str]) -> str | None:
    rel = row["path"]
    if unsafe_relative(rel):
        return f"unsafe path: {rel}"
    target = package_dir.joinpath(*rel.split("/"))
    if _chain_has_symlink(package_dir, target):
        return f"symlink not allowed: {rel}"
    if not _inside(package_dir, target):
        return f"unsafe path: {rel}"
    if not target.is_file():
        return f"missing: {rel}"
    if not re.fullmatch(r"\d+", row["size"]):
        return f"bad size: {rel}"
    expected_size = int(row["size"])
    actual_size = target.stat().st_size
    if actual_size != expected_size:
        return f"size mismatch: {rel} (manifest {expected_size}, actual {actual_size})"
    if not re.fullmatch(r"[0-9a-fA-F]{32}", row["md5"]):
        return f"bad md5: {rel}"
    actual_md5 = file_md5(target)
    if actual_md5 != row["md5"].lower():
        return f"md5 mismatch: {rel}"
    sidecar = Path(str(target) + ".md5")
    if sidecar.is_file():
        try:
            recorded = parse_sidecar(sidecar.read_text(encoding="utf-8"))
        except UnicodeError:
            recorded = None
        if recorded != actual_md5:
            return f"sidecar mismatch: {rel}"
    return None


def verify(package_dir: Path | str) -> VerifyResult:
    package_dir = Path(package_dir)
    if not package_dir.is_dir():
        return VerifyResult(0, 0, [f"package directory not found: {package_dir}"])
    manifest = package_dir / MANIFEST_NAME
    if not manifest.is_file():
        return VerifyResult(0, 0, ["missing MANIFEST.tsv"])
    try:
        rows = read_manifest(manifest)
    except (UnicodeError, ValueError) as exc:
        return VerifyResult(0, 0, [str(exc)])

    errors: list[str] = []
    ok = 0
    seen: set[str] = set()
    for row in rows:
        rel = row["path"]
        if unsafe_relative(rel):
            errors.append(f"unsafe path: {rel}")
            continue
        if rel in seen:
            errors.append(f"duplicate path: {rel}")
            continue
        seen.add(rel)
        problem = check_row(package_dir, row)
        if problem:
            errors.append(problem)
        else:
            ok += 1

    locks = sorted(
        path.relative_to(package_dir).as_posix()
        for path in package_dir.rglob(".LOCK")
        if path.is_file() and path.name == ".LOCK"
    )
    errors.extend(f"leftover lock: {lock}" for lock in locks)
    return VerifyResult(ok, len(rows), errors)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify MANIFEST.tsv byte sizes and MD5 digests after a copy."
    )
    parser.add_argument("package_dir", type=Path, help="Directory that contains MANIFEST.tsv")
    args = parser.parse_args(argv)
    result = verify(args.package_dir)
    for error in result.errors:
        print(error, file=sys.stderr)
    print(result.summary())
    return 0 if result.success else 1


if __name__ == "__main__":
    sys.exit(main())
