from __future__ import annotations

import re
from pathlib import Path

from pack_handoff import extract_facts, is_ephemeral_path, is_workstream_name
from verify_handoff import COLUMNS, verify

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "two-studio-handoff"
ARCHIVE = EXAMPLE / "archive-root"
MTIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(Z|[+-]\d{2}:\d{2})$")
ENTRY = re.compile(
    r"^- (\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2})) "
    r"\| ([A-Za-z0-9][A-Za-z0-9._-]*:[A-Za-z0-9][A-Za-z0-9._-]*) "
    r"\| (HANDOFF|OFFLOAD|NOTE) \| (verified|unverified) \| \S"
)
HEADINGS = (
    "## Goal",
    "## Decisions",
    "## Final results",
    "## Workstream-only rules",
    "## Stale or superseded",
)


def _packages():
    return {
        "STUDIO-A-north-water-001": 4,
        "STUDIO-A-north-water-002": 3,
    }


def test_example_packages_verify():
    for name, count in _packages().items():
        result = verify(ARCHIVE / "packages" / name)
        assert result.errors == [], result.errors
        assert result.summary() == f"{count}/{count} OK"
        assert result.success


def test_example_manifest_schema_and_durable_origins():
    for name in _packages():
        package = ARCHIVE / "packages" / name
        text = (package / "MANIFEST.tsv").read_text(encoding="utf-8")
        lines = text.splitlines()
        assert tuple(lines[0].split("\t")) == COLUMNS
        for line in lines[1:]:
            cols = dict(zip(COLUMNS, line.split("\t")))
            assert not cols["path"].startswith("/")
            assert ".." not in cols["path"]
            assert not is_ephemeral_path(cols["original_path"])
            assert cols["original_path"].startswith(
                "/archives/STUDIO-A/projects/north-water/staging/"
            )
            assert MTIME.match(cols["mtime"])
            payload = package / cols["path"]
            assert payload.is_file()
            sidecar = Path(str(payload) + ".md5")
            assert sidecar.is_file()
            assert sidecar.read_text(encoding="utf-8").split()[0] == cols["md5"]


def test_example_workstreams_follow_the_exchange_rules():
    files = sorted((ARCHIVE / "packages").glob("**/*__*__*.md"))
    assert len(files) == 2
    dates = []
    for path in files:
        assert is_workstream_name(path.name)
        text = path.read_text(encoding="utf-8")
        assert "Authority:" in text
        assert "not a full memory merge" in text
        for heading in HEADINGS:
            assert heading in text
        facts = extract_facts(text)
        assert facts
        assert all(len(fact) <= 420 for _, fact in facts)
        assert all(len(fact) < 500 for _, fact in facts)
        decision_dates = [
            line[:10]
            for line in text.splitlines()
            if re.match(r"^\d{4}-\d{2}-\d{2} - ", line)
        ]
        assert decision_dates == sorted(decision_dates)
        dates.append(path.name)
    assert "2026-04-02" in dates[0]
    assert "2026-04-09" in dates[1]


def test_second_drop_does_not_overwrite_the_first():
    outbox = ARCHIVE / "workstream-exchange" / "outbox-STUDIO-A"
    first = "north-water__STUDIO-A-editor__2026-04-02.md"
    second = "north-water__STUDIO-A-editor__2026-04-09.md"
    assert (outbox / first).is_file()
    assert (outbox / second).is_file()
    package_first = ARCHIVE / "packages" / "STUDIO-A-north-water-001" / first
    package_second = ARCHIVE / "packages" / "STUDIO-A-north-water-002" / second
    assert (outbox / first).read_bytes() == package_first.read_bytes()
    assert (outbox / second).read_bytes() == package_second.read_bytes()
    assert (outbox / (first + ".md5")).read_bytes() == (Path(str(package_first) + ".md5")).read_bytes()
    assert package_first.read_bytes() != package_second.read_bytes()
    assert (ARCHIVE / "packages" / "STUDIO-A-north-water-001").is_dir()
    assert (ARCHIVE / "packages" / "STUDIO-A-north-water-002").is_dir()
    assert (ARCHIVE / "workstream-exchange" / "outbox-STUDIO-B" / "README.md").is_file()


