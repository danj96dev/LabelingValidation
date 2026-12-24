"""Object annotations: boxes, points, polygons and polylines with labels and tags, and the
metrics that compare two sets of them.

Coordinates are physical LPS mm, the same as finding locations, so they do not depend on how
the image is stored. For a 2D image without pixel spacing, mm are pixels. See the labeling
plan, "L6 design".
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

OBJECTS_SCHEMA_VERSION = "1"
Kind = Literal["box", "point", "polygon", "polyline"]
KINDS: tuple[Kind, ...] = ("box", "point", "polygon", "polyline")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


Point = tuple[float, float, float]


class Obj(_Model):
    """One annotation. `points`: box = two opposite corners (positions, so a box drawn
    around whole pixels has its corners on pixel edges); point = one position;
    polygon/polyline = vertices in one slice plane (closed for a polygon)."""

    id: str
    kind: Kind
    label: int = Field(ge=1, le=199)
    points: list[Point]
    axis: int | None = Field(None, ge=0, le=2, description="plane axis (x=0, y=1, z=2) of a "
                                                          "flat object, None for a point")
    tags: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _shape(self):
        n = len(self.points)
        need = {"box": (2, 2), "point": (1, 1), "polygon": (3, None), "polyline": (2, None)}
        lo, hi = need[self.kind]
        if n < lo or (hi is not None and n > hi):
            raise ValueError(f"a {self.kind} needs {lo}{'' if hi == lo else '+'} points, "
                             f"not {n}")
        if self.kind in ("polygon", "polyline"):
            if self.axis is None:
                raise ValueError(f"a {self.kind} lies in a slice: give its axis")
            plane = {round(p[self.axis], 4) for p in self.points}
            if len(plane) != 1:
                raise ValueError(f"a {self.kind}'s vertices must share one slice")
        return self

    # --- geometry --------------------------------------------------------------------------
    @property
    def lo(self) -> np.ndarray:
        return np.min(np.array(self.points, float), axis=0)

    @property
    def hi(self) -> np.ndarray:
        return np.max(np.array(self.points, float), axis=0)

    @property
    def center(self) -> Point:
        c = (self.lo + self.hi) / 2 if self.kind != "polygon" else np.mean(self.points, axis=0)
        return tuple(float(v) for v in c)


class TagDef(_Model):
    """A tag the project defines: a choice among `values`, for each case or each object."""

    values: list[str] = Field(min_length=1)
    scope: Literal["case", "object"] = "case"


class ObjectSet(_Model):
    """What a version stores next to its mask: objects and case tags."""

    schema_version: Literal["1"] = OBJECTS_SCHEMA_VERSION
    objects: list[Obj] = Field(default_factory=list)
    tags: dict[str, str] = Field(default_factory=dict, description="case tags")

    @model_validator(mode="after")
    def _unique_ids(self):
        ids = [o.id for o in self.objects]
        if len(ids) != len(set(ids)):
            raise ValueError("object ids must be unique")
        return self

    def __bool__(self) -> bool:
        return bool(self.objects or self.tags)

    def next_id(self) -> str:
        n = max((int(o.id) for o in self.objects if o.id.isdigit()), default=0)
        return str(n + 1)

    def by_id(self, oid: str) -> Obj | None:
        return next((o for o in self.objects if o.id == oid), None)


def read_objects(path: str | Path) -> ObjectSet:
    with open(path, encoding="utf-8") as f:
        return ObjectSet.model_validate(json.load(f))


def write_objects(objs: ObjectSet, path: str | Path) -> Path:
    """One object per line, so a change to one object is a one-line diff."""
    path = Path(path)
    data = objs.model_dump(mode="json")
    lines = [json.dumps(o, ensure_ascii=False) for o in data["objects"]]
    body = ("[\n  " + ",\n  ".join(lines) + "\n ]") if lines else "[]"
    text = (f'{{"schema_version": {json.dumps(data["schema_version"])},\n'
            f' "objects": {body},\n'
            f' "tags": {json.dumps(data["tags"], ensure_ascii=False)}}}\n')
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)
    return path


# ===================================================================== metrics


def box_iou(a: Obj, b: Obj, spacing=(1.0, 1.0, 1.0)) -> float:
    """IoU of two axis-aligned boxes, each at least one voxel thick on every axis (a box
    drawn in a slice is flat), so flat and solid boxes compare the same way."""
    sp = np.asarray(spacing, float)

    def extent(o):
        lo, hi = o.lo, o.hi
        thin = (hi - lo) < sp
        mid = (lo + hi) / 2
        return np.where(thin, mid - sp / 2, lo), np.where(thin, mid + sp / 2, hi)

    alo, ahi = extent(a)
    blo, bhi = extent(b)
    inter = np.prod(np.clip(np.minimum(ahi, bhi) - np.maximum(alo, blo), 0, None))
    union = np.prod(ahi - alo) + np.prod(bhi - blo) - inter
    return float(inter / union) if union > 0 else 0.0


def _plane_xy(o: Obj) -> np.ndarray:
    """A flat object's vertices in its plane (the two axes other than `axis`)."""
    keep = [a for a in (0, 1, 2) if a != o.axis]
    return np.array(o.points, float)[:, keep]


