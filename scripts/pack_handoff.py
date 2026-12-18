#!/usr/bin/env python3
"""Pack a durable staged directory into MANIFEST.tsv.

The script is intentionally dependency-free (Python 3.9+ standard library)
so an environment can copy this one file and run it.

Typical use:

    python scripts/pack_handoff.py /archives/ENV-A/staging/drop-001 --write-md5
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shlex
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

MANIFEST_NAME = "MANIFEST.tsv"
COLUMNS = ("path", "size", "md5", "original_path", "mtime")
DEFAULT_MAX_FACT_CHARS = 420
HARD_CAP = 500  # importable facts must be strictly shorter than this

EPHEMERAL_COMPONENTS = frozenset({"tmp", "temp", "build", "dist", "cache", ".cache"})
EPHEMERAL_PREFIXES = ("/tmp", "/var/tmp", "/private/tmp", "/dev/shm")

WORKSTREAM_NAME = re.compile(r"^.+__.+-.+__\d{4}-\d{2}-\d{2}\.md$")
BULLET = re.compile(r"^\s*[-*+]\s+(\S.*?)\s*$")
FENCE = re.compile(r"^\s*```")


class PackError(Exception):
    """One or more pack validations failed. Nothing was written."""

    def __init__(self, messages: list[str]) -> None:
        self.messages = list(messages)
        super().__init__("\n".join(self.messages))


def hash_file(path: Path) -> tuple[str, int]:
    """MD5 and byte count from one streaming read. The size is not taken from stat."""

    digest = hashlib.md5()
    size = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            size += len(chunk)
            digest.update(chunk)
    return digest.hexdigest(), size


def file_md5(path: Path) -> str:
    digest, _size = hash_file(path)
    return digest


def iso_mtime(path: Path) -> str:
    stamp = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).replace(microsecond=0)
    return stamp.isoformat()


def normalize_slashes(value: str) -> str:
    return value.replace("\\", "/")


def is_ephemeral_path(original: str) -> bool:
    """True when a path is /tmp or a build, dist, or cache location.

    Comparison uses whole path components, so a directory named "rebuild"
    is durable while a directory named "build" is not.
    """

    raw = normalize_slashes(original).strip()
    if raw.startswith("./"):
        raw = raw[2:]
    if not raw:
        return True
    lowered = raw.lower()
    for prefix in EPHEMERAL_PREFIXES:
        if lowered == prefix or lowered.startswith(prefix + "/"):
            return True
    parts = [part for part in lowered.split("/") if part not in ("", ".")]
    if parts and re.fullmatch(r"[a-z]:", parts[0]):
        parts = parts[1:]
    return any(part in EPHEMERAL_COMPONENTS for part in parts)


def sidecar_text(digest: str, filename: str) -> str:
    return f"{digest}  {filename}\n"


def is_workstream_name(name: str) -> bool:
    return WORKSTREAM_NAME.match(name) is not None


def extract_facts(text: str) -> list[tuple[int, str]]:
    """Return (line_number, fact) for bullet lines outside fenced code."""

    facts: list[tuple[int, str]] = []
    fenced = False
    for line_no, line in enumerate(text.splitlines(), start=1):
        if FENCE.match(line):
            fenced = not fenced
            continue
        if fenced:
            continue
        match = BULLET.match(line)
        if match:
            facts.append((line_no, match.group(1)))
    return facts


def _write_text(path: Path, text: str) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _write_atomic(path: Path, text: str) -> None:
    """Write UTF-8 bytes via a same-directory temp file, fsync, and replace."""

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


def _iter_files(package_dir: Path) -> tuple[list[Path], list[str]]:
    files: list[Path] = []
    errors: list[str] = []
    for path in package_dir.rglob("*"):
        rel = path.relative_to(package_dir)
        if any(part == "_index-backups" for part in rel.parts):
            continue
        if path.is_symlink():
            errors.append(f"symlink not allowed: {rel.as_posix()}")
            continue
        if path.is_dir() or not path.is_file():
            continue
        if path.name == ".LOCK":
            errors.append(f"refusing to pack while a lock is present: {rel.as_posix()}")
            continue
        if path.name == MANIFEST_NAME and path.parent == package_dir:
            continue
        if path.name.endswith(".md5"):
            continue
        files.append(path)
    files.sort(key=lambda item: item.relative_to(package_dir).as_posix())
    return files, errors


def load_origins(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        raise PackError([f"origins file is empty: {path}"])
    header = lines[0].split("\t")
    if header != ["path", "original_path"]:
        raise PackError(["origins file header must be: path<TAB>original_path"])
    mapping: dict[str, str] = {}
    for index, line in enumerate(lines[1:], start=2):
        cols = line.split("\t")
        if len(cols) != 2 or not cols[0] or not cols[1]:
            raise PackError([f"origins file row {index} must have 2 non-empty columns"])
        mapping[cols[0]] = normalize_slashes(cols[1])
    return mapping


def _original_for(
    rel: str,
    file_path: Path,
    original_root: str | None,
    origins: dict[str, str],
) -> str:
    if rel in origins:
        return origins[rel]
    if original_root is not None:
        root = normalize_slashes(original_root).rstrip("/")
        return f"{root}/{rel}"
    return normalize_slashes(str(file_path.resolve()))


def _lint(
    package_dir: Path,
    files: list[Path],
    max_fact_chars: int,
    lint_cmd: str | None,
) -> list[str]:
    errors: list[str] = []
    workstreams = [path for path in files if is_workstream_name(path.name)]
    if lint_cmd:
        try:
            argv = shlex.split(lint_cmd, posix=(os.name != "nt"))
        except ValueError as exc:
            return [f"could not parse lint command: {exc}"]
        if not argv:
            return ["lint command is empty"]
        for path in workstreams:
            try:
                completed = subprocess.run(
                    [*argv, str(path)],
                    capture_output=True,
                    text=True,
                )
            except FileNotFoundError:
                return [f"lint command not found: {argv[0]}"]
            if completed.returncode != 0:
                detail = (completed.stderr or completed.stdout).strip()
                rel = path.relative_to(package_dir).as_posix()
                suffix = f": {detail}" if detail else ""
                errors.append(f"lint command failed for {rel}{suffix}")
        return errors

    if max_fact_chars < 1 or max_fact_chars >= HARD_CAP:
        return [f"fact budget must be >= 1 and < {HARD_CAP}"]

    for path in workstreams:
        rel = path.relative_to(package_dir).as_posix()
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeError:
            errors.append(f"{rel} is not valid UTF-8")
            continue
        for line_no, fact in extract_facts(text):
            length = len(fact)
            if length >= HARD_CAP:
                errors.append(
                    f"{rel}:{line_no} exceeds hard cap of {HARD_CAP - 1} characters ({length})"
                )
            elif length > max_fact_chars:
                errors.append(
                    f"{rel}:{line_no} exceeds fact budget of {max_fact_chars} characters ({length})"
                )
    return errors


def _field_error(rel: str, row: dict[str, object]) -> str | None:
    for column in COLUMNS:
        value = str(row[column])
        if "\t" in value or "\n" in value or "\r" in value:
            return f"manifest field contains a tab or newline: {rel} {column}"
    return None


def pack(
    package_dir: Path | str,
    *,
    write_md5: bool = False,
    original_root: str | None = None,
    origins_file: Path | str | None = None,
    lint_cmd: str | None = None,
    max_fact_chars: int = DEFAULT_MAX_FACT_CHARS,
) -> list[dict[str, str]]:
    """Walk package_dir and write MANIFEST.tsv. Raise PackError on any problem.

    On failure the previous MANIFEST.tsv, if any, is left untouched.
    """

    package_dir = Path(package_dir)
    if package_dir.is_symlink():
        raise PackError([f"refusing to pack a symlinked package directory: {package_dir}"])
    if not package_dir.is_dir():
        raise PackError([f"package directory not found: {package_dir}"])
    if is_ephemeral_path(str(package_dir.resolve())):
        raise PackError(
            [f"refusing to pack an ephemeral staging directory: {package_dir.resolve()}"]
        )

    origins: dict[str, str] = {}
    if origins_file is not None:
        origins = load_origins(Path(origins_file))

    files, errors = _iter_files(package_dir)
    rows: list[dict[str, object]] = []
    for path in files:
        rel = path.relative_to(package_dir).as_posix()
        if rel.startswith("/") or ".." in Path(rel).parts:
            errors.append(f"unsafe path: {rel}")
            continue
        origin = _original_for(rel, path, original_root, origins)
        if is_ephemeral_path(origin):
            errors.append(f"ephemeral original_path: {rel} -> {origin}")
        digest, size = hash_file(path)
        row: dict[str, object] = {
            "path": rel,
            "size": size,
            "md5": digest,
            "original_path": origin,
            "mtime": iso_mtime(path),
            "_abs": path,
        }
        field_problem = _field_error(rel, row)
        if field_problem:
            errors.append(field_problem)
        rows.append(row)

    errors.extend(
        _lint(package_dir, files, max_fact_chars=max_fact_chars, lint_cmd=lint_cmd)
    )
    if errors:
        raise PackError(errors)

    if write_md5:
        for row in rows:
            payload = Path(str(row["_abs"]))
            _write_text(
                Path(str(payload) + ".md5"),
                sidecar_text(str(row["md5"]), payload.name),
            )

    public = [{column: str(row[column]) for column in COLUMNS} for row in rows]
    lines = ["\t".join(COLUMNS)]
    lines.extend("\t".join(row[column] for column in COLUMNS) for row in public)
    _write_atomic(package_dir / MANIFEST_NAME, "\n".join(lines) + "\n")
    return public


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Write MANIFEST.tsv for a durable staged handoff directory. "
            "Optionally write adjacent .md5 files and lint workstream bullets."
        )
    )
    parser.add_argument("package_dir", type=Path, help="Durable staged package directory")
    parser.add_argument(
        "--write-md5",
        action="store_true",
        help="Write an adjacent <file>.md5 sidecar for every payload file",
    )
    parser.add_argument(
        "--original-root",
        help="Durable root recorded as original_path (plus each relative path)",
    )
    parser.add_argument(
        "--origins",
        type=Path,
        help="TSV (path, original_path) overriding original_path per file",
    )
    parser.add_argument(
        "--lint-cmd",
        help=(
            "Delegate workstream lint to this command. The workstream file path "
            "is appended as the last argument. Replaces the built-in length check."
        ),
    )
    parser.add_argument(
        "--max-fact-chars",
        type=int,
        default=DEFAULT_MAX_FACT_CHARS,
        help=f"Built-in fact budget (default {DEFAULT_MAX_FACT_CHARS}, hard cap {HARD_CAP - 1})",
    )
    args = parser.parse_args(argv)
    try:
        rows = pack(
            args.package_dir,
            write_md5=args.write_md5,
            original_root=args.original_root,
            origins_file=args.origins,
            lint_cmd=args.lint_cmd,
            max_fact_chars=args.max_fact_chars,
        )
    except PackError as exc:
        for message in exc.messages:
            print(message, file=sys.stderr)
        return 1
    noun = "file" if len(rows) == 1 else "files"
    print(f"wrote {MANIFEST_NAME} ({len(rows)} {noun})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
