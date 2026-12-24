"""Pre-labels from a segmentation model in ONNX format (ADR 0002: ONNX Runtime, CPU).

A model is a folder with `model.onnx` and `model.toml`, the model card. The card says what the
model outputs (label index -> name) and how to feed it: array orientation, resampling, intensity
normalisation, 2D or 3D, patch size. `predict` prepares the image that way, runs the model
(sliding window when a patch size is given), and resamples the label map back onto the image's
own grid, so the result can be saved as a version like any other mask.

Nothing here knows about projects or the desktop; `Project.prelabel` and the desktop call it.
"""

from __future__ import annotations

import time
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Literal

import numpy as np
import SimpleITK as sitk
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

CARD_FILE = "model.toml"
CARD_SCHEMA_VERSION = "1"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Intensity(_Model):
    mode: Literal["none", "window", "zscore"] = "none"
    window: tuple[float, float] | None = Field(
        None, description="window: clip to [lo, hi], then scale to 0..1")

    @model_validator(mode="after")
    def _window(self):
        if self.mode == "window" and (self.window is None or self.window[1] <= self.window[0]):
            raise ValueError("intensity mode 'window' needs window = [lo, hi] with lo < hi")
        return self


class ModelCard(_Model):
    schema_version: Literal["1"] = CARD_SCHEMA_VERSION
    id: str = Field(pattern=r"^[A-Za-z0-9_.-]+$")
    version: str
    name: str
    description: str = ""
    license: str = ""
    task: Literal["segmentation"] = "segmentation"
    file: str = "model.onnx"
    dims: Literal[2, 3] = Field(3, description="2: the model sees one slice at a time")
    orientation: Literal["LPS", "RAS"] = "LPS"
    spacing: tuple[float, ...] | None = Field(
        None, description="resample to this spacing (x, y[, z]) before inference")
    intensity: Intensity = Intensity()
    patch: tuple[int, ...] | None = Field(
        None, description="sliding window size, (z, y, x) or (y, x) for 2D; none: whole image")
    overlap: float = Field(0.25, ge=0.0, lt=1.0)
    output: Literal["scores", "labels"] = "scores"
    labels: dict[int, str] = Field(description="output value -> label name; 0 is background")

    @field_validator("labels")
    @classmethod
    def _labels(cls, v):
        if not v or any(not 1 <= k <= 199 for k in v):
            raise ValueError("labels: give the output values 1..199 and their names")
        return v

    @model_validator(mode="after")
    def _shapes(self):
        if self.patch is not None and len(self.patch) != self.dims:
            raise ValueError(f"patch must have {self.dims} sizes for a {self.dims}D model")
        if self.spacing is not None and len(self.spacing) not in (2, 3):
            raise ValueError("spacing: give (x, y) or (x, y, z) in mm")
        return self

    @property
    def tag(self) -> str:
        return f"{self.id}@{self.version}"


def load_card(model: str | Path) -> tuple[ModelCard, Path]:
    """The card and the ONNX file of a model folder (or of its model.toml)."""
    p = Path(model)
    card_path = p / CARD_FILE if p.is_dir() else p
    if not card_path.is_file():
        raise ValueError(f"no {CARD_FILE} in {p}")
    with open(card_path, "rb") as f:
        try:
            card = ModelCard.model_validate(tomllib.load(f))
        except tomllib.TOMLDecodeError as exc:
            raise ValueError(f"{card_path.name}: {exc}") from exc
    onnx = card_path.parent / card.file
    if not onnx.is_file():
        raise ValueError(f"{card.file} not found next to {card_path.name}")
    return card, onnx


def _session(onnx: Path):
    import onnxruntime as ort

    opts = ort.SessionOptions()
    opts.log_severity_level = 3  # errors only
    return ort.InferenceSession(str(onnx), opts, providers=["CPUExecutionProvider"])


def _windows(shape: tuple[int, ...], patch: tuple[int, ...], overlap: float):
    """Start indices of sliding windows that cover `shape` (patch clipped to the shape)."""
    starts = []
    for n, p in zip(shape, patch, strict=True):
        p = min(p, n)
        step = max(1, int(p * (1 - overlap)))
        s = list(range(0, n - p + 1, step))
        if s[-1] != n - p:
            s.append(n - p)
        starts.append(s)
    grids = np.meshgrid(*starts, indexing="ij")
    return [tuple(int(g.flat[i]) for g in grids) for i in range(grids[0].size)]


