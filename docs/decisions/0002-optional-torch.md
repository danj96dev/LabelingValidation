# 0002: PyTorch packaging

**Status:** Proposed (2026-12-22). To be decided by measurement before any inference work.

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
