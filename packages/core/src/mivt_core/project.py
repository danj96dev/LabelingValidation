"""Labeling projects: label schema, mask versions and review decisions, stored as plain files.

A project is a folder that mivt owns. It points at a data folder and never writes there::

    my-project/
      mivt-project.toml        # name, data folder, profile, label schema, review policy
      annotations/<case>/
        history.jsonl          # one line per saved version
        v0001.seg.nii.gz       # the mask of each version; never overwritten (.seg.png
                               # for 2D images)
        v0001.objects.json     # boxes, points, polygons, polylines and case tags, when the
                               # version has any (see mivt_core.objects)
      reviews.jsonl            # submit / accept / needs fix / reopen / comment, append-only

Saving creates a new version file and appends one line to the case's history. Review
decisions append to `reviews.jsonl`. A case's review state is derived from both logs, so
there is no state field that can drift from the record.
"""

from __future__ import annotations

import csv
import getpass
import json
import os
import re
import shutil
import tomllib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import numpy as np
import SimpleITK as sitk
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from mivt_core.dataset import CaseRef, discover
from mivt_core.io import grid_difference, image_grid, is_2d_file, read_image, sha256_file
from mivt_core.objects import ObjectSet, TagDef, read_objects, write_objects

PROJECT_FILE = "mivt-project.toml"
PROJECT_SCHEMA_VERSION = "1"
TAG_NAME = re.compile(r"[A-Za-z0-9_-]+")

State = Literal["unlabeled", "in_progress", "submitted", "needs_fix", "accepted"]
STATES: tuple[State, ...] = ("unlabeled", "in_progress", "submitted", "needs_fix", "accepted")
STATE_TEXT = {"unlabeled": "Unlabeled", "in_progress": "In progress", "submitted": "Submitted",
              "needs_fix": "Needs fix", "accepted": "Accepted"}
DECISIONS = ("submit", "accept", "needs_fix", "reopen")
EventKind = Literal["submit", "accept", "needs_fix", "reopen", "comment"]


