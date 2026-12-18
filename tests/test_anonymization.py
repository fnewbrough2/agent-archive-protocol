"""Generic scans for machine paths, live contact data, and secret shapes.

An optional denylist file (one term per line) is read from
``AAP_EXTRA_DENYLIST_FILE``. When that variable is unset or blank, no extra
terms are applied. Blank lines and ``#`` comments in the file are ignored.
Matched extra terms are not printed back, so a private list can stay private.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", ".test-runs", ".pytest_cache", "__pycache__", ".venv", "venv"}

# Placeholders a document may use without naming a real home directory.
_PLACEHOLDER_NAMES = frozenset(
    {
        "example",
        "user",
        "username",
        "yourname",
        "your-name",
        "name",
        "placeholder",
        "me",
    }
)
# /home/<generic> is a role or a fixture, not a person's directory.
_GENERIC_HOME_NAMES = _PLACEHOLDER_NAMES | frozenset(
    {
        "admin",
        "default",
        "guest",
        "home",
        "nobody",
        "owner",
        "public",
        "root",
        "runner",
        "shared",
        "someone",
        "test",
        "ubuntu",
        "users",
    }
)
_MACOS_SHARED = frozenset({"shared"})

_USER_SEGMENT = r"([A-Za-z0-9._-]+)"
_HOME_PATTERNS = (
    ("users", re.compile(r"(?<![A-Za-z0-9])/Users/" + _USER_SEGMENT)),
    ("home", re.compile(r"(?<![A-Za-z0-9])/home/" + _USER_SEGMENT)),
    ("win", re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:\\Users\\" + _USER_SEGMENT, re.IGNORECASE)),
    ("win", re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:/Users/" + _USER_SEGMENT, re.IGNORECASE)),
)
_HOSTNAME = re.compile(r"\b(?:DESKTOP|LAPTOP)-[A-Z0-9]{4,}\b", re.IGNORECASE)
_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
_EXAMPLE_DOMAINS = frozenset(
    {
        "example.com",
        "example.org",
        "example.net",
        "example.edu",
    }
)
_SECRET_PATTERNS = (
    re.compile(r"-----BEGIN (?:[A-Z0-9]+ )?PRIVATE KEY-----"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z\-_]{30,}\b"),
)
_CURSOR_AGENT_LINK = re.compile(re.escape("cursor.com") + r"/agents/", re.IGNORECASE)


def _clean_name(name: str) -> str:
    return name.strip().strip(".,);:\"'`").casefold()


def _is_fake_domain(domain: str) -> bool:
    host = domain.casefold().rstrip(".")
    if host in _EXAMPLE_DOMAINS:
        return True
    if host.split(".")[-1] in {"example", "invalid", "localhost", "test"}:
        return True
    return host.endswith((".example.com", ".example.net", ".example.org"))


def _home_name_allowed(kind: str, name: str) -> bool:
    cleaned = _clean_name(name)
    if not cleaned or cleaned in {".", ".."}:
        return True
    if kind == "home":
        return cleaned in _GENERIC_HOME_NAMES
    return cleaned in _PLACEHOLDER_NAMES or cleaned in _MACOS_SHARED


def load_extra_terms() -> list[str]:
    raw = os.environ.get("AAP_EXTRA_DENYLIST_FILE", "").strip()
    if not raw:
        return []
    path = Path(raw)
    if not path.is_file():
        raise FileNotFoundError("AAP_EXTRA_DENYLIST_FILE does not exist")
    terms: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        term = line.strip()
        if not term or term.startswith("#"):
            continue
        terms.append(term)
    return terms


def _iter_text_files(root: Path):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if name not in SKIP_DIRS]
        for name in filenames:
            path = Path(dirpath) / name
            if path.is_symlink():
                continue
            data = path.read_bytes()
            if b"\0" in data:
                continue
            yield path, data.decode("utf-8")


def collect_hits(root: Path, extra_terms: list[str]) -> list[str]:
    hits: list[str] = []
    for path, text in _iter_text_files(root):
        rel = path.relative_to(root).as_posix()
        folded = text.casefold()
        for kind, pattern in _HOME_PATTERNS:
            for match in pattern.finditer(text):
                if not _home_name_allowed(kind, match.group(1)):
                    hits.append(f"{rel}: home directory path")
                    break
        if _HOSTNAME.search(text):
            hits.append(f"{rel}: hostname")
        for match in _EMAIL.finditer(text):
            if not _is_fake_domain(match.group(1)):
                hits.append(f"{rel}: email address")
                break
        if any(pattern.search(text) for pattern in _SECRET_PATTERNS):
            hits.append(f"{rel}: secret pattern")
        if _CURSOR_AGENT_LINK.search(text):
            hits.append(f"{rel}: cursor agent link")
        for term in extra_terms:
            if term.casefold() in folded:
                hits.append(f"{rel}: extra denylist term")
                break
    return hits


def test_repo_has_no_personal_paths_secrets_or_extra_denylist_terms():
    assert collect_hits(ROOT, load_extra_terms()) == []


def test_license_is_mit():
    lines = (ROOT / "LICENSE").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "MIT License"
    assert lines[2].startswith("Copyright (c) 2026 ")
    assert lines[2].endswith("and contributors")


def test_powershell_verifier_uses_md5_and_exit_codes():
    text = (ROOT / "scripts" / "Verify-Handoff.ps1").read_text(encoding="utf-8")
    assert "Get-FileHash" in text
    assert "-Algorithm MD5" in text
    assert "exit 0" in text
    assert "exit 1" in text
    assert "MANIFEST.tsv" in text


def test_placeholders_and_example_domains_are_allowed(tmp_path: Path):
    sample = "\n".join(
        [
            "/home/ubuntu/project",
            "/home/example/project",
            "/Users/example/project",
            "/Users/Shared/project",
            "C:\\Users\\example\\project",
            "C:/Users/example/project",
            "user@example.com",
            "owner@example.org",
            "owner@studio.example",
        ]
    )
    (tmp_path / "ok.md").write_text(sample + "\n", encoding="utf-8")
    assert collect_hits(tmp_path, []) == []


def test_real_paths_emails_hostnames_and_secrets_are_flagged(tmp_path: Path):
    person = "ada"
    sample = "\n".join(
        [
            "/home/" + person,
            "/Users/" + person,
            "C:\\Users\\" + person,
            person + "@" + "gmail.com",
            "DESKTOP-" + "AB12CD",
            "https://cursor.com" + "/agents/" + "abc",
            "ghp_" + ("a" * 20),
        ]
    )
    (tmp_path / "bad.md").write_text(sample + "\n", encoding="utf-8")
    blob = "\n".join(collect_hits(tmp_path, []))
    assert "home directory path" in blob
    assert "email address" in blob
    assert "hostname" in blob
    assert "cursor agent link" in blob
    assert "secret pattern" in blob
    assert person not in blob
    assert "gmail.com" not in blob


def test_extra_denylist_file_is_optional_and_does_not_echo_terms(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("AAP_EXTRA_DENYLIST_FILE", raising=False)
    assert load_extra_terms() == []

    denylist = tmp_path / "deny.txt"
    denylist.write_text("# note\n\nPurple-Marker\n", encoding="utf-8")
    monkeypatch.setenv("AAP_EXTRA_DENYLIST_FILE", str(denylist))
    assert load_extra_terms() == ["Purple-Marker"]

    root = tmp_path / "tree"
    root.mkdir()
    (root / "note.md").write_text("see the purple-marker here\n", encoding="utf-8")
    hits = collect_hits(root, load_extra_terms())
    assert hits == ["note.md: extra denylist term"]
    assert "Purple-Marker" not in "\n".join(hits)
    assert "purple-marker" not in "\n".join(hits)


def test_missing_extra_denylist_file_is_an_error(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("AAP_EXTRA_DENYLIST_FILE", str(tmp_path / "missing.txt"))
    try:
        load_extra_terms()
    except FileNotFoundError as exc:
        assert "AAP_EXTRA_DENYLIST_FILE" in str(exc)
    else:
        raise AssertionError("missing denylist file was ignored")
