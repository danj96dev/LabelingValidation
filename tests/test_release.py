"""Release metadata, license gate logic, the single-executable entry point and the desktop smoke."""

import ast
import importlib.util
import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

import mivt_core
from mivt_core.cli import build_parser, main
from mivt_core.verify import environment

ROOT = Path(__file__).resolve().parents[1]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod  # dataclasses look the module up
    spec.loader.exec_module(mod)
    return mod


sbom = _load("sbom", "build/release/sbom.py")
POLICY = tomllib.loads((ROOT / "build/release/license-policy.toml").read_text("utf-8"))


@pytest.mark.req("REL-1")
def test_one_version_everywhere(capsys):
    import mivt_desktop

    v = mivt_core.__version__
    for pkg in ("core", "desktop"):
        meta = tomllib.loads((ROOT / f"packages/{pkg}/pyproject.toml").read_text("utf-8"))
        assert meta["project"]["version"] == v, pkg
    assert mivt_desktop.__version__ == v
    assert sbom.project_version() == v  # what the build stamps into the executable
    assert environment()["mivt"].startswith(v)  # recorded in every result's provenance
    with pytest.raises(SystemExit):
        main(["--version"])
    assert capsys.readouterr().out.startswith(f"mivt {v} ")


@pytest.mark.req("REL-2")
@pytest.mark.parametrize(("name", "declared", "expected"), [
    ("x", "MIT", "MIT"),
    ("x", "BSD-3-Clause AND 0BSD AND MIT", "BSD-3-Clause AND 0BSD AND MIT"),
    ("x", "Apache-2.0 OR BSD-2-Clause", "Apache-2.0"),
    ("x", "GPL-3.0-only", ""),
    ("x", "MIT AND GPL-2.0-only", ""),
    ("x", "LGPL-3.0-only OR GPL-2.0-only", ""),  # weak copyleft only where named
    ("shiboken6", "LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only", "LGPL-3.0-only"),
    ("x", "Copyright (c) someone, all rights reserved", ""),  # prose needs [concluded]
    ("vtk", "BSD", "BSD-3-Clause"),  # concluded by policy
])
def test_license_policy(name, declared, expected):
    concluded, problem = sbom.conclude(name, declared, POLICY)
    assert concluded == expected
    assert bool(problem) == (expected == "")


@pytest.mark.req("REL-2")
def test_unattributed_files_are_reported(tmp_path):
    for d in ("numpy", "licenses"):
        (tmp_path / d).mkdir()
    for f in ("qt6core.dll", "mivt.exe", "vcruntime140.dll", "mystery.dll"):
        (tmp_path / f).touch()
    c = sbom.Component("numpy", "1", "pkg:pypi/numpy@1", "MIT", top_level={"numpy"})
    q = sbom.Component("pyside6", "1", "pkg:pypi/pyside6@1", "LGPL", basenames={"qt6core.dll"})
    assert sbom.unattributed(tmp_path, [c, q]) == ["mystery.dll"]


@pytest.mark.req("REL-3")
def test_executable_routes_every_cli_command_headless():
    tree = ast.parse((ROOT / "build/nuitka/mivt.py").read_text("utf-8"))
    routed = next(ast.literal_eval(n.value) for n in ast.walk(tree)
                  if isinstance(n, ast.Assign) and n.targets[0].id == "CLI_COMMANDS")
    sub = next(a for a in build_parser()._actions if a.dest == "cmd")
    assert set(sub.choices) | {"--version"} <= routed


@pytest.mark.req("UI-1")
def test_desktop_smoke_from_source(tmp_path):
    """The same self-test the compiled build runs: real window, VTK views, worker verification."""
    env = {**os.environ, "PYTHONUTF8": "1"}
    p = subprocess.run([sys.executable, "-m", "mivt_desktop", "--smoke-test", "--out", tmp_path],
                       capture_output=True, text=True, timeout=300, env=env)
    report = json.loads((tmp_path / "smoke.json").read_text("utf-8"))
    assert p.returncode == 0 and report["ok"], report
    assert report["build"]["version"] == mivt_core.__version__
