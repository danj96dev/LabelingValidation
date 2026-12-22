# 0001: Native stack

**Status:** Accepted (2026-12-22)

## Context
The app needs volumetric slice views, 3D meshes and long-running computation, all with a responsive UI, offline use,
and a closed-source commercial license.

## Decision
- **PySide6-Essentials** (LGPL-3.0) for the GUI. Not PyQt6, whose GPL would require a commercial license, and not the
  full `PySide6` meta-package, which pulls in add-on modules we don't need and makes licensing harder to audit.
- **VTK** for 2D and 3D rendering, through `QVTKRenderWindowInteractor`. Import specific `vtkmodules.*` rather than `vtk`,
  so builds stay small.
- **Nuitka standalone** (folder) builds. Not onefile: Qt must stay replaceable under the LGPL, and onefile
  self-extractors cause slow starts and antivirus false positives.
- **Python 3.12**, which has the broadest wheel and Nuitka support across the stack.

## Consequences
- The distribution is a folder (zip, installer or AppImage later), not a single file.
- Licensing obligations are listed in `build/THIRD_PARTY_NOTICES.md`; an SBOM gate arrives in M4.
- Render windows must not be re-parented (for example by floating docks), or the OpenGL context can be lost.
