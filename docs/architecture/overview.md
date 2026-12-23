# Architecture overview

The full reasoning is in the [architecture review](review.md). This page is the short version.

```mermaid
flowchart LR
  subgraph Desktop["mivt_desktop (PySide6 + VTK)"]
    UI[Window & viewports] --> Bridge[VerifyService<br/>job events → Qt signals]
  end
  Bridge --> P{{ProcessingProvider}}
  P --> L[LocalProvider<br/>worker subprocess]
  P -. explicit consent .-> R[RemoteProvider<br/>HTTPS]
  R --> S[mivt_server<br/>FastAPI]
  L --> Core[mivt_core<br/>io · verification · reconstruction · reporting]
  S --> Core
```

## Rules

1. **`mivt_core` never imports Qt or FastAPI**, the algorithms (`verify`, `metrics`, `geometry`, `io`) never
   import `jobs`, `providers` or `remote`, and `mivt_desktop` and `mivt_server` never import each other.
   `lint-imports` enforces all three.
2. **Jobs reference files, never in-memory arrays**: a path plus an optional SHA-256, which the runner checks before
   it starts. Local and remote execution use one [contract](../reference/jobs.md), and that is what makes runs
   reproducible.
3. **Jobs run in a subprocess** (`spawn`). The UI thread only renders and handles input.
4. **No automatic upload and no automatic fallback** between local and remote. `RemoteProvider` refuses to send a
   file without a `TransferAuthorization` for it.
5. **Every result carries provenance**: provider, algorithm version, input hashes, config hash and environment.
6. **One loader (SimpleITK), one internal convention (LPS).** NiBabel is used only as a cross-check.

## Packages

| Package | Depends on | Role |
|---|---|---|
| `mivt_core` | NumPy, SciPy, SimpleITK, NiBabel | algorithms, schemas, jobs, providers, CLI |
| `mivt_desktop` | `mivt_core`, PySide6-Essentials, VTK | GUI and rendering |
| `mivt_server` | `mivt_core`, FastAPI, uvicorn | [remote execution](../usage/remote.md) |
