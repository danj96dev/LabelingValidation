"""SBOM, license gate and third-party notices for a Nuitka build.

Usage:  uv run --group build python build/release/sbom.py [--report R] [--dist D] [--version V]

Reads what Nuitka actually bundled (compilation-report.xml), not the dependency tree: VTK declares
matplotlib, for example, but the build excludes it. Writes:
  build/out/sbom.cdx.json                  CycloneDX 1.6
  <dist>/licenses/THIRD_PARTY_NOTICES.md   notices, incl. the LGPL relinking note
  <dist>/licenses/<component>/...          each component's own license files
Exits 1 if any shipped component or file is not covered by license-policy.toml.
"""

from __future__ import annotations

import argparse
import importlib.metadata as md
import json
import re
import shutil
import sys
import tomllib
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "build" / "out"
LICENSE_FILE = re.compile(r"(^|/)(LICEN[CS]E|COPYING|NOTICE|AUTHORS|ThirdPartyNotices)[^/]*$",
                          re.I)
# Nuitka drops the ABI tag of top-level extension modules (_CharLS.cp312-win_amd64.pyd -> .pyd)
ABI_TAG = re.compile(r"\.(cpython-\d+|cp\d+|abi3)[^.]*(?=\.(pyd|so)$)", re.I)
MSVC_RUNTIME = re.compile(r"^(vcruntime|msvcp|concrt|vccorlib)\d.*\.dll$", re.I)
OWN_FILES = {"mivt", "mivt.exe", "licenses", "build-info.json"}


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


@dataclass
class Component:
    name: str
    version: str
    purl: str
    declared: str  # what the metadata says (may be prose)
    concluded: str = ""  # SPDX alternative we use it under
    license_files: list[tuple[Path, str]] = field(default_factory=list)  # (source, dest name)
    top_level: set[str] = field(default_factory=set)  # lower-cased top-level dist entries
    basenames: set[str] = field(default_factory=set)
    problems: list[str] = field(default_factory=list)


# --- license evaluation -----------------------------------------------------------------------

def conclude(name: str, declared: str, policy: dict) -> tuple[str, str]:
    """Return (concluded SPDX expression, problem). Picks the first OR alternative whose terms are
    all allowed; weak copyleft only where [copyleft] names the component."""
    expr = policy.get("concluded", {}).get(name) or declared
    if not expr or not re.fullmatch(r"[A-Za-z0-9.+\- ()]+", expr):
        return "", f"no SPDX license expression (declared: {declared[:60]!r}); add to [concluded]"
    allowed = set(policy["allowed"])
    copyleft = policy.get("copyleft", {}).get(name)
    alternatives = [a.strip(" ()") for a in expr.split(" OR ")]
    for alt in alternatives:
        terms = [t.strip(" ()") for t in alt.split(" AND ")]
        if all(t in allowed or t == copyleft for t in terms):
            return alt, ""
    return "", f"license {expr!r} not allowed by policy"


# --- collecting components --------------------------------------------------------------------

def bundled_distributions(report: Path) -> tuple[list[tuple[str, str]], dict]:
    root = ET.parse(report).getroot()
    dists = [(d.get("name"), d.get("version")) for d in root.iter("distribution")]
    py = root.find("python")
    meta = {"nuitka": root.get("nuitka_version"),
            "python": py.get("python_version") if py is not None else sys.version.split()[0]}
    return sorted(set(dists), key=lambda d: norm(d[0])), meta


def pip_component(name: str, version: str, policy: dict) -> Component:
    key = norm(name)
    try:
        d = md.distribution(name)
    except md.PackageNotFoundError:
        c = Component(key, version, f"pkg:pypi/{key}@{version}", "")
        c.problems.append("not installed in the build environment")
        return c
    m = d.metadata
    declared = m.get("License-Expression") or (m.get("License") or "").strip()
    c = Component(key, d.version, f"pkg:pypi/{key}@{d.version}", declared)
    if d.version != version:
        c.problems.append(f"report says {version}, environment has {d.version}")
    c.concluded, problem = conclude(key, declared if "\n" not in declared else "", policy)
    if problem:
        c.problems.append(problem)
    skip = set(policy.get("skip_license_files", {}).get(key, []))
    for f in d.files or []:
        s = str(f).replace("\\", "/")
        top = s.split("/", 1)[0]
        if not top.endswith((".dist-info", "..")):
            c.top_level.add(top.lower())
            base = s.rsplit("/", 1)[-1].lower()
            c.basenames |= {base, ABI_TAG.sub("", base)}
        if LICENSE_FILE.search(s) and not s.endswith(".py") and Path(s).name not in skip:
            dest = s.split(".dist-info/licenses/", 1)[-1].split(".dist-info/", 1)[-1]
            c.license_files.append((Path(f.locate()), dest))
    for extra in policy.get("license_files", {}).get(key, []):
        c.license_files.append((HERE / extra, Path(extra).name))
    if not c.license_files:
        c.problems.append("no license file found")
    return c


