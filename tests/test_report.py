"""HTML report: content, escaping, snapshots, CLI round trip."""

import json
import struct
import zlib

import numpy as np
import pytest

from mivt_core.cli import main
from mivt_core.phantoms import demo_case
from mivt_core.profile import load_profile
from mivt_core.report import png_bytes, render_html
from mivt_core.verify import verify_case


def _demo_result(tmp_path):
    p = demo_case(tmp_path)
    return p, verify_case(p["prediction"], image=p["image"], reference=p["reference"],
                          profile=load_profile(p["profile"]))


@pytest.mark.req("RPT-1")
def test_png_encoder_round_trip():
    rgb = (np.arange(4 * 5 * 3) % 256).astype(np.uint8).reshape(4, 5, 3)
    data = png_bytes(rgb)
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    w, h = struct.unpack(">II", data[16:24])
    assert (w, h) == (5, 4)
    idat_len = struct.unpack(">I", data[33:37])[0]
    raw = zlib.decompress(data[41:41 + idat_len])
    rows = [raw[i * 16 + 1:(i + 1) * 16] for i in range(4)]
    assert b"".join(rows) == rgb.tobytes()


@pytest.mark.req("RPT-1")
def test_report_contains_verdict_metrics_findings_provenance(tmp_path):
    p, r = _demo_result(tmp_path)
    html = render_html(r)
    assert 'class="verdict fail"' in html
    assert "Not for diagnostic use" in html
    assert "labels.components" in html
    assert r.provenance.inputs[0].sha256 in html
    assert r.provenance.profile_sha256 in html
    assert html.count("data:image/png;base64,") == len(r.labels)
    assert "<script" not in html


@pytest.mark.req("RPT-2")
def test_report_escapes_text(tmp_path):
    _, r = _demo_result(tmp_path)
    r.labels[0].name = "<b>sphere</b>"
    html = render_html(r, include_snapshots=False)
    assert "<b>sphere</b>" not in html and "&lt;b&gt;sphere&lt;/b&gt;" in html


@pytest.mark.req("RPT-3")
def test_report_without_inputs_on_disk_has_no_snapshots(tmp_path):
    _, r = _demo_result(tmp_path)
    for f in r.provenance.inputs:
        f.path = str(tmp_path / "gone" / "x.nii.gz")
    html = render_html(r)
    assert "data:image/png" not in html and 'class="verdict fail"' in html


@pytest.mark.req("CLI-2", "RPT-3")
def test_cli_verify_writes_report_and_report_command(tmp_path, capsys):
    p = demo_case(tmp_path)
    out, rep = tmp_path / "r.json", tmp_path / "r.html"
    code = main(["verify", str(p["prediction"]), "--image", str(p["image"]), "--reference",
                 str(p["reference"]), "--profile", str(p["profile"]), "--out", str(out),
                 "--report", str(rep), "--inline"])
    assert code == 1  # the demo case fails by design
    assert json.loads(out.read_text())["verdict"] == "fail"
    assert 'class="verdict fail"' in rep.read_text(encoding="utf-8")
    assert main(["report", str(out), "-o", str(tmp_path / "again.html")]) == 0
    assert (tmp_path / "again.html").stat().st_size > 1000


@pytest.mark.req("CLI-1")
def test_cli_verify_missing_file_is_usage_error(tmp_path, capsys):
    assert main(["verify", str(tmp_path / "nope.nii.gz")]) == 2
