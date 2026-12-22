"""Command-line entry point. M0: `mivt selfcheck`. M1 adds `mivt verify`."""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp

from mivt_core import __version__


def main(argv: list[str] | None = None) -> int:
    mp.freeze_support()
    parser = argparse.ArgumentParser(prog="mivt")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selfcheck", help="run a demo job in a subprocess and print the result")
    args = parser.parse_args(argv)

    if args.cmd == "selfcheck":
        from mivt_core.worker import run_offset_sphere_dice

        result = run_offset_sphere_dice()
        print(json.dumps(result, indent=2))
        ok = abs(result["dice"] - result["analytic"]) < 0.02
        ok = ok and result["pid"] != result["parent_pid"]
        return 0 if ok else 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
