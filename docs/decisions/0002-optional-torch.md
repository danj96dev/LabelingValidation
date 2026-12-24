# 0002: PyTorch packaging

**Status:** Accepted (2026-12-24): option 3, ONNX Runtime, for local inference. Proposed 2026-12-22.

## Context
Bundling torch is technically possible with Nuitka. The cost is size: CPU-only builds add a few hundred MB, and
CUDA builds add several GB. Building also gets slower, and the CUDA runtime must match the user's driver.
Basic inspection and verification must not depend on torch.

## Options
1. **Separate build variants**: `mivt` (base) and `mivt-gpu` (with CUDA torch). Simplest for users; two builds to test.
2. **Separate worker executable** that speaks the job protocol and is installed alongside the base app. One base build,
   and the worker can be updated on its own.
3. **ONNX Runtime only**: small, and enough for exported models; no training-grade flexibility.

## Leaning
Keep torch out of the base build (it is already in the Nuitka `--nofollow-import-to` list). Before inference work starts,
build a torch variant and record size, build time, startup time and CUDA compatibility on the
[build page](../build.md). Then choose between options 1 and 2.

## Decision (2026-12-24)

**ONNX Runtime in the app; torch nowhere in it.** Measured before deciding: onnxruntime 1.32 (MIT) installs
51 MB with three small dependencies (flatbuffers, protobuf, packaging), runs on CPU on every platform, and loads
any model exported to ONNX, which PyTorch, TensorFlow and nnU-Net can all produce. A CPU torch would add a few
hundred MB, a CUDA one several GB, and the build would have to match the user's driver.

- Customers bring their own models, exported to ONNX, with a small `model.toml` that says how to feed the
  model. mivt ships no trained model, so there is no model licence to manage.
- Models that need a GPU or torch run on a server, behind the same job operation (`segmentation.predict`),
  when that is built (L8). Options 1 and 2 stay possible then.
- Interactive models (click-to-segment) wait for a concrete model choice by the user; the same runtime will
  run them.

**Licence (added 2026-12-24, after the first packaged build).** The licence gate found that every official
onnxruntime build has **Eigen (MPL-2.0)** compiled in. The owner accepted it: the MPL is a file-level copyleft,
Eigen ships unmodified, and the app can still be sold closed source. The obligations (licence text, where
Eigen's source is) are met by the generated notices. Details: [Licences and selling](../licensing.md).
