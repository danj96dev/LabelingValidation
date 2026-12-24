"""Verification profiles: versioned TOML files that define labels, thresholds and tolerances."""

from __future__ import annotations

import hashlib
import json
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

PROFILE_SCHEMA_VERSION = "1"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Thresholds(_Model):
    """Comparison limits. `None` means 'not checked'."""

    dice_min: float | None = Field(None, ge=0, le=1)
    jaccard_min: float | None = Field(None, ge=0, le=1)
    hd_max_mm: float | None = Field(None, ge=0)
    hd95_max_mm: float | None = Field(None, ge=0)
    assd_max_mm: float | None = Field(None, ge=0)
    nsd_min: float | None = Field(None, ge=0, le=1)
    volume_diff_rel_max: float | None = Field(None, ge=0, description="limit on |relative diff|")
    # For 2D images without a pixel spacing (PNG, JPEG): the same limits in pixels.
    hd_max_px: float | None = Field(None, ge=0)
    hd95_max_px: float | None = Field(None, ge=0)
    assd_max_px: float | None = Field(None, ge=0)


class LabelSpec(Thresholds):
    name: str
    required: bool = True
    volume_ml: tuple[float, float] | None = None
    area_mm2: tuple[float, float] | None = None
    area_px: tuple[int, int] | None = None
    max_components: int | None = Field(None, ge=1)


class GeometryTolerance(_Model):
    spacing_mm: float = 1e-4
    origin_mm: float = 1e-3
    direction: float = 1e-5
    max_anisotropy: float = Field(3.0, ge=1, description="warn if max/min spacing exceeds this")
    affine_crosscheck_mm: float = Field(1e-2, description="SimpleITK vs NiBabel agreement")


class ObjectRules(_Model):
    """How boxes, polygons and points are matched and judged (see docs/reference/metrics.md,
    "Objects"). Limits apply to each label and kind that has reference objects."""

    match_iou: float = Field(0.5, gt=0, le=1, description="boxes and polygons: a match needs "
                                                          "at least this IoU")
    point_tolerance_mm: float = Field(5.0, gt=0, description="points: a match is this close")
    point_tolerance_px: float = Field(10.0, gt=0, description="points, images without spacing")
    precision_min: float | None = Field(None, ge=0, le=1)
    recall_min: float | None = Field(None, ge=0, le=1)
    iou_min: float | None = Field(None, ge=0, le=1, description="on the mean IoU of matches")


class Profile(_Model):
    schema_version: Literal["1"] = PROFILE_SCHEMA_VERSION
    name: str = "default"
    nsd_tolerance_mm: float = Field(1.0, gt=0)
    nsd_tolerance_px: float = Field(2.0, gt=0, description="for images without a pixel spacing")
    geometry: GeometryTolerance = GeometryTolerance()
    defaults: Thresholds = Thresholds()
    objects: ObjectRules = ObjectRules()
    labels: dict[int, LabelSpec] = Field(
        default_factory=dict, description="empty: labels are taken from the data, none required"
    )

    def thresholds_for(self, label: int) -> Thresholds:
        merged = self.defaults.model_dump()
        spec = self.labels.get(label)
        if spec is not None:
            for key, value in spec.model_dump(include=set(Thresholds.model_fields)).items():
                if value is not None:
                    merged[key] = value
        return Thresholds(**merged)

    def label_name(self, label: int) -> str:
        spec = self.labels.get(label)
        return spec.name if spec else f"label_{label}"

    def canonical_json(self) -> str:
        return json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))

    def sha256(self) -> str:
        return hashlib.sha256(self.canonical_json().encode()).hexdigest()


def load_profile(path: str | Path | None) -> Profile:
    if path is None:
        return Profile()
    with open(path, "rb") as f:
        return Profile.model_validate(tomllib.load(f))
