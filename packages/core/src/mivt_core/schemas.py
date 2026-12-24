"""Versioned data contracts shared by the CLI, desktop app and (later) the server.

Bump RESULT_SCHEMA_VERSION on any breaking change to the result format.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

RESULT_SCHEMA_VERSION = "2"  # 2: 2D images and pixel units (`space`, *_px, area_mm2)

Severity = Literal["info", "warning", "error"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Finding(_Model):
    """One check outcome. Any `error` finding makes the verdict `fail`."""

    check: str = Field(description="Stable check id, e.g. 'geometry.spacing'")
    severity: Severity
    message: str
    label: int | None = None
    value: float | str | None = None
    limit: float | str | None = None
    location_mm: list[float] | None = Field(
        None, description="physical point (LPS mm) to inspect, when the check can localise it")


class FileRef(_Model):
    role: Literal["image", "prediction", "reference"]
    path: str
    sha256: str
    size_bytes: int


class LabelStats(_Model):
    voxels: int = Field(description="voxels, or pixels of a 2D image")
    volume_ml: float | None = Field(None, description="volumes only")
    area_mm2: float | None = Field(None, description="2D images with a known pixel spacing")

    def size(self) -> float:
        """The label's size in the result's `Space.size_unit`."""
        if self.volume_ml is not None:
            return self.volume_ml
        return self.area_mm2 if self.area_mm2 is not None else float(self.voxels)
    components: int
    bbox_index: list[int] | None = Field(None, description="[x0, y0, z0, x1, y1, z1], inclusive")


class ComparisonMetrics(_Model):
    """Prediction vs reference for one label. See docs/reference/metrics.md."""

    dice: float
    jaccard: float
    volume_diff_ml: float | None = Field(None, description="prediction - reference (volumes)")
    volume_diff_rel: float | None = Field(description="(prediction - reference) / reference")
    hd_mm: float | None = None
    hd95_mm: float | None = None
    assd_mm: float | None = None
    nsd: float = Field(description="normalized surface Dice at profile tolerance")
    nsd_tolerance_mm: float | None = None
    # Images without a pixel spacing: the same distances in pixels; the mm fields are None.
    hd_px: float | None = None
    hd95_px: float | None = None
    assd_px: float | None = None
    nsd_tolerance_px: float | None = None

    def length(self, name: str) -> float | None:
        """A distance metric ("hd", "hd95", "assd") in whichever unit the result has."""
        mm = getattr(self, f"{name}_mm")
        return mm if mm is not None else getattr(self, f"{name}_px")
    hd_location_mm: list[float] | None = Field(
        None, description="physical point (LPS mm) of the boundary voxel realising HD")


class LabelResult(_Model):
    label: int
    name: str
    prediction: LabelStats
    reference: LabelStats | None = None
    comparison: ComparisonMetrics | None = None


class Space(_Model):
    """What the lengths and sizes in a result mean."""

    dims: Literal[2, 3] = 3
    spacing_known: bool = Field(True, description="false: lengths are pixels (*_px fields)")

    @property
    def length_unit(self) -> str:
        return "mm" if self.spacing_known else "px"

    @property
    def size_unit(self) -> str:
        if self.dims == 3:
            return "mL"
        return "mm²" if self.spacing_known else "px"


class Provenance(_Model):
    provider: str = "local"
    operation: str = "verification.verify_case"
    operation_version: str = "1"
    metric_spec_version: str
    tool_version: str
    inputs: list[FileRef]
    profile_sha256: str
    profile: dict
    environment: dict[str, str]
    limitations: list[str]
    started_at: datetime
    finished_at: datetime


class VerificationResult(_Model):
    schema_version: Literal["1", "2"] = RESULT_SCHEMA_VERSION
    verdict: Literal["pass", "fail"]
    space: Space = Space()
    counts: dict[Severity, int]
    findings: list[Finding]
    labels: list[LabelResult]
    provenance: Provenance
