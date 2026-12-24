"""Command-line interface: `mivt verify`, `mivt report`, `mivt project`, `mivt dicom`,
`mivt demo-data`, `mivt selfcheck`.

Exit codes: 0 pass, 1 verification failed, 2 usage or input error.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import sys
from pathlib import Path

from mivt_core.buildinfo import version_string


def _cmd_verify(args) -> int:
    from mivt_core.jobs import verify_request
    from mivt_core.profile import load_profile
    from mivt_core.providers import LocalProvider
    from mivt_core.schemas import VerificationResult

    for path in (args.prediction, args.image, args.reference, args.profile, args.objects,
                 args.reference_objects):
        if path is not None and not Path(path).is_file() and not (
                path == args.image and Path(path).is_dir()):
            print(f"error: no such file: {path}", file=sys.stderr)
            return 2
    try:
        load_profile(args.profile)  # fail fast, before a worker starts
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    req = verify_request(args.prediction, image=args.image, reference=args.reference,
                         profile=args.profile, prediction_objects=args.objects,
                         reference_objects=args.reference_objects,
                         image_series=args.series_uid)
    transfer = None
    if args.remote:
        import os

        from mivt_core.remote import RemoteProvider, TransferAuthorization

        token = os.environ.get("MIVT_TOKEN", "")
        if not token:
            print("error: set MIVT_TOKEN to the server's bearer token", file=sys.stderr)
            return 2
        if not args.allow_upload:
            names = ", ".join(Path(r.path).name for r in req.inputs.values())
            print(f"error: this sends {names} to {args.remote}. "
                  "Add --allow-upload to agree.", file=sys.stderr)
            return 2
        provider = RemoteProvider(args.remote, token)
        transfer = TransferAuthorization.for_files(provider.url,
                                                   [r.path for r in req.inputs.values()])
    else:
        provider = LocalProvider(inline=args.inline)
    with provider:
        try:
            job = provider.submit(req, transfer=transfer)
        except (ConnectionError, PermissionError, RuntimeError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        res = provider.result(job)
        logs = provider.logs(job)
    if res.state != "succeeded":
        print(f"error: {res.error}", file=sys.stderr)
        if logs and args.verbose:
            print(logs, file=sys.stderr)
        return 2
    result = VerificationResult.model_validate(res.payload)

    payload = result.model_dump_json(indent=2)
    if args.out:
        Path(args.out).write_text(payload)
    if args.report:
        from mivt_core.report import render_html

        Path(args.report).write_text(render_html(result), encoding="utf-8")
    if args.json:
        print(payload)
    else:
        _print_summary(result, args.out, args.report)
    return 0 if result.verdict == "pass" else 1


def _cmd_report(args) -> int:
    from pydantic import ValidationError

    from mivt_core.report import render_html
    from mivt_core.schemas import VerificationResult

    try:
        result = VerificationResult.model_validate_json(Path(args.result).read_text())
    except (OSError, ValidationError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    out = Path(args.out or Path(args.result).with_suffix(".html"))
    out.write_text(render_html(result, include_snapshots=not args.no_snapshots),
                   encoding="utf-8")
    print(f"report: {out}")
    return 0


def _print_summary(result, out_path, report_path=None) -> None:
    e, w = result.counts["error"], result.counts["warning"]
    print(f"verdict: {result.verdict.upper()}  "
          f"({e} error{'s' * (e != 1)}, {w} warning{'s' * (w != 1)})")
    sp = result.space
    if sp.dims == 2:
        print("2D image" + ("" if sp.spacing_known else ": no pixel spacing, lengths in pixels"))
    for lr in result.labels:
        line = f"  [{lr.label}] {lr.name:<16} {lr.prediction.size():9.2f} {sp.size_unit}"
        if lr.comparison:
            c = lr.comparison
            hd95 = "n/a" if c.length("hd95") is None else f"{c.length('hd95'):.2f}"
            line += f"  dice {c.dice:.4f}  hd95 {hd95} {sp.length_unit}  nsd {c.nsd:.3f}"
        print(line)
    for o in result.objects:
        kinds = {"box": "boxes", "point": "points", "polygon": "polygons",
                 "polyline": "polylines"}
        kind = o.kind if o.n_pred == 1 else kinds[o.kind]
        line = f"  [{o.label}] {o.name:<16} {o.n_pred:4d} {kind}"
        if o.n_ref is not None:
            line += f"  vs {o.n_ref} reference, {o.matched or 0} matched"
            if o.precision is not None and o.recall is not None:
                line += f"  precision {o.precision:.3f}  recall {o.recall:.3f}"
            if o.mean_iou is not None:
                line += f"  IoU {o.mean_iou:.3f}"
            if o.mean_distance is not None:
                line += f"  distance {o.mean_distance:.2f} {sp.length_unit}"
        print(line)
    for t in result.tags:
        if t.scope == "case":
            ref = f" (reference {t.reference or '-'})" if t.total else ""
            print(f"  tag {t.name} = {t.prediction or '-'}{ref}")
        else:
            print(f"  tag {t.name}: {t.agree} of {t.total} matched objects agree")
    for f in result.findings:
        print(f"  {f.severity.upper():<7} {f.check}: {f.message}")
    if out_path:
        print(f"result: {out_path}")
    if report_path:
        print(f"report: {report_path}")


def _cmd_project(args) -> int:
    from mivt_core.project import STATE_TEXT, Project, ProjectError

    author = args.author
    try:
        if args.action == "init":
            proj = Project.create(args.folder, args.data, name=args.name, profile=args.profile)
            print(f"project {proj.config.name}: {len(proj.cases)} cases from {proj.data_dir}")
            if args.import_predictions:
                n = len(proj.import_predictions(author))
                print(f"{n} prediction(s) imported as v0001")
            return 0
        proj = Project.open(args.folder)
        for w in proj.warnings:
            print(f"warning: {w}", file=sys.stderr)
        if args.action == "status":
            counts = proj.counts()
            print(f"project {proj.config.name}: {len(proj.cases)} cases; "
                  + ", ".join(f"{STATE_TEXT[k].lower()} {v}" for k, v in counts.items()))
            for c in proj.cases:
                v = c.latest
                print(f"  {c.id:<20} {STATE_TEXT[c.state]:<12} "
                      f"{v.id if v else '-':<6} {v.author if v else ''}")
        elif args.action == "import-predictions":
            n = len(proj.import_predictions(author))
            print(f"{n} prediction(s) imported as v0001")
        elif args.action == "add-version":
            v = proj.save_version(args.case, args.mask, author, args.tool, args.note or "")
            print(f"{args.case}: saved {v.id} ({v.sha256[:12]})")
        elif args.action == "export":
            print(f"csv: {proj.export_csv(args.csv)}")
            if args.objects:
                from mivt_core.coco import export_objects_csv

                print(f"objects: {export_objects_csv(proj, args.objects)}")
        elif args.action == "prelabel":
            targets = args.case or [c.id for c in proj.cases if not c.versions]
            if not targets:
                print("every case has a version; name cases with --case to pre-label them anyway")
            for cid in targets:
                v = proj.prelabel(cid, args.model, author)
                print(f"{cid}: {v.id}  {v.note}")
        elif args.action == "series":
            from mivt_core.dicom import list_series

            c = proj.case(args.case)
            if args.uid is not None or args.largest:
                proj.set_series(args.case, None if args.largest else args.uid)
            if c.ref.image is None or not Path(c.ref.image).is_dir():
                raise ProjectError(f"{args.case}: the image is not a DICOM folder")
            in_use = c.ref.image_series
            for i, s in enumerate(list_series(c.ref.image)):
                mark = "*" if s.uid == in_use or (in_use is None and i == 0) else " "
                print(f"{mark} {s.uid}  {s.summary}")
        elif args.action == "tag":
            proj.set_tag(args.name, args.values.split(","), args.scope)
            values = ", ".join(proj.config.tags[args.name].values)
            print(f"tag {args.name} ({args.scope}): {values}")
        elif args.action in ("export-coco", "import-coco"):
            from mivt_core.coco import export_coco, import_coco

            if args.action == "export-coco":
                summary = export_coco(proj, args.file, accepted_only=args.accepted)
            else:
                summary = import_coco(proj, args.file, author)
            for line in summary.lines():
                print(line)
            if args.action == "export-coco":
                print(f"coco: {args.file}")
        elif args.action == "compare":
            return _compare_versions(proj, args.case, args.old, args.new)
        elif args.action == "export-dicom":
            s = proj.export_dicom(args.out, pseudonymise=args.pseudonymise,
                                  accepted_only=args.accepted, key=args.key, creator=author)
            what = "pseudonymised " if args.pseudonymise else ""
            print(f"{s['cases']} case(s) exported as {what}DICOM series + SEG in {s['out']}")
            for line in s["skipped"]:
                print(f"  {line}", file=sys.stderr)
            if s["burned_in"]:
                print(f"  warning: {len(s['burned_in'])} case(s) declare text burned into the "
                      f"images, which is not removed: {', '.join(s['burned_in'])}",
                      file=sys.stderr)
            if args.key:
                print(f"key (case -> original patient ID): {args.key}. Keep it private.")
        elif args.action == "export-seg":
            out = Path(args.out)
            out.mkdir(parents=True, exist_ok=True)
            n = 0
            for c in proj.cases:
                if not c.versions or (args.accepted and c.state != "accepted"):
                    continue
                if c.ref.image is None or not c.ref.image.is_dir():
                    print(f"  {c.id}: skipped (image is not DICOM)", file=sys.stderr)
                    continue
                proj.export_seg(c.id, out / f"{c.id}-seg.dcm", creator=author)
                n += 1
            print(f"{n} DICOM SEG file(s) in {out}")
        else:
            fn = {"submit": proj.submit, "accept": proj.accept, "needs-fix": proj.needs_fix,
                  "reopen": proj.reopen, "comment": proj.comment}[args.action]
            fn(args.case, author, args.note or "")
            print(f"{args.case}: {STATE_TEXT[proj.case(args.case).state].lower()}")
    except (ProjectError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


def _compare_versions(proj, case_id: str, old: str | None, new: str | None) -> int:
    """What changed per label between two versions (default: the latest and the one before)."""
    import SimpleITK as sitk

    from mivt_core.io import as_volume, image_info, read_image
    from mivt_core.metrics import label_diff
    from mivt_core.project import ProjectError

    c = proj.case(case_id)
    ids = [v.id for v in c.versions]
    new = new or (ids[-1] if ids else None)
    old = old or (ids[ids.index(new) - 1] if new in ids and ids.index(new) > 0 else None)
    if old is None or new is None:
        raise ProjectError(f"{case_id} needs two versions to compare (it has {len(ids)})")
    for v in (old, new):
        if v not in ids:
            raise ProjectError(f"{case_id} has no version {v} (versions: {', '.join(ids)})")
    a = sitk.ReadImage(str(proj.version_path(case_id, old)))
    b = sitk.ReadImage(str(proj.version_path(case_id, new)))
    src = c.ref.image or proj.version_path(case_id, new)
    info = image_info(src, read_image(src) if Path(src).is_dir() else a)
    unit = info.size_unit
    rows = label_diff(sitk.GetArrayFromImage(a), sitk.GetArrayFromImage(b),
                      info.size_per_voxel(as_volume(a).GetSpacing()))
    names = {v: lab.name for v, lab in proj.config.labels.items()}
    print(f"{case_id}: {old} -> {new}")
    print(f"  {'label':<20} {'before ' + unit:>10} {'after ' + unit:>10} {'added':>9} "
          f"{'removed':>9} {'dice':>7}")
    for r in rows:
        name = f"[{r['label']}] {names.get(r['label'], '')}".strip()
        print(f"  {name:<20} {r['old']:10.2f} {r['new']:10.2f} {r['added']:9.2f} "
              f"{r['removed']:9.2f} {r['dice']:7.4f}")
    if all(r["dice"] == 1.0 for r in rows):
        print("  no label changed")
    return 0


def _cmd_dicom(args) -> int:
    from mivt_core import dicom

    try:
        if args.action == "info":
            series = dicom.list_series(args.folder)
            if not series:
                print(f"no DICOM image series in {args.folder}", file=sys.stderr)
                return 2
            for i, s in enumerate(series):
                mark = "*" if i == 0 else " "
                print(f"{mark} {s.uid}  {s.modality or 'DICOM'}, "
                      f"{s.description or '(no description)'}, {len(s.files)} images")
            if len(series) > 1:
                print("* = used by default (the largest series)")
        elif args.action == "export-seg":
            from mivt_core.profile import load_profile

            labels = None
            if args.profile:
                labels = [dicom.SegLabel(v, spec.name)
                          for v, spec in load_profile(args.profile).labels.items()]
            out = dicom.write_seg(args.mask, args.series, args.out, labels,
                                  series_uid=args.series_uid, creator=args.creator or "")
            print(f"seg: {out}")
        elif args.action == "import-rtstruct":
            import SimpleITK as sitk

            img, rois, notes = dicom.read_rtstruct(args.rtstruct, args.series,
                                                   series_uid=args.series_uid)
            sitk.WriteImage(img, args.out, useCompression=True)
            print(f"mask: {args.out}")
            for pos, r in enumerate(rois, 1):
                print(f"  {pos}: {r.name}  ({r.contours} contours)")
            for n in notes:
                print(f"  note: {n}")
        else:  # import-seg
            import SimpleITK as sitk

            img, labels = dicom.read_seg(args.seg, args.series, series_uid=args.series_uid)
            sitk.WriteImage(img, args.out, useCompression=True)
            print(f"mask: {args.out}")
            for lab in labels:
                print(f"  {lab.value}: {lab.name}")
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


def _cmd_predict(args) -> int:
    from mivt_core.predict import predict

    try:
        res = predict(args.image, args.model, args.out, series_uid=args.series_uid)
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"{res['model_name']} ({res['model']}), {res['seconds']} s -> {res['out']}")
    for name, n in res["voxels"].items():
        print(f"  {name:<20} {n} voxels")
    return 0


def _cmd_demo(args) -> int:
    from mivt_core.phantoms import demo_2d, demo_case, demo_dataset, write_demo_model

    if args.model:
        write_demo_model(args.out)
        print(f"demo model in {args.out} (threshold and majority vote; not a trained network). "
              f"Try: mivt project prelabel PROJECT --model {args.out}")
        return 0
    if args.two_d:
        paths = demo_2d(args.out, n_cases=args.cases or 6, images_only=args.images_only)
        print(f"{len(paths)} 2D images in {args.out} (open the folder in the desktop app)")
        return 0
    if args.cases:
        dirs = demo_dataset(args.out, n_cases=args.cases, dicom=args.dicom,
                            images_only=args.images_only)
        print(f"{len(dirs)} cases in {args.out} (open the folder in the desktop app)")
        return 0
    paths = demo_case(args.out)
    for k, v in paths.items():
        print(f"{k:<10} {v}")
    print(f"\nTry: mivt verify {paths['prediction']} --image {paths['image']} "
          f"--reference {paths['reference']} --profile {paths['profile']}")
    return 0


def _cmd_selfcheck(_args) -> int:
    from mivt_core.worker import formats_ok, run_demo_verification, run_format_checks, selfcheck_ok

    result = run_demo_verification()
    result["formats"] = formats = run_format_checks()
    print(json.dumps(result, indent=2))
    return 0 if selfcheck_ok(result) and formats_ok(formats) else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mivt", description=__doc__.splitlines()[0])
    parser.add_argument("--version", action="version", version=f"mivt {version_string()}")
    sub = parser.add_subparsers(dest="cmd", required=True)

    v = sub.add_parser("verify", help="verify a segmentation (optionally against a reference)")
    v.add_argument("prediction", help="label mask to verify (NIfTI)")
    v.add_argument("--image", help="intensity image the mask belongs to (grid check)")
    v.add_argument("--series-uid", help="when --image is a DICOM folder with several series: "
                                        "the one to use (default: the largest)")
    v.add_argument("--reference", help="reference label mask to compare against")
    v.add_argument("--profile", help="verification profile (TOML); default: no thresholds")
    v.add_argument("--objects", help="boxes, points, polygons and tags drawn on the image "
                                     "(.objects.json)")
    v.add_argument("--reference-objects", help="reference objects to match against "
                                               "(.objects.json)")
    v.add_argument("--out", help="write result JSON here")
    v.add_argument("--report", help="write a self-contained HTML report here")
    v.add_argument("--json", action="store_true", help="print result JSON instead of a summary")
    v.add_argument("--inline", action="store_true",
                   help="run in this process instead of a worker process (debugging)")
    v.add_argument("--remote", metavar="URL",
                   help="run on a mivt server (token in MIVT_TOKEN); needs --allow-upload")
    v.add_argument("--allow-upload", action="store_true",
                   help="agree to send the input files to the --remote server")
    v.add_argument("-v", "--verbose", action="store_true", help="print worker logs on failure")
    v.set_defaults(fn=_cmd_verify)

    m = sub.add_parser("predict", help="pre-label an image with a model (ONNX + model.toml)")
    m.add_argument("image", help="image file or DICOM folder")
    m.add_argument("--model", required=True, help="model folder (model.onnx + model.toml)")
    m.add_argument("--out", required=True, help="mask to write (.nii.gz, or .png for 2D)")
    m.add_argument("--series-uid", help="when the image is a DICOM folder with several series")
    m.set_defaults(fn=_cmd_predict)

    r = sub.add_parser("report", help="render the HTML report for a result JSON")
    r.add_argument("result", help="result JSON from `mivt verify --out`")
    r.add_argument("-o", "--out", help="output HTML (default: next to the JSON)")
    r.add_argument("--no-snapshots", action="store_true",
                   help="skip slice snapshots (also skipped when inputs are missing)")
    r.set_defaults(fn=_cmd_report)

    from mivt_core.project import default_author

    pj = sub.add_parser("project", help="labeling projects: versions and review decisions")
    who = argparse.ArgumentParser(add_help=False)
    who.add_argument("--author", default=default_author(),
                     help="name recorded with versions and decisions (default: MIVT_AUTHOR "
                          "or your user name)")
    psub = pj.add_subparsers(dest="action", required=True)
    _add = psub.add_parser

    def add(name, **kw):
        return _add(name, parents=[who], **kw)

    psub.add_parser = add
    pi = psub.add_parser("init", help="create a project for a data folder")
    pi.add_argument("folder", help="new, empty project folder")
    pi.add_argument("--data", required=True, help="data folder (one subfolder per case)")
    pi.add_argument("--name", help="project name (default: the folder name)")
    pi.add_argument("--profile", help="profile.toml for labels and thresholds (default: the "
                                      "data folder's)")
    pi.add_argument("--import-predictions", action="store_true",
                    help="make each case's prediction its first version")
    psub.add_parser("status", help="review state of every case").add_argument("folder")
    psub.add_parser("import-predictions",
                    help="make predictions the first version").add_argument("folder")
    pa = psub.add_parser("add-version", help="save a mask as the case's next version")
    pa.add_argument("folder")
    pa.add_argument("case")
    pa.add_argument("mask", help="NIfTI mask on the case's grid")
    pa.add_argument("--tool", default="external", help="what made the mask (default: external)")
    pa.add_argument("--note")
    for action, text in (("submit", "submit the latest version for review"),
                         ("accept", "accept a submitted case"),
                         ("needs-fix", "send a submitted case back (needs --note)"),
                         ("reopen", "reopen an accepted case (needs --note)"),
                         ("comment", "add a comment (needs --note)")):
        pr = psub.add_parser(action, help=text)
        pr.add_argument("folder")
        pr.add_argument("case")
        pr.add_argument("--note", help="text recorded with the decision")
    pe = psub.add_parser("export", help="write a CSV with one row per case")
    pe.add_argument("folder")
    pe.add_argument("--csv", required=True, help="output CSV")
    pe.add_argument("--objects", metavar="CSV", help="also write one row per object here")
    pp = psub.add_parser("prelabel", help="run a model (ONNX) on every case without a version")
    pp.add_argument("folder")
    pp.add_argument("--model", required=True, help="model folder (model.onnx + model.toml)")
    pp.add_argument("--case", action="append",
                    help="pre-label this case (repeatable), even if it has versions")
    ps = psub.add_parser("series", help="list a case's DICOM series, or choose one")
    ps.add_argument("folder")
    ps.add_argument("case")
    ps.add_argument("uid", nargs="?", help="the series to use (before the first version)")
    ps.add_argument("--largest", action="store_true", help="back to the largest series")
    pt = psub.add_parser("tag", help="define a tag (or replace its values)")
    pt.add_argument("folder")
    pt.add_argument("name", help="letters, digits, _ and -")
    pt.add_argument("values", help="comma-separated values, e.g. good,blurry,artifact")
    pt.add_argument("--scope", choices=("case", "object"), default="case",
                    help="tag whole cases (default) or single objects")
    pc = psub.add_parser("export-coco", help="objects of 2D cases as one COCO JSON file")
    pc.add_argument("folder")
    pc.add_argument("file", help="output .json")
    pc.add_argument("--accepted", action="store_true", help="accepted cases only")
    pc = psub.add_parser("import-coco", help="add a COCO file's annotations to 2D cases")
    pc.add_argument("folder")
    pc.add_argument("file", help="COCO .json; images match cases by file name")
    pc = psub.add_parser("compare", help="what changed per label between two versions of a case")
    pc.add_argument("folder")
    pc.add_argument("case")
    pc.add_argument("old", nargs="?", help="older version (default: the one before NEW)")
    pc.add_argument("new", nargs="?", help="newer version (default: the latest)")
    px = psub.add_parser("export-dicom", help="series and latest mask (SEG) of every "
                         "DICOM case, optionally pseudonymised")
    px.add_argument("folder")
    px.add_argument("--out", required=True, help="new, empty output folder")
    px.add_argument("--pseudonymise", action="store_true",
                    help="remove or replace patient identifiers (the patient becomes the "
                         "case id)")
    px.add_argument("--key", help="with --pseudonymise: write case -> original patient ID "
                                  "here (outside --out)")
    px.add_argument("--accepted", action="store_true", help="accepted cases only")
    ps = psub.add_parser("export-seg",
                         help="write the latest version of every DICOM case as DICOM SEG")
    ps.add_argument("folder")
    ps.add_argument("--out", required=True, help="output folder")
    ps.add_argument("--accepted", action="store_true", help="only accepted cases")
    pj.set_defaults(fn=_cmd_project)

    dc = sub.add_parser("dicom", help="DICOM series and DICOM SEG")
    dsub = dc.add_subparsers(dest="action", required=True)
    di = dsub.add_parser("info", help="list the image series in a folder")
    di.add_argument("folder")
    de = dsub.add_parser("export-seg", help="write a NIfTI label mask as DICOM SEG")
    de.add_argument("mask", help="label mask on the series grid (NIfTI)")
    de.add_argument("--series", required=True, help="folder of the source DICOM series")
    de.add_argument("--out", required=True, help="output .dcm")
    de.add_argument("--profile", help="profile.toml for label names")
    de.add_argument("--creator", help="content creator (Family^Given)")
    de.add_argument("--series-uid", help="which series, when the folder holds several")
    dr = dsub.add_parser("import-rtstruct",
                         help="convert an RT Structure Set to a NIfTI label mask")
    dr.add_argument("rtstruct", help="RTSTRUCT file")
    dr.add_argument("--series", required=True, help="folder of the referenced series")
    dr.add_argument("--out", required=True, help="output NIfTI (.nii.gz)")
    dr.add_argument("--series-uid", help="which series, when the folder holds several")
    dm = dsub.add_parser("import-seg", help="convert a DICOM SEG to a NIfTI label mask")
    dm.add_argument("seg", help="DICOM SEG file")
    dm.add_argument("--series", required=True, help="folder of the referenced series")
    dm.add_argument("--out", required=True, help="output NIfTI (.nii.gz)")
    dm.add_argument("--series-uid", help="which series, when the folder holds several")
    dc.set_defaults(fn=_cmd_dicom)

    d = sub.add_parser("demo-data", help="write a synthetic demo case with known defects")
    d.add_argument("out", help="output directory")
    d.add_argument("--cases", type=int, default=0,
                   help="write a folder-per-case dataset with N cases instead of one case")
    d.add_argument("--dicom", action="store_true",
                   help="with --cases: write each image as a synthetic DICOM CT series")
    d.add_argument("--images-only", action="store_true",
                   help="with --cases: images only, no masks or profile (to label from scratch)")
    d.add_argument("--model", action="store_true",
                   help="write the demo pre-label model (for --dicom or plain demo data)")
    d.add_argument("--2d", dest="two_d", action="store_true",
                   help="a folder of 2D images (PNG radiographs, JPEG photos) with PNG masks")
    d.set_defaults(fn=_cmd_demo)

    s = sub.add_parser("selfcheck",
                       help="verify the demo case in a subprocess (exit 0 = as expected)")
    s.set_defaults(fn=_cmd_selfcheck)
    return parser


def main(argv: list[str] | None = None) -> int:
    mp.freeze_support()
    args = build_parser().parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