def _run(session, arr: np.ndarray, card: ModelCard, tick: Callable[[float], None]) -> np.ndarray:
    """Labels for `arr` (z, y, x, or y, x for one slice), patch by patch when a patch size is
    given: scores are averaged where patches overlap, label maps taken from the last patch."""
    name = session.get_inputs()[0].name
    patch = card.patch or arr.shape
    pad = [max(0, p - n) for n, p in zip(arr.shape, patch, strict=True)]
    work = np.pad(arr, [(0, d) for d in pad], mode="edge") if any(pad) else arr
    wins = _windows(work.shape, patch, card.overlap)
    acc = counts = None
    labels = np.zeros(work.shape, np.int64)
    for i, start in enumerate(wins):
        box = tuple(slice(s, s + min(p, n)) for s, p, n in zip(start, patch, work.shape,
                                                               strict=True))
        x = work[box][None, None].astype(np.float32)  # batch, channel
        out = np.asarray(session.run(None, {name: x})[0])
        if card.output == "labels":
            labels[box] = np.rint(out.reshape(out.shape[-work.ndim:])).astype(np.int64)
        else:
            scores = out[0]  # classes, *spatial
            if acc is None:
                acc = np.zeros((scores.shape[0], *work.shape), np.float32)
                counts = np.zeros(work.shape, np.float32)
            acc[(slice(None), *box)] += scores
            counts[box] += 1
        tick((i + 1) / len(wins))
    if card.output == "scores":
        labels = np.argmax(acc / np.maximum(counts, 1), axis=0)
    return labels[tuple(slice(0, n) for n in arr.shape)]


def _normalise(arr: np.ndarray, card: ModelCard) -> np.ndarray:
    a = arr.astype(np.float32)
    if card.intensity.mode == "window":
        lo, hi = card.intensity.window
        return (np.clip(a, lo, hi) - lo) / (hi - lo)
    if card.intensity.mode == "zscore":
        return (a - a.mean()) / max(float(a.std()), 1e-6)
    return a


def predict(image: str | Path, model: str | Path, out: str | Path, *,
            series_uid: str | None = None,
            progress: Callable[[float, str], None] = lambda f, m: None) -> dict:
    """Run the model on the image and write the label map, on the image's grid, to `out`
    (NIfTI, or PNG for a 2D image). Returns what was found, by label name."""
    from mivt_core.io import as_scalar, as_volume, image_info, read_image

    t0 = time.time()
    card, onnx = load_card(model)
    progress(0.02, f"loading {card.name}")
    session = _session(onnx)
    src = read_image(image, series_uid)
    info = image_info(image, src, series_uid)
    if info.components > 1:
        src = as_scalar(src)  # colour: the model sees brightness
    vol = as_volume(sitk.Cast(src, sitk.sitkFloat32))
    if info.invert:  # MONOCHROME1: as displayed, low values bright
        vol = sitk.InvertIntensity(vol, float(sitk.GetArrayViewFromImage(vol).max()))
    work = sitk.DICOMOrient(vol, card.orientation)
    if card.spacing is not None:
        sp = list(card.spacing) + list(work.GetSpacing()[len(card.spacing):])
        size = [max(1, round(n * s / t)) for n, s, t in zip(work.GetSize(), work.GetSpacing(),
                                                              sp, strict=True)]
        work = sitk.Resample(work, size, sitk.Transform(), sitk.sitkLinear, work.GetOrigin(),
                             sp, work.GetDirection(), 0.0, sitk.sitkFloat32)
    arr = _normalise(sitk.GetArrayFromImage(work), card)  # z, y, x
    progress(0.1, "running the model")

    if card.dims == 3:
        labels = _run(session, arr, card, lambda f: progress(0.1 + 0.8 * f, "running the model"))
    else:
        labels = np.zeros(arr.shape, np.int64)
        for k in range(arr.shape[0]):
            labels[k] = _run(session, arr[k], card, lambda f: None)
            progress(0.1 + 0.8 * (k + 1) / arr.shape[0], f"slice {k + 1} of {arr.shape[0]}")
    unknown = sorted(set(np.unique(labels).tolist()) - set(card.labels) - {0})
    labels[np.isin(labels, unknown)] = 0  # values the card does not name are dropped

    lab = sitk.GetImageFromArray(labels.astype(np.uint8))
    lab.CopyInformation(work)
    back = sitk.Resample(lab, vol, sitk.Transform(), sitk.sitkNearestNeighbor, 0, sitk.sitkUInt8)
    if src.GetDimension() == 2:  # a 2D image: a 2D mask, as the other 2D tools write
        back = back[:, :, 0]
    out = Path(out)
    sitk.WriteImage(back, str(out), useCompression=out.name.endswith(".gz"))
    counts = np.bincount(sitk.GetArrayViewFromImage(back).ravel(), minlength=200)
    progress(1.0, "done")
    return {"model": card.tag, "model_name": card.name, "out": str(out),
            "labels": {str(k): v for k, v in card.labels.items()},
            "voxels": {card.labels[k]: int(counts[k]) for k in card.labels},
            "dropped_values": unknown, "seconds": round(time.time() - t0, 2)}
