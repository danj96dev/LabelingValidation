"""Version and build identity.

The version has one source: `mivt_core.__version__`. Release builds add `build-info.json`
next to the executable (written by build/nuitka/build.py) with the commit and build time;
running from source reports `build: "source"`.
"""

from __future__ import annotations

import json
import sys
from functools import cache
from pathlib import Path

from mivt_core import __version__


def _compiled() -> bool:
    return "__compiled__" in globals()


@cache
def build_info() -> dict:
    info: dict = {"version": __version__, "build": "source"}
    if _compiled():
        f = Path(sys.executable).resolve().parent / "build-info.json"
        try:
            info.update(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            info["build"] = "compiled, build-info.json missing"
    return info


def version_string() -> str:
    """`0.1.0 (source)` or `0.1.0 (3fa2c1d9e0+dirty, built 2026-12-22)`."""
    i = build_info()
    if "commit" not in i:
        return f"{i['version']} ({i['build']})"
    dirty = "+dirty" if i.get("dirty") else ""
    return f"{i['version']} ({i['commit'][:10]}{dirty}, built {i.get('built_at', '?')[:10]})"
