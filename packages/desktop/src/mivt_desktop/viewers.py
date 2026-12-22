"""VTK viewports embedded in Qt."""

from __future__ import annotations

import vtkmodules.qt

vtkmodules.qt.PyQtImpl = "PySide6"

# ruff: noqa: E402  (PyQtImpl must be set before the Qt interactor import)
import vtkmodules.vtkInteractionStyle  # noqa: F401  registers interactor styles
import vtkmodules.vtkRenderingOpenGL2  # noqa: F401  registers the OpenGL backend
from vtkmodules.qt.QVTKRenderWindowInteractor import QVTKRenderWindowInteractor
from vtkmodules.vtkCommonCore import vtkLookupTable
from vtkmodules.vtkCommonDataModel import vtkImageData
from vtkmodules.vtkFiltersCore import vtkPolyDataNormals, vtkWindowedSincPolyDataFilter
from vtkmodules.vtkFiltersGeneral import vtkDiscreteFlyingEdges3D
from vtkmodules.vtkInteractionStyle import vtkInteractorStyleImage
from vtkmodules.vtkRenderingCore import (
    vtkActor,
    vtkImageProperty,
    vtkImageSlice,
    vtkPolyDataMapper,
    vtkRenderer,
)
from vtkmodules.vtkRenderingImage import vtkImageResliceMapper


class SliceView(QVTKRenderWindowInteractor):
    """Axial slice of an intensity image with a label overlay."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.renderer = vtkRenderer()
        self.renderer.SetBackground(0.05, 0.05, 0.07)
        self.GetRenderWindow().AddRenderer(self.renderer)
        self.GetRenderWindow().GetInteractor().SetInteractorStyle(vtkInteractorStyleImage())
        self._mappers: list[vtkImageResliceMapper] = []
        self._center = (0.0, 0.0, 0.0)

    def set_data(self, image: vtkImageData, mask: vtkImageData, window=400.0, level=40.0):
        self.renderer.RemoveAllViewProps()
        self._mappers.clear()
        img_prop = vtkImageProperty()
        img_prop.SetColorWindow(window)
        img_prop.SetColorLevel(level)
        img_prop.SetInterpolationTypeToLinear()
        self.renderer.AddViewProp(self._slice(image, img_prop))

        lut = vtkLookupTable()
        lut.SetNumberOfTableValues(2)
        lut.SetTableRange(0, 1)
        lut.SetTableValue(0, 0, 0, 0, 0)
        lut.SetTableValue(1, 1.0, 0.3, 0.2, 0.45)
        lut.Build()
        mask_prop = vtkImageProperty()
        mask_prop.SetLookupTable(lut)
        mask_prop.UseLookupTableScalarRangeOn()
        mask_prop.SetInterpolationTypeToNearest()
        self.renderer.AddViewProp(self._slice(mask, mask_prop))

        self._center = image.GetCenter()
        self.set_slice_fraction(0.5, image)
        cam = self.renderer.GetActiveCamera()
        cam.ParallelProjectionOn()
        self.renderer.ResetCamera()

    def _slice(self, data: vtkImageData, prop: vtkImageProperty) -> vtkImageSlice:
        mapper = vtkImageResliceMapper()
        mapper.SetInputData(data)
        mapper.SliceFacesCameraOff()
        mapper.SliceAtFocalPointOff()
        mapper.GetSlicePlane().SetNormal(0, 0, 1)
        self._mappers.append(mapper)
        actor = vtkImageSlice()
        actor.SetMapper(mapper)
        actor.SetProperty(prop)
        return actor

    def set_slice_fraction(self, frac: float, image: vtkImageData):
        zmin, zmax = image.GetBounds()[4:6]
        z = zmin + frac * (zmax - zmin)
        for m in self._mappers:
            m.GetSlicePlane().SetOrigin(self._center[0], self._center[1], z)
        self.GetRenderWindow().Render()


class SurfaceView(QVTKRenderWindowInteractor):
    """3D surface extracted from a label mask."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.renderer = vtkRenderer()
        self.renderer.SetBackground(0.08, 0.08, 0.1)
        self.GetRenderWindow().AddRenderer(self.renderer)

    def set_mask(self, mask: vtkImageData, label: int = 1):
        surf = vtkDiscreteFlyingEdges3D()
        surf.SetInputData(mask)
        surf.SetValue(0, label)
        smooth = vtkWindowedSincPolyDataFilter()
        smooth.SetInputConnection(surf.GetOutputPort())
        smooth.SetNumberOfIterations(30)
        smooth.SetPassBand(0.005)
        smooth.NonManifoldSmoothingOn()
        smooth.NormalizeCoordinatesOn()
        normals = vtkPolyDataNormals()
        normals.SetInputConnection(smooth.GetOutputPort())
        normals.SetFeatureAngle(80)
        mapper = vtkPolyDataMapper()
        mapper.SetInputConnection(normals.GetOutputPort())
        mapper.ScalarVisibilityOff()
        actor = vtkActor()
        actor.SetMapper(mapper)
        actor.GetProperty().SetColor(1.0, 0.45, 0.35)
        self.renderer.RemoveAllViewProps()
        self.renderer.AddActor(actor)
        self.renderer.ResetCamera()
        self.GetRenderWindow().Render()