def runtime_components(policy: dict, python_version: str, dist: Path | None) -> list[Component]:
    """CPython (and the libraries its license file covers) and, on Windows, the MSVC runtime."""
    base = Path(sys.base_prefix)
    lic = next((p for p in (base / "LICENSE.txt", base / "LICENSE",
                            base / "lib" / f"python{sys.version_info[0]}.{sys.version_info[1]}"
                            / "LICENSE.txt") if p.is_file()), None)
    py = Component("cpython", python_version, f"pkg:generic/cpython@{python_version}", "PSF-2.0",
                   concluded="PSF-2.0")
    py.license_files = [(lic, "LICENSE.txt")] if lic else []
    if not lic:
        py.problems.append("CPython LICENSE file not found")
    for folder in (base, base / "DLLs", base / "lib"):
        if folder.is_dir():
            py.basenames |= {p.name.lower() for p in folder.iterdir() if p.is_file()}
    comps = [py]
    if dist is not None and any(MSVC_RUNTIME.match(p.name) for p in dist.iterdir()):
        comps.append(Component("msvc-runtime", "", "pkg:generic/msvc-runtime",
                               "LicenseRef-MSVC-Redistributable",
                               concluded="LicenseRef-MSVC-Redistributable"))
    for c in comps:
        if c.concluded not in policy["allowed"]:
            c.problems.append(f"license {c.concluded!r} not allowed by policy")
    return comps


def unattributed(dist: Path, comps: list[Component]) -> list[str]:
    """Top-level entries of the build folder that no component accounts for."""
    tops = set().union(*(c.top_level for c in comps))
    bases = set().union(*(c.basenames for c in comps))
    return sorted(p.name for p in dist.iterdir()
                  if p.name not in OWN_FILES and not MSVC_RUNTIME.match(p.name)
                  and p.name.lower() not in tops and p.name.lower() not in bases)


# --- outputs ----------------------------------------------------------------------------------

def cyclonedx(comps: list[Component], version: str, meta: dict) -> dict:
    def entry(c: Component) -> dict:
        e = {"type": "library", "bom-ref": c.purl, "name": c.name, "purl": c.purl,
             "licenses": [{"expression": c.concluded or c.declared or "NOASSERTION"}],
             "properties": [{"name": "mivt:declared-license", "value": c.declared[:200]}]}
        if c.version:
            e["version"] = c.version
        return e

    return {
        "bomFormat": "CycloneDX", "specVersion": "1.6",
        "serialNumber": f"urn:uuid:{uuid.uuid4()}", "version": 1,
        "metadata": {
            "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
            "tools": {"components": [{"type": "application", "name": "mivt build/release/sbom.py"},
                                     {"type": "application", "name": "nuitka",
                                      "version": meta.get("nuitka") or ""}]},
            "component": {"type": "application", "name": "mivt", "version": version,
                          "bom-ref": f"pkg:generic/mivt@{version}"},
        },
        "components": [entry(c) for c in comps],
    }


NOTICES_HEAD = """# Third-party notices

mivt {version} bundles the components below. Each component's license texts are in the folder of
the same name next to this file. This list is generated from the build (`build/release/sbom.py`);
the machine-readable version is `sbom.cdx.json`.

## Qt and PySide6 (LGPL-3.0): replacing them

Qt, PySide6 and Shiboken6 are used under the GNU Lesser General Public License v3
(`pyside6-essentials/LGPL-3.0.txt`, which supplements `GPL-3.0.txt`). They are shipped unmodified,
from the PySide6-Essentials {pyside} wheel, as separate dynamically loaded libraries:

- Windows: `qt6*.dll`, `pyside6.abi3.dll`, `shiboken6.abi3.dll` and the `PySide6/` and
  `shiboken6/` folders in this application's folder;
- Linux: `libQt6*.so*`, `libpyside6*.so*`, `libshiboken6*.so*` and the same folders.

To use a modified Qt, PySide6 or Shiboken6, build version {pyside} (or a binary-compatible
version) and replace those files; the application loads them at start-up. Nothing in the
application prevents this. PySide6's small Python start-up modules are compiled into the
executable, as Qt's own deployment tool `pyside6-deploy` does; the application's build script is
`build/nuitka/build.py`. Source code: Qt <https://download.qt.io/official_releases/qt/>,
PySide6 and Shiboken6 <https://download.qt.io/official_releases/QtForPython/>.

## Components

| Component | Version | License (as used) | Declared |
|---|---|---|---|
"""

