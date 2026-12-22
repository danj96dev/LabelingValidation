"""SimpleITK <-> VTK conversion. Imports only the VTK modules actually used (keeps builds small)."""

from __future__ import annotations

import SimpleITK as sitk
from vtkmodules.util.numpy_support import numpy_to_vtk
from vtkmodules.vtkCommonDataModel import vtkImageData


def sitk_to_vtk(img: sitk.Image) -> vtkImageData:
    """Zero-copy-ish conversion. M0 assumes identity direction; orientation handling lands in M3."""
    arr = sitk.GetArrayFromImage(img)  # z, y, x
    out = vtkImageData()
    out.SetDimensions(img.GetSize())
    out.SetSpacing(img.GetSpacing())
    out.SetOrigin(img.GetOrigin())
    scalars = numpy_to_vtk(arr.ravel(order="C"), deep=True)
    out.GetPointData().SetScalars(scalars)
    return out
