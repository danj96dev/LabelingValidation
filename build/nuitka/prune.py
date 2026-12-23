"""Remove shared libraries in a build folder that nothing loads.

Wheels like VTK ship every library in one folder (`vtk.libs`), and Nuitka copies all of it. This
walks the import tables of every binary outside those folders, follows them into the folders, and
deletes what is never reached. Windows (PE) only for now; on Linux the folders are left alone.
The smoke test is the safety net: run it after every build.
"""

from __future__ import annotations

import struct
from pathlib import Path

PRUNE_DIRS = ("vtk.libs",)
BINARY = (".dll", ".pyd", ".exe")


def pe_imports(path: Path) -> set[str]:
    """Lower-cased DLL names in the import and delay-import tables of a PE file."""
    data = path.read_bytes()
    if data[:2] != b"MZ":
        return set()
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe:pe + 4] != b"PE\0\0":
        return set()
    n_sections, opt_size = struct.unpack_from("<H", data, pe + 6)[0], struct.unpack_from(
        "<H", data, pe + 20)[0]
    opt = pe + 24
    magic = struct.unpack_from("<H", data, opt)[0]
    dirs = opt + (112 if magic == 0x20B else 96)  # PE32+ vs PE32
    sections = [struct.unpack_from("<IIII", data, s + 8)  # vsize, vaddr, rawsize, rawptr
                for s in range(opt + opt_size, opt + opt_size + 40 * n_sections, 40)]

    def off(rva: int) -> int | None:
        for vsize, vaddr, rawsize, rawptr in sections:
            if vaddr <= rva < vaddr + max(vsize, rawsize):
                return rva - vaddr + rawptr
        return None

    def cstr(o: int) -> str:
        return data[o:data.index(b"\0", o)].decode("ascii", "replace").lower()

    names: set[str] = set()
    for index, size, name_field in ((1, 20, 12), (13, 32, 4)):  # import, delay-import
        rva = struct.unpack_from("<I", data, dirs + 8 * index)[0]
        o = off(rva) if rva else None
        while o is not None and o + size <= len(data):
            name_rva = struct.unpack_from("<I", data, o + name_field)[0]
            if not name_rva:
                break
            no = off(name_rva)
            if no is not None:
                names.add(cstr(no))
            o += size
    return names


def prune(dist: Path) -> tuple[int, int]:
    """Delete unreachable libraries in PRUNE_DIRS. Returns (files removed, bytes removed)."""
    pool = {p.name.lower(): p for d in PRUNE_DIRS if (dist / d).is_dir()
            for p in (dist / d).iterdir() if p.suffix.lower() == ".dll"}
    if not pool:
        return 0, 0
    roots = [p for p in dist.rglob("*") if p.suffix.lower() in BINARY and p not in pool.values()]
    keep: set[str] = set()
    todo = [n for p in roots for n in pe_imports(p) if n in pool]
    while todo:
        n = todo.pop()
        if n not in keep:
            keep.add(n)
            todo += [m for m in pe_imports(pool[n]) if m in pool]
    removed = [p for n, p in pool.items() if n not in keep]
    size = sum(p.stat().st_size for p in removed)
    for p in removed:
        p.unlink()
    return len(removed), size
