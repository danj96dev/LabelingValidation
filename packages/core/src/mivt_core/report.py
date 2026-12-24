"""Self-contained HTML report for one VerificationResult: verdict, per-label metrics, findings,
axial snapshots, inputs with hashes, profile and environment. No external assets, no scripts.

Snapshots are rendered here with NumPy (no Qt, no VTK) when the input files are still on disk:
one axial slice per label, at the slice with the most disagreement (or the most area).
Colours follow the desktop app: label fill, missed voxels red, extra voxels amber, each
hatched on its own diagonal.
"""

from __future__ import annotations

import base64
import html
import json
import struct
import zlib
from pathlib import Path

import numpy as np

from mivt_core.schemas import VerificationResult

LABEL_COLORS = ["#B27CE0", "#D96FA6", "#4FC3D9", "#9DB04A", "#7E8CE0", "#4C9BE8", "#3FBF8A",
                "#E8A33D"]
MISSED, EXTRA = "#F47067", "#E3B341"
INTENDED_USE = "Research and engineering QA of segmentation outputs. Not for diagnostic use."


def _rgb(hex_color: str) -> np.ndarray:
    h = hex_color.lstrip("#")
    return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], dtype=np.float32)


def png_bytes(rgb: np.ndarray) -> bytes:
    """Encode an HxWx3 uint8 array as PNG."""
    h, w, _ = rgb.shape
    raw = b"".join(b"\x00" + rgb[y].tobytes() for y in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


# --- snapshots -------------------------------------------------------------------------------


def _read_lps(path: str, mask: bool = True, series_uid: str | None = None):
    """(array z, y, x [, rgb], spacing x, y, z) in display orientation. 2D images become one
    slice; colour stays colour; a MONOCHROME1 image is inverted like on screen."""
    import SimpleITK as sitk

    from mivt_core.io import as_volume, image_info, read_image, read_mask

    img = read_mask(path)[0] if mask else read_image(path, series_uid)
    info = image_info(path, img, series_uid)
    img = sitk.DICOMOrient(as_volume(img), "LPS")
    arr = sitk.GetArrayFromImage(img)
    if info.invert:
        arr = arr.max() + arr.min() - arr
    return arr, img.GetSpacing()


def _window(image: np.ndarray) -> tuple[float, float]:
    lo, hi = np.percentile(image, [0.5, 99.5])
    if hi <= lo:
        return float(lo), float(lo) + 1.0
    fg = image[image > lo + 0.25 * (hi - lo)]
    if 0.05 * image.size < fg.size < 0.95 * image.size:
        f_lo, f_hi = np.percentile(fg, [1.0, 99.5])
        pad = 0.5 * (f_hi - f_lo)
        return float(f_lo - pad), float(f_hi + pad)
    return float(lo), float(hi)


def snapshots(result: VerificationResult, max_px: int = 320) -> list[dict]:
    """[{label, name, z, png (base64), width, height}] or [] if inputs are unavailable."""
    paths = {f.role: f.path for f in result.provenance.inputs}
    if not Path(paths.get("prediction", "")).is_file():
        return []
    try:
        pred, spacing = _read_lps(paths["prediction"])
        ref = image = None
        if Path(paths.get("reference", "")).is_file():
            ref, _ = _read_lps(paths["reference"])
            if ref.shape != pred.shape:
                ref = None
        if paths.get("image") and Path(paths["image"]).exists():  # a file or a DICOM folder
            series = next((f.series_uid for f in result.provenance.inputs
                           if f.role == "image"), None)
            image, _ = _read_lps(paths["image"], mask=False, series_uid=series)
            if image.shape[:3] != pred.shape:
                image = None
    except Exception:  # noqa: BLE001 - snapshots are best effort; the report still renders
        return []
    colour = image is not None and image.ndim == 4
    lo, hi = (_window(image.astype(np.float32)) if image is not None and not colour
              else (0.0, 255.0))
    out = []
    for lr in result.labels:
        p = pred == lr.label
        r = ref == lr.label if ref is not None else None
        score = ((p ^ r).sum(axis=(1, 2)) if r is not None else np.zeros(p.shape[0]))
        why = "most disagreement"
        if not score.any():
            why = "largest area"
            score = (p | r).sum(axis=(1, 2)) if r is not None else p.sum(axis=(1, 2))
        if not score.any():
            continue
        z = int(np.argmax(score))
        if colour:
            rgb = image[z, ..., :3].astype(np.float32)
        else:
            g = (np.clip((image[z].astype(np.float32) - lo) / (hi - lo), 0, 1) * 255
                 if image is not None else np.full(p.shape[1:], 24.0))
            rgb = np.repeat(g[..., None], 3, axis=2)
        for other in result.labels:  # context: every label's prediction, faintly
            if other.label != lr.label:
                m = pred[z] == other.label
                c = _rgb(LABEL_COLORS[(other.label - 1) % len(LABEL_COLORS)])
                rgb[m] = rgb[m] * 0.75 + c * 0.25
        yy, xx = np.indices(p.shape[1:])
        hatch_a, hatch_b = ((xx + yy) % 4) < 2, ((xx - yy) % 4) < 2
        color = _rgb(LABEL_COLORS[(lr.label - 1) % len(LABEL_COLORS)])
        if r is None:
            agree, missed, extra = p[z], np.zeros_like(p[z]), np.zeros_like(p[z])
        else:
            agree, missed, extra = p[z] & r[z], r[z] & ~p[z], p[z] & ~r[z]
        rgb[agree] = rgb[agree] * 0.55 + color * 0.45
        for mask, hatch, c in ((missed, hatch_a, MISSED), (extra, hatch_b, EXTRA)):
            strong, weak = mask & hatch, mask & ~hatch
            rgb[strong] = _rgb(c)
            rgb[weak] = rgb[weak] * 0.6 + _rgb(c) * 0.4
        h_mm, w_mm = p.shape[1] * spacing[1], p.shape[2] * spacing[0]  # pixels when unknown
        k = max_px / max(h_mm, w_mm)
        out.append({"label": lr.label, "name": lr.name, "z": z, "why": why,
                    "png": base64.b64encode(png_bytes(rgb.astype(np.uint8))).decode(),
                    "width": round(w_mm * k), "height": round(h_mm * k)})
    return out


# --- HTML ------------------------------------------------------------------------------------

_CSS = """
:root{--text:#1F2328;--muted:#59636E;--seam:#D0D7DE;--panel:#F6F8FA;--red:#CF222E;
--green:#1A7F37;--amber:#9A6700}
*{box-sizing:border-box}
body{font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif;color:var(--text);
max-width:960px;margin:32px auto;padding:0 24px}
h1{font-size:20px;margin:0}h2{font-size:12px;text-transform:uppercase;letter-spacing:.08em;
color:var(--muted);margin:32px 0 8px;font-weight:600}
.mono,td.num{font-family:ui-monospace,"Cascadia Mono",Consolas,monospace;font-size:12.5px}
.verdict{font-size:28px;font-weight:600;margin:16px 0 2px}.pass{color:var(--green)}
.fail{color:var(--red)}.muted{color:var(--muted)}
.use{border-left:3px solid var(--amber);padding:6px 12px;background:var(--panel);margin:16px 0}
table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:5px 8px;
border-bottom:1px solid var(--seam);vertical-align:top}th{color:var(--muted);font-weight:600;
font-size:12px}td.num,th.num{text-align:right}
.sev-error{color:var(--red);font-weight:600}.sev-warning{color:var(--amber);font-weight:600}
.sev-info{color:var(--muted)}td.bad{color:var(--red);font-weight:600}
.snaps{display:flex;flex-wrap:wrap;gap:16px}figure{margin:0}
figure img{display:block;image-rendering:pixelated;background:#06080B}
figcaption{font-size:12px;color:var(--muted);margin-top:4px}
.key span{display:inline-block;width:10px;height:10px;margin:0 4px 0 12px;vertical-align:-1px}
dl{display:grid;grid-template-columns:max-content 1fr;gap:4px 16px;margin:0}dt{color:var(--muted)}
dd{margin:0;word-break:break-all}td.wrap{word-break:break-all;font-size:11.5px}
details{margin-top:8px}summary{cursor:pointer;color:var(--muted)}pre{background:var(--panel);padding:12px;overflow:auto;
font-size:12px;margin:0}
@media print{body{margin:0}h2{break-after:avoid}}
"""


def _e(v) -> str:
    return html.escape("" if v is None else str(v))


def _f(v, fmt="{:.3f}") -> str:
    return "–" if v is None else fmt.format(v)


def _n(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _loc(p) -> str:
    return " ".join(f"{v:.1f}" for v in p) if p else "–"


def render_html(result: VerificationResult | dict, *, include_snapshots: bool = True) -> str:
    r = result if isinstance(result, VerificationResult) else VerificationResult.model_validate(
        result)
    pv = r.provenance
    pred = next((f for f in pv.inputs if f.role == "prediction"), None)
    case = Path(pred.path).parent.name if pred else "case"
    title = f"Verification report · {case}"

    failing = {(f.label, f.check.split(".")[-1]) for f in r.findings
               if f.severity == "error" and f.label is not None}
    sp = r.space
    lu, su = sp.length_unit, sp.size_unit
    size_fmt = "{:.0f}" if su == "px" else "{:.2f}"
    loc_unit = "LPS mm" if sp.spacing_known else "x, y, z px"
    rows = []
    for lr in r.labels:
        c = lr.comparison

        def cell(metric, value, fmt="{:.3f}", lab=lr.label):
            bad = " bad" if (lab, metric) in failing else ""
            return f'<td class="num{bad}">{_f(value, fmt)}</td>'

        rows.append(
            f"<tr><td>{lr.label}</td><td>{_e(lr.name)}</td>"
            f'<td class="num">{size_fmt.format(lr.prediction.size())}</td>'
            f'<td class="num">{_f(lr.reference.size() if lr.reference else None, size_fmt)}'
            f"</td>{cell('dice', c.dice if c else None)}"
            f"{cell(f'hd95_{lu}', c.length('hd95') if c else None, '{:.2f}')}"
            f"{cell(f'assd_{lu}', c.length('assd') if c else None, '{:.2f}')}"
            f"{cell('nsd', c.nsd if c else None)}"
            f"{cell('components', lr.prediction.components, '{:d}')}</tr>")

    objects_html = ""
    if r.objects or r.tags:
        obad = {(f.label, f.check.split(".")[-1]) for f in r.findings
                if f.severity == "error" and f.check.startswith("objects.")}

        def ocell(o, metric, value, fmt="{:.3f}"):
            bad = " bad" if (o.label, metric) in obad else ""
            return f'<td class="num{bad}">{_f(value, fmt)}</td>'

        orows = "".join(
            f"<tr><td>{o.label}</td><td>{_e(o.name)}</td><td>{o.kind}</td>"
            f'<td class="num">{o.n_pred}</td><td class="num">{_f(o.n_ref, "{:d}")}</td>'
            f'<td class="num">{_f(o.matched, "{:d}")}</td>'
            f"{ocell(o, 'precision', o.precision)}{ocell(o, 'recall', o.recall)}"
            f"{ocell(o, 'iou', o.mean_iou)}"
            f'<td class="num">{_f(o.mean_distance, "{:.2f}")}</td></tr>' for o in r.objects)
        trows = "".join(
            f"<tr><td>{_e(t.name)}</td><td>{t.scope}</td>"
            + (f"<td>{_e(t.prediction or '–')}</td><td>{_e(t.reference or '–')}</td>"
               if t.scope == "case" else
               f'<td colspan="2">{t.agree} of {t.total} matched objects agree</td>')
            + "</tr>" for t in r.tags)
        objects_html = (
            "<h2>Objects</h2>"
            + (f'<table><tr><th>#</th><th>Label</th><th>Kind</th><th class="num">Pred</th>'
               f'<th class="num">Ref</th><th class="num">Matched</th>'
               f'<th class="num">Precision</th><th class="num">Recall</th>'
               f'<th class="num">Mean IoU</th><th class="num">Mean dist {lu}</th></tr>'
               f"{orows}</table>" if r.objects else "")
            + (f"<h3>Tags</h3><table><tr><th>Tag</th><th>Scope</th><th>Prediction</th>"
               f"<th>Reference</th></tr>{trows}</table>" if r.tags else ""))

    findings = "".join(
        f'<tr><td class="mono">F{i}</td><td class="sev-{f.severity}">{f.severity}</td>'
        f'<td>{_e(f.message)}<div class="muted mono">{_e(f.check)}</div></td>'
        f'<td class="mono">{_loc(f.location_mm)}</td></tr>'
        for i, f in enumerate(sorted(r.findings, key=lambda f: ("error", "warning", "info")
                                     .index(f.severity)), start=1)
    ) or '<tr><td colspan="4" class="muted">No findings.</td></tr>'

    snaps = snapshots(r) if include_snapshots else []
    snap_html = ""
    if snaps:
        where = (lambda s: f'axial slice {s["z"] + 1}') if sp.dims == 3 else (lambda s: "image")
        figs = "".join(
            f'<figure><img alt="{where(s).capitalize()} for {_e(s["name"])}" '
            f'width="{s["width"]}" height="{s["height"]}" '
            f'src="data:image/png;base64,{s["png"]}"><figcaption>{_e(s["name"])} · '
            f'{where(s)} ({s["why"]})</figcaption></figure>' for s in snaps)
        view = ("Radiological view (patient right on the left)." if sp.dims == 3
                else "As stored (first row at the top).")
        snap_html = (
            f'<h2>Snapshots</h2><p class="muted key">{view}'
            f'<span style="background:{MISSED}"></span>missed (reference only)'
            f'<span style="background:{EXTRA}"></span>extra (prediction only)</p>'
            f'<div class="snaps">{figs}</div>')

    inputs = "".join(
        f'<tr><td>{f.role}</td><td class="mono wrap">{_e(f.path)}</td>'
        f'<td class="mono wrap">{f.sha256}</td><td class="num">{f.size_bytes:,}</td></tr>'
        for f in pv.inputs)
    env = "".join(f"<dt>{_e(k)}</dt><dd class='mono'>{_e(v)}</dd>"
                  for k, v in sorted(pv.environment.items()))
    limits = "".join(f"<li>{_e(x)}</li>" for x in pv.limitations)
    counts = r.counts
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>{_e(title)}</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><style>{_CSS}</style></head>
<body>
<h1>{_e(title)}</h1>
<div class="verdict {r.verdict}">{r.verdict.capitalize()}</div>
<div class="muted">{_n(counts.get("error", 0), "error")} · {_n(counts.get("warning", 0), "warning")}
· {counts.get("info", 0)} info · provider {_e(pv.provider)} ·
{pv.finished_at:%Y-%m-%d %H:%M UTC}</div>
<p class="use">{INTENDED_USE}</p>

<h2>Labels</h2>
{"" if sp.dims == 3 else f'<p class="muted">2D image{"" if sp.spacing_known else
 ": no pixel spacing, so sizes and distances are in pixels"}.</p>'}
<table><tr><th>#</th><th>Label</th><th class="num">Pred {su}</th><th class="num">Ref {su}</th>
<th class="num">Dice</th><th class="num">HD95 {lu}</th><th class="num">ASSD {lu}</th>
<th class="num">NSD</th><th class="num">Parts</th></tr>{"".join(rows)}</table>
{objects_html}

<h2>Findings</h2>
<table><tr><th></th><th>Severity</th><th>Finding</th><th>Location ({loc_unit})</th></tr>
{findings}</table>
{snap_html}
<h2>Inputs</h2>
<table><tr><th>Role</th><th>Path</th><th>SHA-256</th><th class="num">Bytes</th></tr>{inputs}</table>

<h2>Profile</h2>
<dl><dt>name</dt><dd>{_e(pv.profile.get("name"))}</dd><dt>sha256</dt>
<dd class="mono">{pv.profile_sha256}</dd></dl>
<details><summary>Full profile</summary><pre>{_e(json.dumps(pv.profile, indent=2))}</pre>
</details>

<h2>Provenance</h2>
<dl><dt>operation</dt><dd class="mono">{_e(pv.operation)} v{_e(pv.operation_version)}</dd>
<dt>metric spec</dt><dd class="mono">v{_e(pv.metric_spec_version)}</dd>
<dt>tool</dt><dd class="mono">mivt {_e(pv.tool_version)}</dd>
<dt>started</dt><dd class="mono">{pv.started_at.isoformat()}</dd>
<dt>finished</dt><dd class="mono">{pv.finished_at.isoformat()}</dd>{env}</dl>
<h2>Limitations</h2><ul>{limits}</ul>
<p class="muted">Result schema v{r.schema_version}. Generated by mivt {_e(pv.tool_version)}.</p>
</body></html>
"""
