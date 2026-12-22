"""Versioned data contracts shared by the CLI, desktop app and (later) the server.

Bump RESULT_SCHEMA_VERSION on any breaking change to the result format.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

RESULT_SCHEMA_VERSION = "1"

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
    voxels: int
    volume_ml: float
    components: int
    bbox_index: list[int] | None = Field(None, description="[x0, y0, z0, x1, y1, z1], inclusive")


class ComparisonMetrics(_Model):
    """Prediction vs reference for one label. See docs/reference/metrics.md."""

    dice: float
    jaccard: float
    volume_diff_ml: float = Field(description="prediction - reference")
    volume_diff_rel: float | None = Field(description="(prediction - reference) / reference")
    hd_mm: float | None
    hd95_mm: float | None
    assd_mm: float | None
    nsd: float = Field(description="normalized surface Dice at profile tolerance")
    nsd_tolerance_mm: float
    hd_location_mm: list[float] | None = Field(
        None, description="physical point (LPS mm) of the boundary voxel realising HD")


class LabelResult(_Model):
    label: int
    name: str
    prediction: LabelStats
    reference: LabelStats | None = None
    comparison: ComparisonMetrics | None = None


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
    schema_version: Literal["1"] = RESULT_SCHEMA_VERSION
    verdict: Literal["pass", "fail"]
    counts: dict[Severity, int]
    findings: list[Finding]
    labels: list[LabelResult]
    provenance: Provenance
