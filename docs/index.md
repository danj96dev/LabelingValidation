# mivt

A native desktop workstation for **verifying medical image segmentations**. It runs fully offline and can
optionally send jobs to a self-hosted or commercial processing server.

!!! note "Placeholder name"
    `mivt` (medical imaging verification toolkit) is a working name. Renaming means changing the package
    names under `packages/` and `build/nuitka/build.py`.

!!! warning "Intended use"
    Research and engineering QA of segmentation outputs. **Not for diagnostic use.**

## Status

| Milestone | Scope | State |
|---|---|---|
| M0 | Packaging spike: PySide6 + VTK + Nuitka on Windows and Linux | Windows passed; Linux not yet tested (CI disabled) |
| M1 | Core verification engine and `mivt verify` CLI | done: [usage](usage/verify.md), [metric spec](reference/metrics.md) |
| M2 | Job runner, local provider, HTML reports | done: [jobs](reference/jobs.md), [report](usage/verify.md#html-report) |
| M3 | Desktop vertical slice | done: [desktop app](usage/desktop.md) |
| M4 | Release hardening: version, SBOM + license gate, notices, traceability | done on Windows: [release checks](build.md#release-checks), [trace matrix](reference/trace.md); Linux build not yet run |
| M5 | Minimal remote backend (FastAPI) | done: [remote processing](usage/remote.md) |

## Where to read next

- [Getting started](getting-started.md): set up, run, test.
- [Verify a segmentation](usage/verify.md): the CLI, with a runnable demo.
- [Review cases in the desktop app](usage/desktop.md): the workstation and its shortcuts.
- [Remote processing](usage/remote.md): run a server, connect to it, and what is sent.
- [Architecture overview](architecture/overview.md): the one-page picture.
- [Build & release](build.md): Nuitka builds, smoke tests and release checks.
