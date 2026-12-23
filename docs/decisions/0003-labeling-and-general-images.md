# 0003: Labeling and medical images in general

**Status:** Accepted (2026-12-23). Supersedes the "verification first, not an annotation tool" positioning in
PRODUCT.md and the MVP scope of the [architecture review](../architecture/review.md).

## Context
M0 to M5 built a verification tool: it reads 3D NIfTI volumes with predicted and reference masks, checks them
against a profile and reports. It cannot create or change a label. Customers who need verified labels usually also
need to produce or correct them. A tool that only checks is a harder sell than one that helps them label their data.

## Decision
mivt becomes a **labeling and verification** tool for medical images in general:

- Mask editing (correction first, then drawing from scratch), object annotations (boxes, points, polygons, tags),
  versions with history, review decisions, and model-assisted pre-labeling.
- Images: 3D volumes, 2D greyscale and 2D colour images, in NIfTI, NRRD, MHA, DICOM and common image formats.
- Verification stays a core strength and is applied to the labels themselves (rules, version comparison,
  inter-annotator agreement).
- Whole-slide pathology and video are evaluated later, not committed.

The plan, milestones L0–L9 and status live in the [labeling plan](../architecture/labeling-plan.md).

## Consequences
- New core modules (`labelops`, project store, general image model) and a Label mode in the desktop.
- New dependencies (pydicom, highdicom, possibly ONNX Runtime), each through the license gate.
- The UI grows. The rules that keep it lean: one layout with two modes, keyboard-first, masks and objects as the
  only annotation model, and every milestone usable on its own.
- Intended use is unchanged: research and engineering, not diagnosis. Labels for training data and quality checks.
- The working name `mivt` ("verification toolkit") should be reconsidered before external use.
