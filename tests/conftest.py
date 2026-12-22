import numpy as np
import pytest
import SimpleITK as sitk


def write_mask(path, arr, spacing=(1.0, 1.0, 1.0), direction=None, origin=None):
    """Write a z,y,x uint8 array as NIfTI and return the path as str."""
    img = sitk.GetImageFromArray(np.asarray(arr, dtype=np.uint8))
    img.SetSpacing(spacing)
    if direction is not None:
        img.SetDirection(direction)
    if origin is not None:
        img.SetOrigin(origin)
    sitk.WriteImage(img, str(path))
    return str(path)


@pytest.fixture
def cube():
    """20^3 array with a 10^3 cube of label 1 at index 5..14."""
    a = np.zeros((20, 20, 20), np.uint8)
    a[5:15, 5:15, 5:15] = 1
    return a