def _inside(poly: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Even-odd rule: which of the sample points (x, y) lie inside the polygon."""
    inside = np.zeros(x.shape, bool)
    px, py = poly[:, 0], poly[:, 1]
    j = len(poly) - 1
    for i in range(len(poly)):
        cross = (py[i] > y) != (py[j] > y)
        with np.errstate(divide="ignore", invalid="ignore"):
            xin = (px[j] - px[i]) * (y - py[i]) / (py[j] - py[i]) + px[i]
        inside ^= cross & (x < xin)
        j = i
    return inside


def polygon_iou(a: Obj, b: Obj, spacing=(1.0, 1.0, 1.0), samples: int = 4) -> float:
    """IoU of two polygons in the same slice, by sampling their union bounding box on a grid
    `samples` times finer than the pixels. Polygons in different slices or planes: 0."""
    if a.axis != b.axis or abs(a.points[0][a.axis] - b.points[0][b.axis]) > \
            np.asarray(spacing)[a.axis] / 2:
        return 0.0
    pa, pb = _plane_xy(a), _plane_xy(b)
    keep = [ax for ax in (0, 1, 2) if ax != a.axis]
    step = np.asarray(spacing, float)[keep] / samples
    lo = np.minimum(pa.min(0), pb.min(0))
    hi = np.maximum(pa.max(0), pb.max(0))
    xs = np.arange(lo[0] + step[0] / 2, hi[0], step[0])
    ys = np.arange(lo[1] + step[1] / 2, hi[1], step[1])
    if not len(xs) or not len(ys):
        return 0.0
    gx, gy = np.meshgrid(xs, ys)
    ia, ib = _inside(pa, gx, gy), _inside(pb, gx, gy)
    union = int((ia | ib).sum())
    return float((ia & ib).sum() / union) if union else 0.0


def polygon_area(o: Obj) -> float:
    """Shoelace area in the polygon's plane (mm², or px² without spacing)."""
    p = _plane_xy(o)
    x, y = p[:, 0], p[:, 1]
    return float(abs(np.dot(x, np.roll(y, 1)) - np.dot(y, np.roll(x, 1))) / 2)


def _greedy(scores: np.ndarray, ok) -> list[tuple[int, int]]:
    """Pairs (pred i, ref j), best score first, each object used once, while ok(score)."""
    pairs = []
    if scores.size == 0:
        return pairs
    order = np.dstack(np.unravel_index(np.argsort(-scores, axis=None), scores.shape))[0]
    used_p, used_r = set(), set()
    for i, j in order:
        s = scores[i, j]
        if not ok(s):
            break
        if i in used_p or j in used_r:
            continue
        pairs.append((int(i), int(j)))
        used_p.add(i)
        used_r.add(j)
    return pairs


def match(pred: list[Obj], ref: list[Obj], kind: Kind, *, spacing=(1.0, 1.0, 1.0),
          match_iou: float = 0.5, point_tolerance: float = 5.0) -> dict:
    """Match predicted and reference objects of one kind and label. Returns counts, pairs
    with their score (IoU, or distance for points) and the unmatched objects."""
    out = {"n_pred": len(pred), "n_ref": len(ref), "pairs": [], "missed": [], "extra": []}
    if kind == "polyline":  # not matched in L6: counts only
        return out
    if kind == "point":
        d = np.array([[np.linalg.norm(np.subtract(p.points[0], r.points[0])) for r in ref]
                      for p in pred]).reshape(len(pred), len(ref))
        pairs = _greedy(-d, lambda s: -s <= point_tolerance)
        out["pairs"] = [(pred[i], ref[j], float(d[i, j])) for i, j in pairs]
    else:
        f = box_iou if kind == "box" else polygon_iou
        m = np.array([[f(p, r, spacing) for r in ref] for p in pred]).reshape(len(pred),
                                                                              len(ref))
        pairs = _greedy(m, lambda s: s >= match_iou and s > 0)
        out["pairs"] = [(pred[i], ref[j], float(m[i, j])) for i, j in pairs]
    mp = {id(p) for p, _, _ in out["pairs"]}
    mr = {id(r) for _, r, _ in out["pairs"]}
    out["missed"] = [r for r in ref if id(r) not in mr]
    out["extra"] = [p for p in pred if id(p) not in mp]
    return out
