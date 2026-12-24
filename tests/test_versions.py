"""Melder and component are released together, so they carry the same version."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).parents[1]


def test_same_version():
    manifest = json.loads((ROOT / "custom_components/homelab/manifest.json").read_text())
    source = (ROOT / "custom_components/homelab/melder.py").read_text()
    assert re.search(r'^__version__ = "(.+)"$', source, re.M)[1] == manifest["version"]