NOTICES_TAIL = """
`cpython` covers the Python runtime and the libraries its license file lists (OpenSSL, libffi,
bzip2, xz, expat, zlib, mpdecimal). `msvc-runtime` is the Microsoft Visual C++ runtime, shipped
under the Visual Studio redistributable terms.
"""

EIGEN_NOTICE = """
## Eigen in ONNX Runtime (MPL-2.0): source code

`onnxruntime` {ort} contains the Eigen C++ library, compiled into `onnxruntime.dll` (Linux:
`libonnxruntime.so*`), under the Mozilla Public License 2.0; the license text is in
`onnxruntime/onnxruntime/ThirdPartyNotices.txt`. Eigen is used unmodified, as Microsoft ships
it. Its source code is available at <https://gitlab.com/libeigen/eigen>; the exact version is
pinned in
ONNX Runtime's `cmake/deps.txt` for release {ort}:
<https://github.com/microsoft/onnxruntime/blob/v{ort}/cmake/deps.txt>. ONNX Runtime's own source:
<https://github.com/microsoft/onnxruntime>.
"""


def write_notices(lic_dir: Path, comps: list[Component], version: str) -> None:
    if lic_dir.exists():
        shutil.rmtree(lic_dir)
    lic_dir.mkdir(parents=True)
    pyside = next((c.version for c in comps if c.name == "pyside6-essentials"), "?")
    rows = []
    for c in comps:
        for src, dest in c.license_files:
            target = lic_dir / c.name / dest
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, target)
        declared = c.declared.splitlines()[0][:60] if c.declared else ""
        rows.append(f"| {c.name} | {c.version or '-'} | {c.concluded or '?'} | {declared} |")
    text = NOTICES_HEAD.format(version=version, pyside=pyside) + "\n".join(rows) + "\n"
    ort = next((c.version for c in comps if c.name == "onnxruntime"), None)
    tail = NOTICES_TAIL + (EIGEN_NOTICE.format(ort=ort) if ort else "")
    (lic_dir / "THIRD_PARTY_NOTICES.md").write_text(text + tail, encoding="utf-8")


def project_version() -> str:
    init = (ROOT / "packages/core/src/mivt_core/__init__.py").read_text(encoding="utf-8")
    return re.search(r'__version__ = "([^"]+)"', init).group(1)


def run(report: Path, dist: Path | None, version: str, policy_path: Path) -> int:
    policy = tomllib.loads(policy_path.read_text(encoding="utf-8"))
    dists, meta = bundled_distributions(report)
    comps = [pip_component(n, v, policy) for n, v in dists]
    comps += runtime_components(policy, meta["python"], dist)
    problems = [f"{c.name}: {p}" for c in comps for p in c.problems]
    if dist is not None:
        problems += [f"{name}: shipped but not attributed to any component"
                     for name in unattributed(dist, comps)]
    bom = cyclonedx(comps, version, meta)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "sbom.cdx.json").write_text(json.dumps(bom, indent=2), encoding="utf-8")
    if dist is not None and not problems:
        write_notices(dist / "licenses", comps, version)
        shutil.copyfile(OUT / "sbom.cdx.json", dist / "licenses" / "sbom.cdx.json")
    for c in comps:
        print(f"  {c.name:<22} {c.version:<12} {c.concluded or '?'}")
    if problems:
        print("\nLicense gate FAILED:", *problems, sep="\n  ", file=sys.stderr)
        return 1
    print(f"\nLicense gate passed: {len(comps)} components. SBOM: {OUT / 'sbom.cdx.json'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--report", type=Path, default=OUT / "compilation-report.xml")
    p.add_argument("--dist", type=Path, default=OUT / "app.dist")
    p.add_argument("--version", default=None)
    p.add_argument("--policy", type=Path, default=HERE / "license-policy.toml")
    a = p.parse_args(argv)
    dist = a.dist if a.dist.is_dir() else None
    return run(a.report, dist, a.version or project_version(), a.policy)


if __name__ == "__main__":
    raise SystemExit(main())