def test_catalog_row_and_coordination_log():
    catalog = (ARCHIVE / "CATALOG.md").read_text(encoding="utf-8")
    assert "STUDIO-A-north-water-001" in catalog
    assert "STUDIO-A-north-water-002" in catalog
    assert "packages/STUDIO-A-north-water-001" in catalog
    log = (ARCHIVE / "_COORDINATION-LOG.md").read_text(encoding="utf-8")
    actions = []
    for line in log.splitlines():
        if not line.startswith("- "):
            continue
        assert ENTRY.match(line), line
        actions.append(line.split("|")[2].strip())
    assert actions == ["OFFLOAD", "HANDOFF", "NOTE", "OFFLOAD", "HANDOFF", "NOTE"]
    assert "added 5, skipped 0, conflicts 0" in log
    assert "added 1, skipped 1, conflicts 1" in log
    assert "Kept the newer master file name" in log


def test_index_backups_are_prefixes_and_no_lock_remains():
    assert list(ARCHIVE.rglob(".LOCK")) == []
    backups = ARCHIVE / "_index-backups"
    log = (ARCHIVE / "_COORDINATION-LOG.md").read_text(encoding="utf-8")
    log_backups = sorted(backups.glob("*_COORDINATION-LOG.md"))
    assert len(log_backups) == 6
    previous = ""
    for path in log_backups:
        text = path.read_text(encoding="utf-8")
        assert log.startswith(text)
        assert text.startswith(previous)
        assert len(text) > len(previous)
        previous = text
    assert previous != log

    catalog = (ARCHIVE / "CATALOG.md").read_text(encoding="utf-8")
    catalog_backups = sorted(backups.glob("*__CATALOG.md"))
    assert len(catalog_backups) == 2
    first = catalog_backups[0].read_text(encoding="utf-8")
    second = catalog_backups[1].read_text(encoding="utf-8")
    assert "north-water-001" not in first
    assert "north-water-001" in second
    assert "north-water-002" not in second
    assert catalog.startswith(second)
    assert second.startswith(first)


def _subject_key(fact: str) -> str:
    text = re.sub(r" \(imported from [^)]+, \d{4}-\d{2}-\d{2}\)$", "", fact.strip())
    colon = text.find(":")
    is_at = text.find(" is ")
    indexes = [index for index in (colon, is_at) if index >= 0]
    if not indexes:
        return text.casefold()
    return text[: min(indexes)].strip().casefold()


def test_tombstones_keep_the_subject_key():
    spec = (ROOT / "WORKSTREAM-EXCHANGE.md").read_text(encoding="utf-8")
    assert "leftmost" in spec
    assert "neither delimiter" in spec
    assert "same calendar day" in spec
    assert "Unicode code-point order" in spec
    template = (ROOT / "templates" / "workstream-export.md").read_text(encoding="utf-8")
    assert "<subject key>: superseded" in template

    second = (
        ARCHIVE / "packages" / "STUDIO-A-north-water-002" / "north-water__STUDIO-A-editor__2026-04-09.md"
    ).read_text(encoding="utf-8")
    final = second.split("## Final results", 1)[1].split("## Workstream-only rules", 1)[0]
    stale = second.split("## Stale or superseded", 1)[1]
    final_keys = {_subject_key(fact) for _, fact in extract_facts(final)}
    stale_facts = [fact for _, fact in extract_facts(stale)]
    assert _subject_key(stale_facts[0]) == "master file name"
    assert "master file name" in final_keys
    assert "superseded" not in _subject_key(stale_facts[0])

    first = (
        ARCHIVE / "packages" / "STUDIO-A-north-water-001" / "north-water__STUDIO-A-editor__2026-04-02.md"
    ).read_text(encoding="utf-8")
    for _, fact in extract_facts(first.split("## Stale or superseded", 1)[1]):
        assert fact.find(":") != -1
        assert _subject_key(fact) == fact.split(":", 1)[0].strip().casefold()
        if " is " in fact:
            assert fact.find(":") < fact.find(" is ")


def test_prefixes_do_not_collide():
    names = sorted(path.name for path in (ARCHIVE / "packages").iterdir())
    assert names == ["STUDIO-A-north-water-001", "STUDIO-A-north-water-002"]
    assert all(name.startswith("STUDIO-A-") for name in names)
    outboxes = [path.name for path in (ARCHIVE / "workstream-exchange").iterdir()]
    assert sorted(outboxes) == ["outbox-STUDIO-A", "outbox-STUDIO-B"]