class ProjectError(ValueError):
    """A request the project refuses: wrong state, missing note, geometry mismatch, ..."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LabelDef(_Model):
    name: str
    group: str | None = None
    color: str | None = Field(None, pattern=r"^#[0-9A-Fa-f]{6}$")
    required: bool = True


class ReviewPolicy(_Model):
    self_review: bool = Field(True, description="may the author of a submission review it")


class ProjectConfig(_Model):
    schema_version: Literal["1"] = PROJECT_SCHEMA_VERSION
    name: str
    data: str = Field(description="data folder, relative to the project folder or absolute")
    profile: str | None = None
    review: ReviewPolicy = ReviewPolicy()
    labels: dict[int, LabelDef] = Field(default_factory=dict)
    tags: dict[str, TagDef] = Field(default_factory=dict)
    series: dict[str, str] = Field(default_factory=dict, description="case id -> the DICOM "
                                   "series UID to use, when not the largest in the folder")

    @field_validator("tags")
    @classmethod
    def _tag_names(cls, v):
        for name in v:
            if not TAG_NAME.fullmatch(name):
                raise ValueError(f"tag name {name!r}: use letters, digits, _ and -")
        return v


class Version(_Model):
    id: str
    parent: str | None
    author: str
    time: str
    tool: str
    sha256: str
    file: str
    note: str = ""
    objects: str | None = Field(None, description="objects file; a version saved without "
                                "objects shares its parent's (files are never overwritten)")


class ReviewEvent(_Model):
    case: str
    kind: EventKind
    version: str | None
    author: str
    time: str
    text: str = ""
    location_mm: tuple[float, float, float] | None = None


@dataclass
class ProjectCase:
    ref: CaseRef
    versions: list[Version] = field(default_factory=list)
    events: list[ReviewEvent] = field(default_factory=list)

    @property
    def id(self) -> str:
        return self.ref.id

    @property
    def latest(self) -> Version | None:
        return self.versions[-1] if self.versions else None

    @property
    def last_decision(self) -> ReviewEvent | None:
        return next((e for e in reversed(self.events) if e.kind in DECISIONS), None)

    @property
    def last_note(self) -> ReviewEvent | None:
        """The newest event that carries text (a note on a decision, or a comment)."""
        return next((e for e in reversed(self.events) if e.text), None)

    @property
    def state(self) -> State:
        """Derived, never stored. A version saved after the last decision means work is in
        progress again: editing a submitted or accepted case reopens it."""
        if not self.versions:
            return "unlabeled"
        dec = self.last_decision
        if dec is None or dec.version != self.latest.id or dec.kind == "reopen":
            return "in_progress"
        return {"submit": "submitted", "accept": "accepted", "needs_fix": "needs_fix"}[dec.kind]


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def default_author() -> str:
    return os.environ.get("MIVT_AUTHOR") or getpass.getuser()


def _read_jsonl(path: Path, model, warnings: list[str]) -> list:
    """A crash can leave a half-written last line. Bad lines are skipped and reported, never
    fatal, so one damaged line cannot lock a team out of its project."""
    if not path.exists():
        return []
    out = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            out.append(model.model_validate_json(line))
        except ValueError:
            warnings.append(f"{path.name}:{n}: unreadable line skipped")
    return out


def _append(path: Path, record: BaseModel) -> None:
    line = record.model_dump_json() + "\n"
    if path.exists() and path.stat().st_size:
        with open(path, "rb") as f:  # a crash can leave a line without its newline:
            f.seek(-1, os.SEEK_END)  # start a fresh line, or this record is lost too
            if f.read(1) != b"\n":
                line = "\n" + line
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(line)
        f.flush()
        os.fsync(f.fileno())


def _toml_str(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)  # JSON strings are valid TOML basic strings


def dump_config(cfg: ProjectConfig) -> str:
    lines = [f"schema_version = {_toml_str(cfg.schema_version)}",
             f"name = {_toml_str(cfg.name)}",
             f"data = {_toml_str(cfg.data)}"]
    if cfg.profile:
        lines.append(f"profile = {_toml_str(cfg.profile)}")
    lines += ["", "[review]", f"self_review = {str(cfg.review.self_review).lower()}"]
    for value, lab in sorted(cfg.labels.items()):
        lines += ["", f"[labels.{value}]", f"name = {_toml_str(lab.name)}"]
        if lab.group:
            lines.append(f"group = {_toml_str(lab.group)}")
        if lab.color:
            lines.append(f"color = {_toml_str(lab.color)}")
        if not lab.required:
            lines.append("required = false")
    for name, tag in cfg.tags.items():
        values = ", ".join(_toml_str(v) for v in tag.values)
        lines += ["", f"[tags.{name}]", f"values = [{values}]",
                  f"scope = {_toml_str(tag.scope)}"]
    if cfg.series:
        lines += ["", "[series]"]
        lines += [f"{_toml_str(case)} = {_toml_str(uid)}"
                  for case, uid in sorted(cfg.series.items())]
    return "\n".join(lines) + "\n"


class Project:
    def __init__(self, folder: Path, config: ProjectConfig):
        self.folder = folder
        self.config = config
        self.warnings: list[str] = []
        self.cases: list[ProjectCase] = []
        self.reload(config=False)

    # ---------------------------------------------------------------- create / open
    @classmethod
    def create(cls, folder: str | Path, data: str | Path, name: str | None = None,
               profile: str | Path | None = None,
               labels: dict[int, LabelDef] | None = None) -> Project:
        folder, data = Path(folder).absolute(), Path(data).absolute()
        if (folder / PROJECT_FILE).exists():
            raise ProjectError(f"{folder} already holds a project")
        if folder.exists() and any(folder.iterdir()):
            raise ProjectError(f"{folder} is not empty; choose a new folder for the project")
        if not data.is_dir():
            raise ProjectError(f"no such data folder: {data}")
        cases, found_profile = discover(data, need_prediction=False)
        if not cases:
            raise ProjectError(f"no cases in {data} (one subfolder per case, with an image "
                               "and/or a prediction NIfTI)")
        profile = Path(profile).absolute() if profile else found_profile
        if labels is None and profile:
            from mivt_core.profile import load_profile

            labels = {v: LabelDef(name=s.name, required=s.required)
                      for v, s in load_profile(profile).labels.items()}
        cfg = ProjectConfig(name=name or folder.name, data=_portable(data, folder),
                            profile=_portable(profile, folder) if profile else None,
                            labels=labels or {})
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "annotations").mkdir()
        (folder / PROJECT_FILE).write_text(dump_config(cfg), encoding="utf-8", newline="\n")
        return cls(folder, cfg)

    @classmethod
    def open(cls, folder: str | Path) -> Project:
        folder = Path(folder).absolute()
        path = folder / PROJECT_FILE
        if not path.exists():
            raise ProjectError(f"no {PROJECT_FILE} in {folder}")
        return cls(folder, cls._read_config(path))

    @staticmethod
    def _read_config(path: Path) -> ProjectConfig:
        with open(path, "rb") as f:
            return ProjectConfig.model_validate(tomllib.load(f))

    @staticmethod
    def is_project(folder: str | Path) -> bool:
        return (Path(folder) / PROJECT_FILE).is_file()

    # ---------------------------------------------------------------- paths
    @property
    def data_dir(self) -> Path:
        return (self.folder / self.config.data).resolve()

    @property
    def profile_path(self) -> Path | None:
        return (self.folder / self.config.profile).resolve() if self.config.profile else None

    @property
    def reviews_path(self) -> Path:
        return self.folder / "reviews.jsonl"

    def case_dir(self, case_id: str) -> Path:
        return self.folder / "annotations" / case_id

    # ---------------------------------------------------------------- reading
    def reload(self, config: bool = True) -> None:
        """Read the cases, versions and reviews again; with `config`, also the project file
        (another process, such as a pre-label run, may have added labels)."""
        path = self.folder / PROJECT_FILE
        if config and path.exists():
            self.config = self._read_config(path)
        self.warnings = []
        refs, _ = discover(self.data_dir, need_prediction=False)
        events = _read_jsonl(self.reviews_path, ReviewEvent, self.warnings)
        self.cases = []
        for ref in refs:
            ref.image_series = self.config.series.get(ref.id)
            versions = _read_jsonl(self.case_dir(ref.id) / "history.jsonl", Version,
                                   self.warnings)
            self.cases.append(ProjectCase(ref, versions, [e for e in events
                                                          if e.case == ref.id]))
        known = {c.id for c in self.cases}
        orphans = sorted({e.case for e in events} - known)
        if orphans:
            self.warnings.append(f"reviews for cases not in the data folder: {orphans}")

    def case(self, case_id: str) -> ProjectCase:
        for c in self.cases:
            if c.id == case_id:
                return c
        raise ProjectError(f"no case {case_id!r} in this project")

    def version_path(self, case_id: str, version_id: str | None = None) -> Path:
        c = self.case(case_id)
        v = c.latest if version_id is None else next(
            (v for v in c.versions if v.id == version_id), None)
        if v is None:
            raise ProjectError(f"{case_id} has no version {version_id or ''}".strip())
        return self.case_dir(case_id) / v.file

    def display_ref(self, case_id: str) -> CaseRef:
        """What to show: the latest version as the mask, else the source prediction
        (a pre-label), else nothing (the case is still to be labelled)."""
        c = self.case(case_id)
        pred = self.version_path(case_id) if c.versions else c.ref.prediction
        objs = c.ref.prediction_objects
        if c.versions:
            objs = (self.case_dir(case_id) / c.latest.objects) if c.latest.objects else None
        return CaseRef(id=c.id, folder=c.ref.folder, image=c.ref.image, prediction=pred,
                       reference=c.ref.reference, prediction_objects=objs,
                       reference_objects=c.ref.reference_objects,
                       image_series=c.ref.image_series)

    def counts(self) -> dict[str, int]:
        out = dict.fromkeys(STATES, 0)
        for c in self.cases:
            out[c.state] += 1
        return out

    # ---------------------------------------------------------------- label schema
    def add_label(self, name: str, value: int | None = None, group: str | None = None,
                  color: str | None = None) -> int:
        """Add a label to the schema (next free value unless given) and rewrite the project
        file. Existing labels are never renumbered."""
        name = name.strip()
        if not name:
            raise ProjectError("a label needs a name")
        if any(lab.name.lower() == name.lower() for lab in self.config.labels.values()):
            raise ProjectError(f"a label named {name!r} exists")
        if value is None:
            value = max(self.config.labels, default=0) + 1
        if not 1 <= value <= 199:
            raise ProjectError("label values run from 1 to 199")
        if value in self.config.labels:
            raise ProjectError(f"label value {value} is taken")
        labels = {**self.config.labels, value: LabelDef(name=name, group=group, color=color)}
        self._write_config(self.config.model_copy(update={"labels": labels}))
        return value

    def set_tag(self, name: str, values: list[str], scope: str = "case") -> None:
        """Define a tag (or replace its values). Values already used on cases stay in their
        files; a value no longer listed is reported by verification, not deleted."""
        values = [v.strip() for v in values if v.strip()]
        try:
            tag = TagDef(values=list(dict.fromkeys(values)), scope=scope)
            cfg = ProjectConfig.model_validate(
                {**self.config.model_dump(), "tags": {**self.config.tags, name: tag}})
        except ValidationError as exc:
            msg = exc.errors()[0]["msg"].removeprefix("Value error, ")
            raise ProjectError(f"tag {name!r}: {msg}") from exc
        self._write_config(cfg)

    def set_series(self, case_id: str, uid: str | None) -> None:
        """Use the DICOM series `uid` for the case (None: back to the largest). Refused once
        the case has versions: their masks are on the grid of the series they were made on."""
        from mivt_core.dicom import list_series

        c = self.case(case_id)
        if c.ref.image is None or not Path(c.ref.image).is_dir():
            raise ProjectError(f"{case_id}: the image is not a DICOM folder")
        series = list_series(c.ref.image)
        if uid is not None and uid not in {s.uid for s in series}:
            raise ProjectError(f"{case_id}: no series {uid} in its folder")
        if uid == series[0].uid:
            uid = None  # the largest is the default: nothing to store
        if uid == c.ref.image_series:
            return
        if c.versions:
            raise ProjectError(f"{case_id} has versions on the grid of its current series; "
                               "the series can only change before the first version")
        chosen = {k: v for k, v in self.config.series.items() if k != case_id}
        if uid is not None:
            chosen[case_id] = uid
        self._write_config(self.config.model_copy(update={"series": chosen}))
        c.ref.image_series = uid

    def _write_config(self, cfg: ProjectConfig) -> None:
        path = self.folder / PROJECT_FILE
        tmp = path.with_name(path.name + ".part")
        tmp.write_text(dump_config(cfg), encoding="utf-8", newline="\n")
        os.replace(tmp, path)
        self.config = cfg

    def recovery_path(self, case_id: str) -> Path:
        """Unsaved edits of a case, written by the desktop while you work (see labelops)."""
        return self.case_dir(case_id) / "recovery.npz"

    # ---------------------------------------------------------------- versions
    def save_version(self, case_id: str, mask: str | Path, author: str, tool: str,
                     note: str = "", objects: ObjectSet | None = None) -> Version:
        """Copy `mask` in as the case's next version, with `objects` when given (else the
        version keeps its parent's objects). Nothing is overwritten; a mask on a different
        grid from the case is refused."""
        c = self.case(case_id)
        if objects is not None:  # before anything is written
            self._check_objects(objects)
        mask = Path(mask)
        name = mask.name.lower()
        if name.endswith(".dcm"):  # DICOM SEG or RTSTRUCT: convert onto the case's series
            return self._save_seg(c, mask, author, tool, note, objects)
        if name.endswith((".tif", ".tiff", ".bmp")):  # 2D masks are kept as PNG
            import tempfile

            with tempfile.TemporaryDirectory() as tmp:
                png = Path(tmp) / "mask.png"
                sitk.WriteImage(sitk.ReadImage(str(mask)), str(png))
                return self.save_version(case_id, png, author, tool, note, objects)
        if not name.endswith((".nii.gz", ".nii", ".png")):
            raise ProjectError("versions are NIfTI masks (.nii.gz or .nii), PNG masks of 2D "
                               "images (.png) or DICOM SEG (.dcm)")
        grid_src = c.ref.image or c.ref.prediction
        if grid_src is not None:
            why = grid_difference(image_grid(mask), image_grid(grid_src, c.ref.image_series))
            if why:
                raise ProjectError(f"mask is not on the case grid ({why})")
        n = len(c.versions) + 1
        vid = f"v{n:04d}"
        suffix = (".seg.nii.gz" if name.endswith(".nii.gz") else
                  ".seg.png" if name.endswith(".png") else ".seg.nii")
        d = self.case_dir(case_id)
        d.mkdir(parents=True, exist_ok=True)
        target = d / f"{vid}{suffix}"
        if target.exists():  # a crash after the copy and before the log line
            raise ProjectError(f"{target.name} exists but is not in the history; "
                               "check the folder before saving again")
        tmp = target.with_name(target.name + ".part")
        shutil.copyfile(mask, tmp)
        os.replace(tmp, target)
        obj_file = c.latest.objects if c.latest else None
        if objects is not None:
            obj_file = write_objects(objects, d / f"{vid}.objects.json").name
        v = Version(id=vid, parent=c.latest.id if c.latest else None, author=author,
                    time=now(), tool=tool, sha256=sha256_file(target), file=target.name,
                    note=note, objects=obj_file)
        _append(d / "history.jsonl", v)
        c.versions.append(v)
        return v

    def objects(self, case_id: str, version_id: str | None = None) -> ObjectSet:
        """The objects and case tags of the latest (or given) version; empty when none."""
        c = self.case(case_id)
        v = c.latest if version_id is None else next(
            (v for v in c.versions if v.id == version_id), None)
        if v is None or v.objects is None:
            return ObjectSet()
        return read_objects(self.case_dir(case_id) / v.objects)

    def save_objects(self, case_id: str, objects: ObjectSet, author: str, tool: str,
                     note: str = "") -> Version:
        """A new version that changes only the objects: the mask is copied from the latest
        version, or an empty mask on the case grid when there is none yet."""
        import tempfile

        c = self.case(case_id)
        if c.latest is not None:
            return self.save_version(case_id, self.version_path(case_id), author, tool, note,
                                     objects)
        if c.ref.image is None:
            raise ProjectError(f"{case_id}: no image to put objects on")
        img = read_image(c.ref.image, c.ref.image_series)
        empty = sitk.Image(img.GetSize(), sitk.sitkUInt8)
        empty.CopyInformation(img)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / ("empty.png" if is_2d_file(c.ref.image) else "empty.nii.gz")
            sitk.WriteImage(empty, str(out), useCompression=out.suffix == ".gz")
            return self.save_version(case_id, out, author, tool, note, objects)

    def _check_objects(self, objs: ObjectSet) -> None:
        """Labels must be in the schema (when it has any) and tags defined with the value."""
        labels = self.config.labels
        for o in objs.objects:
            if labels and o.label not in labels:
                raise ProjectError(f"object {o.id}: label {o.label} is not in the schema")
            self._check_tags(o.tags, "object", f"object {o.id}")
        self._check_tags(objs.tags, "case", "case")

    def _check_tags(self, tags: dict[str, str], scope: str, what: str) -> None:
        for name, value in tags.items():
            t = self.config.tags.get(name)
            if t is None or t.scope != scope:
                raise ProjectError(f"{what}: no {scope} tag {name!r} in the project")
            if value not in t.values:
                raise ProjectError(f"{what}: {value!r} is not a value of tag {name!r}")

    def _save_seg(self, c: ProjectCase, seg: Path, author: str, tool: str,
                  note: str, objects: ObjectSet | None = None) -> Version:
        import tempfile

        from mivt_core.dicom import file_modality, read_seg

        if c.ref.image is None or not Path(c.ref.image).is_dir():
            raise ProjectError("a DICOM SEG or RTSTRUCT needs the case image to be a DICOM "
                               "series")
        if file_modality(seg) == "RTSTRUCT":
            return self._save_rtstruct(c, seg, author, tool, note, objects)
        try:
            img, _labels = read_seg(seg, c.ref.image, c.ref.image_series)
        except ValueError as exc:
            raise ProjectError(str(exc)) from exc
        with tempfile.TemporaryDirectory() as tmp:
            nii = Path(tmp) / "seg.nii.gz"
            sitk.WriteImage(img, str(nii), useCompression=True)
            return self.save_version(c.id, nii, author, tool,
                                     note or f"from DICOM SEG {seg.name}", objects)

    def _save_rtstruct(self, c: ProjectCase, rt: Path, author: str, tool: str, note: str,
                       objects: ObjectSet | None = None) -> Version:
        """Contours to a mask: ROIs match schema labels by name (case ignored); ROIs with
        contours and a new name are added to the schema, after the file was read."""
        import tempfile

        from mivt_core.dicom import read_rtstruct

        try:
            img, rois, notes = read_rtstruct(rt, c.ref.image, c.ref.image_series)
        except ValueError as exc:
            raise ProjectError(str(exc)) from exc
        drawn = [(pos, r) for pos, r in enumerate(rois, 1) if r.contours]
        if not drawn:
            raise ProjectError(f"{rt.name} has no closed contours on this series")
        by_name = {d.name.lower(): v for v, d in self.config.labels.items()}
        lut = np.zeros(len(rois) + 1, np.uint16)
        for pos, r in drawn:
            value = by_name.get(r.name.strip().lower())
            if value is None:
                value = self.add_label(r.name.strip() or f"ROI {r.number}")
                by_name[r.name.strip().lower()] = value
            lut[pos] = value
        arr = lut[sitk.GetArrayFromImage(img)]
        out = sitk.GetImageFromArray(arr.astype(np.uint8 if arr.max() < 256 else np.uint16))
        out.CopyInformation(img)
        text = note or f"from RTSTRUCT {rt.name}"
        if notes:
            text += " (" + "; ".join(notes) + ")"
        if tool in ("dicom-seg", "external"):
            tool = "dicom-rtstruct"
        with tempfile.TemporaryDirectory() as tmp:
            nii = Path(tmp) / "rtstruct.nii.gz"
            sitk.WriteImage(out, str(nii), useCompression=True)
            return self.save_version(c.id, nii, author, tool, text, objects)

    def pseudonym_seed(self) -> str:
        """The project's secret for pseudonymised exports, made on first use: the same seed
        gives the same replacement UIDs and date shift, so a second export matches the
        first. It stays in the project folder and never goes into an export."""
        import secrets

        path = self.folder / "pseudonym-seed.txt"
        if not path.is_file():
            path.write_text(secrets.token_hex(16) + "\n", encoding="utf-8")
        return path.read_text(encoding="utf-8").strip()

    def export_dicom(self, out: str | Path, *, pseudonymise: bool = False,
                     accepted_only: bool = False, key: str | Path | None = None,
                     creator: str = "") -> dict:
        """Every DICOM case with a version: its series and its latest mask as DICOM SEG, in
        `out/<case>/`. With `pseudonymise`, patient identifiers are removed or replaced and
        the patient becomes the case id (see dicom.pseudonymise_series); `key` then gets a
        CSV of case id and original patient ID, and must lie outside `out`."""
        import csv
        import shutil

        from mivt_core.dicom import SegLabel, pick_series, pseudonymise_series, write_seg

        out = Path(out).absolute()
        if key is not None:
            key = Path(key).absolute()
            if not pseudonymise:
                raise ProjectError("a key file only makes sense with pseudonymisation")
            if out == key.parent or out in key.parents:
                raise ProjectError("the key file must not be inside the export folder")
        if out.exists() and any(out.iterdir()):
            raise ProjectError(f"{out} is not empty; choose a new folder")
        seed = self.pseudonym_seed() if pseudonymise else ""
        labels = [SegLabel(v, d.name, d.color) for v, d in self.config.labels.items()]
        summary = {"cases": 0, "skipped": [], "burned_in": [], "out": str(out)}
        rows = []
        for c in self.cases:
            if not c.versions or (accepted_only and c.state != "accepted"):
                continue
            if c.ref.image is None or not Path(c.ref.image).is_dir():
                summary["skipped"].append(f"{c.id}: the image is not DICOM")
                continue
            case_out = out / c.id
            series_out = case_out / "series"
            if pseudonymise:
                res = pseudonymise_series(c.ref.image, series_out, c.id, seed, c.ref.image_series)
                rows.append((c.id, res.original_patient_id))
                if res.burned_in:
                    summary["burned_in"].append(c.id)
            else:
                series_out.mkdir(parents=True)
                for f in pick_series(c.ref.image, c.ref.image_series).files:
                    shutil.copy2(f, series_out / f.name)
            desc = f"{self.config.name} {c.id}"
            try:
                write_seg(self.version_path(c.id), series_out, case_out / f"{c.id}-seg.dcm",
                          labels, creator=creator, description=desc)
            except ValueError as exc:  # an empty mask: the series alone is still useful
                summary["skipped"].append(f"{c.id}: no SEG ({exc})")
            summary["cases"] += 1
        if key is not None:
            key.parent.mkdir(parents=True, exist_ok=True)
            with open(key, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(["case", "original_patient_id"])
                w.writerows(rows)
        return summary

    def export_seg(self, case_id: str, out: str | Path, version_id: str | None = None,
                   creator: str = "") -> Path:
        """The case's latest (or given) version as DICOM SEG, referencing its series."""
        from mivt_core.dicom import SegLabel, write_seg

        c = self.case(case_id)
        if c.ref.image is None or not Path(c.ref.image).is_dir():
            raise ProjectError(f"{case_id}: the image is not a DICOM series")
        labels = [SegLabel(v, d.name, d.color) for v, d in self.config.labels.items()]
        try:
            return write_seg(self.version_path(case_id, version_id), c.ref.image, out, labels,
                             series_uid=c.ref.image_series, creator=creator,
                             description=f"{self.config.name} {c.id}")
        except ValueError as exc:
            raise ProjectError(str(exc)) from exc

    def prelabel(self, case_id: str, model: str | Path, author: str,
                 progress=lambda f, m: None) -> Version:
        """Run a segmentation model (see mivt_core.predict) on the case's image and save the
        result as the next version, tool `model:<id>@<version>`. Model label names map to the
        schema by name; names the schema lacks are added after the model ran."""
        import tempfile

        from mivt_core.predict import load_card, predict

        c = self.case(case_id)
        if c.ref.image is None:
            raise ProjectError(f"{case_id}: no image to run a model on")
        try:
            card, _ = load_card(model)
        except (ValueError, OSError) as exc:
            raise ProjectError(f"model: {exc}") from exc
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / ("pred.png" if is_2d_file(c.ref.image) else "pred.nii.gz")
            try:
                res = predict(c.ref.image, model, out, series_uid=c.ref.image_series,
                              progress=progress)
            except Exception as exc:  # noqa: BLE001 - onnxruntime raises its own types
                raise ProjectError(f"{case_id}: the model failed: {exc}") from exc
            by_name = {d.name.lower(): v for v, d in self.config.labels.items()}
            lut = np.zeros(256, np.uint8)
            for value, name in card.labels.items():
                target = by_name.get(name.lower())
                if target is None:
                    target = self.add_label(name)
                    by_name[name.lower()] = target
                lut[value] = target
            img = sitk.ReadImage(str(out))
            mapped = sitk.GetImageFromArray(lut[sitk.GetArrayFromImage(img)])
            mapped.CopyInformation(img)
            sitk.WriteImage(mapped, str(out), useCompression=out.suffix == ".gz")
            found = ", ".join(f"{k} {n}" for k, n in res["voxels"].items() if n) or "nothing"
            return self.save_version(case_id, out, author, f"model:{card.tag}",
                                     f"pre-label by {card.name}: {found}")

    def first_model_version(self, case_id: str) -> Version | None:
        """The case's first version when a model made it (a pre-label), else None."""
        c = self.case(case_id)
        first = c.versions[0] if c.versions else None
        return first if first is not None and first.tool.startswith("model:") else None

    def import_predictions(self, author: str) -> list[str]:
        """Make each case's source prediction (and its objects, when it has some) its first
        version: a starting point to correct. Cases that already have versions are left
        alone. Object labels and tags the project does not define are dropped, with a
        warning in `self.warnings`."""
        done = []
        for c in self.cases:
            if not c.versions and c.ref.prediction is not None:
                objs = None
                if c.ref.prediction_objects is not None:
                    objs = self._fit_objects(c.id, read_objects(c.ref.prediction_objects))
                self.save_version(c.id, c.ref.prediction, author, "import:prediction",
                                  note=f"from {c.ref.prediction.name}", objects=objs)
                done.append(c.id)
        return done

    def _fit_objects(self, case_id: str, objs: ObjectSet) -> ObjectSet:
        labels, tags = self.config.labels, self.config.tags
        keep, dropped = [], 0
        for o in objs.objects:
            if labels and o.label not in labels:
                dropped += 1
                continue
            ok = {k: v for k, v in o.tags.items() if k in tags and tags[k].scope == "object"
                  and v in tags[k].values}
            dropped_tags = len(o.tags) - len(ok)
            if dropped_tags:
                self.warnings.append(f"{case_id}: object {o.id}: {dropped_tags} tag(s) not "
                                     "defined in the project, dropped")
            keep.append(o.model_copy(update={"tags": ok}))
        if dropped:
            self.warnings.append(f"{case_id}: {dropped} object(s) with labels not in the "
                                 "schema, dropped")
        ctags = {k: v for k, v in objs.tags.items() if k in tags and tags[k].scope == "case"
                 and v in tags[k].values}
        if len(ctags) != len(objs.tags):
            self.warnings.append(f"{case_id}: case tags not defined in the project, dropped")
        return ObjectSet(objects=keep, tags=ctags)

    # ---------------------------------------------------------------- review
    def _event(self, c: ProjectCase, kind: EventKind, author: str, text: str,
               location_mm=None) -> ReviewEvent:
        e = ReviewEvent(case=c.id, kind=kind, version=c.latest.id if c.latest else None,
                        author=author, time=now(), text=text.strip(),
                        location_mm=tuple(location_mm) if location_mm is not None else None)
        _append(self.reviews_path, e)
        c.events.append(e)
        return e

    def submit(self, case_id: str, author: str, text: str = "") -> ReviewEvent:
        c = self.case(case_id)
        if c.state not in ("in_progress", "needs_fix"):
            raise ProjectError(f"cannot submit a case that is {STATE_TEXT[c.state].lower()}")
        return self._event(c, "submit", author, text)

    def _decide(self, case_id: str, kind: EventKind, author: str, text: str,
                location_mm) -> ReviewEvent:
        c = self.case(case_id)
        if c.state != "submitted":
            raise ProjectError(f"only a submitted case can be reviewed; this one is "
                               f"{STATE_TEXT[c.state].lower()}")
        submitter = c.last_decision.author
        if not self.config.review.self_review and author == submitter:
            raise ProjectError("this project does not allow reviewing your own submission")
        return self._event(c, kind, author, text, location_mm)

    def accept(self, case_id: str, author: str, text: str = "",
               location_mm=None) -> ReviewEvent:
        return self._decide(case_id, "accept", author, text, location_mm)

    def needs_fix(self, case_id: str, author: str, text: str,
                  location_mm=None) -> ReviewEvent:
        if not text.strip():
            raise ProjectError("say what needs fixing")
        return self._decide(case_id, "needs_fix", author, text, location_mm)

    def reopen(self, case_id: str, author: str, text: str) -> ReviewEvent:
        c = self.case(case_id)
        if c.state != "accepted":
            raise ProjectError("only an accepted case can be reopened")
        if not text.strip():
            raise ProjectError("say why the case is reopened")
        return self._event(c, "reopen", author, text)

    def comment(self, case_id: str, author: str, text: str, location_mm=None) -> ReviewEvent:
        if not text.strip():
            raise ProjectError("a comment needs text")
        return self._event(self.case(case_id), "comment", author, text, location_mm)

    # ---------------------------------------------------------------- export
    CSV_COLUMNS = ("case", "state", "versions", "latest_version", "latest_author",
                   "latest_time", "last_decision", "decided_by", "decided_at", "comments",
                   "last_note")

    def export_csv(self, out: str | Path) -> Path:
        """One row per case; then the number of objects of the latest version, the model of a
        pre-label and how close the latest version still is to it (lowest Dice over the labels
        in either), and one column per case tag (`tag:<name>`)."""
        from mivt_core.metrics import label_diff

        out = Path(out)
        case_tags = [n for n, t in self.config.tags.items() if t.scope == "case"]
        with open(out, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow([*self.CSV_COLUMNS, "objects", "prelabel_model", "prelabel_dice_min",
                        *(f"tag:{n}" for n in case_tags)])
            for c in self.cases:
                v, d, note = c.latest, c.last_decision, c.last_note
                objs = self.objects(c.id) if v and v.objects else ObjectSet()
                model, dice = "", ""
                first = self.first_model_version(c.id)
                if first is not None:
                    model = first.tool.removeprefix("model:")
                    if v.id == first.id:
                        dice = "1.0000"
                    else:
                        a = sitk.GetArrayFromImage(sitk.ReadImage(str(self.case_dir(c.id) /
                                                                      first.file)))
                        b = sitk.GetArrayFromImage(sitk.ReadImage(str(self.case_dir(c.id) /
                                                                      v.file)))
                        rows = label_diff(a, b, 1.0)
                        dices = [r["dice"] for r in rows if r.get("dice") is not None]
                        dice = f"{min(dices):.4f}" if dices else ""
                w.writerow([c.id, c.state, len(c.versions), v.id if v else "",
                            v.author if v else "", v.time if v else "",
                            d.kind if d else "", d.author if d else "", d.time if d else "",
                            sum(e.kind == "comment" for e in c.events),
                            note.text if note else "", len(objs.objects), model, dice,
                            *(objs.tags.get(n, "") for n in case_tags)])
        return out


def _portable(path: Path, base: Path) -> str:
    """Relative when possible, so a project and its data can move together."""
    try:
        return Path(os.path.relpath(path, base)).as_posix()
    except ValueError:  # another drive on Windows
        return str(path)
