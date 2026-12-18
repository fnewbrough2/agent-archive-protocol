from __future__ import annotations

import hashlib
import re
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


@pytest.fixture
def durable_dir(request):
    """A staging directory that is not /tmp and not a build, dist, or cache folder."""

    base = ROOT / ".test-runs"
    base.mkdir(exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", request.node.name)[:60]
    digest = hashlib.sha1(request.node.nodeid.encode("utf-8")).hexdigest()[:8]
    path = base / f"{safe}-{digest}"
    if path.exists():
        shutil.rmtree(path)
    path.mkdir()
    yield path
    shutil.rmtree(path, ignore_errors=True)
