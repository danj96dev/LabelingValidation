"""Command-line interface: `mivt verify`, `mivt demo-data`, `mivt selfcheck`.

Exit codes: 0 pass, 1 verification failed, 2 usage or input error.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import sys
from pathlib import Path

from mivt_core import __version__


def _cmd_verify(args) -> int:
    from mivt_core.profile import load_profile
    from mivt_core.verify import verify_case

    try:
        profile = load_profile(args.profile)
        result = verify_case(args.prediction, image=args.image, reference=args.reference,
                             profile=profile)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    payload = result.model_dump_json(indent=2)
    if args.out:
        Path(args.out).write_text(payload)
    if args.json:
        print(payload)
    else:
        _print_summary(result, args.out)
    return 0 if result.verdict == "pass" else 1


def _print_summary(result, out_path) -> None:
    print(f"verdict: {result.verdict.upper()}  "
          f"({result.counts['error']} errors, {result.counts['warning']} warnings)")
    for lr in result.labels:
        line = f"  [{lr.label}] {lr.name:<16} {lr.prediction.volume_ml:9.2f} mL"
        if lr.comparison:
            c = lr.comparison
            hd95 = "n/a" if c.hd95_mm is None else f"{c.hd95_mm:.2f}"
            line += f"  dice {c.dice:.4f}  hd95 {hd95} mm  nsd {c.nsd:.3f}"
        print(line)
    for f in result.findings:
        print(f"  {f.severity.upper():<7} {f.check}: {f.message}")
    if out_path:
        print(f"result: {out_path}")


def _cmd_demo(args) -> int:
    from mivt_core.phantoms import demo_case, demo_dataset

    if args.cases:
        dirs = demo_dataset(args.out, n_cases=args.cases)
        print(f"{len(dirs)} cases in {args.out} (open the folder in the desktop app)")
        return 0
    paths = demo_case(args.out)
    for k, v in paths.items():
        print(f"{k:<10} {v}")
    print(f"\nTry: mivt verify {paths['prediction']} --image {paths['image']} "
          f"--reference {paths['reference']} --profile {paths['profile']}")
    return 0


def _cmd_selfcheck(_args) -> int:
    from mivt_core.worker import run_demo_verification, selfcheck_ok

    result = run_demo_verification()
    print(json.dumps(result, indent=2))
    return 0 if selfcheck_ok(result) else 1


def main(argv: list[str] | None = None) -> int:
    mp.freeze_support()
    parser = argparse.ArgumentParser(prog="mivt", description=__doc__.splitlines()[0])
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    v = sub.add_parser("verify", help="verify a segmentation (optionally against a reference)")
    v.add_argument("prediction", help="label mask to verify (NIfTI)")
    v.add_argument("--image", help="intensity image the mask belongs to (grid check)")
    v.add_argument("--reference", help="reference label mask to compare against")
    v.add_argument("--profile", help="verification profile (TOML); default: no thresholds")
    v.add_argument("--out", help="write result JSON here")
    v.add_argument("--json", action="store_true", help="print result JSON instead of a summary")
    v.set_defaults(fn=_cmd_verify)

    d = sub.add_parser("demo-data", help="write a synthetic demo case with known defects")
    d.add_argument("out", help="output directory")
    d.add_argument("--cases", type=int, default=0,
                   help="write a folder-per-case dataset with N cases instead of one case")
    d.set_defaults(fn=_cmd_demo)

    s = sub.add_parser("selfcheck",
                       help="verify the demo case in a subprocess (exit 0 = as expected)")
    s.set_defaults(fn=_cmd_selfcheck)

    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
